"""
fablegear / quench / api.py

The public surface: measure(), plan_gain(), apply_gain(), level().

Quench drives ffmpeg and nothing else. Measurement is ffmpeg's loudnorm filter (EBU R128)
in one subprocess pass, which yields integrated loudness and true peak together. Levelling
is ffmpeg's volume filter with the recipes in quench/codecs.py, written to a temp file,
verified with ffprobe, then swapped into place with a .bak safety net.

Quench never edits a tag and never listens for tempo or key: those are Anvil's and Iron's
jobs. ffmpeg writes the audio only; the original's tags and other non-audio bytes are carried
onto it unchanged by anvil/carry.py, because ffmpeg's own carry-over loses frames.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from anvil.carry import carry_metadata
from anvil.errors import AnvilError
from quench.codecs import NORMALISABLE_SUFFIXES, codec_args, has_room_for
from quench.errors import MeasureFailed, NotEnoughSpace, RewriteFailed, UnsupportedFormat
from quench.schema import FORCED_MIN_GAIN_DB, MIN_GAIN_DB, GainPlan, Loudness, QuenchResult

log = logging.getLogger(__name__)

# The default true-peak ceiling. config.TRUE_PEAK_CEILING_DBTP is the app's setting; this is
# the package default so Quench stands on its own in a script or a test.
DEFAULT_TRUE_PEAK_CEILING_DBTP: float = -1.0

_MEASURE_TIMEOUT_S = 120
_REWRITE_TIMEOUT_S = 600


# Resolve ffmpeg once at import time -- on macOS with Homebrew the server process may not
# inherit the shell PATH, so fall back to the common install locations (same as iron/api.py).
def _find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for candidate in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
        if Path(candidate).exists():
            return candidate
    return name  # last resort -- surfaces a clear FileNotFoundError if truly absent


_FFMPEG = _find_tool("ffmpeg")
_FFPROBE = _find_tool("ffprobe")


# ─── Measurement ──────────────────────────────────────────────────────────────

def measure(path: Path, *, start: float | None = None, duration: float | None = None) -> Loudness:
    """
    Integrated loudness (LUFS) and true peak (dBTP) of *path*, or of the window
    [start, start+duration) when given.

    One ffmpeg subprocess pass, so memory use is bounded regardless of file size. Raises
    MeasureFailed when loudnorm reports nothing usable (corrupt stream, digital silence).
    """
    cmd = [_FFMPEG, "-hide_banner"]
    if start is not None:
        cmd += ["-ss", str(max(0.0, float(start)))]
    if duration is not None:
        cmd += ["-t", str(float(duration))]
    cmd += ["-i", str(path), "-af", "loudnorm=print_format=json", "-f", "null", "-"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=_MEASURE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise MeasureFailed(f"ffmpeg loudnorm could not run for {path.name}: {e}") from e

    # loudnorm prints its JSON summary to stderr after the last '{'
    idx = result.stderr.rfind("{")
    end = result.stderr.rfind("}")
    if idx == -1 or end == -1 or end < idx:
        raise MeasureFailed(f"no loudnorm JSON in ffmpeg output for {path.name}")
    try:
        data = json.loads(result.stderr[idx: end + 1])
        lufs = float(data["input_i"])
    except (ValueError, KeyError, TypeError) as e:
        raise MeasureFailed(f"unreadable loudnorm JSON for {path.name}: {e}") from e
    if not math.isfinite(lufs):
        raise MeasureFailed(f"non-finite LUFS for {path.name} (silent file?)")

    true_peak: float | None = None
    try:
        tp = float(data["input_tp"])
        if math.isfinite(tp):
            true_peak = round(tp, 2)
    except (KeyError, TypeError, ValueError):
        pass
    return Loudness(integrated_lufs=round(lufs, 2), true_peak_dbtp=true_peak)


# ─── Gain planning ────────────────────────────────────────────────────────────

def capped_gain_db(
    lufs: float,
    true_peak: float | None,
    target: float,
    ceiling: float = DEFAULT_TRUE_PEAK_CEILING_DBTP,
) -> float:
    """
    dB of gain to reach *target* LUFS, capped so the true peak can never cross *ceiling*.
    Falls back to the uncapped gain when true_peak is unknown, rather than blocking
    levelling outright.

    A requested boost is clamped to [0, want]: it may be reduced to whatever headroom
    exists, but it must never invert into an attenuation. Most commercial masters already
    peak above a -1.0 dBTP ceiling, so an unclamped `min(want, ceiling - true_peak)` would
    go negative and quietly turn "make this louder" into "make this quieter, and re-encode
    it" -- lossy generation loss for no benefit. When there is no headroom the honest answer
    is 0.0 (nothing safe to do), and the caller skips the rewrite entirely.

    An attenuation (want < 0) passes through unchanged -- lowering level can't push a peak up.
    """
    want = target - lufs
    if true_peak is None or want <= 0:
        return want
    return max(0.0, min(want, ceiling - true_peak))


def plan_gain(before: Loudness, target: float, ceiling: float = DEFAULT_TRUE_PEAK_CEILING_DBTP) -> GainPlan:
    requested = target - before.integrated_lufs
    applied = capped_gain_db(before.integrated_lufs, before.true_peak_dbtp, target, ceiling)
    return GainPlan(requested_db=requested, applied_db=applied, capped=(applied != requested))


# ─── Rewrite ──────────────────────────────────────────────────────────────────

def _verify_output(tmp_path: Path) -> None:
    """ffprobe must see a positive duration, or the rewrite is treated as failed."""
    try:
        r = subprocess.run(
            [_FFPROBE, "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", str(tmp_path)],
            capture_output=True, text=True, timeout=30,
        )
        seconds = float(r.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise RewriteFailed(f"could not verify ffmpeg output for {tmp_path.name}: {e}") from e
    if not seconds > 0:
        raise RewriteFailed(f"ffmpeg output for {tmp_path.name} has no audio (duration {seconds})")


def _stamp(path: Path) -> tuple[int, int, int]:
    """Identity of the file's current contents: inode, size, modification time."""
    st = path.stat()
    return st.st_ino, st.st_size, st.st_mtime_ns


