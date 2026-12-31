"""
helpers.py — Shared infrastructure for FableGear Flask blueprints.

Contains shared globals, utilities, and SSE streaming primitives that all
blueprint modules and app.py import.  Does NOT import from app.py or any
blueprint — this is the clean layer that prevents circular imports.

The _stream() generator defined here is the canonical fix for the bug where
_sse_response() called an undefined _stream local.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from flask import Response, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from mutagen import File as MutagenFile

from pioneer_export_validator import (
    validate_copied_file_exists,
    validate_export_paths,
)

log = logging.getLogger(__name__)


def api_error_response(
    message: str,
    *,
    status: int = 500,
    code: str = "internal_error",
    details: str | None = None,
):
    payload = {
        "ok": False,
        "error": code,
        "message": message,
    }
    if details:
        payload["details"] = details

    # Use Flask's jsonify when available and in context
    # Fall back to simple JSON if outside Flask context
    try:
        from flask import jsonify as _jsonify
        return _jsonify(payload), status
    except (ImportError, RuntimeError):
        # Create a simple tuple that can be converted to response later
        # This is a fallback for cases where Flask context is not available
        import json
        return (json.dumps(payload), status, {"Content-Type": "application/json"})


def api_error_from_exc(exc: Exception, *, status: int = 500, code: str = "internal_error"):
    # Only include debug details when running in Flask debug mode
    # Safely handle cases where we're not in a Flask context
    detail = None
    try:
        # Use a local import to avoid circular import issues
        # and access current_app only if we can do so safely
        from flask import current_app
        # Try to get debug mode - if this fails, we're not in a context
        detail = str(exc) if current_app.debug else None
    except (RuntimeError, ImportError, AttributeError):
        # Not in a Flask application context - default to no debug info
        detail = None
    return api_error_response(
        "Something went wrong.",
        status=status,
        code=code,
        details=detail,
    )


def _is_user_mount(mountpoint: str) -> bool:
    if sys.platform == "darwin":
        return mountpoint.startswith("/Volumes/") or mountpoint == "/Volumes"
    if sys.platform.startswith("win"):
        return (
            len(mountpoint) == 3
            and mountpoint[1] == ":"
            and mountpoint[2] in ("/", "\\")
            and mountpoint[0].upper() not in ("A", "B")
        )
    return mountpoint.startswith("/media/") or mountpoint.startswith("/mnt/")


def get_connected_volumes() -> list[dict]:
    """Return connected user volumes with stable name/path fields."""
    try:
        import psutil
    except Exception:
        return []

    volumes: list[dict] = []
    try:
        for part in psutil.disk_partitions():
            mountpoint = part.mountpoint
            if not _is_user_mount(mountpoint):
                continue
            name = mountpoint.rstrip("/\\") if sys.platform.startswith("win") else Path(mountpoint).name
            volumes.append({
                "name": name or mountpoint,
                "path": mountpoint,
            })
    except Exception:
        return []

    return volumes


# ── Resource root — handles both dev and PyInstaller bundle ──────────────────

_REPO_ROOT = Path(
    os.environ.get("FABLEGEAR_ROOT")
    or getattr(sys, "_MEIPASS", None)
    or Path(__file__).parent.resolve()
)
# Both the repo root and the chop_shop/ tool package must be importable: cli.py
# and several routes import duplicate_detector, renamer, renamer_learned, etc.
# by bare name, but those modules live in chop_shop/.
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "chop_shop")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

REPO_ROOT: Path = _REPO_ROOT
CLI_PATH: Path = REPO_ROOT / "cli.py"  # sentinel string, not a file path — frozen bundles match argv[1].endswith('cli.py') in main.py; do not 'fix' this


# ── FableGear archive (shared tool database) ─────────────────────────────────

_ARCHIVE = None
_ARCHIVE_ERROR: str | None = None
_archive_lock: threading.Lock = threading.Lock()


def get_archive():
    """Open (once) the FableGear archive for in-process tool calls.

    Returns None when unavailable — but never silently: the failure reason is
    kept in get_archive_error() and logged at WARNING, because a missing
    archive means tool runs leave no record in fg_processing_log.
    """
    global _ARCHIVE, _ARCHIVE_ERROR
    with _archive_lock:
        if _ARCHIVE is None and _ARCHIVE_ERROR is None:
            try:
                from fablegear_database.database import FableGearDatabase
                _ARCHIVE = FableGearDatabase()
            except Exception as exc:
                _ARCHIVE_ERROR = f"{type(exc).__name__}: {exc}"
                import logging
                logging.getLogger(__name__).warning(
                    "FableGear archive unavailable — in-process tool runs will NOT be recorded: %s",
                    _ARCHIVE_ERROR,
                )
        return _ARCHIVE


def get_archive_error() -> str | None:
    """The reason the archive failed to open, or None if it opened (or wasn't tried)."""
    return _ARCHIVE_ERROR


# ── Flask extensions (lazy-init; app.py calls .init_app(app)) ────────────────

limiter: Limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["1000 per hour"],
    storage_uri="memory://",
)


# ── Active-process tracker (interrupt / emergency-stop) ───────────────────────

_proc_lock: threading.Lock = threading.Lock()
_active_procs: dict[str, subprocess.Popen] = {}

_PROC_REGISTRY_LOCK: threading.Lock = threading.Lock()
_PROC_REGISTRY_PATH: Path = Path.home() / ".fablegear" / "runtime" / "active_subprocesses.json"


def _runtime_token() -> str:
    token = os.environ.get("FABLEGEAR_RUNTIME_TOKEN", "").strip()
    if token:
        return token
    token = str(uuid.uuid4())
    os.environ["FABLEGEAR_RUNTIME_TOKEN"] = token
    return token


_RUNTIME_TOKEN: str = _runtime_token()


