"""
Anvil: two writers on one file must not lose each other's tags.

A tag write reads the whole file, merges, and replaces it. Before the per-file hold and the
changed-source check, two writers that both read before either replaced each built from the
same old bytes, and the later replace silently dropped the earlier writer's fields.
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import anvil
from anvil import TrackFields, api, safety
from anvil.errors import SourceChanged

FAKE_MPEG = b"\xff\xfb\x90\x44" + bytes(range(256)) * 4
FIELDS = {
    "title": "Title", "artist": "Artist", "album": "Album", "initial_key": "8A",
    "mix_descriptor": "Extended Mix", "track_role": "Full", "time_signature": "4/4",
}


def _mp3(tmp_path: Path) -> Path:
    path = tmp_path / "t.mp3"
    path.write_bytes(FAKE_MPEG)
    return path


def _assert_all_present(path: Path) -> None:
    got = anvil.read_fields(path)
    assert {name: getattr(got, name) for name in FIELDS} == FIELDS
    assert path.read_bytes().endswith(FAKE_MPEG)
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_stale_replacement_is_refused_and_leaves_no_temp_file(tmp_path):
    path = _mp3(tmp_path)
    stamp = safety.file_stamp(path)
    path.write_bytes(b"ID3-by-someone-else" + FAKE_MPEG)
    theirs = path.read_bytes()

    with pytest.raises(SourceChanged):
        safety.atomic_write(path, b"built from the old bytes", expected=stamp)

    assert path.read_bytes() == theirs
    assert [p.name for p in tmp_path.iterdir()] == ["t.mp3"]


def test_a_write_that_lands_mid_merge_is_merged_not_overwritten(tmp_path, monkeypatch):
    """A writer that ignores Anvil's lock changes the file after we read it."""
    path = _mp3(tmp_path)
    real = api.atomic_write
    calls = []

    def racing(target, data, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            # Someone else's complete write, between our read and our replace.
            monkeypatch.setattr(api, "atomic_write", real)
            api._write_fields_once(path, TrackFields(artist="Artist"), False, None, None, True)
            monkeypatch.setattr(api, "atomic_write", racing)
        return real(target, data, **kwargs)

    monkeypatch.setattr(api, "atomic_write", racing)
    result = anvil.write_fields(path, TrackFields(title="Title"))

    assert result.written == {"title": "Title"}
    got = anvil.read_fields(path)
    assert (got.title, got.artist) == ("Title", "Artist")
    assert len(calls) == 2  # refused once, merged again from the new contents


def test_threads_writing_different_fields_all_land(tmp_path):
    path = _mp3(tmp_path)
    start = threading.Barrier(len(FIELDS))
    errors = []

    def write(name, value):
        try:
            start.wait()
            anvil.write_fields(path, TrackFields(**{name: value}))
        except Exception as exc:  # surfaced below; a thread must not swallow it
            errors.append(exc)

    threads = [threading.Thread(target=write, args=item) for item in FIELDS.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    _assert_all_present(path)


def test_processes_writing_different_fields_all_land(tmp_path):
    """The app and a CLI run are separate processes; the in-process lock cannot help there."""
    path = _mp3(tmp_path)
    go = tmp_path.parent / (tmp_path.name + ".go")
    script = (
        "import sys, time, os, anvil\n"
        "path, go, name, value = sys.argv[1:5]\n"
        "while not os.path.exists(go): time.sleep(0.001)\n"
        "anvil.write_fields(path, anvil.TrackFields(**{name: value}))\n"
    )
    env = dict(os.environ, PYTHONPATH=str(Path(anvil.__file__).resolve().parents[1]))
    procs = [
        subprocess.Popen([sys.executable, "-c", script, str(path), str(go), name, value], env=env)
        for name, value in FIELDS.items()
    ]
    go.write_text("go")
    try:
        assert [proc.wait(timeout=60) for proc in procs] == [0] * len(procs)
    finally:
        go.unlink()
    _assert_all_present(path)


def test_clear_fields_takes_the_same_hold(tmp_path):
    path = _mp3(tmp_path)
    anvil.write_fields(path, TrackFields(**FIELDS))
    start = threading.Barrier(2)

    def clear():
        start.wait()
        anvil.clear_fields(path, ["album"])

    def write():
        start.wait()
        anvil.write_fields(path, TrackFields(bpm=174.0))

    threads = [threading.Thread(target=clear), threading.Thread(target=write)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    got = anvil.read_fields(path)
    assert (got.album, got.bpm, got.title) == (None, 174.0, "Title")


def test_a_one_shot_force_list_covers_every_field(tmp_path):
    path = _mp3(tmp_path)
    anvil.write_fields(path, TrackFields(title="Old", artist="Old"))
    anvil.write_fields(path, TrackFields(title="New", artist="New"), force=(n for n in ("title", "artist")))
    got = anvil.read_fields(path)
    assert (got.title, got.artist) == ("New", "New")


def test_the_process_lock_is_not_on_the_audio_file(tmp_path, monkeypatch):
    # The audio file is replaced by every write and may sit on a volume that refuses flock,
    # so the lock is a file of our own that stays put.
    monkeypatch.setattr(safety, "_lock_dir", lambda: tmp_path / "locks")
    (tmp_path / "locks").mkdir()
    music = tmp_path / "music"
    music.mkdir()
    path = _mp3(music)
    with safety.exclusive(path):
        held = list((tmp_path / "locks").iterdir())
        assert len(held) == 1 and held[0].suffix == ".lock"
        assert [p.name for p in music.iterdir()] == [path.name]