def _carry_metadata_onto(original: Path, rewritten: Path) -> None:
    """
    Replace whatever tags ffmpeg wrote into *rewritten* with *original*'s own, byte for byte.

    ffmpeg rebuilds tags from the fields it has names for, so its output loses the rest:
    the whole ID3 chunk on WAV, Serato cue and beat-grid frames on MP3 and AIFF. See
    anvil/carry.py. If the carry-over cannot be done the rewrite fails and the original
    stays; a levelled file with fewer tags is never an acceptable result. The one thing
    left behind on purpose is a stored loudness measurement (ReplayGain and its relatives):
    it describes the audio before this gain, and a player would apply it a second time.
    """
    try:
        carried = carry_metadata(original.read_bytes(), rewritten.read_bytes(), drop_loudness=True)
        with open(rewritten, "wb") as handle:
            handle.write(carried)
            handle.flush()
            os.fsync(handle.fileno())
    except (AnvilError, OSError) as e:
        raise RewriteFailed(f"could not carry tags over to the levelled {original.name}: {e}") from e


def apply_gain(path: Path, gain_db: float) -> None:
    """
    Apply *gain_db* to *path* in place, keeping container, bit depth, tags and cover art.

    Write -> verify -> move original to .bak -> move temp to path -> delete .bak. Restores
    from .bak if the final move fails, and logs CRITICAL if even that restore fails (the
    original is then still on disk as the .bak). Raises UnsupportedFormat, NotEnoughSpace or
    RewriteFailed; never returns a half-replaced file.
    """
    args = codec_args(path)
    if args is None:
        raise UnsupportedFormat(f"no safe loudness rewrite for {path.suffix} files: {path.name}")

    has_room, free_bytes, needed_bytes = has_room_for(path)
    if not has_room:
        raise NotEnoughSpace(
            f"not enough free space on {path.parent} for {path.name} "
            f"({free_bytes / 1_048_576:.1f} MB free, need ~{needed_bytes / 1_048_576:.1f} MB)"
        )

    try:
        tmp_fd, tmp_path_str = tempfile.mkstemp(suffix=path.suffix, dir=path.parent)
    except OSError as e:  # read-only folder, quota, vanished drive: one file's failure, not the batch's
        raise RewriteFailed(f"could not create a working file next to {path.name}: {e}") from e
    tmp_path = Path(tmp_path_str)
    os.close(tmp_fd)
    bak = path.with_suffix(path.suffix + ".bak")
    original_moved = False

    try:
        source = _stamp(path)
        cmd = [
            _FFMPEG, "-y", "-i", str(path),
            "-af", f"volume={gain_db:.4f}dB",
            # Audio only. Tags and cover art are not ffmpeg's to carry: it would rebuild them
            # from the fields it knows and drop the rest, and it refuses the whole file over
            # a cover image it cannot parse. _carry_metadata_onto puts the original's back.
            "-map", "0:a:0",
            "-map_metadata", "-1",
            *args,
            str(tmp_path),
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=_REWRITE_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as e:
            raise RewriteFailed(f"ffmpeg could not run for {path.name}: {e}") from e
        if result.returncode != 0:
            raise RewriteFailed(f"ffmpeg failed for {path.name}:\n{result.stderr[-500:]}")
        _verify_output(tmp_path)
        _carry_metadata_onto(path, tmp_path)
        _verify_output(tmp_path)
        if _stamp(path) != source:
            # Something else rewrote the file while ffmpeg was reading it (a tag write, a
            # sync). The levelled copy is audio from one version and tags from another.
            raise RewriteFailed(f"{path.name} changed while it was being levelled; left as it is")

        shutil.move(str(path), str(bak))
        original_moved = True
        shutil.move(str(tmp_path), str(path))
        bak.unlink()
    except Exception as e:
        if original_moved and not path.exists() and bak.exists():
            try:
                shutil.move(str(bak), str(path))
                log.warning("Restored original from .bak: %s", path.name)
            except Exception as restore_err:
                log.critical("RESTORE FAILED for %s -- original is at %s: %s", path.name, bak, restore_err)
        if isinstance(e, (UnsupportedFormat, NotEnoughSpace, RewriteFailed)):
            raise
        raise RewriteFailed(f"levelling failed for {path.name}: {e}") from e
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


# ─── The whole job ────────────────────────────────────────────────────────────

def level(
    path: Path,
    *,
    target: float,
    tolerance: float,
    ceiling: float = DEFAULT_TRUE_PEAK_CEILING_DBTP,
    force: bool = False,
) -> QuenchResult:
    """
    Measure *path*, decide, and (only when worthwhile and safe) rewrite it at *target* LUFS.

    Skips, with a reason rather than an error, when the container is one Quench will not
    rewrite, when the file is already within *tolerance* of the target (unless *force*),
    when the true-peak *ceiling* leaves no headroom for the boost, or when the gain that is
    safe to apply is under MIN_GAIN_DB (unless *force*): too small to be worth a rewrite. A measurement or
    rewrite failure lands in `result.error`; this function does not raise for one file,
    so a batch keeps going.
    """
    result = QuenchResult(path=path)
    if path.suffix.lower() not in NORMALISABLE_SUFFIXES:
        result.skipped, result.skip_reason = True, "unsupported_format"
        return result

    try:
        result.before = measure(path)
    except MeasureFailed as e:
        result.error = str(e)
        return result

    if (not force) and abs(result.before.integrated_lufs - target) <= tolerance:
        result.skipped, result.skip_reason = True, "in_tolerance"
        return result

    result.plan = plan_gain(result.before, target, ceiling)
    floor = FORCED_MIN_GAIN_DB if force else MIN_GAIN_DB
    if abs(result.plan.applied_db) < floor:
        # Nothing safe to apply at all, or a change too small to be worth a rewrite.
        # "no_headroom" only when the true-peak cap is what took the boost away.
        no_headroom = result.plan.capped and abs(result.plan.applied_db) < FORCED_MIN_GAIN_DB
        reason = "no_headroom" if no_headroom else "gain_too_small"
        result.skipped, result.skip_reason = True, reason
        return result

    try:
        apply_gain(path, result.plan.applied_db)
    except (UnsupportedFormat, NotEnoughSpace, RewriteFailed) as e:
        result.error = str(e)
        return result
    result.levelled = True
    try:
        result.after = measure(path)
    except MeasureFailed:
        result.after = None  # the rewrite succeeded; a failed re-measure is informational
    return result
