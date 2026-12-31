"""
Anvil's Ogg support (container family B, second half) -- Vorbis and Opus.

The re-paging in ogg.py is the riskiest code in Anvil: growing or shrinking
the comment packet forces the entire page layout to be recomputed, and a
mistake there produces a file that looks fine to a lenient parser but fails a
real decoder or corrupts audio. These tests check both: that fields round
-trip, and that decodability + audio content survive rewriting untouched.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import anvil
from anvil import TrackFields
from anvil.ogg import _packets_from_pages, _parse_pages


def _require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed — skipping Ogg fixture test")


def _decode_pcm(path: Path) -> bytes:
    out = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-f", "s16le", "-"],
        check=True, capture_output=True,
    )
    return out.stdout


@pytest.fixture
def vorbis_file(tmp_path: Path) -> Path:
    _require_ffmpeg()
    path = tmp_path / "test.ogg"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=1", "-ac", "2",
         "-c:a", "vorbis", "-q:a", "2", "-strict", "-2", str(path)],
        check=True, capture_output=True,
    )
    return path


@pytest.fixture
def opus_file(tmp_path: Path) -> Path:
    _require_ffmpeg()
    path = tmp_path / "test.opus"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=1", "-c:a", "libopus", str(path)],
        check=True, capture_output=True,
    )
    return path


@pytest.mark.parametrize("fixture_name", ["vorbis_file", "opus_file"])
def test_write_then_read_round_trips(fixture_name, request):
    path = request.getfixturevalue(fixture_name)
    anvil.write_fields(
        path,
        TrackFields(title="Midnight Drive", artist="Test Artist", bpm=128.5, initial_key="Am"),
    )
    fields = anvil.read_fields(path)
    assert fields.title == "Midnight Drive"
    assert fields.artist == "Test Artist"
    assert fields.bpm == pytest.approx(128.5)
    assert fields.initial_key == "Am"


@pytest.mark.parametrize("fixture_name", ["vorbis_file", "opus_file"])
def test_rewrite_preserves_decodable_audio(fixture_name, request):
    """The defect this guards: a page-layout bug that still parses as valid
    Ogg but silently corrupts or truncates the actual audio samples."""
    path = request.getfixturevalue(fixture_name)
    before_pcm = _decode_pcm(path)

    anvil.write_fields(path, TrackFields(bpm=140.0), force=True)

    after_pcm = _decode_pcm(path)
    # Exactly the same samples, and the same number of them. An earlier version of this
    # test compared only the shared prefix, which hid a rewrite that decoded 1,024 frames
    # short because re-packed audio pages carried the wrong granule position.
    assert len(before_pcm) > 0
    assert after_pcm == before_pcm


def _long_file(tmp_path: Path, codec_args: list[str], name: str) -> Path:
    """Long enough for many audio pages, so a re-paging bug has page boundaries to move."""
    _require_ffmpeg()
    path = tmp_path / name
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=30", "-ac", "2", *codec_args, str(path)],
        check=True, capture_output=True,
    )
    return path


def _audio_pages(data: bytes, header_packets: int) -> list[tuple[int, int, bytes, bytes]]:
    """(flags, granule, segment table, body) of every page after the header pages."""
    pages = _parse_pages(data)
    done = 0
    for index, page in enumerate(pages):
        done += sum(1 for length in page.segments if length < 255)
        if done >= header_packets:
            return [(p.flags, p.granule, bytes(p.segments), bytes(p.data)) for p in pages[index + 1:]]
    raise AssertionError("no audio pages found")


@pytest.mark.parametrize(
    ("codec_args", "name", "header_packets"),
    [(["-c:a", "vorbis", "-q:a", "2", "-strict", "-2"], "long.ogg", 3),
     (["-c:a", "libopus"], "long.opus", 2)],
)
@pytest.mark.parametrize("title_len", [12, 150_000])
def test_rewrite_leaves_every_audio_page_as_it_was(tmp_path, codec_args, name, header_packets, title_len):
    """A tag write must not move a packet between pages or restamp a granule position.

    title_len 150_000 makes the comment packet span several pages, so the audio pages'
    sequence numbers shift: the one field of theirs that is allowed to change.
    """
    path = _long_file(tmp_path, codec_args, name)
    before = path.read_bytes()
    before_pcm = _decode_pcm(path)
    audio_before = _audio_pages(before, header_packets)
    assert len(audio_before) > 3

    anvil.write_fields(path, TrackFields(title="T" * title_len, bpm=140.0), force=True)

    after = path.read_bytes()
    assert _audio_pages(after, header_packets) == audio_before
    seqs = [p.seq for p in _parse_pages(after)]
    assert seqs == list(range(len(seqs)))
    assert _decode_pcm(path) == before_pcm
    assert anvil.read_fields(path).title == "T" * title_len

    # And back down again: fewer header pages, audio still untouched.
    anvil.write_fields(path, TrackFields(title="Short"), force=True)
    assert _audio_pages(path.read_bytes(), header_packets) == audio_before
    assert _decode_pcm(path) == before_pcm


def test_headers_sharing_a_page_with_audio_are_refused(vorbis_file):
    """Re-paging audio is how granule positions went wrong, so a file that would need it
    (it breaks the encapsulation spec) is refused instead."""
    from anvil.errors import UnsupportedFormat
    from anvil.ogg import _build_pages, write_comments

    pages = _parse_pages(vorbis_file.read_bytes())
    packets, granules = _packets_from_pages(pages)
    glued, _count = _build_pages(packets, granules, pages[0].serial, frozenset({0}))
    with pytest.raises(UnsupportedFormat):
        write_comments(glued, [("TITLE", "x")])


def test_chained_stream_reusing_the_serial_is_refused(vorbis_file):
    """A second beginning-of-stream page means a second stream, even under the same serial
    number; shifting its page numbers with the first stream's would break playback."""
    from anvil.errors import UnsupportedFormat
    from anvil.ogg import write_comments

    data = vorbis_file.read_bytes()
    with pytest.raises(UnsupportedFormat):
        write_comments(data + data, [("TITLE", "x")])


