"""
Quench must hand a levelled file back with every tag it came in with.

Found on 24 real library tracks (2026-12-31): 5 of 5 rewritten files lost tags. WAV lost its
whole ID3 chunk; MP3 and AIFF lost Serato's GEOB cue and beat-grid frames, UFID and COMM,
came back as ID3v2.3 and had multi-value frames cut to one value; FLAC had `comment` renamed.
ffmpeg rebuilds tags from the fields it knows, so the fix carries the original's metadata
over byte for byte (anvil/carry.py). These tests build each case with a real ffmpeg.
"""
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2] / "fablegear"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import mutagen
import mutagen.flac
import mutagen.id3 as mid3

import quench
from anvil import containers, flac
from anvil.carry import carry_metadata
from anvil.errors import UnsupportedFormat
from quench import api as quench_api

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

JPEG = b"\xff\xd8\xff\xe0" + b"cover-art-bytes" * 40 + b"\xff\xd9"
GAIN_DB = -6.0


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
                   check=True, capture_output=True)


def _tone(path: Path, codec: list[str]) -> Path:
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=44100",
            "-ac", "2", "-map_metadata", "-1", *codec, str(path))
    return path


def _pcm(path: Path) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", "s16le", "-"],
        check=True, capture_output=True,
    ).stdout


def _rich_id3() -> mid3.ID3:
    """The frames a DJ library actually carries, including the ones ffmpeg has no name for."""
    tag = mid3.ID3()
    tag.add(mid3.TIT2(encoding=3, text="Tone"))
    tag.add(mid3.TPE1(encoding=3, text=["Serum", "Paul T"]))          # multi-value
    tag.add(mid3.TBPM(encoding=3, text="174"))
    tag.add(mid3.TKEY(encoding=3, text="8A"))
    tag.add(mid3.TDRL(encoding=3, text="2019-03-01"))                 # v2.4-only frame
    tag.add(mid3.TXXX(encoding=3, desc="ARTISTS", text=["Serum", "Paul T"]))
    tag.add(mid3.COMM(encoding=3, lang="eng", desc="", text="peak time"))
    tag.add(mid3.UFID(owner="http://musicbrainz.org", data=b"0f3c-mbid"))
    tag.add(mid3.POPM(email="rating@example.invalid", rating=196, count=3))
    tag.add(mid3.PRIV(owner="TRAKTOR4", data=b"\x00\x01traktor"))
    tag.add(mid3.WPUB(url="https://label.example.invalid"))
    for name in ("Serato Markers2", "Serato BeatGrid", "Serato Overview"):
        tag.add(mid3.GEOB(encoding=0, mime="application/octet-stream", desc=name,
                          data=name.encode() + bytes(range(256))))
    tag.add(mid3.APIC(encoding=0, mime="image/jpeg", type=3, desc="", data=JPEG))
    return tag


def _id3_blob(tmp_path: Path) -> bytes:
    scratch = tmp_path / "tag-only.mp3"
    scratch.write_bytes(b"")
    _rich_id3().save(scratch, v2_version=4)
    return scratch.read_bytes()


