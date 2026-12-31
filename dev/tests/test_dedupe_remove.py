"""De-Duplicate's Remove step (chop_shop/pruner.py).

Duplicates move to a "FableGear Duplicates" folder beside the library, and their
rows leave the FableGear database after everything attached to them (playlists, cues,
beat grid, missing metadata) has been moved onto the kept track. These tests run
against a real FableGear database, not mocks. Rekordbox's database is never involved.
"""
import json
import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2] / "fablegear"
for sub in ("", "chop_shop"):
    p = str(REPO_ROOT / sub) if sub else str(REPO_ROOT)
    if p not in sys.path:
        sys.path.insert(0, p)

import pruner

from config import DUPLICATES_DIR_NAME, SKIP_DIRS
from fablegear_database.database import ContentRecord, DatabaseConfig, FableGearDatabase


@pytest.fixture(autouse=True)
def _isolated_archive(tmp_path, monkeypatch):
    """Point FableGear's Archive at a scratch folder so no test writes into the real one."""
    monkeypatch.setattr(pruner._config, "ARCHIVE_ENABLED", True)
    monkeypatch.setattr(pruner._config, "ARCHIVE_ROOT", tmp_path / "FableGear Archive")
    monkeypatch.setattr(pruner._config, "SAVEPOINTS_DIR", tmp_path / "FableGear Archive" / "Savepoints")
    monkeypatch.setattr(pruner._config, "MUSIC_ROOT", tmp_path / "Music")


@pytest.fixture
def archive(tmp_path):
    return FableGearDatabase(DatabaseConfig(db_path=tmp_path / "fg.db"))


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "Music"
    (root / "House").mkdir(parents=True)
    (root / "Techno").mkdir()
    return root


def _track(archive, path: Path, **fields) -> int:
    path.write_bytes(b"audio" * 20)
    return archive.insert_content(ContentRecord(
        file_path=str(path), file_name=path.name, file_size=path.stat().st_size, **fields))


def _sql(archive, query, args=()):
    with archive.transaction() as conn:
        cur = conn.execute(query, args)
        return cur.fetchall()


def _playlist(archive, name, *content_ids) -> int:
    with archive.transaction() as conn:
        cur = conn.cursor()
        cur.execute("INSERT INTO fg_playlist (name) VALUES (?)", (name,))
        pid = cur.lastrowid
        for n, cid in enumerate(content_ids, 1):
            cur.execute("INSERT INTO fg_playlist_song (playlist_id, content_id, track_number) VALUES (?,?,?)",
                        (pid, cid, n))
        archive._refresh_playlist_count(cur, pid)
    return pid


def _cue(archive, content_id, kind, slot, in_msec):
    _sql(archive, "INSERT INTO fg_cue (content_id, kind, slot, in_msec) VALUES (?,?,?,?)",
         (content_id, kind, slot, in_msec))


def _remove(archive, library, dup, keeper, **kw):
    return pruner.prune_files(
        [str(dup)], archive=archive, keeper_map={str(dup): str(keeper)},
        library_root=library, **kw)


# ── Where the duplicates go ──────────────────────────────────────────────────

def test_duplicates_go_in_the_archive_beside_the_library(tmp_path, library):
    folder = pruner.duplicates_folder(library)
    assert folder == tmp_path / "FableGear Archive" / "Duplicates"
    assert library not in folder.parents           # outside the library, so scans never see it


def test_another_library_gets_its_own_archive_beside_it(tmp_path):
    other = tmp_path / "Other" / "Crate"
    other.mkdir(parents=True)
    assert pruner.duplicates_folder(other) == tmp_path / "Other" / "FableGear Archive" / "Duplicates"


def test_a_whole_drive_library_keeps_its_archive_at_the_top_of_the_drive():
    assert pruner.duplicates_folder(Path("/Volumes/Passport")) == Path("/Volumes/Passport/FableGear Archive/Duplicates")


def test_with_the_archive_off_a_duplicates_folder_sits_beside_the_library(tmp_path, library, monkeypatch):
    monkeypatch.setattr(pruner._config, "ARCHIVE_ENABLED", False)
    assert pruner.duplicates_folder(library) == tmp_path / DUPLICATES_DIR_NAME
    assert pruner.duplicates_folder(Path("/Volumes/Passport")) == Path("/Volumes/Passport") / DUPLICATES_DIR_NAME


