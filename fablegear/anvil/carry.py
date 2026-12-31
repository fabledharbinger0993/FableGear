"""
fablegear / anvil / carry.py

Carry everything that is not audio from an original file onto a re-encoded copy of it.

Quench (and anything else that pushes a file through ffmpeg) gets back a file whose audio
is what it asked for and whose metadata is whatever ffmpeg's muxer chose to keep. Measured
on real library files, that is not much: the WAV muxer drops the ID3 chunk outright, the
MP3 and AIFF muxers drop every frame ffmpeg has no name for (Serato's GEOB cue and
beat-grid frames, UFID, POPM), downgrade ID3v2.4 to v2.3 and cut multi-value text frames to
their first value, and the FLAC muxer renames comments.

ffmpeg cannot be configured out of this, because it parses tags into a key/value
dictionary and writes a new tag from that. So this module does not ask it to. It takes the
audio from the re-encoded file and every other byte from the original:

  MP3    the original's ID3v2 block, byte for byte, then the new MPEG frames, then the
         original's ID3v1 trailer if it had one.
  WAV    the original's chunks in their original order, with only the format and sample
  AIFF   chunks swapped for the new ones. The ID3 chunk, bext, cue points, sampler loops,
         LIST and anything else pass through untouched.
  FLAC   the new STREAMINFO (and seek table, if the encoder wrote one), then every other
         metadata block of the original: comments, pictures, application blocks, cue sheet.

A seek table cannot be carried: it indexes the old frames. Seeking still works without one.
"""

from __future__ import annotations

from anvil import containers, flac
from anvil.errors import UnsupportedFormat

# Chunks that describe or hold the samples, and so must come from the re-encoded file.
_AUDIO_CHUNKS = {
    containers.WAV: (b"fmt ", b"fact", b"data"),
    containers.AIFF: (b"FVER", b"COMM", b"SSND"),
}
_SAMPLE_CHUNK = {containers.WAV: b"data", containers.AIFF: b"SSND"}

_FLAC_STREAMINFO = 0
_FLAC_PADDING = 1
_FLAC_SEEKTABLE = 3

_ID3V1_SIZE = 128


def carry_metadata(original: bytes, rewritten: bytes) -> bytes:
    """
    Return `rewritten`'s audio wrapped in `original`'s metadata.

    Both must be the same container. Raises UnsupportedFormat for a container this module
    has no recipe for (Ogg, MP4) or a mismatched pair, and CorruptHeader if either file's
    structure cannot be walked; the caller must then keep the original file.
    """
    kind = containers.sniff(original)
    if containers.sniff(rewritten) != kind:
        raise UnsupportedFormat("re-encoded file is not the same container as the original")
    if kind == containers.MP3:
        return _carry_mp3(original, rewritten)
    if kind in _AUDIO_CHUNKS:
        return _carry_chunked(original, rewritten, kind)
    if kind == containers.FLAC:
        return _carry_flac(original, rewritten)
    raise UnsupportedFormat(f"no metadata carry-over for {kind} files")


def _id3v1(data: bytes) -> bytes:
    tail = data[-_ID3V1_SIZE:]
    return tail if len(data) > _ID3V1_SIZE and tail[:3] == b"TAG" else b""


def _carry_mp3(original: bytes, rewritten: bytes) -> bytes:
    tag = containers.extract_id3(original, containers.MP3) or b""
    new_tag = containers.extract_id3(rewritten, containers.MP3) or b""
    audio = rewritten[len(new_tag):]
    trailer = _id3v1(audio)
    if trailer:
        audio = audio[:-_ID3V1_SIZE]
    return tag + audio + _id3v1(original)


def _carry_chunked(original: bytes, rewritten: bytes, kind: str) -> bytes:
    endian, container_id, _id3_chunk = containers._chunk_config(kind)
    audio_ids = _AUDIO_CHUNKS[kind]
    sample_id = _SAMPLE_CHUNK[kind]

    new_audio = {
        chunk_id: payload
        for chunk_id, payload in containers._parse_chunks(rewritten, endian)
        if chunk_id in audio_ids
    }
    if sample_id not in new_audio:
        raise UnsupportedFormat("re-encoded file has no sample chunk")

    out: list[tuple[bytes, bytes]] = []
    placed: set[bytes] = set()
    for chunk_id, payload in containers._parse_chunks(original, endian):
        if chunk_id not in audio_ids:
            out.append((chunk_id, payload))
        elif chunk_id in new_audio and chunk_id not in placed:
            out.append((chunk_id, new_audio[chunk_id]))
            placed.add(chunk_id)
        # An audio chunk the new file does not have (a 'fact' the encoder did not write, a
        # second 'data') describes samples that no longer exist, so it is dropped.

    # Audio chunks only the new file has go in ahead of the samples, where a reader that
    # needs the format before the data will find them.
    missing = [(cid, new_audio[cid]) for cid in audio_ids if cid in new_audio and cid not in placed]
    if missing:
        at = next((i for i, (cid, _p) in enumerate(out) if cid == sample_id), len(out))
        out[at:at] = [item for item in missing if item[0] != sample_id]
        if sample_id not in placed:
            out.append((sample_id, new_audio[sample_id]))

    # The form type travels with the format chunk: big-endian AIFF vs AIFF-C is the encoder's call.
    return containers._build_chunks(container_id, rewritten[8:12], out, endian)


def _carry_flac(original: bytes, rewritten: bytes) -> bytes:
    old_blocks, _old_audio = flac._parse_blocks(original)
    new_blocks, new_audio = flac._parse_blocks(rewritten)

    streaminfo = [b for b in new_blocks if b[0] == _FLAC_STREAMINFO]
    if not streaminfo:
        raise UnsupportedFormat("re-encoded FLAC has no STREAMINFO block")
    seektable = [b for b in new_blocks if b[0] == _FLAC_SEEKTABLE]
    kept = [
        b for b in old_blocks
        if b[0] not in (_FLAC_STREAMINFO, _FLAC_SEEKTABLE, _FLAC_PADDING)
    ]
    return flac._build_blocks([streaminfo[0], *seektable, *kept]) + rewritten[new_audio:]