def _make_mp3(tmp_path: Path) -> Path:
    path = _tone(tmp_path / "t.mp3", ["-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "0"])
    _rich_id3().save(path, v2_version=4, v1=2)  # v1=2: also write an ID3v1 trailer
    return path


def _make_chunked(tmp_path: Path, name: str, codec: str, kind: str, extra: list[tuple[bytes, bytes]]) -> Path:
    path = _tone(tmp_path / name, ["-c:a", codec])
    endian, container_id, id3_chunk = containers._chunk_config(kind)
    data = path.read_bytes()
    chunks = [c for c in containers._parse_chunks(data, endian) if c[0] != b"LIST"]
    chunks = [*extra[:1], *chunks, *extra[1:], (id3_chunk, _id3_blob(tmp_path))]
    path.write_bytes(containers._build_chunks(container_id, data[8:12], chunks, endian))
    return path


def _make_wav(tmp_path: Path) -> Path:
    cue = struct.pack("<I", 1) + struct.pack("<II4sIII", 1, 44100, b"data", 0, 0, 44100)
    bext = b"FableGear test".ljust(602, b"\x00")
    info = b"INFO" + b"INAM" + struct.pack("<I", 4) + b"Tone"
    return _make_chunked(tmp_path, "t.wav", "pcm_s16le", containers.WAV,
                         [(b"bext", bext), (b"cue ", cue), (b"LIST", info), (b"odd ", b"abc")])


def _make_aiff(tmp_path: Path) -> Path:
    marker = struct.pack(">HhIB", 1, 1, 44100, 4) + b"drop" + b"\x00"
    return _make_chunked(tmp_path, "t.aiff", "pcm_s16be", containers.AIFF,
                         [(b"NAME", b"Tone"), (b"MARK", marker)])


def _make_flac(tmp_path: Path) -> Path:
    path = _tone(tmp_path / "t.flac", ["-c:a", "flac", "-sample_fmt", "s16"])
    audio = mutagen.flac.FLAC(path)
    audio["title"] = "Tone"
    audio["artist"] = ["Serum", "Paul T"]
    audio["comment"] = "peak time"
    audio["bpm"] = "174"
    audio["initialkey"] = "8A"
    audio["SERATO_MARKERS_V2"] = "YXBwbGljYXRpb24vb2N0ZXQtc3RyZWFt"
    picture = mutagen.flac.Picture()
    picture.type, picture.mime, picture.data = 3, "image/jpeg", JPEG
    audio.add_picture(picture)
    audio.save()
    return path


def _non_audio(path: Path) -> object:
    """Everything in the file that is not samples, in a form two files can be compared by."""
    data = path.read_bytes()
    kind = containers.sniff(data)
    if kind == containers.MP3:
        tail = data[-128:] if data[-128:-125] == b"TAG" else b""
        return containers.extract_id3(data, kind), tail
    if kind == containers.FLAC:
        blocks, _audio = flac._parse_blocks(data)
        return [b for b in blocks if b[0] not in (0, 1, 3)]
    endian, _cid, _id3 = containers._chunk_config(kind)
    return [c for c in containers._parse_chunks(data, endian)
            if c[0] not in (b"fmt ", b"fact", b"data", b"FVER", b"COMM", b"SSND")]


MAKERS = {"mp3": _make_mp3, "wav": _make_wav, "aiff": _make_aiff, "flac": _make_flac}


@pytest.mark.parametrize("fmt", sorted(MAKERS))
def test_levelling_keeps_every_byte_that_is_not_audio(tmp_path, fmt):
    path = MAKERS[fmt](tmp_path)
    before = _non_audio(path)
    before_pcm = _pcm(path)
    before_tags = mutagen.File(path).tags.pprint()
    assert before  # the fixture really carries metadata

    quench.apply_gain(path, GAIN_DB)

    assert _non_audio(path) == before
    assert mutagen.File(path).tags.pprint() == before_tags
    after_pcm = _pcm(path)
    assert after_pcm != before_pcm                      # the gain was applied
    if fmt != "mp3":                                    # lossless: not one sample more or fewer
        assert len(after_pcm) == len(before_pcm)
    assert not list(tmp_path.glob("*.bak"))


def test_levelled_audio_is_the_requested_gain(tmp_path):
    """Carrying tags must not carry the old samples with them."""
    path = _make_wav(tmp_path)
    before = quench.measure(path)
    quench.apply_gain(path, GAIN_DB)
    after = quench.measure(path)
    assert after.integrated_lufs == pytest.approx(before.integrated_lufs + GAIN_DB, abs=0.2)


def test_untagged_mp3_stays_untagged(tmp_path):
    path = _tone(tmp_path / "bare.mp3", ["-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "0"])
    assert path.read_bytes()[:3] != b"ID3"
    quench.apply_gain(path, GAIN_DB)
    assert path.read_bytes()[:3] != b"ID3"              # ffmpeg's own tag was not left behind


def test_failed_carry_over_leaves_the_original_alone(tmp_path, monkeypatch):
    path = _make_mp3(tmp_path)
    original = path.read_bytes()

    def refuse(_original, _rewritten):
        raise UnsupportedFormat("simulated")

    monkeypatch.setattr(quench_api, "carry_metadata", refuse)
    with pytest.raises(quench.RewriteFailed):
        quench.apply_gain(path, GAIN_DB)

    assert path.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ["t.mp3"]


def test_carry_refuses_a_mismatched_pair(tmp_path):
    wav = _make_wav(tmp_path).read_bytes()
    mp3 = _make_mp3(tmp_path).read_bytes()
    with pytest.raises(UnsupportedFormat):
        carry_metadata(wav, mp3)


# ── Tags stacked at the end of an MP3 ────────────────────────────────────────

def _ape_tag(items: dict[str, str], *, header: bool) -> bytes:
    body = b"".join(
        struct.pack("<II", len(value.encode()), 0) + key.encode() + b"\x00" + value.encode()
        for key, value in items.items()
    )
    def block(flags: int) -> bytes:
        return b"APETAGEX" + struct.pack("<IIII", 2000, len(body) + 32, len(items), flags) + bytes(8)
    has_header = 1 << 31
    if not header:
        return body + block(0)
    return block(has_header | (1 << 29)) + body + block(has_header)


def _lyrics3v2() -> bytes:
    fields = b"LYR00012la la la la\n"
    body = b"LYRICSBEGIN" + fields
    return body + f"{len(body):06d}".encode() + b"LYRICS200"


@pytest.mark.parametrize("trailer", [
    pytest.param(lambda: _ape_tag({"Mood": "dark", "Source": "vinyl rip"}, header=True), id="ape"),
    pytest.param(lambda: _ape_tag({"Mood": "dark"}, header=False), id="ape-no-header"),
    pytest.param(_lyrics3v2, id="lyrics3v2"),
    pytest.param(lambda: b"LYRICSBEGINla la la" + b"LYRICSEND", id="lyrics3v1"),
    pytest.param(lambda: _ape_tag({"Mood": "dark"}, header=True) + _lyrics3v2(), id="ape+lyrics3"),
])
@pytest.mark.parametrize("id3v1", [True, False])
def test_levelling_an_mp3_keeps_the_tags_stacked_at_its_end(tmp_path, trailer, id3v1):
    path = _make_mp3(tmp_path)
    data = path.read_bytes()
    assert data[-128:-125] == b"TAG"
    body, v1 = data[:-128], data[-128:]
    extra = trailer()
    path.write_bytes(body + extra + (v1 if id3v1 else b""))
    tail = extra + (v1 if id3v1 else b"")
    head = containers.extract_id3(data, containers.MP3)

    quench.apply_gain(path, GAIN_DB)

    after = path.read_bytes()
    assert after.endswith(tail) and after.startswith(head)
    assert after.count(extra) == 1


def test_audio_that_merely_ends_like_a_tag_is_not_cut(tmp_path):
    """A bogus APE footer whose size runs past the start of the file is audio, not a tag."""
    fake = b"APETAGEX" + struct.pack("<IIII", 2000, 10**9, 1, 0) + bytes(8)
    from anvil.carry import _mp3_trailer_start
    assert _mp3_trailer_start(b"\xff\xfb" * 400 + fake) == 800 + len(fake)
    assert _mp3_trailer_start(b"\xff\xfb" * 400) == 800


def test_a_wav_that_keeps_its_samples_in_a_list_is_refused(tmp_path):
    path = _make_wav(tmp_path)
    data = path.read_bytes()
    chunks = [*containers._parse_chunks(data, "little"), (b"LIST", b"wavl" + b"data" + struct.pack("<I", 4) + bytes(4))]
    path.write_bytes(containers._build_chunks(b"RIFF", data[8:12], chunks, "little"))
    original = path.read_bytes()

    with pytest.raises(quench.RewriteFailed):
        quench.apply_gain(path, GAIN_DB)
    assert path.read_bytes() == original


def test_a_file_changed_while_it_is_levelled_is_left_as_it_now_is(tmp_path, monkeypatch):
    path = _make_mp3(tmp_path)
    real_carry = quench_api._carry_metadata_onto

    def retag_meanwhile(original, rewritten):
        real_carry(original, rewritten)
        tags = mid3.ID3(original)
        tags.add(mid3.TIT2(encoding=3, text="Renamed while levelling"))
        tags.save(original)

    monkeypatch.setattr(quench_api, "_carry_metadata_onto", retag_meanwhile)
    with pytest.raises(quench.RewriteFailed, match="changed while"):
        quench.apply_gain(path, GAIN_DB)

    assert str(mid3.ID3(path)["TIT2"]) == "Renamed while levelling"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["t.mp3"]


# ── Stored loudness measurements are the one thing left behind ───────────────
# A ReplayGain value describes the audio before the gain. Carried over, a player that
# honours it would turn the levelled file up or down a second time.

def _without(lines: str, *needles: str) -> list[str]:
    return [ln for ln in lines.splitlines() if not any(n in ln.upper() for n in needles)]


def _add_id3_loudness(path: Path) -> None:
    audio = None if path.suffix == ".mp3" else mutagen.File(path)
    tags = mid3.ID3(path) if audio is None else audio.tags
    tags.add(mid3.TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text="-7.20 dB"))
    tags.add(mid3.TXXX(encoding=3, desc="replaygain_track_peak", text="0.988553"))
    tags.add(mid3.TXXX(encoding=3, desc="MP3GAIN_UNDO", text="+004,+004,N"))
    tags.add(mid3.RVA2(desc="track", channel=1, gain=-7.2, peak=0.98))
    if audio is None:
        tags.save(path, v2_version=4)
    else:
        audio.save(v2_version=4)


@pytest.mark.parametrize("fmt", ["mp3", "wav", "aiff"])
def test_levelling_drops_stale_loudness_frames_and_nothing_else(tmp_path, fmt):
    path = MAKERS[fmt](tmp_path)
    plain = mutagen.File(path).tags.pprint()
    _add_id3_loudness(path)
    assert "REPLAYGAIN" in mutagen.File(path).tags.pprint().upper()

    quench.apply_gain(path, GAIN_DB)

    after = mutagen.File(path).tags.pprint()
    assert not any(word in after.upper() for word in ("REPLAYGAIN", "MP3GAIN", "RVA2"))
    assert sorted(after.splitlines()) == sorted(plain.splitlines())


def test_levelling_a_flac_drops_stale_loudness_comments_and_nothing_else(tmp_path):
    path = _make_flac(tmp_path)
    plain = mutagen.File(path).tags.pprint()
    audio = mutagen.flac.FLAC(path)
    audio["REPLAYGAIN_TRACK_GAIN"] = "-7.20 dB"
    audio["replaygain_album_peak"] = "0.98"
    audio["R128_TRACK_GAIN"] = "-512"
    audio.save()
    pictures = len(mutagen.flac.FLAC(path).pictures)

    quench.apply_gain(path, GAIN_DB)

    after = mutagen.flac.FLAC(path)
    assert sorted(after.tags.pprint().splitlines()) == sorted(plain.splitlines())
    assert len(after.pictures) == pictures


def test_an_ape_tag_keeps_everything_but_its_loudness_items(tmp_path):
    from anvil.carry import _ape_without_loudness
    for header in (True, False):
        mixed = _ape_tag({"Mood": "dark", "REPLAYGAIN_TRACK_GAIN": "-7.2 dB",
                          "mp3gain_minmax": "089,178", "Source": "vinyl rip"}, header=header)
        assert _ape_without_loudness(mixed) == _ape_tag({"Mood": "dark", "Source": "vinyl rip"}, header=header)
        only = _ape_tag({"REPLAYGAIN_TRACK_GAIN": "-7.2 dB", "MP3GAIN_UNDO": "+004,+004,N"}, header=header)
        assert _ape_without_loudness(only) == b""
        clean = _ape_tag({"Mood": "dark"}, header=header)
        assert _ape_without_loudness(clean) is clean


def test_levelling_an_mp3_drops_loudness_from_its_ape_tag(tmp_path):
    path = _make_mp3(tmp_path)
    data = path.read_bytes()
    body, v1 = data[:-128], data[-128:]
    path.write_bytes(body + _ape_tag({"Mood": "dark", "REPLAYGAIN_TRACK_GAIN": "-7.2 dB"}, header=True) + v1)

    quench.apply_gain(path, GAIN_DB)

    after = path.read_bytes()
    assert after.endswith(_ape_tag({"Mood": "dark"}, header=True) + v1)
    assert b"REPLAYGAIN" not in after


def test_carry_keeps_loudness_tags_unless_told_the_level_changed(tmp_path):
    path = _make_mp3(tmp_path)
    _add_id3_loudness(path)
    data = path.read_bytes()
    assert b"REPLAYGAIN_TRACK_GAIN" in carry_metadata(data, data)
    assert b"REPLAYGAIN_TRACK_GAIN" not in carry_metadata(data, data, drop_loudness=True)


def test_a_tag_with_a_flagged_frame_is_carried_untouched():
    # Anvil writes frames without flags, so dropping a loudness frame from a tag that also
    # holds a compressed or encrypted frame would leave that frame unreadable.
    from anvil import id3
    from anvil.carry import _id3_without_loudness
    from anvil.containers import MP3

    def tag(flags):
        return id3.ID3Tag(version=4, frames=[
            id3.Frame("TXXX", id3.encode_txxx("REPLAYGAIN_TRACK_GAIN", "-7.2 dB", 4)),
            id3.Frame("GEOB", b"\x00\x00\x00\x10opaque-compressed", flags),
        ])

    plain = id3.serialize_tag(tag(0)) + b"\xff\xfb\x90\x44" + bytes(400)
    assert b"REPLAYGAIN" not in _id3_without_loudness(plain, MP3)

    blob = bytearray(id3.serialize_tag(tag(0)))
    at = blob.index(b"GEOB")
    blob[at + 9] = 0x08  # the v2.4 "compressed" format flag
    flagged = bytes(blob) + b"\xff\xfb\x90\x44" + bytes(400)
    assert id3.parse_tag(flagged[:len(blob)]).frames[1].flags == 0x08
    assert _id3_without_loudness(flagged, MP3) is flagged
