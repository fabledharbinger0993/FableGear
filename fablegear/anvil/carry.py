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
         original's trailing tags if it had any (APEv2, Lyrics3, ID3v1).
  WAV    the original's chunks in their original order, with only the format and sample
  AIFF   chunks swapped for the new ones. The ID3 chunk, bext, cue points, sampler loops,
         LIST and anything else pass through untouched.
  FLAC   the new STREAMINFO (and seek table, if the encoder wrote one), then every other
         metadata block of the original: comments, pictures, application blocks, cue sheet.

A seek table cannot be carried: it indexes the old frames. Seeking still works without one.

One kind of tag must NOT be carried when the caller has changed the level of the audio:
a stored loudness measurement (ReplayGain, MP3Gain's undo record, ID3's relative-volume
frames, Opus-style R128 gains). It describes the old samples, and a player that honours it
would turn the levelled file up or down a second time. `carry_metadata(...,
drop_loudness=True)` leaves those out; with nothing of the kind in the file the result is
still byte for byte the original's metadata.
"""

from __future__ import annotations

import struct

from anvil import containers, flac, id3
from anvil.errors import AnvilError, UnsupportedFormat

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
_LYRICS3V1_MAX = 5100 + 20      # the v1 format caps lyrics at 5,100 bytes
_APE_FOOTER_SIZE = 32
_APE_HAS_HEADER = 1 << 31


# Stored loudness measurements, by the name they go under in ID3 TXXX frames, APE items and
# Vorbis comments (all compared upper-case), and the ID3 frames that do the same job.
_LOUDNESS_PREFIXES = ("REPLAYGAIN_", "MP3GAIN_", "R128_")
_LOUDNESS_FRAMES = frozenset({"RVA2", "RVAD", "RGAD"})


def _is_loudness_name(name: str) -> bool:
    return name.upper().startswith(_LOUDNESS_PREFIXES)


def carry_metadata(original: bytes, rewritten: bytes, *, drop_loudness: bool = False) -> bytes:
    """
    Return `rewritten`'s audio wrapped in `original`'s metadata.

    drop_loudness: leave out stored loudness measurements (see the module docstring). Set it
    whenever `rewritten`'s level differs from `original`'s.

    Both must be the same container. Raises UnsupportedFormat for a container this module
    has no recipe for (Ogg, MP4) or a mismatched pair, and CorruptHeader if either file's
    structure cannot be walked; the caller must then keep the original file.
    """
    kind = containers.sniff(original)
    if containers.sniff(rewritten) != kind:
        raise UnsupportedFormat("re-encoded file is not the same container as the original")
    if kind == containers.MP3:
        carried = _carry_mp3(original, rewritten, drop_loudness)
    elif kind in _AUDIO_CHUNKS:
        carried = _carry_chunked(original, rewritten, kind)
    elif kind == containers.FLAC:
        carried = _carry_flac(original, rewritten)
        return _flac_without_loudness(carried) if drop_loudness else carried
    else:
        raise UnsupportedFormat(f"no metadata carry-over for {kind} files")
    return _id3_without_loudness(carried, kind) if drop_loudness else carried


def _id3_without_loudness(data: bytes, kind: str) -> bytes:
    """`data` with loudness frames removed from its ID3v2 tag; `data` itself if it has none."""
    blob = containers.extract_id3(data, kind)
    if not blob:
        return data
    try:
        tag = id3.parse_tag(blob)
    except (AnvilError, ValueError):
        return data     # a tag Anvil cannot read (ID3v2.2) is carried as it stands
    kept = []
    for frame in tag.frames:
        if frame.id in _LOUDNESS_FRAMES:
            continue
        if frame.id == "TXXX":
            try:
                description, _value = id3.decode_txxx(frame.data)
            except (AnvilError, ValueError, UnicodeError):
                description = ""
            if _is_loudness_name(description):
                continue
        kept.append(frame)
    if len(kept) == len(tag.frames):
        return data
    if any(frame.flags & 0x00FF for frame in kept):
        # A compressed, encrypted or grouped frame: Anvil writes frames without flags, so
        # re-serialising would make that frame unreadable. Keep the whole tag as it stands.
        return data
    tag.frames = kept
    return containers.install_id3(data, kind, id3.serialize_tag(tag))


def _flac_without_loudness(data: bytes) -> bytes:
    comments = flac.read_comments(data)
    kept = [(name, value) for name, value in comments if not _is_loudness_name(name)]
    return data if len(kept) == len(comments) else flac.write_comments(data, kept)


def _ape_without_loudness(tag: bytes) -> bytes:
    """
    An APEv2 tag (as found at the end of an MP3) without its loudness items. Returns the
    tag unchanged if it has none or cannot be walked, and b"" if nothing else was in it.
    """
    footer = tag[-_APE_FOOTER_SIZE:]
    has_header = bool(int.from_bytes(footer[20:24], "little") & _APE_HAS_HEADER)
    count = int.from_bytes(footer[16:20], "little")
    body = tag[_APE_FOOTER_SIZE if has_header else 0:-_APE_FOOTER_SIZE]

    kept: list[bytes] = []
    pos = 0
    for _ in range(count):
        key_end = body.find(b"\x00", pos + 8)
        if pos + 8 > len(body) or key_end < 0:
            return tag
        end = key_end + 1 + int.from_bytes(body[pos:pos + 4], "little")
        if end > len(body):
            return tag
        if not _is_loudness_name(body[pos + 8:key_end].decode("ascii", "replace")):
            kept.append(body[pos:end])
        pos = end
    if pos != len(body) or len(kept) == count:
        return tag
    if not kept:
        return b""

    items = b"".join(kept)

    def block(original: bytes) -> bytes:
        return original[:12] + struct.pack("<II", len(items) + _APE_FOOTER_SIZE, len(kept)) + original[20:]

    return (block(tag[:_APE_FOOTER_SIZE]) if has_header else b"") + items + block(footer)


def _mp3_trailer_without_loudness(trailer: bytes) -> bytes:
    """The trailing tag stack with loudness items taken out of its APEv2 tag, if it has one."""
    rest = _mp3_trailer_start(trailer, ape=False)      # where Lyrics3 / ID3v1 begin
    ape_start = _mp3_trailer_start(trailer)
    if ape_start == rest:
        return trailer
    return trailer[:ape_start] + _ape_without_loudness(trailer[ape_start:rest]) + trailer[rest:]


def _mp3_trailer_start(data: bytes, floor: int = 0, *, ape: bool = True) -> int:
    """
    Where an MP3's trailing tags begin (len(data) when it has none).

    Tags are stacked at the end of the file in a fixed order, so they are peeled off from
    the back: ID3v1 (128 bytes, "TAG"), then Lyrics3 (v2 ends "LYRICS200" after a six-digit
    size, v1 ends "LYRICSEND"), then APEv2 (a 32-byte "APETAGEX" footer that gives the
    tag's size, plus a 32-byte header when the footer says there is one). Nothing at or
    before `floor` (the end of the ID3v2 tag) is ever treated as a trailer. With ape=False
    the APE tag is not peeled, which gives where the tags after it begin.
    """
    end = len(data)
    if end - floor > _ID3V1_SIZE and data[end - _ID3V1_SIZE:end - _ID3V1_SIZE + 3] == b"TAG":
        end -= _ID3V1_SIZE

    if end - floor >= 15 and data[end - 9:end] == b"LYRICS200":
        digits = data[end - 15:end - 9]
        if digits.isdigit() and 0 < int(digits) + 15 <= end - floor:
            end -= int(digits) + 15
    elif end - floor >= 20 and data[end - 9:end] == b"LYRICSEND":
        begin = data.rfind(b"LYRICSBEGIN", max(floor, end - _LYRICS3V1_MAX), end)
        if begin >= 0:
            end = begin

    if ape and end - floor >= _APE_FOOTER_SIZE and data[end - _APE_FOOTER_SIZE:end - _APE_FOOTER_SIZE + 8] == b"APETAGEX":
        footer = data[end - _APE_FOOTER_SIZE:end]
        size = int.from_bytes(footer[12:16], "little")       # items + footer
        flags = int.from_bytes(footer[20:24], "little")
        if flags & _APE_HAS_HEADER:
            size += _APE_FOOTER_SIZE
        if _APE_FOOTER_SIZE <= size <= end - floor:
            end -= size
    return end


def _carry_mp3(original: bytes, rewritten: bytes, drop_loudness: bool = False) -> bytes:
    tag = containers.extract_id3(original, containers.MP3) or b""
    new_tag = containers.extract_id3(rewritten, containers.MP3) or b""
    audio = rewritten[len(new_tag):_mp3_trailer_start(rewritten, len(new_tag))]
    trailer = original[_mp3_trailer_start(original, len(tag)):]
    if drop_loudness:
        trailer = _mp3_trailer_without_loudness(trailer)
    return tag + audio + trailer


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
        if kind == containers.WAV and chunk_id == b"LIST" and payload[:4] == b"wavl":
            # A 'wavl' list holds the samples themselves (data and silence chunks). Carrying it
            # would leave the old, unlevelled audio in the file beside the new.
            raise UnsupportedFormat("WAV keeps its samples in a LIST/wavl chunk; not rewriting")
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