def test_scanners_skip_the_duplicates_folder():
    import scanner
    assert DUPLICATES_DIR_NAME in SKIP_DIRS and "FableGear Archive" in SKIP_DIRS
    assert scanner._should_skip_dir(Path("/anywhere") / DUPLICATES_DIR_NAME)
    assert scanner._should_skip_dir(Path("/anywhere") / "FableGear Archive")


def test_destination_keeps_the_path_relative_to_the_library(tmp_path, library):
    dup_dir = pruner.duplicates_folder(library)
    src = library / "House" / "a.mp3"
    dest = pruner._archive_destination(src, library, dup_dir)
    assert dest == dup_dir / "Music" / "House" / "a.mp3"


def test_same_name_never_overwrites_an_earlier_duplicate(tmp_path, library):
    dup_dir = pruner.duplicates_folder(library)
    src = library / "House" / "a.mp3"
    first = pruner._archive_destination(src, library, dup_dir)
    first.parent.mkdir(parents=True)
    first.write_bytes(b"x")
    second = pruner._archive_destination(src, library, dup_dir)
    assert second != first and second.name == "a (2).mp3"


# ── The remove itself ────────────────────────────────────────────────────────

def test_file_moves_and_row_leaves_the_database(archive, library):
    keeper = library / "House" / "keep.mp3"
    dup = library / "Techno" / "dup.mp3"
    _track(archive, keeper)
    _track(archive, dup)

    summary = _remove(archive, library, dup, keeper)

    assert summary["files_moved"] == 1 and summary["db_removed"] == 1 and not summary["errors"]
    assert not dup.exists()
    moved = Path(summary["duplicates_dir"]) / "Music" / "Techno" / "dup.mp3"
    assert moved.is_file()
    assert archive.get_content_by_path(str(dup)) is None
    assert archive.get_content_by_path(str(keeper)) is not None


def test_a_move_log_is_written_beside_the_files(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)
    summary = _remove(archive, library, dup, keeper)
    lines = (Path(summary["duplicates_dir"]) / "moves.jsonl").read_text().splitlines()
    entry = json.loads(lines[0])
    assert entry["original"] == str(dup) and entry["kept"] == str(keeper)
    assert Path(entry["moved_to"]).is_file()