def test_second_serial_is_refused_before_packets_are_assembled(vorbis_file, opus_file):
    """Two logical streams must come back as unsupported (so the caller can fall back), not
    as a corrupt header from decoding packets stitched together across streams."""
    from anvil.errors import UnsupportedFormat
    from anvil.ogg import _serialize_page, write_comments

    first = _parse_pages(vorbis_file.read_bytes())
    other = _parse_pages(opus_file.read_bytes())
    # Interleave a page of another stream straight after the first page, mid-headers.
    stray = other[1]
    mixed = [first[0], stray, *first[1:]]
    data = b"".join(
        _serialize_page(p.flags, p.granule, p.serial if p is not stray else first[0].serial + 1,
                        p.seq, p.segments, p.data)
        for p in mixed
    )
    with pytest.raises(UnsupportedFormat):
        write_comments(data, [("TITLE", "x")])


@pytest.mark.parametrize("fixture_name", ["vorbis_file", "opus_file"])
def test_stream_with_no_audio_keeps_its_end_of_stream_mark(fixture_name, request):
    from anvil.ogg import _FLAG_EOS, _header_page_count, _serialize_page, write_comments

    pages = _parse_pages(request.getfixturevalue(fixture_name).read_bytes())
    n = _header_page_count(pages, 3 if fixture_name == "vorbis_file" else 2)
    headers = pages[:n]
    data = b"".join(
        _serialize_page(p.flags | (_FLAG_EOS if p is headers[-1] else 0), p.granule, p.serial,
                        p.seq, p.segments, p.data)
        for p in headers
    )
    out = _parse_pages(write_comments(data, [("TITLE", "x" * 100_000)]))
    assert [bool(p.flags & _FLAG_EOS) for p in out] == [False] * (len(out) - 1) + [True]

    # Without that mark on the input, none is invented.
    plain = b"".join(
        _serialize_page(p.flags, p.granule, p.serial, p.seq, p.segments, p.data) for p in headers
    )
    assert not any(p.flags & _FLAG_EOS for p in _parse_pages(write_comments(plain, [("TITLE", "x")])))


@pytest.mark.parametrize("fixture_name", ["vorbis_file", "opus_file"])
def test_rewrite_preserves_declared_duration(fixture_name, request):
    path = request.getfixturevalue(fixture_name)
    before = path.read_bytes()
    pages_before = _parse_pages(before)
    _packets_before, granules_before = _packets_from_pages(pages_before)

    anvil.write_fields(path, TrackFields(bpm=140.0), force=True)

    after = path.read_bytes()
    pages_after = _parse_pages(after)
    _packets_after, granules_after = _packets_from_pages(pages_after)

    assert granules_after[-1] == granules_before[-1]


@pytest.mark.parametrize("fixture_name", ["vorbis_file", "opus_file"])
def test_identification_packet_alone_on_first_page(fixture_name, request):
    """Spec requirement: the first page of a Vorbis/Opus stream must contain
    only the identification packet. Violating this is exactly what an earlier
    version of the greedy page-packer did for any file short enough that
    every packet fit under the 255-segment cap."""
    path = request.getfixturevalue(fixture_name)
    anvil.write_fields(path, TrackFields(bpm=140.0), force=True)

    data = path.read_bytes()
    pages = _parse_pages(data)
    first_page = pages[0]
    # Exactly one segment ending the ident packet -- nothing else on this page.
    assert len(first_page.segments) >= 1
    assert first_page.segments[-1] < 255  # ident packet terminates on this page
    packets, _granules = _packets_from_pages([first_page])
    assert len(packets) == 1


@pytest.mark.parametrize("fixture_name", ["vorbis_file", "opus_file"])
def test_merge_semantics_keep_existing_value(fixture_name, request):
    path = request.getfixturevalue(fixture_name)
    anvil.write_fields(path, TrackFields(bpm=120.0))
    result = anvil.write_fields(path, TrackFields(bpm=175.0))
    assert result.written == {}
    assert result.kept["bpm"] == pytest.approx(120.0)
