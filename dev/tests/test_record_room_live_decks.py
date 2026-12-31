"""Record Room live decks: analysis accuracy, mixer maths, and template/script wiring.

The decks run in the WebView, so most of this drives the real JS under node. Without
node these tests skip (see CLAUDE.md: a run with skips covers less than CI).
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

REPO_ROOT = Path(__file__).resolve().parents[2]
APP = REPO_ROOT / "fablegear"
RR = APP / "static" / "record_room"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _render_deck_partial() -> str:
    env = Environment(loader=FileSystemLoader(str(APP / "templates")))
    return env.get_template("partials/record_room/deck.html").render()


@needs_node
def test_deck_analysis_on_synthetic_audio():
    """Waveform data, first-beat phase, tempo refinement and the fallback estimate, against
    audio whose tempo and first beat are known exactly."""
    script = REPO_ROOT / "dev" / "tests" / "js" / "deck_analysis_check.js"
    r = subprocess.run(
        ["node", str(script), str(RR / "deck_analysis.js")],
        capture_output=True, text=True, timeout=300,
    )
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


@needs_node
def test_mixer_curves():
    harness = """
    const M = require(process.argv[1]);
    const out = {
      xf0: M.xfadeGains(0), xfMid: M.xfadeGains(0.5), xf1: M.xfadeGains(1), xfQuarter: M.xfadeGains(0.25),
      eqCut: M.eqDb(-1), eqFlat: M.eqDb(0), eqBoost: M.eqDb(1),
      fader0: M.faderGain(0), fader1: M.faderGain(1), faderOver: M.faderGain(3), faderHalf: M.faderGain(0.5),
      unity: M.dbToGain(0), meterSilence: M.levelToMeter(0), meterFull: M.levelToMeter(1), meterHot: M.levelToMeter(2),
      levelBeforeAudio: M.level('a'),
    };
    console.log(JSON.stringify(out));
    """
    r = subprocess.run(["node", "-e", harness, str(RR / "deck_mixer.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    # Crossfader: hard over silences the far side; centred leaves both channels at full level.
    assert out["xf0"][0] == 1 and out["xf0"][1] < 1e-9
    assert out["xf1"][1] == 1 and out["xf1"][0] < 1e-9
    assert out["xfMid"] == [1, 1]
    assert out["xfQuarter"][0] == 1 and 0 < out["xfQuarter"][1] < 1
    # EQ: flat at centre, deep cut, modest boost.
    assert out["eqFlat"] == 0 and out["eqCut"] <= -20 and 0 < out["eqBoost"] <= 12
    # Faders: closed is silent, open is unity and never more.
    assert out["fader0"] == 0 and out["fader1"] == 1 and out["faderOver"] == 1 and 0 < out["faderHalf"] < 0.5
    assert out["unity"] == 1
    assert out["meterSilence"] == 0 and out["meterFull"] == 1 and out["meterHot"] == 1
    assert out["levelBeforeAudio"] == 0  # no audio graph yet: must not throw


def test_every_element_the_deck_script_uses_exists_in_the_template():
    """deck.js looks controls up by id and silently skips any it cannot find, so a renamed
    id would leave a dead button with no error. Check every id against the rendered panel."""
    html = _render_deck_partial()
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    assert len(ids) == len(re.findall(r'\bid="([^"]+)"', html)), "duplicate ids in the deck panel"
    js = (RR / "deck.js").read_text(encoding="utf-8")

    missing = []
    for suffix in set(re.findall(r"_d\(\s*\w+\s*,\s*'([a-z0-9-]+)'\s*\)", js)):
        for deck in ("a", "b"):
            if f"deck-{deck}-{suffix}" not in ids:
                missing.append(f"deck-{deck}-{suffix}")
    for slot in range(4):  # built as 'hc-' + slot
        for deck in ("a", "b"):
            if f"deck-{deck}-hc-{slot}" not in ids:
                missing.append(f"deck-{deck}-hc-{slot}")
    for el_id in set(re.findall(r"getElementById\('(deck-[a-z0-9-]+)'\)", js)):
        if el_id.endswith("-"):  # prefix that a deck id or meter name is appended to
            assert any(i.startswith(el_id) for i in ids), el_id
        elif el_id != "deck-toggle-btn":  # lives in index.html's scan bar
            if el_id not in ids:
                missing.append(el_id)
    assert not missing, f"deck.js refers to ids the template does not render: {sorted(missing)}"

    for which in ("a", "b", "master"):
        assert f"deck-meter-{which}" in ids


def test_mixer_controls_are_declared_for_both_channels():
    html = _render_deck_partial()
    controls = re.findall(r'data-mx="(\w+)"(?:\s+data-deck="(\w)")?', html)
    assert sorted(controls) == sorted(
        [(name, deck) for deck in ("a", "b") for name in ("trim", "high", "mid", "low", "fader")]
        + [("master", ""), ("xfade", "")]
    )
    # Every control is reachable without a mouse: deck_mixer.js turns these into ARIA sliders,
    # and needs a label to announce.
    for tag in re.findall(r"<div[^>]*data-mx=[^>]*>", html):
        assert "data-label=" in tag, tag


def test_scripts_load_in_dependency_order():
    index = (APP / "templates" / "index.html").read_text(encoding="utf-8")
    order = [index.index(f"/static/record_room/{name}") for name in ("deck_analysis.js", "deck_mixer.js", "deck.js?")]
    assert order == sorted(order), "deck.js needs DeckAnalysis and DeckMixer defined before it runs"


def test_decks_stay_offline_and_out_of_the_file_layer():
    """The decks must not reach the network (self-contained app) and must not write to the
    library or to audio files: manual beat-grid fixes are kept in the WebView only."""
    for name in ("deck.js", "deck_analysis.js", "deck_mixer.js"):
        src = (RR / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://", src), f"{name} references a remote URL"
    js = (RR / "deck.js").read_text(encoding="utf-8")
    fetched = set(re.findall(r"fetch\('(/api/[a-z/]+)'", js))
    assert fetched == {"/api/library/tracks/"}, fetched
    writes = re.findall(r"method:\s*'(\w+)'", js)
    assert writes == ["POST"], "the only write the decks make is saving a hot cue"