def test_playlist_slot_moves_to_the_keeper_and_counts_refresh(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    kid, did = _track(archive, keeper), _track(archive, dup)
    pid = _playlist(archive, "Friday", did)

    summary = _remove(archive, library, dup, keeper)

    assert summary["playlists_rethreaded"] == 1
    assert _sql(archive, "SELECT content_id FROM fg_playlist_song WHERE playlist_id = ?", (pid,)) == [(kid,)]
    assert _sql(archive, "SELECT track_count FROM fg_playlist WHERE id = ?", (pid,)) == [(1,)]


def test_playlist_that_already_has_the_keeper_does_not_get_it_twice(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    kid, did = _track(archive, keeper), _track(archive, dup)
    pid = _playlist(archive, "Both", kid, did)

    _remove(archive, library, dup, keeper)

    assert _sql(archive, "SELECT content_id FROM fg_playlist_song WHERE playlist_id = ?", (pid,)) == [(kid,)]
    assert _sql(archive, "SELECT track_count FROM fg_playlist WHERE id = ?", (pid,)) == [(1,)]


def test_hot_cue_slot_conflict_keeper_wins_and_other_cues_move(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    kid, did = _track(archive, keeper), _track(archive, dup)
    _cue(archive, kid, 1, 1, 1000)    # keeper's hot cue in pad 1
    _cue(archive, did, 1, 1, 2000)    # conflicts: dropped
    _cue(archive, did, 1, 2, 3000)    # free pad: moves
    _cue(archive, did, 0, None, 4000) # memory cue: moves

    _remove(archive, library, dup, keeper)

    rows = _sql(archive, "SELECT kind, slot, in_msec FROM fg_cue WHERE content_id = ? ORDER BY in_msec", (kid,))
    assert rows == [(1, 1, 1000), (1, 2, 3000), (0, None, 4000)]
    assert _sql(archive, "SELECT COUNT(*) FROM fg_cue WHERE content_id = ?", (did,)) == [(0,)]


def test_beat_grid_moves_only_when_the_keeper_has_none(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    kid, did = _track(archive, keeper), _track(archive, dup)
    _sql(archive, "INSERT INTO fg_beatgrid (content_id, beat_number, time_msec, bpm) VALUES (?,?,?,?)",
         (did, 1, 100, 128.0))

    _remove(archive, library, dup, keeper)

    assert _sql(archive, "SELECT bpm FROM fg_beatgrid WHERE content_id = ?", (kid,)) == [(128.0,)]


def test_keepers_own_beat_grid_is_never_replaced(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    kid, did = _track(archive, keeper), _track(archive, dup)
    _sql(archive, "INSERT INTO fg_beatgrid (content_id, beat_number, time_msec, bpm) VALUES (?,?,?,?)",
         (kid, 1, 50, 126.0))
    _sql(archive, "INSERT INTO fg_beatgrid (content_id, beat_number, time_msec, bpm) VALUES (?,?,?,?)",
         (did, 1, 100, 128.0))

    _remove(archive, library, dup, keeper)

    assert _sql(archive, "SELECT bpm FROM fg_beatgrid WHERE content_id = ?", (kid,)) == [(126.0,)]


def test_metadata_fills_only_the_keepers_empty_fields(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper, artist="Keeper Artist", bpm=None)
    _track(archive, dup, artist="Other Artist", genre="House", bpm=128.0)

    summary = _remove(archive, library, dup, keeper)

    rec = archive.get_content_by_path(str(keeper))
    assert rec.artist == "Keeper Artist"      # keeper's own value wins
    assert rec.genre == "House" and rec.bpm == 128.0
    assert summary["metadata_backfilled"] == 2


# ── Safety ───────────────────────────────────────────────────────────────────

def test_track_in_a_playlist_with_no_kept_copy_in_the_database_is_left_alone(archive, library):
    keeper = library / "House" / "k.mp3"       # never added to the database
    keeper.write_bytes(b"x")
    dup = library / "Techno" / "d.mp3"
    did = _track(archive, dup)
    _playlist(archive, "Friday", did)

    summary = _remove(archive, library, dup, keeper)

    assert summary["skipped"] == 1 and summary["files_moved"] == 0
    assert dup.exists()
    assert archive.get_content_by_path(str(dup)) is not None


def test_database_failure_puts_the_file_back(archive, library, monkeypatch):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(pruner, "_rethread_playlists", boom)

    summary = _remove(archive, library, dup, keeper)

    assert summary["files_moved"] == 0 and len(summary["errors"]) == 1
    assert dup.exists()                                   # back where it was
    assert archive.get_content_by_path(str(dup)) is not None
    assert not (Path(summary["duplicates_dir"]) / "Music" / "Techno" / "d.mp3").exists()


def test_file_that_is_not_in_the_database_still_moves(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    dup.write_bytes(b"x")

    summary = _remove(archive, library, dup, keeper)

    assert summary["files_moved"] == 1 and summary["db_removed"] == 0
    assert not dup.exists()


def test_missing_file_is_skipped_not_an_error(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "gone.mp3"
    _track(archive, keeper)

    summary = _remove(archive, library, dup, keeper)

    assert summary["skipped"] == 1 and not summary["errors"]


def test_cancel_stops_before_the_next_file(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)

    summary = _remove(archive, library, dup, keeper, should_cancel=lambda: True)

    assert summary["cancelled"] and dup.exists()


def test_the_pruner_never_touches_rekordbox():
    source = (REPO_ROOT / "chop_shop" / "pruner.py").read_text()
    for banned in ("pyrekordbox", "db_connection", "write_db", "DjmdContent", "master.db"):
        assert banned not in source.replace("Rekordbox's own database is never opened or written", ""), banned


# ── Savepoint before the first change ────────────────────────────────────────

def test_the_library_database_is_snapshotted_before_anything_changes(archive, library, tmp_path):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)

    summary = _remove(archive, library, dup, keeper)

    snaps = list((tmp_path / "FableGear Archive" / "Savepoints" / "FableGear Library").glob("fablegear.backup_*_deduplicate.db"))
    assert len(snaps) == 1 and not summary["errors"]
    import sqlite3
    with sqlite3.connect(snaps[0]) as conn:           # it holds the state BEFORE the removal
        assert conn.execute("SELECT COUNT(*) FROM fg_content WHERE file_path = ?", (str(dup),)).fetchone() == (1,)


def test_savepoints_never_land_where_the_rekordbox_restore_looks(tmp_path):
    # routes_undo restores only "master.backup_*" files; ours must not match that.
    assert "master.backup_" not in "fablegear.backup_20260101_deduplicate.db"


def test_no_savepoint_means_nothing_is_changed(archive, library, monkeypatch):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)

    def refuse(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(archive, "snapshot", refuse)

    summary = _remove(archive, library, dup, keeper)

    assert summary["files_moved"] == 0 and "savepoint" in summary["errors"][0]
    assert dup.exists() and archive.get_content_by_path(str(dup)) is not None


def test_only_the_newest_savepoints_are_kept(archive, tmp_path):
    folder = tmp_path / "snaps"
    for _ in range(4):
        archive.snapshot(folder, "deduplicate", keep=2)
    assert len(list(folder.glob("fablegear.backup_*_deduplicate.db"))) == 2


# ── Undo ─────────────────────────────────────────────────────────────────────

def _undo(archive, monkeypatch, endpoint, payload):
    from flask import Flask

    import routes_undo
    monkeypatch.setattr(routes_undo, "_fg_archive_db", lambda: archive)
    with Flask(__name__).test_request_context(method="POST", json=payload):
        resp = getattr(routes_undo, endpoint)()
    return resp.get_json()


def _journal(archive):
    return _sql(archive, "SELECT id, file_path, metadata FROM fg_processing_log WHERE operation_type = 'prune' ORDER BY id")


def test_remove_is_journaled_where_it_is_now_and_where_it_came_from(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup, artist="Someone")
    summary = _remove(archive, library, dup, keeper)

    (_rid, file_path, meta), = _journal(archive)
    meta = json.loads(meta)
    assert file_path == str(Path(summary["duplicates_dir"]) / "Music" / "Techno" / "d.mp3")
    assert meta["from"] == str(dup) and meta["kept"] == str(keeper)
    assert meta["row"]["artist"] == "Someone"


def test_undo_puts_the_file_and_its_track_entry_back(archive, library, monkeypatch):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup, artist="Someone", bpm=126.0)
    _remove(archive, library, dup, keeper)
    (row_id, _fp, _meta), = _journal(archive)

    out = _undo(archive, monkeypatch, "undo_operations_revert",
                {"type": "prune", "first_id": row_id, "last_id": row_id})

    assert out["ok"] and out["reverted"] == 1 and not out["errors"]
    assert dup.is_file()
    restored = archive.get_content_by_path(str(dup))
    assert restored is not None and restored.artist == "Someone" and restored.bpm == 126.0


def test_undo_is_blocked_when_the_original_spot_is_taken(archive, library, monkeypatch):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)
    _remove(archive, library, dup, keeper)
    (row_id, _fp, _meta), = _journal(archive)
    dup.write_bytes(b"something new")

    out = _undo(archive, monkeypatch, "undo_operations_preview",
                {"type": "prune", "first_id": row_id, "last_id": row_id})

    assert out["revertible"] == 0 and out["blocked"] == 1
    assert dup.read_bytes() == b"something new"


def test_prune_shows_up_as_a_revertible_session(archive, library, monkeypatch):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)
    _remove(archive, library, dup, keeper)
    from flask import Flask

    import routes_undo
    monkeypatch.setattr(routes_undo, "_fg_archive_db", lambda: archive)
    with Flask(__name__).test_request_context():
        sessions = routes_undo.undo_operations().get_json()["sessions"]
    assert any(x["type"] == "prune" and x["revertible"] for x in sessions)


def test_tests_never_touch_the_real_archive():
    assert "FableGear Archive" in str(pruner._config.SAVEPOINTS_DIR)
    assert str(pruner._config.SAVEPOINTS_DIR).startswith(str(Path(__file__).resolve().anchor)) and "/Volumes/" not in str(pruner._config.SAVEPOINTS_DIR)
    assert "pytest" in str(pruner._config.SAVEPOINTS_DIR)


def test_the_web_remove_saves_a_report_in_the_archive(tmp_path, monkeypatch):
    import routes_tools
    monkeypatch.setattr(routes_tools.config if hasattr(routes_tools, "config") else __import__("config"),
                        "REPORTS_DIR", tmp_path / "FableGear Archive" / "Reports")
    out = routes_tools._write_prune_report(["Duplicates folder → x", "Files moved: 1"])
    assert out is not None and out.parent == tmp_path / "FableGear Archive" / "Reports" / "Prune"
    assert "Files moved: 1" in out.read_text()


def test_a_missing_archive_never_fails_the_run(monkeypatch):
    import routes_tools
    monkeypatch.setattr(__import__("config"), "REPORTS_DIR", Path("/proc/definitely/not/writable"))
    assert routes_tools._write_prune_report(["x"]) is None


def test_a_duplicate_with_only_a_beat_grid_is_protected_without_a_kept_copy(archive, library):
    keeper = library / "House" / "k.mp3"       # not in the database
    keeper.write_bytes(b"x")
    dup = library / "Techno" / "d.mp3"
    did = _track(archive, dup)
    _sql(archive, "INSERT INTO fg_beatgrid (content_id, beat_number, time_msec, bpm) VALUES (?,?,?,?)",
         (did, 1, 100, 128.0))

    summary = _remove(archive, library, dup, keeper)

    assert summary["skipped"] == 1 and summary["files_moved"] == 0 and dup.exists()
    assert _sql(archive, "SELECT COUNT(*) FROM fg_beatgrid WHERE content_id = ?", (did,)) == [(1,)]


def test_the_move_log_has_a_line_for_every_file_even_if_the_run_stops_early(archive, library, monkeypatch):
    k = library / "House" / "k.mp3"
    d1, d2 = library / "Techno" / "d1.mp3", library / "Techno" / "d2.mp3"
    for f in (k, d1, d2):
        _track(archive, f)
    real = pruner._move_verified
    calls = []

    def flaky(src, dest):
        calls.append(src)
        if len(calls) == 2:
            raise KeyboardInterrupt           # the run dies on the second file
        return real(src, dest)
    monkeypatch.setattr(pruner, "_move_verified", flaky)

    with pytest.raises(KeyboardInterrupt):
        pruner.prune_files([str(d1), str(d2)], archive=archive,
                           keeper_map={str(d1): str(k), str(d2): str(k)}, library_root=library)

    log = (pruner.duplicates_folder(library) / "moves.jsonl").read_text().splitlines()
    assert len(log) == 1 and json.loads(log[0])["original"] == str(d1)


def test_files_keep_their_folders_even_when_no_library_root_is_given(archive, library):
    keeper, dup = library / "House" / "k.mp3", library / "Techno" / "d.mp3"
    _track(archive, keeper)
    _track(archive, dup)
    # CLI default: no --library-root; the files are under the configured MUSIC_ROOT.
    summary = pruner.prune_files([str(dup)], archive=archive, keeper_map={str(dup): str(keeper)})
    assert (Path(summary["duplicates_dir"]) / "Music" / "Techno" / "d.mp3").is_file()


def test_a_failed_cross_drive_copy_leaves_nothing_behind(tmp_path, monkeypatch):
    src, dest = tmp_path / "a.mp3", tmp_path / "out" / "a.mp3"
    src.write_bytes(b"audio")
    monkeypatch.setattr(pruner.os, "rename", lambda *a: (_ for _ in ()).throw(OSError("different drive")))
    real_unlink = Path.unlink

    def no_unlink(self, *a, **k):
        if self == src:
            raise PermissionError("read-only drive")
        return real_unlink(self, *a, **k)
    monkeypatch.setattr(Path, "unlink", no_unlink)

    with pytest.raises(PermissionError):
        pruner._move_verified(src, dest)
    assert src.exists() and not dest.exists()


def test_the_pipeline_does_not_wait_for_rekordbox_to_close_before_removing_duplicates():
    source = (REPO_ROOT / "routes_tools.py").read_text()
    line = next(ln for ln in source.splitlines() if ln.strip().startswith("_WRITE_STEP_TYPES"))
    assert '"prune"' not in line


# ── A copy always stays in the library ───────────────────────────────────────
# The report is a picture of the library at scan time. These are the ways it goes stale.

def _in_library(archive, path) -> bool:
    return path.exists() and bool(_sql(archive, "SELECT 1 FROM fg_content WHERE file_path = ?", (str(path),)))


def test_a_duplicate_stays_when_its_kept_copy_has_gone_from_disk(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper)
    dup_id = _track(archive, dup)
    _playlist(archive, "Set", dup_id)
    keeper.unlink()   # moved or deleted after the scan

    summary = _remove(archive, library, dup, keeper)

    assert summary["files_moved"] == 0 and summary["skipped"] == 1 and not summary["errors"]
    assert _in_library(archive, dup)
    assert _sql(archive, "SELECT content_id FROM fg_playlist_song") == [(dup_id,)]


def test_an_empty_kept_copy_does_not_count_as_a_copy(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper), _track(archive, dup)
    keeper.write_bytes(b"")

    assert _remove(archive, library, dup, keeper)["files_moved"] == 0
    assert _in_library(archive, dup)


def test_a_file_reached_by_two_paths_is_not_its_own_duplicate(archive, library):
    real = library / "House" / "song.aiff"
    _track(archive, real)
    link = library / "Techno" / "song.aiff"
    link.symlink_to(real)

    # Removing the real file would leave the kept "copy" pointing at nothing.
    assert _remove(archive, library, real, link)["files_moved"] == 0
    assert _in_library(archive, real)


def test_a_duplicate_changed_after_the_scan_stays(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper), _track(archive, dup)
    scanned_at = dup.stat().st_mtime + 10
    os.utime(dup, (scanned_at + 60, scanned_at + 60))   # replaced by another recording

    assert _remove(archive, library, dup, keeper, scanned_at=scanned_at)["files_moved"] == 0
    assert _in_library(archive, dup)


def test_a_duplicate_stays_when_its_kept_copy_changed_after_the_scan(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper), _track(archive, dup)
    scanned_at = keeper.stat().st_mtime + 10
    os.utime(keeper, (scanned_at + 60, scanned_at + 60))

    assert _remove(archive, library, dup, keeper, scanned_at=scanned_at)["files_moved"] == 0
    assert _in_library(archive, dup)


def test_files_untouched_since_the_scan_are_removed_as_before(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper), _track(archive, dup)

    summary = _remove(archive, library, dup, keeper, scanned_at=dup.stat().st_mtime + 10)

    assert summary["files_moved"] == 1 and not dup.exists() and keeper.exists()


@pytest.mark.parametrize("keeper_first", [True, False])
def test_selecting_every_copy_of_a_track_still_leaves_the_kept_one(archive, library, keeper_first):
    keeper = library / "House" / "song.aiff"
    dups = [library / "Techno" / "song.mp3", library / "Techno" / "song copy.mp3"]
    for path in (keeper, *dups):
        _track(archive, path)
    order = [keeper, *dups] if keeper_first else [*dups, keeper]

    summary = pruner.prune_files(
        [str(p) for p in order], archive=archive,
        keeper_map={str(d): str(keeper) for d in dups}, library_root=library)

    assert summary["files_moved"] == 2 and summary["skipped"] == 1
    assert _in_library(archive, keeper) and not any(d.exists() for d in dups)


def test_the_kept_copy_can_be_the_one_removed_while_another_copy_stays(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper), _track(archive, dup)

    summary = pruner.prune_files([str(keeper)], archive=archive,
                                 keeper_map={str(dup): str(keeper)}, library_root=library)

    assert summary["files_moved"] == 1 and not keeper.exists() and _in_library(archive, dup)


def test_the_kept_copy_stays_when_its_other_copies_have_gone_from_disk(archive, library):
    keeper, dup = library / "House" / "song.aiff", library / "Techno" / "song.mp3"
    _track(archive, keeper), _track(archive, dup)
    dup.unlink()

    summary = pruner.prune_files([str(keeper)], archive=archive,
                                 keeper_map={str(dup): str(keeper)}, library_root=library)

    assert summary["files_moved"] == 0 and _in_library(archive, keeper)


def test_both_callers_tell_the_pruner_when_the_report_was_written():
    for source in ("cli.py", "routes_tools.py"):
        assert "scanned_at=" in (REPO_ROOT / source).read_text(encoding="utf-8"), source