def _read_proc_registry_unlocked() -> dict[str, dict]:
    if not _PROC_REGISTRY_PATH.exists():
        return {}
    try:
        data = json.loads(_PROC_REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # ValueError covers json.JSONDecodeError. A corrupted/unreadable
        # registry silently resets tracking to "nothing running" — log it,
        # since the emergency-stop / orphan-detection path depends on this
        # file to know what's still out there.
        log.warning("Could not read subprocess registry %s: %s", _PROC_REGISTRY_PATH, exc)
        return {}
    if isinstance(data, dict):
        return data
    return {}


def _write_proc_registry_unlocked(data: dict[str, dict]) -> None:
    _PROC_REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _PROC_REGISTRY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(_PROC_REGISTRY_PATH)


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _tokens_from_command(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _is_fablegear_cli_token(tok: str) -> bool:
    """True only for FableGear's OWN cli.py entry point.

    Basename matching alone ("does some token end in cli.py") is not enough.
    The companion guard, `str(REPO_ROOT) in command`, looks like it narrows that
    down but does not: setup.sh creates the venv INSIDE the repo
    ($SCRIPT_DIR/venv), so on a standard install sys.executable is already
    `<REPO_ROOT>/venv/bin/python`. The repo path is therefore present in the
    command line of *anything* launched with FableGear's interpreter, and an
    unrelated `.../some_other_project/cli.py` run with that Python satisfied both
    checks — reported as a running FableGear scan, blocking /api/update/apply and
    eligible for os.killpg() by the emergency stop.

    Compare against str(CLI_PATH) as a string rather than requiring a file on
    disk: in frozen PyInstaller bundles CLI_PATH is a sentinel that never exists
    (see its definition, and main.py's argv[1].endswith('cli.py') dispatch), yet
    every spawn site builds its command with exactly `str(CLI_PATH)`.
    """
    if Path(tok).name != "cli.py":
        return False
    if tok == str(CLI_PATH):
        return True
    try:
        return Path(tok).resolve() == CLI_PATH.resolve()
    except OSError:
        return False


def _cli_tool_from_tokens(tokens: list[str]) -> str | None:
    for idx, tok in enumerate(tokens):
        if _is_fablegear_cli_token(tok):
            if idx + 1 < len(tokens):
                return tokens[idx + 1]
            return None
    return None


def _command_matches_cli_tool(command: str, tool: str | None = None) -> bool:
    tokens = _tokens_from_command(command)
    if not tokens:
        return False
    tool_name = _cli_tool_from_tokens(tokens)
    if tool_name is None:
        return False
    if tool and tool_name != tool:
        return False
    return True


def _pid_command(pid: int) -> str:
    try:
        out = subprocess.check_output(
            ["ps", "-ww", "-p", str(pid), "-o", "command="],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.0,
        )
        return out.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def _pid_ppid(pid: int) -> int:
    try:
        out = subprocess.check_output(
            ["ps", "-p", str(pid), "-o", "ppid="],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.0,
        )
        return int(out.strip() or "0")
    except (subprocess.SubprocessError, OSError, ValueError):
        return 0


def _pid_matches_cli_tool(pid: int, tool: str | None = None) -> bool:
    command = _pid_command(pid)
    if not command:
        return False
    if str(REPO_ROOT) not in command:
        return False
    return _command_matches_cli_tool(command, tool)


def _registry_meta_matches_cli_tool(meta: dict, tool: str | None = None) -> bool:
    cmd = meta.get("cmd")
    if not isinstance(cmd, list) or not cmd:
        return False
    command = " ".join(str(x) for x in cmd)
    if str(REPO_ROOT) not in command:
        return False
    return _command_matches_cli_tool(command, tool)


def _list_orphaned_cli_pids(tool: str | None = None) -> list[int]:
    # pgrep -f matches the pattern anywhere in a process's argv, and treats it
    # as an extended regex. Both properties make it a PREFILTER, never proof:
    #   - `vim /path/to/FableGear/cli.py`, a `tail -f` on it, or the shell that
    #     merely mentions the path in its own argv all match.
    #   - an install path containing regex metacharacters (`My Library (2024)`)
    #     would otherwise be interpreted rather than matched literally.
    # Callers feed this list to _kill_process_group_or_pid(), which starts with
    # os.killpg() — so an unvalidated hit means SIGKILLing an unrelated process
    # GROUP (the user's editor and its shell). Every hit is therefore re-read
    # from the process table and checked with the same predicate the ps-based
    # scan below applies, so both paths agree on what counts as a FableGear CLI.
    pattern = re.escape(f"{REPO_ROOT}/cli.py")
    if tool:
        pattern = f"{pattern} {re.escape(tool)}"

    try:
        out = subprocess.check_output(
            ["pgrep", "-f", pattern],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.0,
        )
        pgrep_pids: set[int] = set()
        for line in out.splitlines():
            try:
                pid = int(line.strip())
            except ValueError:
                continue
            if pid <= 0 or pid == os.getpid() or not _pid_exists(pid):
                continue
            if not _pid_matches_cli_tool(pid, tool):
                continue
            pgrep_pids.add(pid)
        if pgrep_pids:
            return sorted(pgrep_pids)
    except (subprocess.SubprocessError, OSError):
        # pgrep unavailable/failed — fall through to the ps-based scan below.
        pass

    try:
        out = subprocess.check_output(
            ["ps", "-ww", "-ax", "-o", "pid=,ppid=,command="],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        # Last-resort fallback (pgrep already failed above). If this also
        # fails we silently report zero orphans, which would defeat the
        # emergency-stop "kill orphaned cli.py processes" feature — log it.
        log.warning("Could not enumerate processes via ps for orphan detection: %s", exc)
        return []

    pids: list[int] = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            continue
        pid_raw, ppid_raw, command = parts
        try:
            pid = int(pid_raw)
            int(ppid_raw)
        except ValueError:
            continue
        if str(REPO_ROOT) not in command:
            continue
        if not _command_matches_cli_tool(command, tool):
            continue
        pids.append(pid)
    return pids


def _register_active_process(request_id: str, process: subprocess.Popen, cmd: list[str]) -> None:
    with _PROC_REGISTRY_LOCK:
        reg = _read_proc_registry_unlocked()
        reg[request_id] = {
            "pid": process.pid,
            "cmd": [str(x) for x in cmd],
            "started_at": time.time(),
            "owner_pid": os.getpid(),
            "runtime_token": _RUNTIME_TOKEN,
        }
        _write_proc_registry_unlocked(reg)


def _unregister_active_process(request_id: str) -> None:
    with _PROC_REGISTRY_LOCK:
        reg = _read_proc_registry_unlocked()
        if request_id in reg:
            reg.pop(request_id, None)
            _write_proc_registry_unlocked(reg)


def _kill_process_group_or_pid(pid: int, sig: int) -> bool:
    try:
        os.killpg(pid, sig)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        try:
            os.kill(pid, sig)
            return True
        except ProcessLookupError:
            return False
        except OSError as exc:
            # Both killpg and kill failed for a reason other than "already
            # gone" (e.g. permissions). Callers treat False as "not killed"
            # but don't log themselves — without this, a failed
            # emergency-stop/cancel is invisible.
            log.warning("Failed to kill pid %s with signal %s: %s", pid, sig, exc)
            return False


def list_running_managed_subprocesses(tool: str | None = None) -> list[int]:
    running: set[int] = set()

    with _proc_lock:
        for proc in _active_procs.values():
            try:
                if proc.poll() is not None:
                    continue
                command = " ".join(str(x) for x in (proc.args if isinstance(proc.args, (list, tuple)) else [proc.args]))
                if not _command_matches_cli_tool(command, tool):
                    continue
                running.add(int(proc.pid))
            except Exception as exc:
                log.warning("Error while checking tracked process %r: %s", getattr(proc, "pid", None), exc)
                continue

    with _PROC_REGISTRY_LOCK:
        reg = _read_proc_registry_unlocked()
        changed = False
        for key, meta in list(reg.items()):
            pid = int(meta.get("pid", 0) or 0)
            if pid <= 0 or not _pid_exists(pid):
                reg.pop(key, None)
                changed = True
                continue

            cmd = _pid_command(pid)
            if cmd and _command_matches_cli_tool(cmd, None) and str(REPO_ROOT) in cmd:
                if tool and not _command_matches_cli_tool(cmd, tool):
                    continue
                running.add(pid)
                continue

            # Some macOS process states may not expose full argv via ps.
            # Fall back to registry metadata when parent linkage still matches.
            if _registry_meta_matches_cli_tool(meta, tool):
                owner_pid = int(meta.get("owner_pid", 0) or 0)
                ppid = _pid_ppid(pid)
                owner_alive = _pid_exists(owner_pid) if owner_pid > 0 else False
                if owner_pid <= 0 or ppid == owner_pid or ppid == 1 or not owner_alive:
                    running.add(pid)
                    continue

            reg.pop(key, None)
            changed = True
        if changed:
            _write_proc_registry_unlocked(reg)

    running.update(_list_orphaned_cli_pids(tool=tool))
    return sorted(running)


def terminate_managed_subprocesses(force: bool = False, include_orphans: bool = True, tool: str | None = None) -> dict:
    sig = signal.SIGKILL if force else signal.SIGTERM
    tracked_pids: set[int] = set()
    orphan_pids: set[int] = set()

    with _proc_lock:
        for proc in list(_active_procs.values()):
            try:
                if proc.poll() is not None:
                    continue
                command = " ".join(str(x) for x in (proc.args if isinstance(proc.args, (list, tuple)) else [proc.args]))
                if not _command_matches_cli_tool(command, tool):
                    continue
                if _kill_process_group_or_pid(int(proc.pid), sig):
                    tracked_pids.add(int(proc.pid))
            except Exception as exc:
                # This loop IS the emergency-stop/cancel-job kill path — a
                # silently skipped process here means the user believes the
                # job was cancelled while it keeps running against the
                # shared library.
                log.error("Error while terminating tracked process %r: %s", getattr(proc, "pid", None), exc)
                continue

        # Only remove entries for subprocesses that have actually exited.
        for request_id, proc in list(_active_procs.items()):
            try:
                if proc.poll() is not None:
                    _active_procs.pop(request_id, None)
            except Exception:
                _active_procs.pop(request_id, None)

    if include_orphans:
        for pid in list_running_managed_subprocesses(tool=tool):
            if pid in tracked_pids:
                continue
            if _kill_process_group_or_pid(pid, sig):
                orphan_pids.add(pid)

    with _PROC_REGISTRY_LOCK:
        reg = _read_proc_registry_unlocked()
        changed = False
        for key, meta in list(reg.items()):
            pid = int(meta.get("pid", 0) or 0)
            if pid in tracked_pids or pid in orphan_pids:
                if _pid_exists(pid):
                    continue
                reg.pop(key, None)
                changed = True
                continue
            if pid <= 0 or not _pid_exists(pid):
                reg.pop(key, None)
                changed = True
        if changed:
            _write_proc_registry_unlocked(reg)

    return {
        "tracked": len(tracked_pids),
        "orphans": len(orphan_pids),
        "pids": sorted(tracked_pids | orphan_pids),
        "force": bool(force),
        "tool": tool,
    }


# ── Step state tracker ────────────────────────────────────────────────────────

try:
    from state_tracker import get_step_status, mark_step_complete
    _STATE_TRACKER_AVAILABLE = True
except ImportError:
    _STATE_TRACKER_AVAILABLE = False

    def mark_step_complete(*a, **kw):  # type: ignore[misc]
        pass

    def get_step_status(*a, **kw) -> dict:  # type: ignore[misc]
        return {}


# ── Shared export job state ───────────────────────────────────────────────────
# Used by routes_player (library export).

_EXPORT_JOBS: dict[str, dict] = {}
_EXPORT_LOCK: threading.Lock = threading.Lock()


# ── Job / token size limits ───────────────────────────────────────────────────

_MAX_ANALYSIS_JOBS: int = 100
_MAX_EXPORT_JOBS: int = 50
_MAX_PREVIEW_JOBS: int = 100
_MAX_PRUNE_TOKENS: int = 200


def _evict_old_jobs(store: dict, max_size: int) -> None:
    """Trim a job dict to *max_size* by removing the oldest entries."""
    if len(store) > max_size:
        excess = len(store) - max_size
        for key in list(store.keys())[:excess]:
            del store[key]


# ── Path / config helpers ─────────────────────────────────────────────────────

def _backup_dir() -> Path:
    """Return the configured backup directory, with a sensible fallback."""
    try:
        from config import BACKUP_DIR
        return BACKUP_DIR
    except Exception:
        return Path.home() / "rekordbox-toolkit" / "backups"


def _drives_guard(*needs: str):
    """
    Verify that required drive-backed resources are accessible before a route
    proceeds.  Call at the top of any handler that uses the DJ drive or music
    library, *before* any lazy imports that depend on config.py.

    Parameters
    ----------
    *needs : str
        Any subset of 'local_db', 'device_db', 'music_root'.
        Omit a key if that resource is not required for the operation.

    Returns
    -------
    None
        All required resources are accessible — safe to continue.
    (Response, int)
        A JSON error response with HTTP 503 and ``drives_offline: true``.
        Return this immediately from the route handler.

    Example
    -------
    guard = _drives_guard('device_db', 'music_root')
    if guard:
        return guard
    """
    from user_config import get_drive_status
    status = get_drive_status()

    if not status["configured"]:
        return jsonify({
            "ok": False,
            "error": "FableGear is not configured yet.",
            "hint": "Run: python3 cli.py setup",
            "drives_offline": True,
        }), 503

    def _vol_name(path_str):
        if not path_str:
            return "drive"
        parts = Path(path_str).parts
        return parts[2] if len(parts) >= 3 and parts[1] == "Volumes" else path_str

    missing = []
    if "local_db" in needs and not status["local_db_ok"]:
        missing.append("local Rekordbox database not found — is Rekordbox installed?")
    if "device_db" in needs and not status["device_db_ok"]:
        missing.append(f"DJ drive database offline — connect \"{_vol_name(status['device_db_path'])}\" and try again")
    if "music_root" in needs and not status["music_root_ok"]:
        missing.append(f"music library offline — connect \"{_vol_name(status['music_root_path'])}\" and try again")

    if missing:
        return jsonify({
            "ok": False,
            "error": "; ".join(missing),
            "hint": "Reconnect the drive and try again.",
            "drives_offline": True,
        }), 503

    return None


def _current_fablegear_mode() -> str:
    try:
        from config import FABLEGEAR_MODE
        return str(FABLEGEAR_MODE).strip() or "rural"
    except Exception:
        return "rural"


def _detect_pioneer_drive_layout(drive_path: str | Path) -> dict:
    """Classify a mounted drive by the Pioneer export layout it contains."""
    drive = Path(drive_path)
    master_db = drive / "PIONEER" / "Master" / "master.db"
    rekordbox_dir = drive / "PIONEER" / "rekordbox"
    export_library = rekordbox_dir / "exportLibrary.db"
    export_pdb = rekordbox_dir / "export.pdb"
    export_ext = rekordbox_dir / "exportExt.pdb"

    if master_db.exists():
        return {
            "pioneer": True,
            "layout": "master-db",
            "export_supported": True,
            "export_error": None,
            "export_note": (
                "Writes FableGear's own database layout, not a standard Rekordbox "
                "USB export. Waveforms, beat grids, and hot-cue analysis (ANLZ data) "
                "are not included — some players may show blank waveforms for these "
                "tracks. For full ANLZ-inclusive OneLibrary exports (CDJ-3000 6.8+, "
                "XDJ-AZ, OMNIS-DUO, OPUS-QUAD), use `cli.py export-onelibrary`."
            ),
            "db_path": str(master_db),
        }

    from device_export import is_fablegear_export

    if is_fablegear_export(drive):
        return {
            "pioneer": True,
            "layout": "fablegear-usb",
            "export_supported": True,
            "export_error": None,
            "export_note": (
                "FableGear USB library (CDJ-ready). Exporting replaces it: export.pdb for "
                "CDJ-3000 firmware 3.2x and older players, OneLibrary for newer ones, and ANLZ "
                "beat grids and waveforms per track. Audio already on the drive is kept."
            ),
            "db_path": str(rekordbox_dir),
        }

    if export_library.exists() or export_pdb.exists() or export_ext.exists():
        db_path = export_library if export_library.exists() else export_pdb if export_pdb.exists() else export_ext
        return {
            "pioneer": True,
            "layout": "rekordbox-usb-export",
            "export_supported": False,
            "export_error": (
                "This drive holds a Rekordbox-made USB export "
                "(PIONEER/rekordbox/exportLibrary.db, export.pdb, exportExt.pdb). "
                "FableGear won't overwrite another program's library: use a blank drive."
            ),
            "export_note": None,
            "db_path": str(db_path),
        }

    if not (drive / "PIONEER").exists():
        return {
            "pioneer": False,
            "layout": "blank",
            "export_supported": True,
            "export_error": None,
            "export_note": (
                "No Pioneer library yet. FableGear writes a CDJ-ready USB library: export.pdb for "
                "CDJ-3000 firmware 3.2x and older players, OneLibrary for newer ones, the audio "
                "under Contents/, and ANLZ beat grids and waveforms per track."
            ),
            "db_path": None,
        }

    return {
        "pioneer": False,
        "layout": None,
        "export_supported": False,
        "export_error": None,
        "export_note": None,
        "db_path": None,
    }


# ── Rekordbox status helpers ──────────────────────────────────────────────────

def _rb_is_running() -> bool:
    """Return True if a Rekordbox process is currently active."""
    try:
        from db_connection import rekordbox_is_running
        return rekordbox_is_running()
    except Exception as exc:
        # Fails "open" (assume not running) to match db_connection's own
        # FileNotFoundError fallback — but that decision must not be silent:
        # this gates the write guards (_require_rb_closed, _run_export) that
        # exist specifically to protect the shared library from concurrent
        # writes while Rekordbox has it open.
        log.warning("Could not determine whether Rekordbox is running: %s", exc)
        return False


def _backup_info() -> dict:
    """Return the age of the most recent timestamped backup, if any."""
    backup_dir = _backup_dir()
    if not backup_dir.exists():
        return {"exists": False, "name": None, "age": None}
    backups = sorted(backup_dir.glob("master.backup_*.db"), reverse=True)
    if not backups:
        return {"exists": False, "name": None, "age": None}
    latest = backups[0]
    age = datetime.datetime.now() - datetime.datetime.fromtimestamp(latest.stat().st_mtime)
    h = int(age.total_seconds() // 3600)
    m = int((age.total_seconds() % 3600) // 60)
    age_str = f"{h}h {m}m ago" if h else f"{m}m ago"
    return {"exists": True, "name": latest.name, "age": age_str}


def _release_info() -> dict:
    """Return a short git-based release blurb for the UI status row."""
    env_version = os.environ.get("FABLEGEAR_VERSION", "").strip()
    if env_version:
        return {
            "exists": True,
            "label": f"Version: {env_version}",
            "tag": env_version,
            "commit": None,
            "source": "env",
        }

    if getattr(sys, "frozen", False):
        # Self-contained app: the build stamps VERSION into the bundle. Never run git here --
        # without the Command Line Tools it pops up Apple's developer-tools installer.
        try:
            bundled = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").split()[0]
        except (OSError, IndexError):
            return {"exists": False, "label": "Version: unknown", "tag": None,
                    "commit": None, "source": "none"}
        return {"exists": True, "label": f"Version: {bundled}", "tag": bundled,
                "commit": None, "source": "bundle"}

    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
        ).strip()
    except Exception:
        return {
            "exists": False,
            "label": "Version: unknown",
            "tag": None,
            "commit": None,
            "source": "none",
        }

    try:
        tag = subprocess.check_output(
            ["git", "describe", "--tags", "--exact-match", "HEAD"],
            cwd=str(REPO_ROOT),
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
        ).strip()
    except Exception:
        tag = None

    if tag:
        label = f"Release: {tag} ({commit})"
        source = "git-tag"
    else:
        label = f"Build: {commit} (unreleased)"
        source = "git-head"

    return {
        "exists": True,
        "label": label,
        "tag": tag,
        "commit": commit,
        "source": source,
    }


def _subprocess_env() -> dict:
    """Return an environment dict for subprocesses running cli.py."""
    env = os.environ.copy()
    env["FABLEGEAR_SERVER_OWNER_PID"] = str(os.getpid())
    env["FABLEGEAR_RUNTIME_TOKEN"] = _RUNTIME_TOKEN
    env.setdefault("PYTHONUNBUFFERED", "1")
    # cli.py imports the tool modules (duplicate_detector, renamer, …) by bare
    # name, but they live in chop_shop/. The subprocess runs with cwd=REPO_ROOT,
    # so chop_shop/ must be on PYTHONPATH or every shell-out tool raises
    # ModuleNotFoundError.
    _extra = [str(REPO_ROOT / "chop_shop"), str(REPO_ROOT)]
    _existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        os.pathsep.join([*_extra, _existing]) if _existing
        else os.pathsep.join(_extra)
    )
    return env


# ── SSE streaming — _stream is the canonical subprocess SSE generator ─────────

def _stream(
    cmd: list[str],
    library_root: str = "",
    step_name: str = "",
    prelude_lines: list[str] | None = None,
    cleanup_paths: list[Path] | None = None,
):
    """
    Generator: spawn *cmd* as a subprocess, stream stdout as SSE events.

    Yields:
      data: {"line": "..."}\\n\\n   — for each stdout line
      data: {"done": true, "exit_code": N}\\n\\n  — terminal event

    This is the fix for the _sse_response bug where _stream was called but
    never defined in the original monolithic app.py.
    """
    if not cmd or cmd[0] != sys.executable:
        raise ValueError(f"_stream only launches Python subprocesses, got: {cmd[0] if cmd else '(empty)'}")
    request_id = str(uuid.uuid4())
    exit_code = 0

    if prelude_lines:
        for line in prelude_lines:
            yield f"data: {json.dumps({'line': line})}\n\n"

    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(REPO_ROOT),
            env=_subprocess_env(),
            start_new_session=True,
        )
        with _proc_lock:
            _active_procs[request_id] = process
        _register_active_process(request_id, process, cmd)
        try:
            for line in iter(process.stdout.readline, ""):
                yield f"data: {json.dumps({'line': line.rstrip()})}\n\n"
            process.wait()
            exit_code = process.returncode
        finally:
            if process.poll() is None:
                _kill_process_group_or_pid(int(process.pid), signal.SIGTERM)
                try:
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    _kill_process_group_or_pid(int(process.pid), signal.SIGKILL)
            if process.poll() is not None:
                with _proc_lock:
                    _active_procs.pop(request_id, None)
                _unregister_active_process(request_id)
    except Exception as exc:
        log.error("Subprocess stream failed for cmd=%r: %s", cmd, exc)
        with _proc_lock:
            _active_procs.pop(request_id, None)
        _unregister_active_process(request_id)
        yield f"data: {json.dumps({'line': f'[SERVER ERROR] {exc}'})}\n\n"
        exit_code = 1

    if library_root and step_name:
        mark_step_complete(library_root, step_name, exit_code)

    if cleanup_paths:
        for p in cleanup_paths:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    yield f"data: {json.dumps({'done': True, 'exit_code': exit_code})}\n\n"
    yield ": end\n\n"  # flush Waitress buffer


def _sse_response(
    cmd: list[str],
    library_root: str = "",
    step_name: str = "",
    prelude_lines: list[str] | None = None,
    cleanup_paths: list[Path] | None = None,
) -> Response:
    """Wrap _stream() in a Flask SSE Response."""
    return Response(
        _stream(
            cmd,
            library_root=library_root,
            step_name=step_name,
            prelude_lines=prelude_lines,
            cleanup_paths=cleanup_paths,
        ),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def _sse_smart_skip_process(
    base_cmd: list[str],
    roots: list[Path],
    detect_bpm: bool,
    detect_key: bool,
    library_root: str = "",
    cleanup_on_done: list[Path] | None = None,
) -> Response:
    """
    SSE response for the Forge smart-skip path.

    Passes --smart-skip to the CLI subprocess so the scan runs inside the
    process that is registered in _active_procs — making it cancellable and
    keeping log lines flowing to the UI throughout.
    """
    cmd = [*base_cmd, "--smart-skip"]
    return _sse_response(
        cmd,
        library_root=library_root,
        step_name="process",
        cleanup_paths=cleanup_on_done,
    )


# ── Tag-presence helpers (used by smart-skip logic) ───────────────────────────

def _tag_value_present(value) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, tuple)):
        if not value:
            return False
        value = value[0]
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8", errors="ignore")
        except Exception:
            return False
    text = str(value).strip()
    return text not in {"", "0", "0.0"}


def _track_needs_tag_work(path: Path, detect_bpm: bool, detect_key: bool) -> tuple[bool, bool]:
    """Return (needs_bpm, needs_key) using fast tag presence checks only."""
    try:
        audio = MutagenFile(str(path), easy=False)
        tags = audio.tags if audio else None
    except Exception:
        return detect_bpm, detect_key

    if tags is None:
        return detect_bpm, detect_key

    tag_type = type(tags).__name__
    is_vorbis = "VCFLACDict" in tag_type or "VComment" in tag_type
    is_mp4 = "MP4Tags" in tag_type or "MP4" in tag_type

    has_bpm = False
    has_key = False

    if is_vorbis:
        has_bpm = _tag_value_present(tags.get("bpm"))
        has_key = _tag_value_present(tags.get("initialkey"))
    elif is_mp4:
        has_bpm = _tag_value_present(tags.get("tmpo"))
        has_key = _tag_value_present(tags.get("----:com.apple.iTunes:initialkey"))
    else:
        has_bpm = _tag_value_present(tags.get("TBPM"))
        has_key = _tag_value_present(tags.get("TKEY"))

    needs_bpm = detect_bpm and not has_bpm
    needs_key = detect_key and not has_key
    return needs_bpm, needs_key


def _smart_skip_candidates(roots: list[Path], detect_bpm: bool, detect_key: bool) -> dict:
    """Build process candidate list excluding tracks already complete for requested tag ops."""
    from config import AUDIO_EXTENSIONS
    from scanner import scan_directory

    pending: list[str] = []
    total = 0
    skipped_complete = 0
    unreadable = 0
    invalid_paths = 0

    for root in roots:
        if root.is_file():
            total += 1
            if root.suffix.lower() not in AUDIO_EXTENSIONS:
                invalid_paths += 1
                continue
            needs_bpm, needs_key = _track_needs_tag_work(root, detect_bpm, detect_key)
            if needs_bpm or needs_key:
                pending.append(str(root))
            else:
                skipped_complete += 1
            continue

        if not root.is_dir():
            invalid_paths += 1
            continue

        for track in scan_directory(root):
            total += 1
            # Use bpm/key already read by extract_metadata — avoids a second
            # MutagenFile open per file (halves I/O on the smart-skip pre-scan).
            # track.bpm/key are None when the tag is absent, unparseable, or
            # the file errored — all three cases correctly trigger processing.
            needs_bpm = detect_bpm and track.bpm is None
            needs_key = detect_key and track.key is None
            if needs_bpm or needs_key:
                pending.append(str(track.path))
            else:
                skipped_complete += 1
            if track.errors:
                unreadable += 1

    return {
        "total": total,
        "pending": pending,
        "pending_count": len(pending),
        "skipped_complete": skipped_complete,
        "unreadable": unreadable,
        "invalid_paths": invalid_paths,
    }


def _sse_done(lines: list[str], exit_code: int = 0) -> Response:
    """Return an SSE Response containing a static list of lines then done."""
    def _gen():
        for line in lines:
            yield f"data: {json.dumps({'line': line})}\n\n"
        yield f"data: {json.dumps({'done': True, 'exit_code': exit_code})}\n\n"
        yield ": end\n\n"  # flush Waitress buffer

    return Response(
        _gen(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _stream_pipeline(steps: list[dict]):
    """
    Generator: run a list of pipeline steps sequentially.

    Each step dict: {"name": str, "cmd": list[str], "type": str (optional),
                     "needs_csv": bool (optional), "library_root": str (optional)}

    SSE events beyond normal {"line": "..."} stream:
      {"step_start": N, "step_name": "...", "total_steps": N}
      {"step_end": N, "step_name": "...", "exit_code": N}
      {"done": true, "exit_code": 0}
      {"done": true, "exit_code": N, "failed_step": "..."}
    """
    request_id = str(uuid.uuid4())
    total = len(steps)
    last_report_path: str | None = None

    for idx, step in enumerate(steps, 1):
        name = step["name"]
        cmd = list(step["cmd"])
        if not cmd or cmd[0] != sys.executable:
            raise ValueError(f"_stream_pipeline only launches Python subprocesses, got: {cmd[0] if cmd else '(empty)'}")

        if step.get("needs_csv") and last_report_path:
            cmd.append(last_report_path)

        yield f"data: {json.dumps({'step_start': idx, 'step_name': name, 'total_steps': total})}\n\n"

        exit_code = 0
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=str(REPO_ROOT),
                env=_subprocess_env(),
                start_new_session=True,
            )
            with _proc_lock:
                _active_procs[request_id] = process
            _register_active_process(request_id, process, cmd)
            try:
                for line in iter(process.stdout.readline, ""):
                    stripped = line.rstrip()
                    if stripped.startswith("FABLEGEAR_REPORT_PATH: "):
                        last_report_path = stripped[len("FABLEGEAR_REPORT_PATH: "):]
                    yield f"data: {json.dumps({'line': stripped})}\n\n"
                process.wait()
                exit_code = process.returncode
            finally:
                if process.poll() is None:
                    _kill_process_group_or_pid(int(process.pid), signal.SIGTERM)
                    try:
                        process.wait(timeout=2.0)
                    except Exception:
                        _kill_process_group_or_pid(int(process.pid), signal.SIGKILL)
                if process.poll() is not None:
                    with _proc_lock:
                        _active_procs.pop(request_id, None)
                    _unregister_active_process(request_id)
        except Exception as exc:
            with _proc_lock:
                _active_procs.pop(request_id, None)
            _unregister_active_process(request_id)
            yield f"data: {json.dumps({'line': f'[SERVER ERROR] {exc}'})}\n\n"
            exit_code = 1

        try:
            _pipe_root = step.get("library_root", "")
            if not _pipe_root:
                from config import MUSIC_ROOT as _MR
                _pipe_root = str(_MR)
        except Exception:
            _pipe_root = ""
        if _pipe_root:
            mark_step_complete(_pipe_root, step.get("type", name), exit_code)

        yield f"data: {json.dumps({'step_end': idx, 'step_name': name, 'exit_code': exit_code})}\n\n"

        if exit_code != 0:
            yield f"data: {json.dumps({'done': True, 'exit_code': exit_code, 'failed_step': name})}\n\n"
            yield ": end\n\n"  # flush Waitress buffer
            return

    yield f"data: {json.dumps({'done': True, 'exit_code': 0})}\n\n"
    yield ": end\n\n"  # flush Waitress buffer


def _require_rb_closed():
    """Return an error response tuple if Rekordbox is running, else None."""
    if _rb_is_running():
        return jsonify({"error": "Rekordbox is running. Close it before running write operations."}), 409
    return None


def _get_library_root(req, primary_field: str) -> str:
    """
    Best-effort extraction of the library root from the current request.
    Checks ?library_root= first, then the primary path param, then config.MUSIC_ROOT.
    """
    root = req.args.get("library_root", "").strip()
    if root:
        return root
    path = req.args.get(primary_field, "").strip()
    if path:
        return str(Path(path))
    try:
        from config import MUSIC_ROOT
        return str(MUSIC_ROOT)
    except Exception:
        return ""


# ── USB / library export job runner (shared between player + mobile) ──────────

def export_target_reachable(drive_path: str) -> bool:
    """
    Cheap liveness check for a USB export target: is it still mounted (or at
    least still present on disk)? Used by _run_export to detect a mid-export
    unmount instead of letting it surface as a cascade of per-file
    OSError/FileNotFoundError copy failures, or a cryptic failure deep
    inside a pyrekordbox commit() call against a vanished volume.
    """
    import os as _os
    from pathlib import Path as _Path

    try:
        return _os.path.ismount(drive_path) or _Path(drive_path).exists()
    except OSError:
        return False


# Drive layouts the Record Room exports to through device_export (a CDJ-ready USB library).
DEVICE_EXPORT_LAYOUTS = ("blank", "fablegear-usb")

# Rekordbox colour ids -> FableGear's stored hex (same table as fablegear_database.rekordbox_sync).
_RB_COLOR_HEX = {1: "#ff007f", 2: "#ff0000", 3: "#ffaa00", 4: "#ffff00",
                 5: "#00ff00", 6: "#00f3ff", 7: "#0000ff", 8: "#7f00ff"}


def _rekordbox_export_sources(src, playlist_ids: list) -> tuple[list, list, list[str]]:
    """Selected Rekordbox playlists (plus the folders above them) as device_export sources.

    Reads only. Returns (tracks, playlists, errors)."""
    from pathlib import Path as _Path

    from device_export import SourcePlaylist, SourceTrack

    def _name(obj, attr):
        rel = getattr(obj, attr, None)
        return getattr(rel, "Name", None) or getattr(rel, "ScaleName", None)

    def _int(v):
        try:
            return int(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            return None

    by_id = {str(p.ID): p for p in src.get_playlist().all()}
    errors: list[str] = []
    tracks: dict[str, SourceTrack] = {}
    nodes: dict[str, SourcePlaylist] = {}

    def _add_folders(pl) -> None:
        parent = str(getattr(pl, "ParentID", "") or "")
        while parent and parent in by_id and parent not in nodes:
            f = by_id[parent]
            grand = str(getattr(f, "ParentID", "") or "")
            nodes[parent] = SourcePlaylist(key=parent, name=f.Name or "Folder",
                                           parent_key=grand if grand in by_id else None, is_folder=True)
            parent = grand

    for pl_id in playlist_ids:
        pl = by_id.get(str(pl_id))
        if pl is None:
            errors.append(f"Playlist {pl_id} not found in source library")
            continue
        if int(getattr(pl, "Attribute", 0) or 0) == 1:
            errors.append(f"Playlist {pl.Name or pl_id} is a folder and cannot be exported directly")
            continue
        parent = str(getattr(pl, "ParentID", "") or "")
        node = SourcePlaylist(key=str(pl.ID), name=pl.Name or "Playlist",
                              parent_key=parent if parent in by_id else None)
        _add_folders(pl)
        for song in src.get_playlist_songs(PlaylistID=pl.ID).order_by("TrackNo").all():
            t = song.Content
            if t is None:
                continue
            path = t.FolderPath or ""
            if not path.startswith("/") and not (len(path) > 2 and path[1] == ":"):
                errors.append(f"{t.Title or 'Track'} has no absolute source path")
                continue
            if not _Path(path).exists():
                errors.append(f"{_Path(path).name}: source file is missing")
                continue
            if path not in tracks:
                bpm = _int(getattr(t, "BPM", None))
                tracks[path] = SourceTrack(
                    path=_Path(path), title=t.Title, artist=_name(t, "Artist"), album=_name(t, "Album"),
                    genre=_name(t, "Genre"), label=_name(t, "Label"), bpm=bpm / 100 if bpm else None,
                    key=_name(t, "Key"), duration=_int(getattr(t, "Length", None)),
                    year=_int(getattr(t, "ReleaseYear", None)), track_number=_int(getattr(t, "TrackNo", None)),
                    disc_number=_int(getattr(t, "DiscNo", None)), comment=getattr(t, "Commnt", None),
                    rating=_int(getattr(t, "Rating", None)) or 0,
                    color=_RB_COLOR_HEX.get(_int(getattr(t, "ColorID", None)) or 0),
                    bit_rate=_int(getattr(t, "BitRate", None)), sample_rate=_int(getattr(t, "SampleRate", None)),
                )
            node.track_paths.append(path)
        nodes[node.key] = node
    # Folders before their children, playlists in the order chosen.
    ordered = [n for n in nodes.values() if n.is_folder] + [n for n in nodes.values() if not n.is_folder]
    return list(tracks.values()), ordered, errors


def _run_device_export(job_id: str, playlist_ids: list, drive_path: str) -> None:
    """Background thread: the Record Room's CDJ-ready export (see device_export.py)."""
    from config import LOCAL_DB as _DB
    from db_connection import read_db
    from device_export import export_playlists_to_drive

    def _update(patch: dict) -> None:
        with _EXPORT_LOCK:
            _EXPORT_JOBS[job_id].update(patch)

    try:
        with read_db(_DB) as src:
            tracks, playlists, errors = _rekordbox_export_sources(src, playlist_ids)
        if not tracks:
            _update({"status": "complete_with_errors" if errors else "complete", "errors": errors,
                     "tracks_total": 0, "tracks_done": 0, "current_track": ""})
            return
        _update({"tracks_total": len(tracks), "tracks_done": 0, "status": "running"})

        fg_db = None
        try:
            from fablegear_database import FableGearDatabase
            fg_db = FableGearDatabase(create=False)  # read only: Iron's analysis, grids and cues
        except Exception as exc:
            log.info("USB export without FableGear's own analysis (%s); using the source's values", exc)

        def _progress(done: int, total: int, name: str) -> None:
            _update({"tracks_done": done, "tracks_total": total or len(tracks), "current_track": name})

        res = export_playlists_to_drive(
            Path(drive_path), tracks, playlists, fablegear_db=fg_db, progress=_progress,
            still_mounted=lambda: export_target_reachable(drive_path),
        )
        errors += res.errors
        lost = any("disappeared" in e for e in res.errors)
        _update({
            "status": "failed" if lost else ("complete_with_errors" if errors else "complete"),
            "tracks_done": res.tracks_written, "tracks_total": res.tracks_written,
            "errors": errors, "current_track": "",
            "layout": "fablegear-usb", "anlz_written": res.anlz_written,
            "tracks_from_fablegear": res.tracks_from_fablegear,
        })
    except Exception as exc:
        log.exception("USB export failed")
        _update({"status": "failed", "errors": [str(exc)], "current_track": ""})


def _run_export(job_id: str, playlist_ids: list, drive_path: str) -> None:
    """
    Background thread: export selected playlists from the main Rekordbox DB
    to a supported Pioneer-style target database.

    Supported target layout:
      - PIONEER/Master/master.db
      - /Contents/... media copied onto the target drive

    Unsupported Pioneer USB exports such as exportLibrary.db/export.pdb are
    detected and rejected up front rather than being mis-written.
    """
    import shutil as _shutil
    from pathlib import Path as _Path

    from pyrekordbox import Rekordbox6Database

    from config import LOCAL_DB as _DB
    from config import MUSIC_ROOT as _MUSIC_ROOT
    from db_connection import read_db, rekordbox_is_running

    def _safe_segment(value: str, fallback: str) -> str:
        text = str(value or "").strip().replace("/", "_").replace("\\", "_")
        return text or fallback

    def _export_relative_path(src_path: _Path, track) -> _Path:
        """
        Compute path relative to Contents directory on USB drive.

        For files under MUSIC_ROOT: use relative path from root (Artist/Album/track.mp3)
        For files outside MUSIC_ROOT: use hash-based name to avoid collisions

        All paths are validated by pioneer_export_validator before DB insertion.
        """
        try:
            # If file is under MUSIC_ROOT, use its relative path structure
            return src_path.resolve().relative_to(_MUSIC_ROOT.resolve())
        except (ValueError, OSError):
            # File is outside MUSIC_ROOT (e.g., external drive)
            # Use a deterministic path based on filename + hash to avoid collisions
            import hashlib

            file_stem = src_path.stem or "track"
            file_ext = src_path.suffix or ""

            # Hash the full source path to create a unique identifier
            path_hash = hashlib.md5(str(src_path.resolve()).encode()).hexdigest()[:8]

            # Return: External/<filename>-<hash>.<ext>
            # This ensures deterministic, collision-free names
            safe_name = _safe_segment(file_stem, "track")
            return _Path("External") / f"{safe_name}-{path_hash}{file_ext}"

    def _update(patch: dict) -> None:
        with _EXPORT_LOCK:
            _EXPORT_JOBS[job_id].update(patch)

    def _volume_still_mounted() -> bool:
        return export_target_reachable(drive_path)

    try:
        drive_info = _detect_pioneer_drive_layout(drive_path)
        if drive_info.get("layout") in DEVICE_EXPORT_LAYOUTS and drive_info.get("export_supported"):
            _run_device_export(job_id, playlist_ids, drive_path)
            return
        if not drive_info.get("pioneer"):
            _update({"status": "failed", "errors": [f"No Pioneer export structure detected on {drive_path}"]})
            return
        if not drive_info.get("export_supported"):
            _update({"status": "failed", "errors": [drive_info.get("export_error") or "Unsupported Pioneer drive layout"]})
            return

        usb_db_path = _Path(str(drive_info["db_path"]))
        contents_root = _Path(drive_path) / "Contents"

        if rekordbox_is_running():
            _update({"status": "failed",
                      "errors": ["Rekordbox is running — close it before exporting to USB"]})
            return

        backup_path = usb_db_path.with_suffix(".export_backup.db")
        _shutil.copy2(str(usb_db_path), str(backup_path))

        source_playlists: dict[str, object] = {}
        selected_playlists: list[object] = []
        playlist_tracks: dict[str, list[dict]] = {}
        export_tracks: dict[str, dict] = {}
        errors: list[str] = []

        with read_db(_DB) as src:
            for playlist in src.get_playlist().all():
                source_playlists[str(playlist.ID)] = playlist

            for pl_id in playlist_ids:
                pl = source_playlists.get(str(pl_id))
                if pl is None:
                    errors.append(f"Playlist {pl_id} not found in source library")
                    continue
                if int(getattr(pl, "Attribute", 0) or 0) == 1:
                    errors.append(f"Playlist {pl.Name or pl_id} is a folder and cannot be exported directly")
                    continue

                selected_playlists.append(pl)
                songs = src.get_playlist_songs(PlaylistID=pl.ID).order_by("TrackNo").all()
                playlist_entries: list[dict] = []
                for song in songs:
                    t = song.Content
                    if t is None:
                        continue
                    path = t.FolderPath or ""
                    if not path or not path.startswith("/"):
                        errors.append(f"{t.Title or 'Track'} has no absolute source path")
                        continue
                    source_path = _Path(path)
                    if not source_path.exists():
                        errors.append(f"{source_path.name}: source file is missing")
                        continue
                    dest_path = contents_root / _export_relative_path(source_path, t)
                    dest_key = str(dest_path)
                    export_tracks.setdefault(dest_key, {
                        "source_path": source_path,
                        "dest_path": dest_path,
                        "track": t,
                        "title": t.Title or source_path.name,
                        "usb_row": None,
                    })
                    playlist_entries.append({
                        "dest_key": dest_key,
                        "track_no": int(getattr(song, "TrackNo", 0) or 0),
                    })
                playlist_tracks[str(pl.ID)] = playlist_entries

        # ── Validate all export paths before opening database ────────────────
        try:
            export_entries = list(export_tracks.values())
            validated_entries = validate_export_paths(export_entries)

            # Update export_tracks with validated metadata
            for entry in validated_entries:
                dest_key = str(entry["dest_path"])
                export_tracks[dest_key] = entry
        except Exception as exc:
            from pioneer_export_validator import PioneerExportError

            if isinstance(exc, PioneerExportError):
                error_msg = str(exc)
            else:
                error_msg = f"Path validation failed: {exc}"

            _update({"status": "failed", "errors": [error_msg], "current_track": ""})
            return

        total = len(export_tracks)
        _update({"tracks_total": total, "tracks_done": 0, "status": "running"})

        if total == 0:
            final_status = "complete_with_errors" if errors else "complete"
            _update({"status": final_status, "tracks_done": 0, "errors": errors, "current_track": ""})
            return

        usb = Rekordbox6Database(str(usb_db_path))

        try:
            path_to_usb_row: dict[str, object] = {}
            for row in usb.get_content().all():
                if row.FolderPath:
                    path_to_usb_row[row.FolderPath] = row

            done = 0
            drive_lost = False
            for entry in export_tracks.values():
                if not _volume_still_mounted():
                    drive_lost = True
                    errors.append(
                        f"USB drive at {drive_path} disappeared mid-export "
                        f"({done}/{total} tracks copied before it went away). "
                        f"A backup of the target database is at {backup_path}."
                    )
                    break

                source_path = entry["source_path"]
                dest_path = entry["dest_path"]
                dest_key = str(dest_path)
                _update({"current_track": entry["title"]})

                try:
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    if (not dest_path.exists()) or dest_path.stat().st_size != source_path.stat().st_size:
                        _shutil.copy2(str(source_path), str(dest_path))

                    # Validate copy succeeded (post-copy check)
                    validate_copied_file_exists(str(dest_path))
                except Exception as exc:
                    errors.append(f"Copy {source_path.name}: {exc}")
                    done += 1
                    _update({"tracks_done": done})
                    continue

                usb_row = path_to_usb_row.get(dest_key)
                if usb_row is None:
                    legacy_row = path_to_usb_row.get(str(source_path))
                    if legacy_row is not None:
                        try:
                            legacy_row.FolderPath = dest_key
                            usb.flush()
                            usb_row = legacy_row
                            path_to_usb_row[dest_key] = usb_row
                        except Exception as exc:
                            errors.append(f"Migrate {source_path.name}: {exc}")

                if usb_row is None:
                    try:
                        # Pass validated metadata fields to add_content
                        usb_row = usb.add_content(
                            dest_key,
                            OrgFolderPath=entry.get("OrgFolderPath"),
                            rb_LocalFolderPath=entry.get("rb_LocalFolderPath"),
                        )
                        usb.flush()
                        path_to_usb_row[dest_key] = usb_row
                    except Exception as exc:
                        errors.append(f"{source_path.name}: {exc}")

                entry["usb_row"] = usb_row

                done += 1
                _update({"tracks_done": done})

            if drive_lost:
                # Volume vanished mid-copy — don't attempt further writes
                # against a database that may no longer be reachable.
                try:
                    usb.rollback()
                except Exception:
                    pass
            else:
                if not _volume_still_mounted():
                    drive_lost = True
                    errors.append(
                        f"USB drive at {drive_path} disappeared before the database "
                        f"commit could run. A backup of the target database is at "
                        f"{backup_path}."
                    )
                    try:
                        usb.rollback()
                    except Exception:
                        pass

            if not drive_lost:
                usb.commit()

                usb_playlist_index: dict[tuple[str, str, int], object] = {}
                for row in usb.get_playlist().all():
                    key = (
                        row.Name or "",
                        str(getattr(row, "ParentID", "") or ""),
                        int(getattr(row, "Attribute", 0) or 0),
                    )
                    usb_playlist_index[key] = row

                usb_playlists_by_source_id: dict[str, object] = {}

                def _ensure_usb_playlist(src_playlist):
                    src_id = str(src_playlist.ID)
                    if src_id in usb_playlists_by_source_id:
                        return usb_playlists_by_source_id[src_id]

                    parent_usb = None
                    parent_id = str(getattr(src_playlist, "ParentID", "") or "")
                    if parent_id:
                        parent_src = source_playlists.get(parent_id)
                        if parent_src is not None:
                            parent_usb = _ensure_usb_playlist(parent_src)

                    parent_key = str(getattr(parent_usb, "ID", "") or "") if parent_usb is not None else ""
                    attribute = int(getattr(src_playlist, "Attribute", 0) or 0)
                    playlist_key = (src_playlist.Name or "", parent_key, attribute)
                    usb_playlist = usb_playlist_index.get(playlist_key)

                    if usb_playlist is None:
                        if attribute == 1:
                            usb_playlist = usb.create_playlist_folder(src_playlist.Name or "Folder", parent=parent_usb)
                        else:
                            usb_playlist = usb.create_playlist(src_playlist.Name or "Playlist", parent=parent_usb)
                        usb.flush()
                        usb_playlist_index[playlist_key] = usb_playlist

                    usb_playlists_by_source_id[src_id] = usb_playlist
                    return usb_playlist

                for src_playlist in selected_playlists:
                    usb_pl = _ensure_usb_playlist(src_playlist)

                    already_linked: set[str] = {
                        str(s.ContentID)
                        for s in usb.get_playlist_songs(PlaylistID=usb_pl.ID).all()
                    }

                    for playlist_entry in playlist_tracks.get(str(src_playlist.ID), []):
                        export_entry = export_tracks.get(playlist_entry["dest_key"])
                        usb_row = export_entry.get("usb_row") if export_entry else None
                        if usb_row is None:
                            continue
                        if str(usb_row.ID) not in already_linked:
                            try:
                                usb.add_to_playlist(usb_pl, usb_row, track_no=None)
                                already_linked.add(str(usb_row.ID))
                            except Exception as exc:
                                track_name = export_entry["source_path"].name if export_entry else "track"
                                errors.append(f"Link {track_name}: {exc}")

                usb.commit()

        finally:
            try:
                usb.close()
            except Exception:
                pass

        if drive_lost:
            final_status = "failed"
        else:
            final_status = "complete_with_errors" if errors else "complete"
        _update({"status": final_status, "errors": errors, "current_track": ""})

    except Exception as exc:
        _update({"status": "failed", "errors": [str(exc)], "current_track": ""})
