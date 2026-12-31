/* ════════════════════════════════════════════════════════════════════════
   FableGear — record_room / deck.js
   Live decks: two CDJ-style players (A/B) and a two-channel mixer.

   Each deck has a real waveform (whole-track overview + a scrolling close-up
   with its beat grid), CDJ cueing, a tempo fader with selectable range,
   Master Tempo (speed without key change), key shift, pitch bend, beat sync,
   hot cues and loops. Analysis lives in deck_analysis.js, the mixer in
   deck_mixer.js; this file is transport, grid handling, drawing and wiring.
   ──────────────────────────────────────────────────────────────────────── */

/* ── Shared Web Audio engine (offline: SoundTouchJS time-stretch) ──────────
   Each deck decodes its track into an AudioBuffer and plays it through a
   SoundTouch PitchShifter, so the TEMPO fader changes tempo (pitch held) and
   the KEY control changes key (tempo held) — real CDJ behavior, running
   entirely in the WebView's built-in audio engine. No network, fully offline. */
let _actx = null;
function _deckCtx() {
  if (!_actx) _actx = new (window.AudioContext || window.webkitAudioContext)();
  return _actx;
}
let _PitchShifterPromise = null;
function _deckLib() {
  // The vendored library is a local ES module — imported on demand, never fetched
  // from a CDN, so the decks work offline just like the rest of FableGear.
  if (!_PitchShifterPromise) {
    _PitchShifterPromise = import('/static/vendor/soundtouch.js').then(m => m.PitchShifter);
  }
  return _PitchShifterPromise;
}

const _DECK_BLOCK = 4096;                 // SoundTouch node block size (frames)
const _DECK_TEMPO_RANGES = [6, 10, 16, 50];   // ±%; 50 is the WIDE setting
const _DECK_BEND = 0.04;                  // pitch-bend buttons: ±4% while held
const _DECK_ZOOMS = [2, 4, 8, 16, 32];    // seconds of audio across the close-up
const _DECK_GRID_STORE = 'fg.deckGrid.v1';

/* ── Per-deck state ───────────────────────────────────────────────────── */
function _deckBlank() {
  return {
    trackId: null,
    meta: { bpm: 0, key: '', duration: 0, title: '', artist: '', album: '' },
    tempoPct: 0, tempoRange: 10, pitchSemitones: 0, keyLock: true, playing: false,
    bend: 0,            // held pitch-bend, as a fraction of speed
    pll: 0,             // sync's small automatic correction, same units
    pllErr: 0,          // smoothed beat offset the correction works from
    sync: false,        // following the other deck
    shifter: null, buffer: null, connected: false, loadToken: 0,
    anchor: null,       // { pos, t }: last position report from the audio callback
    floor: null,        // position to hold on screen until fresh audio reaches the speakers
    alignPending: false,   // slide onto the other deck's beat at the next audio block
    analysis: null,     // DeckAnalysis.analyze() result
    wave: null,         // per-frame layer heights derived from analysis
    overview: null,     // cached whole-track rendering (offscreen canvas)
    grid: null,         // { bpm, firstBeat, barOffset }
    gridSource: '',     // 'library' | 'estimated' | 'edited'
    cueSec: 0, cuePreview: false,
    taps: [],
    dirty: true,
    hotcues: [null, null, null, null],   // slot -> {inMsec, color} | null
    loop: { active: false, inSec: null, outSec: null },
  };
}
const _decks = { a: _deckBlank(), b: _deckBlank() };
let _deckNextTarget = 'a';
let _deckZoomIdx = 2;
let _deckRaf = null;
let _deckPhaseShown = 0;

function _deckOther(id) { return id === 'a' ? 'b' : 'a'; }

/* ── Camelot key ↔ semitone maps ───────────────────────────────────────── */
const _CAMELOT_TO_ST = {
  '1A':8,'2A':3,'3A':10,'4A':5,'5A':0,'6A':7,'7A':2,'8A':9,'9A':4,'10A':11,'11A':6,'12A':1,
  '1B':11,'2B':6,'3B':1,'4B':8,'5B':3,'6B':10,'7B':5,'8B':0,'9B':7,'10B':2,'11B':9,'12B':4,
};
const _ST_TO_CAMELOT_A = {0:'5A',1:'12A',2:'7A',3:'2A',4:'9A',5:'4A',6:'11A',7:'6A',8:'1A',9:'8A',10:'3A',11:'10A'};
const _ST_TO_CAMELOT_B = {0:'8B',1:'3B',2:'10B',3:'5B',4:'12B',5:'7B',6:'2B',7:'9B',8:'4B',9:'11B',10:'6B',11:'1B'};

function _deckShiftKey(key, semitones) {
  const st = _CAMELOT_TO_ST[key];
  if (st === undefined) return key || '—';
  const isA = key.endsWith('A');
  const shifted = ((st + semitones) % 12 + 12) % 12;
  return isA ? _ST_TO_CAMELOT_A[shifted] : _ST_TO_CAMELOT_B[shifted];
}

/* ── Helpers ──────────────────────────────────────────────────────────── */
function _d(id, el) { return document.getElementById('deck-' + id + '-' + el); }
function _deckToast(msg, kind) { if (typeof showToast === 'function') showToast(msg, kind); }

function _deckGain(id) {
  return DeckMixer.input(_deckCtx(), id);
}

/* Track tempo the deck works from: the beat grid's once it exists (library
   value, refined or corrected), the library's until then. */
function _deckBpm(id) {
  const dk = _decks[id];
  return (dk.grid && dk.grid.bpm) || dk.meta.bpm || 0;
}

function _deckDur(id) {
  const dk = _decks[id];
  return (dk.shifter && dk.shifter.duration) || dk.meta.duration || 0;
}

/* Delay between the audio callback reporting a source position and that audio
   being heard. The report is the END of the block just produced, and the
   browser queues that block behind the one already playing, so the sound is
   about two blocks behind the report, plus the output device's own latency.
   Measured in headless Chromium at 186 ms before output latency (two 4096-frame
   blocks at 44.1 kHz are 185.8 ms), the same at -6%, 0% and +6% tempo. Not
   measured in WKWebView: there it may be a few tens of ms out, which only
   moves where the playhead sits against the sound. Both decks share the path,
   so it cancels out of beat sync. */
function _deckLatency() {
  const ctx = _actx;
  if (!ctx) return 0;
  return 2 * _DECK_BLOCK / ctx.sampleRate + (ctx.outputLatency || 0);
}

/* Source position (seconds) of the next sample the engine will hand to the
   audio system.

   The library's own `timePlayed` is how far it has READ the source, and it
   reads ahead in ~0.37 s gulps, so on its own it is too coarse to place a beat.
   Subtracting what is still sitting in SoundTouch's three buffers gives the
   position of the audio actually leaving the engine, to within a few ms. This
   reads private fields of the vendored (pinned, unmodified) soundtouch.js; if
   they are ever missing it falls back to the coarse value rather than failing. */
function _deckRawPos(id) {
  const dk = _decks[id];
  const sh = dk.shifter;
  if (!sh) return 0;
  const read = sh.timePlayed || 0;
  try {
    const f = sh._filter, st = sh._soundtouch;
    const tempo = st._tempo, rate = st._rate;
    const pendingOut = f.outputBuffer.frameCount - f.outputBufferPosition;
    const inFrames = st._inputBuffer.frameCount, midFrames = st._intermediateBuffer.frameCount;
    // rate > 1: source → stretch → resample → out.  Otherwise: source → resample → stretch → out.
    const held = rate > 1
      ? inFrames + midFrames * rate + pendingOut * tempo * rate
      : inFrames + midFrames * tempo * rate + pendingOut * tempo * rate;
    const pos = read - held / sh.sampleRate;
    return Number.isFinite(pos) ? Math.max(0, pos) : read;
  } catch (_) {
    return read;
  }
}

/* Raw position carried forward to this instant. The engine reports once per
   audio block (~93 ms), so the last report is advanced at the deck's current
   speed. Beat sync compares decks on this value: the output delay is the same
   for both, so it drops out. */
function _deckRawNow(id) {
  const dk = _decks[id];
  if (!dk.shifter) return 0;
  if (!dk.playing || !dk.anchor) return _deckRawPos(id);
  const el = Math.min((performance.now() - dk.anchor.t) / 1000, 0.3);
  return dk.anchor.pos + el * _deckEffectiveRate(id);
}

/* Position being heard (seconds) + duration: what the playhead, cue points and
   loop points work from. Right after play or a jump the sound has not reached
   the speakers yet, so the position holds at the target (`floor`) until it has. */
function _deckPos(id) {
  const dk = _decks[id];
  const dur = _deckDur(id);
  if (!dk.shifter) return { cur: 0, dur };
  let cur = _deckRawPos(id);
  if (dk.playing && dk.anchor) {
    cur = _deckRawNow(id) - _deckLatency() * _deckEffectiveRate(id);
    if (dk.floor != null) {
      if (cur >= dk.floor) dk.floor = null; else cur = dk.floor;
    }
  }
  return { cur: Math.max(0, Math.min(cur, dur || Infinity)), dur };
}

/* Jump to a position (seconds).
   NOTE: PitchShifter.percentagePlayed's setter/getter are asymmetric in the
   vendored lib — the getter returns 0-100 but the setter expects a 0-1
   fraction (it sets sourcePosition = perc * duration * sampleRate directly).
   Every seek goes through here so that quirk lives in one place. */
function _deckSeek(id, sec) {
  const dk = _decks[id];
  const dur = _deckDur(id);
  if (!dk.shifter || !(dur > 0)) return;
  const t = Math.max(0, Math.min(sec, dur - 0.01));
  dk.shifter.percentagePlayed = t / dur;
  dk.anchor = { pos: t, t: performance.now() };
  dk.floor = t;
  dk.dirty = true;
  _deckKick();
}

// Show/clear the "decoding…" state while a track is being decoded for a deck.
function _deckSetDecoding(id, on) {
  document.getElementById('deck-half-' + id)?.classList.toggle('deck-decoding', !!on);
}

/* ── Playback UI ──────────────────────────────────────────────────────── */
function _deckSetPlayingUI(id, playing) {
  const dk = _decks[id];
  dk.playing = playing;
  const ico = _d(id, 'play-ico');
  const btn = _d(id, 'play-btn');
  if (playing) {
    _d(id, 'vinyl')?.classList.add('deck-spin');
    if (ico) ico.innerHTML = '&#10074;&#10074;';
    if (btn) { btn.lastChild.textContent = ' PAUSE'; btn.classList.add('deck-btn-active'); }
  } else {
    _d(id, 'vinyl')?.classList.remove('deck-spin');
    if (ico) ico.innerHTML = '&#9654;';
    if (btn) { btn.lastChild.textContent = ' PLAY'; btn.classList.remove('deck-btn-active'); }
  }
  dk.dirty = true;
  _deckKick();
  window.leRefreshPlaybackButtons?.();
}

// Called by the SoundTouch pipeline when the track runs out.
function _deckOnEnded(id) {
  const dk = _decks[id];
  _deckDisconnect(id);
  dk.cuePreview = false;
  _deckSetPlayingUI(id, false);
  _deckSeek(id, dk.cueSec || 0);
}

/* ── Loop enforcement ─────────────────────────────────────────────────────
   Called from the shifter's own 'play' event (real audio-block callback —
   see deckLoadTrack) so it fires reliably even when rAF is throttled or
   stopped by a backgrounded tab. Works on the engine's raw position: the
   audio past the out point has already been produced, so the overshoot is
   carried into the loop to keep its length exact from pass to pass. */
function _deckLoopCheck(id) {
  const dk = _decks[id];
  if (!dk.loop.active || dk.loop.outSec == null || !dk.shifter) return;
  const dur = _deckDur(id);
  const raw = _deckRawPos(id);
  const len = dk.loop.outSec - dk.loop.inSec;
  if (dur && len > 0 && raw >= dk.loop.outSec) {
    const over = (raw - dk.loop.outSec) % len;
    dk.shifter.percentagePlayed = (dk.loop.inSec + over) / dur;
    dk.anchor = { pos: dk.loop.inSec + over, t: performance.now() };
    dk.floor = null;
  }
}

/* ── Animation loop (one for both decks) ───────────────────────────────── */
function _deckKick() {
  if (_deckRaf == null) _deckRaf = requestAnimationFrame(_deckTick);
}

function _deckTick() {
  _deckRaf = null;
  let active = false;
  _deckSyncFollow();
  for (const id of ['a', 'b']) {
    const dk = _decks[id];
    if (dk.playing) _deckLoopCheck(id);
    if (dk.playing || dk.dirty) {
      dk.dirty = false;
      const { cur, dur } = _deckPos(id);
      _deckDrawOverview(id, dur ? cur / dur : 0);
      _deckDrawZoom(id, cur);
      _deckUpdateTimes(id, cur, dur);
    }
    if (dk.playing) active = true;
  }
  _deckDrawPhase();
  if (_deckDrawMeters()) active = true;
  if (active) _deckKick();
}

/* ── Public: load a track into a specific deck ────────────────────────── */
async function deckLoadTrack(trackId, meta, targetDeck, opts) {
  const id = targetDeck || _deckNextTarget;
  const dk = _decks[id];
  if (!dk) return null;
  const andPlay = !!(opts && opts.play);

  // Tear down whatever is currently on this deck.
  _deckDisconnect(id);
  dk.cuePreview = false;
  _deckSetPlayingUI(id, false);
  dk.shifter = null;
  dk.buffer = null;
  dk.anchor = null;
  dk.floor = null;
  dk.alignPending = false;
  dk.analysis = null;
  dk.wave = null;
  dk.overview = null;
  dk.grid = null;
  dk.gridSource = '';
  dk.cueSec = 0;
  dk.bend = 0;
  dk.pll = 0;
  dk.taps = [];
  _deckSetSync(id, false);

  dk.trackId = trackId;
  dk.meta = {
    bpm: parseFloat(meta.bpm) || 0,
    key: meta.key || '',
    duration: parseFloat(meta.duration) || 0,
    title: meta.title || 'Untitled',
    artist: meta.artist || '',
    album: meta.album || '',
  };

  dk.hotcues = [null, null, null, null];
  dk.loop = { active: false, inSec: null, outSec: null };
  _deckRenderHotcues(id);
  _deckRenderLoopUI(id);
  _deckRenderGridUI(id);
  _deckFetchCues(id, trackId);

  const titleEl = _d(id, 'title');
  const artistEl = _d(id, 'artist');
  if (titleEl) titleEl.textContent = dk.meta.title;
  if (artistEl) artistEl.textContent = dk.meta.artist + (dk.meta.album ? ' — ' + dk.meta.album : '');

  const artEl = _d(id, 'art');
  if (artEl) {
    const dbSource = (typeof _leGetState === 'function') ? _leGetState('_leDbSource', 'fablegear') : 'fablegear';
    artEl.style.display = 'none';
    artEl.src = trackId != null
      ? `/api/library/tracks/${encodeURIComponent(trackId)}/art?db=${encodeURIComponent(dbSource)}`
      : '';
  }

  const origKeyEl = _d(id, 'orig-key');
  const durEl = _d(id, 'dur');
  if (origKeyEl) origKeyEl.textContent = dk.meta.key || '—';
  if (durEl) durEl.textContent = dk.meta.duration ? _deckFmtTime(dk.meta.duration) : '—';

  dk.tempoPct = 0;
  dk.pitchSemitones = 0;
  const tempoSlider = _d(id, 'tempo-slider');
  const pitchSlider = _d(id, 'pitch-slider');
  if (tempoSlider) tempoSlider.value = '0';
  if (pitchSlider) pitchSlider.value = '0';
  _deckUpdateControls(id);
  _deckUpdateTimes(id, 0, dk.meta.duration || 0);

  // Single audio focus: the inline sample player never doubles up on a deck.
  window.leInlinePause?.();

  deckSetPanel(true);
  document.getElementById('deck-half-' + id)?.classList.add('deck-loaded');
  _deckNextTarget = _deckOther(id);
  window.leRefreshPlaybackButtons?.();

  // Decode the track and build its SoundTouch pipeline. A per-deck load token
  // guards against a newer load landing before this decode resolves.
  const token = ++dk.loadToken;
  _deckSetDecoding(id, true);
  try {
    const ctx = _deckCtx();
    const PitchShifter = await _deckLib();
    const res = await fetch('/api/library/tracks/' + encodeURIComponent(trackId) + '/stream');
    if (!res.ok) throw new Error('stream ' + res.status);
    const buffer = await ctx.decodeAudioData(await res.arrayBuffer());
    if (token !== dk.loadToken) return id;   // superseded by a newer load
    dk.buffer = buffer;
    dk.shifter = new PitchShifter(ctx, buffer, _DECK_BLOCK, () => _deckOnEnded(id));
    dk.connected = false;
    // Position reports, beat alignment and loop enforcement run inside the
    // engine's own audio-block callback rather than requestAnimationFrame —
    // rAF throttles or fully stops when the window is backgrounded/minimized,
    // but audio keeps playing regardless, so a rAF-driven loop check can
    // silently miss the loop-out point entirely. (The library's 'play' event
    // is no use here: it only fires when its read-ahead position moves.)
    const shifter = dk.shifter;
    const pull = shifter.node.onaudioprocess;
    shifter.node.onaudioprocess = (ev) => {
      pull(ev);
      if (dk.shifter !== shifter) return;
      dk.anchor = { pos: _deckRawPos(id), t: performance.now() };
      if (dk.alignPending) { dk.alignPending = false; _deckAlignNow(id); }
      _deckLoopCheck(id);
    };
    if (!dk.meta.duration) {
      dk.meta.duration = buffer.duration;
      if (durEl) durEl.textContent = _deckFmtTime(buffer.duration);
    }
    _deckUpdateControls(id);   // applies tempo/pitch to the fresh pipeline
    _deckSetDecoding(id, false);
    dk.dirty = true;
    if (andPlay) _deckPlay(id);
    _deckAnalyze(id, token);   // waveform + beat grid, in the background
  } catch (e) {
    if (token === dk.loadToken) {
      _deckSetDecoding(id, false);
      _deckToast('Could not load Deck ' + id.toUpperCase() + ' (' + (e.message || e) + ').', 'error');
    }
  }
  return id;
}

/* ── Waveform + beat-grid analysis of the decoded track ───────────────────
   Runs in slices on this thread and yields between them, because a deck that
   is already playing gets its audio from callbacks on the same thread. */
async function _deckAnalyze(id, token) {
  const dk = _decks[id];
  const buffer = dk.buffer;
  if (!buffer) return;
  const channels = [];
  for (let c = 0; c < Math.min(2, buffer.numberOfChannels); c++) channels.push(buffer.getChannelData(c));
  let analysis;
  try {
    analysis = await DeckAnalysis.analyze(channels, buffer.sampleRate, {
      yieldFn: () => new Promise(r => setTimeout(r, 0)),
    });
  } catch (e) {
    return;   // the deck still plays; it just has no waveform or grid
  }
  if (token !== dk.loadToken) return;
  dk.analysis = analysis;
  dk.wave = _deckBuildWave(analysis);
  dk.overview = null;

  const saved = _deckGridLoad(dk.trackId);
  if (saved) {
    dk.grid = saved;
    dk.gridSource = 'edited';
  } else if (dk.meta.bpm > 0) {
    dk.grid = DeckAnalysis.fitGrid(analysis, dk.meta.bpm);
    dk.gridSource = 'library';
  } else {
    const est = DeckAnalysis.estimateBpm(analysis);
    dk.grid = est ? DeckAnalysis.fitGrid(analysis, est, { refine: 0.02 }) : null;
    dk.gridSource = dk.grid ? 'estimated' : '';
  }
  _deckRenderGridUI(id);
  _deckUpdateControls(id);
  dk.dirty = true;
  _deckKick();
}

/* Per-frame heights for the three drawn layers. The outer layer is the peak
   level in the deck's colour; the inner layers show how much of the sound at
   that moment is mids and highs, so kicks read as solid colour and hats and
   vocals as a bright core. */
function _deckBuildWave(an) {
  const n = an.n;
  let maxPeak = 1e-6;
  for (let i = 0; i < n; i++) if (an.peak[i] > maxPeak) maxPeak = an.peak[i];
  const h1 = new Float32Array(n), h2 = new Float32Array(n), h3 = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const lo = an.low[i], mi = an.mid[i] * 1.5, hi = an.high[i] * 3;
    const tot = lo + mi + hi || 1;
    const h = an.peak[i] / maxPeak;
    h1[i] = h;
    h2[i] = h * (mi + hi) / tot;
    h3[i] = h * hi / tot;
  }
  return { n, fps: an.fps, h1, h2, h3 };
}

/* ── Public deck API (used by the library list + drag-drop) ───────────── */
function deckPlay(id) { _deckPlay(id); }
function deckPause(id) { _deckPauseDeck(id); }
function deckPauseAll() { _deckPauseDeck('a'); _deckPauseDeck('b'); }
function deckFindTrack(trackId) {
  for (const id of ['a', 'b']) {
    if (_decks[id].trackId != null && String(_decks[id].trackId) === String(trackId)) return id;
  }
  return null;
}
function deckIsPlaying(trackId) {
  const id = deckFindTrack(trackId);
  return id ? !!_decks[id].playing : false;
}
window.deckLoadTrack = deckLoadTrack;
window.deckPlay = deckPlay;
window.deckPause = deckPause;
window.deckPauseAll = deckPauseAll;
window.deckFindTrack = deckFindTrack;
window.deckIsPlaying = deckIsPlaying;

// Read-only introspection for diagnostics (support + tests). No side effects.
window.deckState = (id) => {
  const dk = _decks[id];
  if (!dk) return null;
  const st = dk.shifter && dk.shifter._soundtouch;
  return {
    trackId: dk.trackId, playing: dk.playing, connected: dk.connected,
    keyLock: dk.keyLock, tempoPct: dk.tempoPct, tempoRange: dk.tempoRange,
    pitchSemitones: dk.pitchSemitones, sync: dk.sync, bend: dk.bend, pll: dk.pll,
    hasShifter: !!dk.shifter,
    timePlayed: dk.shifter ? dk.shifter.timePlayed : null,
    position: _deckPos(id).cur,
    duration: dk.shifter ? dk.shifter.duration : null,
    cueSec: dk.cueSec,
    grid: dk.grid ? { bpm: dk.grid.bpm, firstBeat: dk.grid.firstBeat, barOffset: dk.grid.barOffset } : null,
    gridSource: dk.gridSource,
    effectiveBpm: _deckEffectiveBpm(id),
    analysed: !!dk.analysis,
    loop: { active: dk.loop.active, inSec: dk.loop.inSec, outSec: dk.loop.outSec },
    stTempo: st ? st.tempo : null, stRate: st ? st.rate : null, stPitch: st ? st.pitch : null,
  };
};

/* ── Transport ────────────────────────────────────────────────────────────
   A SoundTouch pipeline is a ScriptProcessorNode that only pulls audio while
   connected to the graph. So "play" = connect the node, "pause" = disconnect
   it; the source position is preserved across the two. */
function _deckConnect(id) {
  const dk = _decks[id];
  if (dk.shifter && !dk.connected) { dk.shifter.connect(_deckGain(id)); dk.connected = true; }
}
function _deckDisconnect(id) {
  const dk = _decks[id];
  if (dk.shifter && dk.connected) { try { dk.shifter.disconnect(); } catch (_) {} dk.connected = false; }
}

function _deckPlay(id) {
  const dk = _decks[id];
  if (!dk.shifter) return;                  // nothing decoded yet
  window.leInlinePause?.();                  // single audio focus
  const ctx = _deckCtx();
  if (ctx.state === 'suspended') ctx.resume();   // WKWebView needs a gesture-time resume
  // Carry the position forward from "now" until the first audio callback reports.
  dk.anchor = { pos: _deckRawPos(id), t: performance.now() };
  dk.floor = _deckRawPos(id);
  _deckConnect(id);
  _deckSetPlayingUI(id, true);
  // A synced deck drops in on the other deck's beat.
  if (dk.sync && _decks[_deckOther(id)].playing) _deckPhaseAlign(id);
}

function _deckPauseDeck(id) {
  const dk = _decks[id];
  if (!dk.playing && !dk.connected) return;
  _deckDisconnect(id);
  dk.cuePreview = false;
  dk.pll = 0;
  dk.floor = null;
  dk.alignPending = false;
  _deckSetPlayingUI(id, false);
}

function _deckTogglePlay(id) {
  _decks[id].playing ? _deckPauseDeck(id) : _deckPlay(id);
}

/* ── CUE (CDJ behaviour) ──────────────────────────────────────────────────
   Playing            : press = back to the cue point and stop.
   Stopped, elsewhere : press = set the cue point here.
   Stopped, at cue    : hold  = play for as long as it is held, then snap back. */
function _deckCueDown(id, canHold) {
  const dk = _decks[id];
  if (!dk.shifter) return;
  if (dk.playing && !dk.cuePreview) {
    _deckPauseDeck(id);
    _deckSeek(id, dk.cueSec);
    return;
  }
  if (dk.playing) return;
  const { cur } = _deckPos(id);
  if (Math.abs(cur - dk.cueSec) < 0.02) {
    if (canHold) { dk.cuePreview = true; _deckPlay(id); }
  } else {
    dk.cueSec = cur;
    dk.dirty = true;
    _deckKick();
  }
}
function _deckCueUp(id) {
  const dk = _decks[id];
  if (!dk.cuePreview) return;
  _deckPauseDeck(id);          // clears cuePreview
  _deckSeek(id, dk.cueSec);
}

/* ── Rate engine ──────────────────────────────────────────────────────── */
// Speed set by the tempo fader, the bend buttons and sync's fine correction.
function _deckTempoFactor(id) {
  const dk = _decks[id];
  return (1 + dk.tempoPct / 100) * (1 + dk.bend + dk.pll);
}

// Source seconds consumed per second of output.
function _deckEffectiveRate(id) {
  const dk = _decks[id];
  const tempoFactor = _deckTempoFactor(id);
  return dk.keyLock ? tempoFactor : tempoFactor * Math.pow(2, dk.pitchSemitones / 12);
}

function _deckApplyRate(id) {
  const dk = _decks[id];
  if (!dk.shifter) return;
  if (dk.keyLock) {
    // Master Tempo ON — independent controls: TEMPO time-stretches (pitch
    // held) and KEY shifts pitch (tempo held).
    dk.shifter.tempo = _deckTempoFactor(id);
    dk.shifter.rate = 1;
    dk.shifter.pitchSemitones = dk.pitchSemitones;
  } else {
    // Master Tempo OFF — vinyl: speed and pitch ride together on a single rate.
    dk.shifter.tempo = 1;
    dk.shifter.pitchSemitones = 0;
    dk.shifter.rate = _deckEffectiveRate(id);
  }
}

/* ── Controls update ──────────────────────────────────────────────────── */
function _deckUpdateControls(id) {
  const dk = _decks[id];
  const rate = _deckEffectiveRate(id);
  const bpm = _deckBpm(id);

  const sign = dk.tempoPct >= 0 ? '+' : '';
  const pctEl = _d(id, 'tempo-pct');
  if (pctEl) pctEl.textContent = sign + dk.tempoPct.toFixed(2) + '%';

  const bpmEl = _d(id, 'bpm-input');
  if (bpmEl && document.activeElement !== bpmEl) {
    bpmEl.value = bpm ? (bpm * rate).toFixed(2) : '—';
  }

  const rpmEl = _d(id, 'rpm');
  if (rpmEl) rpmEl.textContent = (33 * rate).toFixed(1);

  const shiftedKey = _deckCurrentKey(id) || '—';
  const keyEl = _d(id, 'key-input');
  if (keyEl) keyEl.value = shiftedKey;

  const stEl = _d(id, 'semitone-val');
  if (stEl) stEl.textContent = (dk.pitchSemitones >= 0 ? '+' : '') + dk.pitchSemitones + ' st';

  const vinyl = _d(id, 'vinyl');
  if (vinyl) vinyl.style.animationDuration = (1.8 / Math.abs(rate || 1)) + 's';

  const klBtn = _d(id, 'keylock-btn');
  if (klBtn) {
    klBtn.classList.toggle('deck-keylock-on', dk.keyLock);
    klBtn.setAttribute('aria-pressed', dk.keyLock ? 'true' : 'false');
  }

  _deckApplyRate(id);
  _deckHarmonyUpdate();
  dk.dirty = true;
  _deckKick();
}

/* ── Tempo fader ──────────────────────────────────────────────────────── */
function _deckSetTempoPct(id, pct) {
  const dk = _decks[id];
  dk.tempoPct = Math.max(-dk.tempoRange, Math.min(dk.tempoRange, pct));
  const slider = _d(id, 'tempo-slider');
  if (slider) slider.value = String(dk.tempoPct);
  _deckUpdateControls(id);
}

function _deckSetTempoRange(id, range) {
  const dk = _decks[id];
  dk.tempoRange = range;
  const slider = _d(id, 'tempo-slider');
  if (slider) {
    slider.min = String(-range);
    slider.max = String(range);
    slider.step = range <= 6 ? '0.02' : (range <= 16 ? '0.05' : '0.5');
  }
  const btn = _d(id, 'range-btn');
  if (btn) btn.textContent = range >= 50 ? 'WIDE' : '±' + range;
  _deckSetTempoPct(id, dk.tempoPct);
}

function _deckCycleTempoRange(id) {
  const dk = _decks[id];
  const i = _DECK_TEMPO_RANGES.indexOf(dk.tempoRange);
  _deckSetTempoRange(id, _DECK_TEMPO_RANGES[(i + 1) % _DECK_TEMPO_RANGES.length]);
}

/* ── BPM text entry ───────────────────────────────────────────────────── */
function _deckBpmInput(id, val) {
  const dk = _decks[id];
  const targetBpm = parseFloat(val);
  const bpm = _deckBpm(id);
  if (!targetBpm || !bpm) { _deckUpdateControls(id); return; }
  const pitchFactor = dk.keyLock ? 1 : Math.pow(2, dk.pitchSemitones / 12);
  const pct = (targetBpm / (bpm * pitchFactor) - 1) * 100;
  if (!_deckFitTempoRange(id, pct)) {
    _deckToast('That tempo is outside the fader range, even on WIDE.', 'warning');
  }
  _deckSetSync(id, false);
  _deckSetTempoPct(id, pct);
}

// Widen the fader range if `pct` needs it. False when even WIDE cannot reach.
function _deckFitTempoRange(id, pct) {
  const dk = _decks[id];
  if (Math.abs(pct) <= dk.tempoRange) return true;
  const fit = _DECK_TEMPO_RANGES.find(r => r >= Math.abs(pct));
  if (!fit) return false;
  _deckSetTempoRange(id, fit);
  return true;
}

/* ── Effective BPM ────────────────────────────────────────────────────── */
function _deckEffectiveBpm(id) {
  return _deckBpm(id) * _deckEffectiveRate(id);
}

/* ── SYNC: follow the other deck's tempo and beats ────────────────────────
   Sync is a toggle on the deck that should follow; the other deck is the
   master. Tempos an octave apart (87 against 174) are matched at half or
   double rather than dragging the fader 50%. */

// 2 when this deck should run at double the master's beat rate, 0.5 for half.
function _deckSyncRatio(id) {
  const mine = _deckBpm(id), theirs = _deckEffectiveBpm(_deckOther(id));
  if (!mine || !theirs) return 1;
  let best = 1, bestDist = Infinity;
  for (const m of [1, 2, 0.5]) {
    const dist = Math.abs(Math.log(theirs * m / mine));
    if (dist < bestDist) { bestDist = dist; best = m; }
  }
  return best;
}

// Fader setting (%) that puts this deck on the master's tempo, ignoring bend.
function _deckSyncTargetPct(id) {
  const dk = _decks[id];
  const other = _decks[_deckOther(id)];
  const oid = _deckOther(id);
  const masterBpm = _deckBpm(oid) * (1 + other.tempoPct / 100)
    * (other.keyLock ? 1 : Math.pow(2, other.pitchSemitones / 12));
  const pitchFactor = dk.keyLock ? 1 : Math.pow(2, dk.pitchSemitones / 12);
  return (masterBpm * _deckSyncRatio(id) / (_deckBpm(id) * pitchFactor) - 1) * 100;
}

/* How far this deck's beats sit from the master's, in beats of the faster
   deck: positive = this deck is behind. Null when either grid is missing. */
function _deckPhaseError(id) {
  const oid = _deckOther(id);
  const g = _decks[id].grid, og = _decks[oid].grid;
  if (!g || !og || !_decks[id].shifter || !_decks[oid].shifter) return null;
  const ratio = _deckSyncRatio(id);
  let mine = (_deckRawNow(id) - g.firstBeat) * g.bpm / 60;
  let theirs = (_deckRawNow(oid) - og.firstBeat) * og.bpm / 60;
  if (ratio === 2) theirs *= 2;          // this deck beats twice per master beat
  if (ratio === 0.5) mine *= 2;          // master beats twice per beat of this deck
  let e = (theirs - mine) % 1;
  if (e > 0.5) e -= 1;
  if (e < -0.5) e += 1;
  return e;
}

/* One-shot: slide this deck by less than a beat so its beats land on the
   master's. A jump only takes effect at the start of the next audio block, so
   the slide is carried out inside that block's callback (see deckLoadTrack),
   where this deck's position is exact rather than up to a block stale. */
function _deckPhaseAlign(id) {
  if (_decks[id].playing) _decks[id].alignPending = true;
}
function _deckAlignNow(id) {
  const dk = _decks[id];
  const e = _deckPhaseError(id);
  const dur = _deckDur(id);
  if (e == null || !dk.grid || !dk.shifter || !(dur > 0)) return;
  const beatSec = 60 / dk.grid.bpm;
  const unit = _deckSyncRatio(id) === 0.5 ? beatSec / 2 : beatSec;
  const t = _deckRawPos(id) + e * unit;
  if (t < 0 || t >= dur) return;
  dk.shifter.percentagePlayed = t / dur;      // fraction, not percent — see _deckSeek
  dk.anchor = { pos: t, t: performance.now() };
  dk.floor = null;
}

function _deckSetSync(id, on) {
  const dk = _decks[id];
  dk.sync = !!on;
  if (!on) dk.pll = 0;
  const btn = _d(id, 'sync-btn');
  if (btn) {
    btn.classList.toggle('deck-btn-active', dk.sync);
    btn.setAttribute('aria-pressed', dk.sync ? 'true' : 'false');
  }
}

function _deckSyncToggle(id) {
  const dk = _decks[id];
  if (dk.sync) { _deckSetSync(id, false); _deckUpdateControls(id); return; }
  const oid = _deckOther(id);
  if (!_deckBpm(id) || !_deckBpm(oid)) {
    _deckToast('Sync needs a tempo on both decks. Use TAP in BEAT GRID to set one by ear.', 'warning');
    return;
  }
  const pct = _deckSyncTargetPct(id);
  if (!_deckFitTempoRange(id, pct)) {
    _deckToast('Deck ' + oid.toUpperCase() + ' is too far from this tempo to sync. Check both beat grids.', 'warning');
    return;
  }
  _deckSetSync(oid, false);              // one master, one follower
  _deckSetSync(id, true);
  _deckSetTempoPct(id, pct);
  if (dk.playing && _decks[oid].playing) _deckPhaseAlign(id);
  _deckToast('Deck ' + id.toUpperCase() + ' synced to Deck ' + oid.toUpperCase() + ' at '
    + _deckEffectiveBpm(id).toFixed(2) + ' BPM', 'success');
}

/* Runs every frame: keeps a synced deck on the master's tempo as that fader
   moves, and trims out drift with a small speed correction eased in proportion
   to the beat offset (at most ±4%, and far less once the beats are close). */
function _deckSyncFollow() {
  for (const id of ['a', 'b']) {
    const dk = _decks[id];
    if (!dk.sync) continue;
    const oid = _deckOther(id);
    if (!_decks[oid].shifter || !_deckBpm(oid) || !_deckBpm(id)) continue;
    const pct = _deckSyncTargetPct(id);
    if (Math.abs(pct - dk.tempoPct) > 0.005) {
      if (!_deckFitTempoRange(id, pct)) { _deckSetSync(id, false); _deckUpdateControls(id); continue; }
      _deckSetTempoPct(id, pct);
    }
    let pll = 0;
    if (dk.playing && _decks[oid].playing && !dk.bend) {
      const e = _deckPhaseError(id);
      if (e != null) {
        // Smooth the reading (it carries a few ms of timing noise per frame) so
        // the correction does not chase that noise; a large offset bypasses the
        // smoothing so a fresh sync still pulls in quickly.
        dk.pllErr = Math.abs(e - dk.pllErr) > 0.1 ? e : dk.pllErr * 0.9 + e * 0.1;
        if (Math.abs(dk.pllErr) > 0.006) pll = Math.max(-0.04, Math.min(0.04, dk.pllErr * 0.2));
      }
    } else {
      dk.pllErr = 0;
    }
    if (pll !== dk.pll) { dk.pll = pll; _deckApplyRate(id); }
  }
}

/* ── Pitch bend ───────────────────────────────────────────────────────────
   Playing: hold to run slightly fast or slow, the way a hand on the platter
   does, to slide the beats into line. Stopped: each press steps the position
   10 ms for fine cueing. */
function _deckBendStart(id, dir) {
  const dk = _decks[id];
  if (!dk.shifter) return;
  if (!dk.playing) { _deckSeek(id, _deckPos(id).cur + dir * 0.01); return; }
  dk.bend = dir * _DECK_BEND;
  dk.pll = 0;
  _d(id, dir > 0 ? 'bend-up' : 'bend-down')?.classList.add('deck-btn-active');
  _deckApplyRate(id);
}
function _deckBendEnd(id) {
  const dk = _decks[id];
  _d(id, 'bend-up')?.classList.remove('deck-btn-active');
  _d(id, 'bend-down')?.classList.remove('deck-btn-active');
  if (!dk.bend) return;
  dk.bend = 0;
  _deckApplyRate(id);
}

/* ── KEY MATCH: shift this deck's key to the other deck's key ─────────── */
function _deckCurrentKey(id) {
  const dk = _decks[id];
  let displaySemitones = 0;
  if (!dk.keyLock) {
    // Vinyl mode: the fader (not a momentary bend) decides the sounding key.
    const rate = (1 + dk.tempoPct / 100) * Math.pow(2, dk.pitchSemitones / 12);
    displaySemitones = Math.round(12 * Math.log2(rate));
  } else if (dk.pitchSemitones !== 0) {
    displaySemitones = dk.pitchSemitones;
  }
  return displaySemitones !== 0 ? _deckShiftKey(dk.meta.key, displaySemitones) : (dk.meta.key || '');
}

function _deckKeyMatch(fromId, toId) {
  const srcKey = _deckCurrentKey(fromId);
  const dst = _decks[toId];
  const srcSt = _CAMELOT_TO_ST[srcKey];
  const dstSt = _CAMELOT_TO_ST[dst.meta.key];
  if (srcSt === undefined || dstSt === undefined) {
    _deckToast('Key match needs Camelot keys on both decks — run Forge first.', 'warning');
    return;
  }
  let shift = srcSt - dstSt;                 // pitch-class distance
  if (shift > 6) shift -= 12;                // choose the smaller direction
  if (shift < -6) shift += 12;
  dst.pitchSemitones = shift;                // slider range is ±6, so always fits
  const slider = _d(toId, 'pitch-slider');
  if (slider) slider.value = String(shift);
  _deckUpdateControls(toId);
  _deckToast('Deck ' + toId.toUpperCase() + ' key shifted ' + (shift >= 0 ? '+' : '') + shift
    + ' st to match ' + srcKey + '.', 'success');
}

/* ── Harmonic compatibility indicator (mixer) ─────────────────────────── */
function _deckParseCamelot(key) {
  const m = String(key || '').trim().toUpperCase().match(/^(\d{1,2})([AB])$/);
  if (!m) return null;
  const n = Number(m[1]);
  return (n >= 1 && n <= 12) ? { n: n, mode: m[2] } : null;
}

function _deckIsHarmonicMatch(keyA, keyB) {
  const a = _deckParseCamelot(keyA);
  const b = _deckParseCamelot(keyB);
  if (!a || !b) return false;
  if (a.n === b.n) return true;                                   // same slot or relative maj/min
  if (a.mode === b.mode &&
      ((a.n % 12) + 1 === b.n || (b.n % 12) + 1 === a.n)) return true;  // wheel neighbours
  return false;
}

function _deckHarmonyUpdate() {
  const el = document.getElementById('deck-harmony');
  if (!el) return;
  const keyA = _deckCurrentKey('a');
  const keyB = _deckCurrentKey('b');
  if (!_decks.a.trackId || !_decks.b.trackId || !keyA || !keyB) {
    el.className = 'deck-harmony';
    el.title = 'Harmonic compatibility of the two decks’ current keys';
    return;
  }
  const match = _deckIsHarmonicMatch(keyA, keyB);
  el.className = 'deck-harmony ' + (match ? 'deck-harmony-good' : 'deck-harmony-clash');
  el.title = keyA + ' vs ' + keyB + (match ? ' — harmonic mix' : ' — key clash; try MATCH');
}

/* ── Beat grid: manual correction ─────────────────────────────────────────
   The library tempo can be wrong — drum and bass read at half or two-thirds
   speed is the common case — and no grid fit is right every time. Every fix
   is one press, shows at once on the waveform, and is remembered for the
   track on this computer. Nothing here writes to the library or the file. */
function _deckGridStore() {
  try { return JSON.parse(localStorage.getItem(_DECK_GRID_STORE) || '{}') || {}; } catch (_) { return {}; }
}
function _deckGridLoad(trackId) {
  const g = _deckGridStore()[String(trackId)];
  return (g && g.bpm > 0 && Number.isFinite(g.firstBeat))
    ? { bpm: g.bpm, firstBeat: g.firstBeat, barOffset: g.barOffset | 0 } : null;
}
function _deckGridSave(id) {
  const dk = _decks[id];
  if (dk.trackId == null) return;
  try {
    const all = _deckGridStore();
    if (dk.grid && dk.gridSource === 'edited') {
      all[String(dk.trackId)] = { bpm: dk.grid.bpm, firstBeat: dk.grid.firstBeat, barOffset: dk.grid.barOffset, t: Date.now() };
      const keys = Object.keys(all);
      if (keys.length > 2000) {          // keep the store bounded: drop the oldest
        keys.sort((x, y) => (all[x].t || 0) - (all[y].t || 0)).slice(0, keys.length - 2000).forEach(k => delete all[k]);
      }
    } else {
      delete all[String(dk.trackId)];
    }
    localStorage.setItem(_DECK_GRID_STORE, JSON.stringify(all));
  } catch (_) { /* storage unavailable: the fix still holds until the track is unloaded */ }
}

function _deckRenderGridUI(id) {
  const dk = _decks[id];
  const el = _d(id, 'grid-bpm');
  if (!el) return;
  if (!dk.grid) {
    el.textContent = dk.trackId == null ? '—' : (dk.analysis ? 'no tempo' : '…');
    el.title = 'Track tempo the grid is drawn at';
    return;
  }
  const tag = { library: '', estimated: ' est', edited: ' edit' }[dk.gridSource] || '';
  el.textContent = dk.grid.bpm.toFixed(2) + tag;
  el.title = {
    library: 'Library tempo, fine-tuned against this audio',
    estimated: 'No tempo in the library — estimated from the audio. Check it by ear.',
    edited: 'Corrected by hand on this computer. ↺ goes back to the library tempo.',
  }[dk.gridSource] || '';
}

function _deckGridCommit(id, grid) {
  const dk = _decks[id];
  if (!grid) return;
  dk.grid = grid;
  dk.gridSource = 'edited';
  _deckGridSave(id);
  _deckRenderGridUI(id);
  _deckRenderLoopUI(id);
  _deckUpdateControls(id);
}

function _deckGridNeedsTrack(id) {
  if (_decks[id].analysis) return false;
  _deckToast(_decks[id].trackId == null ? 'Load a track first.' : 'Still reading the track — try again in a moment.', 'warning');
  return true;
}

// Multiply the grid tempo (½, 2, 3/2, 2/3) and refit the beat positions.
function _deckGridScale(id, factor) {
  const dk = _decks[id];
  if (_deckGridNeedsTrack(id)) return;
  if (!dk.grid) { _deckToast('No tempo to correct yet — use TAP to set one.', 'warning'); return; }
  const bpm = dk.grid.bpm * factor;
  if (bpm < 40 || bpm > 300) { _deckToast('That would put the tempo at ' + bpm.toFixed(0) + ' BPM.', 'warning'); return; }
  _deckGridCommit(id, DeckAnalysis.fitGrid(dk.analysis, bpm));
}

// Slide the whole grid earlier or later.
function _deckGridNudge(id, sec) {
  const dk = _decks[id];
  if (!dk.grid) return;
  const beatSec = 60 / dk.grid.bpm;
  const fb = ((dk.grid.firstBeat + sec) % beatSec + beatSec) % beatSec;
  _deckGridCommit(id, { bpm: dk.grid.bpm, firstBeat: fb, barOffset: dk.grid.barOffset });
}

// Put beat 1 of the bar exactly at the current position.
function _deckGridSetOne(id) {
  const dk = _decks[id];
  if (!dk.grid) { _deckToast('No tempo yet — use TAP first.', 'warning'); return; }
  const beatSec = 60 / dk.grid.bpm;
  const { cur } = _deckPos(id);
  const k = Math.floor(cur / beatSec);
  _deckGridCommit(id, { bpm: dk.grid.bpm, firstBeat: cur - k * beatSec, barOffset: k & 3 });
}

/* Tap tempo: tap along for four or more beats. The taps give the tempo to
   within a percent or two; the grid fit then tightens it against the audio. */
function _deckGridTap(id) {
  const dk = _decks[id];
  if (_deckGridNeedsTrack(id)) return;
  const now = performance.now();
  if (dk.taps.length && now - dk.taps[dk.taps.length - 1] > 2500) dk.taps = [];
  dk.taps.push(now);
  if (dk.taps.length > 16) dk.taps.shift();
  const btn = _d(id, 'grid-tap');
  if (btn) btn.textContent = dk.taps.length < 4 ? 'TAP ' + dk.taps.length : 'TAP';
  if (dk.taps.length < 4) return;
  const interval = (dk.taps[dk.taps.length - 1] - dk.taps[0]) / (dk.taps.length - 1);
  // Taps follow what is heard, so undo the deck's current speed to get track tempo.
  const bpm = 60000 / interval / (dk.playing ? _deckEffectiveRate(id) : 1);
  if (bpm < 40 || bpm > 300) return;
  _deckGridCommit(id, DeckAnalysis.fitGrid(dk.analysis, bpm, { refine: 0.03 }));
}

function _deckGridReset(id) {
  const dk = _decks[id];
  if (_deckGridNeedsTrack(id)) return;
  dk.taps = [];
  if (dk.meta.bpm > 0) {
    dk.grid = DeckAnalysis.fitGrid(dk.analysis, dk.meta.bpm);
    dk.gridSource = 'library';
  } else {
    const est = DeckAnalysis.estimateBpm(dk.analysis);
    dk.grid = est ? DeckAnalysis.fitGrid(dk.analysis, est, { refine: 0.02 }) : null;
    dk.gridSource = dk.grid ? 'estimated' : '';
  }
  _deckGridSave(id);       // removes the stored correction
  _deckRenderGridUI(id);
  _deckRenderLoopUI(id);
  _deckUpdateControls(id);
}

/* ── Waveform drawing ─────────────────────────────────────────────────── */
let _deckPalette = null;
let _deckPaletteAt = 0;
// Deck colours come from the app tokens: A = cyan (--accent-rgb), B = magenta (--accent-b-rgb).
function _deckColors(id) {
  const now = performance.now();
  if (!_deckPalette || now - _deckPaletteAt > 2000) {
    const rs = getComputedStyle(document.body);
    const parse = (v, fb) => {
      const p = (v || '').split(',').map(s => parseInt(s, 10));
      return (p.length === 3 && p.every(Number.isFinite)) ? p : fb;
    };
    const mk = (rgb) => {
      const tint = rgb.map(c => Math.round(c + (255 - c) * 0.55));
      return { rgb: rgb.join(','), low: `rgb(${rgb.join(',')})`, mid: `rgb(${tint.join(',')})`, high: 'rgba(255,255,255,0.92)' };
    };
    _deckPalette = {
      a: mk(parse(rs.getPropertyValue('--accent-rgb'), [0, 212, 232])),
      b: mk(parse(rs.getPropertyValue('--accent-b-rgb'), [255, 45, 120])),
    };
    _deckPaletteAt = now;
  }
  return _deckPalette[id];
}

// Size a canvas's backing store to its CSS box. Returns [ctx, w, h] in CSS px, or null when hidden.
function _deckCanvas(canvas) {
  if (!canvas) return null;
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return null;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return [ctx, w, h];
}

// Fill mirrored columns for one layer between frame f0 and f1 across w pixels.
function _deckFillLayer(ctx, heights, n, w, mid, amp, frameAt, framesPerPx) {
  ctx.beginPath();
  for (let x = 0; x < w; x++) {
    const fa = frameAt(x);
    let v = 0;
    if (framesPerPx <= 1) {
      const f = Math.round(fa);
      if (f >= 0 && f < n) v = heights[f];
    } else {
      const a = Math.max(0, Math.floor(fa)), b = Math.min(n, Math.ceil(fa + framesPerPx));
      for (let f = a; f < b; f++) if (heights[f] > v) v = heights[f];
    }
    if (v > 0.004) {
      const bh = Math.max(0.5, v * amp);
      ctx.rect(x, mid - bh, 1, bh * 2);
    }
  }
  ctx.fill();
}

/* Whole-track overview. The waveform itself is drawn once into an offscreen
   canvas per size; each frame only blits it, dims the played part and adds
   the cue, hot-cue and loop markers. */
function _deckDrawOverview(id, progress) {
  const sized = _deckCanvas(_d(id, 'wave-canvas'));
  if (!sized) return;
  const [ctx, w, h] = sized;
  const dk = _decks[id];
  const col = _deckColors(id);
  ctx.clearRect(0, 0, w, h);
  if (dk.wave) {
    const dpr = window.devicePixelRatio || 1;
    if (!dk.overview || dk.overview.width !== Math.round(w * dpr) || dk.overview.height !== Math.round(h * dpr)) {
      const off = document.createElement('canvas');
      off.width = Math.round(w * dpr); off.height = Math.round(h * dpr);
      const octx = off.getContext('2d');
      octx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const fpp = dk.wave.n / w;
      const at = (x) => x * fpp;
      const amp = h / 2 * 0.94;
      octx.fillStyle = col.low;  _deckFillLayer(octx, dk.wave.h1, dk.wave.n, w, h / 2, amp, at, fpp);
      octx.fillStyle = col.mid;  _deckFillLayer(octx, dk.wave.h2, dk.wave.n, w, h / 2, amp, at, fpp);
      octx.fillStyle = col.high; _deckFillLayer(octx, dk.wave.h3, dk.wave.n, w, h / 2, amp, at, fpp);
      dk.overview = off;
    }
    ctx.drawImage(dk.overview, 0, 0, w, h);
    ctx.fillStyle = 'rgba(7,9,14,0.62)';            // dim what has already played
    ctx.fillRect(0, 0, progress * w, h);
  }
  const dur = _deckDur(id);
  if (dur > 0) {
    if (dk.loop.inSec != null && dk.loop.outSec != null) {
      ctx.fillStyle = dk.loop.active ? 'rgba(26,130,0,0.45)' : 'rgba(138,171,186,0.25)';
      ctx.fillRect(dk.loop.inSec / dur * w, 0, Math.max(1, (dk.loop.outSec - dk.loop.inSec) / dur * w), h);
    }
    ctx.fillStyle = '#f0b44b';                       // cue point
    ctx.fillRect(dk.cueSec / dur * w - 0.5, 0, 1.5, h);
    ctx.fillStyle = '#ffffff';
    for (const hc of dk.hotcues) if (hc) ctx.fillRect(hc.inMsec / 1000 / dur * w - 0.5, 0, 1, h * 0.45);
  }
  const posEl = _d(id, 'wave-pos');
  if (posEl) posEl.style.left = (progress * w) + 'px';
}

/* Scrolling close-up. The playhead is fixed at the centre and the track moves
   under it. Time is scaled by the deck's speed, so when two decks are at the
   same tempo their beat lines move at the same pace and can be read against
   each other — the visual half of beat matching. */
function _deckZoomScale(id, w) {
  const rate = _deckEffectiveRate(id) || 1;
  return { pxPerSec: w / _DECK_ZOOMS[_deckZoomIdx], rate };
}

function _deckDrawZoom(id, pos) {
  const sized = _deckCanvas(_d(id, 'zoom-canvas'));
  if (!sized) return;
  const [ctx, w, h] = sized;
  const dk = _decks[id];
  const col = _deckColors(id);
  const cx = Math.round(w / 2);
  const mid = h / 2;
  ctx.clearRect(0, 0, w, h);

  if (!dk.wave) {
    if (dk.trackId != null) {
      ctx.fillStyle = 'rgba(138,171,186,0.7)';
      ctx.font = '10px ui-monospace, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(dk.shifter ? 'READING WAVEFORM…' : 'DECODING…', cx, mid + 3);
    }
    return;
  }

  const { pxPerSec, rate } = _deckZoomScale(id, w);
  const secPerPx = rate / pxPerSec;                  // track seconds per pixel
  const fpp = secPerPx * dk.wave.fps;
  const at = (x) => (pos + (x - cx) * secPerPx) * dk.wave.fps;
  const xOf = (t) => cx + (t - pos) / secPerPx;
  const tLeft = pos - cx * secPerPx, tRight = pos + (w - cx) * secPerPx;
  const dur = _deckDur(id);

  // Loop region sits behind the waveform.
  if (dk.loop.inSec != null && dk.loop.outSec != null) {
    ctx.fillStyle = dk.loop.active ? 'rgba(26,130,0,0.30)' : 'rgba(138,171,186,0.14)';
    ctx.fillRect(xOf(dk.loop.inSec), 0, (dk.loop.outSec - dk.loop.inSec) / secPerPx, h);
  }

  const amp = mid * 0.92;
  ctx.fillStyle = col.low;  _deckFillLayer(ctx, dk.wave.h1, dk.wave.n, w, mid, amp, at, fpp);
  ctx.fillStyle = col.mid;  _deckFillLayer(ctx, dk.wave.h2, dk.wave.n, w, mid, amp, at, fpp);
  ctx.fillStyle = col.high; _deckFillLayer(ctx, dk.wave.h3, dk.wave.n, w, mid, amp, at, fpp);

  // Beat grid: a line per beat, a taller brighter one on beat 1 of each bar.
  if (dk.grid) {
    const beatSec = 60 / dk.grid.bpm;
    const beatPx = beatSec / secPerPx;
    const k0 = Math.ceil((Math.max(0, tLeft) - dk.grid.firstBeat) / beatSec);
    const k1 = Math.floor((Math.min(dur || tRight, tRight) - dk.grid.firstBeat) / beatSec);
    for (let k = k0; k <= k1; k++) {
      const bar = (((k - dk.grid.barOffset) % 4) + 4) % 4 === 0;
      if (!bar && beatPx < 6) continue;              // too dense: bars only
      const x = Math.round(xOf(dk.grid.firstBeat + k * beatSec));
      ctx.fillStyle = bar ? 'rgba(255,255,255,0.85)' : 'rgba(255,255,255,0.32)';
      if (bar) { ctx.fillRect(x, 0, 1, h); ctx.fillRect(x - 2, 0, 5, 3); }
      else { ctx.fillRect(x, 0, 1, 5); ctx.fillRect(x, h - 5, 1, 5); }
    }
  }

  // Cue point and hot cues.
  const flag = (t, colour, label) => {
    if (t < tLeft || t > tRight) return;
    const x = Math.round(xOf(t));
    ctx.fillStyle = colour;
    ctx.fillRect(x, 0, 1.5, h);
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x + 9, 0); ctx.lineTo(x + 9, 9); ctx.lineTo(x, 9); ctx.fill();
    if (label) {
      ctx.fillStyle = '#07090e';
      ctx.font = 'bold 8px ui-monospace, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(label, x + 4.5, 7.5);
    }
  };
  flag(dk.cueSec, '#f0b44b', 'C');
  dk.hotcues.forEach((hc, i) => { if (hc) flag(hc.inMsec / 1000, '#ffffff', String(i + 1)); });

  // Before the start / after the end.
  ctx.fillStyle = 'rgba(7,9,14,0.55)';
  if (tLeft < 0) ctx.fillRect(0, 0, xOf(0), h);
  if (dur && tRight > dur) ctx.fillRect(xOf(dur), 0, w - xOf(dur), h);

  // Playhead.
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(cx - 1, 0, 2, h);
}

/* Phase meter between the two close-ups: where Deck B's beats fall against
   Deck A's. Centre = locked; left = B is early; right = B is late. */
function _deckDrawPhase() {
  const dot = document.getElementById('deck-phase-dot');
  const bar = document.getElementById('deck-phase');
  if (!dot || !bar) return;
  const e = (_decks.a.grid && _decks.b.grid) ? _deckPhaseError('b') : null;
  if (e == null) { bar.classList.add('deck-phase-off'); return; }
  bar.classList.remove('deck-phase-off');
  // Light smoothing: single readings carry a few ms of timing noise.
  _deckPhaseShown = Math.abs(e - _deckPhaseShown) > 0.15 ? e : _deckPhaseShown * 0.8 + e * 0.2;
  dot.style.left = (50 + _deckPhaseShown * 100) + '%';   // > 0: B is behind (late) → right
  bar.classList.toggle('deck-phase-locked', Math.abs(_deckPhaseShown) < 0.04);
}

// Returns true while there is still level to show (keeps the loop alive for decay).
function _deckDrawMeters() {
  let live = false;
  for (const which of ['a', 'b', 'master']) {
    const el = document.getElementById('deck-meter-' + which);
    if (!el) continue;
    const pk = DeckMixer.level(which);
    const t = DeckMixer.levelToMeter(pk);
    const prev = parseFloat(el.dataset.t || '0');
    const shown = t >= prev ? t : Math.max(t, prev - 0.03);   // fast attack, eased fall
    el.dataset.t = String(shown);
    el.style.setProperty('--mx-level', String(shown));
    el.classList.toggle('mx-meter-clip', pk >= 0.99);
    if (shown > 0.001) live = true;
  }
  return live;
}

function _deckUpdateTimes(id, cur, dur) {
  const elapsedEl = _d(id, 'time-elapsed');
  const remainEl = _d(id, 'time-remaining');
  if (elapsedEl) elapsedEl.textContent = _deckFmtTime(cur);
  if (remainEl) remainEl.textContent = '-' + _deckFmtTime(Math.max(0, dur - cur));
}

function _deckFmtTime(s) {
  const m = Math.floor(s / 60);
  const ss = Math.floor(s % 60);
  return m + ':' + (ss < 10 ? '0' : '') + ss;
}

/* ── Waveform scrub ───────────────────────────────────────────────────── */
// Overview: click or drag to jump anywhere in the track.
function _deckWaveScrub(id, e) {
  const wrap = _d(id, 'wave-wrap');
  if (!wrap) return;
  const rect = wrap.getBoundingClientRect();
  const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  _deckSeek(id, pct * _deckDur(id));
}

// Close-up: drag the track under the playhead, like moving a record by hand.
function _deckBindZoomDrag(id) {
  const wrap = _d(id, 'zoom-wrap');
  if (!wrap) return;
  let drag = null;
  wrap.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || !_decks[id].shifter) return;
    e.preventDefault();
    try { wrap.setPointerCapture(e.pointerId); } catch (_) { /* synthetic events */ }
    drag = { x: e.clientX, pos: _deckPos(id).cur };
    wrap.classList.add('deck-zoom-dragging');
  });
  wrap.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const { pxPerSec, rate } = _deckZoomScale(id, wrap.clientWidth);
    _deckSeek(id, drag.pos - (e.clientX - drag.x) / pxPerSec * rate);
  });
  const end = () => { drag = null; wrap.classList.remove('deck-zoom-dragging'); };
  wrap.addEventListener('pointerup', end);
  wrap.addEventListener('pointercancel', end);
}

function _deckSetZoom(idx) {
  _deckZoomIdx = Math.max(0, Math.min(_DECK_ZOOMS.length - 1, idx));
  _decks.a.dirty = _decks.b.dirty = true;
  _deckKick();
}

/* ── Hot cues ─────────────────────────────────────────────────────────────
   4 pads per deck (Record Room's own call — Rekordbox ships 8, but the
   "not too busy" sizing goal from the performance-mode audit wins here).
   Backed by fg_cue via /api/library/tracks/<id>/cues — see routes_player.py.
   Click an empty pad: sets it at the current position. Click a set pad:
   jumps there (playback keeps running, CDJ-style). Right-click a set pad:
   clears it. */
async function _deckFetchCues(id, trackId) {
  try {
    const res = await fetch('/api/library/tracks/' + encodeURIComponent(trackId) + '/cues');
    if (!res.ok) return;
    const cues = await res.json();
    if (!Array.isArray(cues)) return;
    if (_decks[id].trackId !== trackId) return;  // a newer load superseded this fetch
    for (const c of cues) {
      if (c.kind === 1 && c.slot >= 0 && c.slot < 4) {
        _decks[id].hotcues[c.slot] = { inMsec: c.in_msec, color: c.color || null };
      }
    }
    _deckRenderHotcues(id);
  } catch (_) { /* offline / library not built — pads just stay empty */ }
}

function _deckRenderHotcues(id) {
  const dk = _decks[id];
  for (let slot = 0; slot < 4; slot++) {
    const pad = _d(id, 'hc-' + slot);
    if (pad) pad.classList.toggle('deck-hotcue-set', !!dk.hotcues[slot]);
  }
  dk.dirty = true;
  _deckKick();
}

function _deckPostCue(id, slot, inMsec) {
  const dk = _decks[id];
  if (dk.trackId == null) return;
  fetch('/api/library/tracks/' + encodeURIComponent(dk.trackId) + '/cues', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind: 1, slot, in_msec: inMsec }),
  }).catch(() => {
    _deckToast('Hot cue not saved — offline or library unavailable.', 'warning');
  });
}

function _deckHotcueTap(id, slot) {
  const dk = _decks[id];
  const existing = dk.hotcues[slot];
  const { cur, dur } = _deckPos(id);
  if (existing) {
    // Jump — keep playing, don't stop the mix.
    _deckSeek(id, existing.inMsec / 1000);
    return;
  }
  // Set — capture the current position.
  if (!dk.shifter || dur <= 0) {
    _deckToast('Load a track before setting hot cues.', 'warning');
    return;
  }
  const inMsec = Math.round(cur * 1000);
  dk.hotcues[slot] = { inMsec, color: null };
  _deckRenderHotcues(id);
  _deckPostCue(id, slot, inMsec);
}

function _deckHotcueClear(id, slot) {
  const dk = _decks[id];
  if (!dk.hotcues[slot]) return;
  dk.hotcues[slot] = null;
  _deckRenderHotcues(id);
  _deckPostCue(id, slot, null);
}

/* ── Loop ─────────────────────────────────────────────────────────────────
   IN / OUT define a loop at any length; LOOP re-arms the last loop without
   redefining it, or — with none defined — drops a 4-beat loop on the beat;
   the ½×/2× pair halves/doubles an *active* loop's length. Loop state is
   playback-session only (not persisted) — same scope as tempo/pitch, unlike
   hot cues. */
function _deckRenderLoopUI(id) {
  const dk = _decks[id];
  const btn = _d(id, 'reloop');
  if (btn) btn.classList.toggle('deck-loop-active', dk.loop.active);
  const lenEl = _d(id, 'loop-len');
  if (lenEl) {
    const bpm = _deckBpm(id);
    if (dk.loop.inSec != null && dk.loop.outSec != null && bpm) {
      const beats = (dk.loop.outSec - dk.loop.inSec) * bpm / 60;
      const whole = Math.round(beats);
      lenEl.textContent = whole >= 1 ? String(whole) : (beats >= 0.2 ? '1/' + Math.round(1 / beats) : '—');
    } else {
      lenEl.textContent = '—';
    }
  }
  dk.dirty = true;
  _deckKick();
}

function _deckLoopIn(id) {
  const dk = _decks[id];
  if (!dk.shifter) return;
  dk.loop.inSec = _deckPos(id).cur;
  dk.loop.active = false;   // defining a new IN cancels whatever was looping
  if (dk.loop.outSec != null && dk.loop.outSec <= dk.loop.inSec) dk.loop.outSec = null;
  _deckRenderLoopUI(id);
}

function _deckLoopOut(id) {
  const dk = _decks[id];
  if (!dk.shifter) return;
  const cur = _deckPos(id).cur;
  if (dk.loop.inSec == null || cur <= dk.loop.inSec) {
    _deckToast('Set LOOP IN first, further back in the track.', 'warning');
    return;
  }
  dk.loop.outSec = cur;
  dk.loop.active = true;
  _deckRenderLoopUI(id);
}

function _deckReloopToggle(id) {
  const dk = _decks[id];
  if (!dk.shifter) return;
  if (dk.loop.inSec == null || dk.loop.outSec == null) {
    // Nothing defined yet: a 4-beat loop starting on the beat just passed.
    if (!dk.grid) { _deckToast('Set LOOP IN and OUT, or give the track a tempo for a beat loop.', 'warning'); return; }
    const beatSec = 60 / dk.grid.bpm;
    const { cur } = _deckPos(id);
    const k = Math.floor((cur - dk.grid.firstBeat) / beatSec + 0.25);   // snap forward if within a quarter beat
    dk.loop.inSec = Math.max(0, dk.grid.firstBeat + k * beatSec);
    dk.loop.outSec = dk.loop.inSec + 4 * beatSec;
    dk.loop.active = true;
    _deckRenderLoopUI(id);
    return;
  }
  dk.loop.active = !dk.loop.active;
  if (dk.loop.active) {
    const raw = _deckRawPos(id);
    if (raw < dk.loop.inSec || raw >= dk.loop.outSec) _deckSeek(id, dk.loop.inSec);
  }
  _deckRenderLoopUI(id);
}

function _deckLoopScale(id, factor) {
  const dk = _decks[id];
  if (!dk.loop.active || dk.loop.inSec == null || dk.loop.outSec == null) return;
  const len = (dk.loop.outSec - dk.loop.inSec) * factor;
  if (len < 0.05) return;  // don't let ½× collapse the loop to nothing
  dk.loop.outSec = dk.loop.inSec + len;
  _deckRenderLoopUI(id);
}

/* ── Wire up one deck ─────────────────────────────────────────────────── */
// Press-and-hold wiring that also works from the keyboard (Space / Enter).
function _deckHold(el, onDown, onUp) {
  if (!el) return;
  el.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    try { el.setPointerCapture(e.pointerId); } catch (_) { /* synthetic events */ }
    onDown();
  });
  el.addEventListener('pointerup', onUp);
  el.addEventListener('pointercancel', onUp);
  el.addEventListener('keydown', (e) => {
    if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); onDown(); }
  });
  el.addEventListener('keyup', (e) => {
    if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); onUp(); }
  });
  el.addEventListener('blur', onUp);
}

function _deckInitOne(id) {
  const other = _deckOther(id);
  _d(id, 'play-btn')?.addEventListener('click', () => _deckTogglePlay(id));

  const cueBtn = _d(id, 'cue-btn');
  _deckHold(cueBtn,
    () => { cueBtn.classList.add('deck-btn-cue-active'); _deckCueDown(id, true); },
    () => { cueBtn.classList.remove('deck-btn-cue-active'); _deckCueUp(id); });

  _deckHold(_d(id, 'bend-down'), () => _deckBendStart(id, -1), () => _deckBendEnd(id));
  _deckHold(_d(id, 'bend-up'), () => _deckBendStart(id, 1), () => _deckBendEnd(id));

  _d(id, 'sync-btn')?.addEventListener('click', () => _deckSyncToggle(id));
  _d(id, 'keymatch-btn')?.addEventListener('click', () => _deckKeyMatch(other, id));
  _d(id, 'range-btn')?.addEventListener('click', () => _deckCycleTempoRange(id));

  const tempoSlider = _d(id, 'tempo-slider');
  if (tempoSlider) {
    tempoSlider.addEventListener('input', function () {
      _deckSetSync(id, false);             // taking the fader takes the deck out of sync
      _decks[id].tempoPct = parseFloat(this.value);
      _deckUpdateControls(id);
    });
    tempoSlider.addEventListener('dblclick', () => { _deckSetSync(id, false); _deckSetTempoPct(id, 0); });
  }

  const bpmInput = _d(id, 'bpm-input');
  if (bpmInput) {
    let before = '';
    bpmInput.addEventListener('focus', function () { before = this.value; this.select(); });
    bpmInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { this.blur(); }
      if (e.key === 'Escape') { this.value = before; this.blur(); }
    });
    // Only a real edit counts: tabbing through must not move the fader or drop sync.
    bpmInput.addEventListener('blur', function () {
      if (this.value !== before) _deckBpmInput(id, this.value); else _deckUpdateControls(id);
    });
  }

  const setPitch = (st) => {
    const dk = _decks[id];
    dk.pitchSemitones = Math.max(-6, Math.min(6, st));
    const slider = _d(id, 'pitch-slider');
    if (slider) slider.value = String(dk.pitchSemitones);
    _deckUpdateControls(id);
  };
  _d(id, 'pitch-slider')?.addEventListener('input', function () { setPitch(parseInt(this.value, 10)); });
  _d(id, 'pitch-slider')?.addEventListener('dblclick', () => setPitch(0));
  _d(id, 'pitch-up')?.addEventListener('click', () => setPitch(_decks[id].pitchSemitones + 1));
  _d(id, 'pitch-down')?.addEventListener('click', () => setPitch(_decks[id].pitchSemitones - 1));

  _d(id, 'keylock-btn')?.addEventListener('click', () => {
    _decks[id].keyLock = !_decks[id].keyLock;
    _deckUpdateControls(id);
  });

  // Overview: press to jump, keep dragging to scan.
  const wave = _d(id, 'wave-wrap');
  if (wave) {
    let scrubbing = false;
    wave.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      scrubbing = true;
      try { wave.setPointerCapture(e.pointerId); } catch (_) { /* synthetic events */ }
      _deckWaveScrub(id, e);
    });
    wave.addEventListener('pointermove', (e) => { if (scrubbing) _deckWaveScrub(id, e); });
    const end = () => { scrubbing = false; };
    wave.addEventListener('pointerup', end);
    wave.addEventListener('pointercancel', end);
  }
  _deckBindZoomDrag(id);

  for (let slot = 0; slot < 4; slot++) {
    const pad = _d(id, 'hc-' + slot);
    if (!pad) continue;
    pad.addEventListener('click', () => _deckHotcueTap(id, slot));
    pad.addEventListener('contextmenu', (e) => { e.preventDefault(); _deckHotcueClear(id, slot); });
  }

  _d(id, 'loop-in')?.addEventListener('click', () => _deckLoopIn(id));
  _d(id, 'loop-out')?.addEventListener('click', () => _deckLoopOut(id));
  _d(id, 'reloop')?.addEventListener('click', () => _deckReloopToggle(id));
  _d(id, 'loop-halve')?.addEventListener('click', () => _deckLoopScale(id, 0.5));
  _d(id, 'loop-double')?.addEventListener('click', () => _deckLoopScale(id, 2));

  _d(id, 'grid-half')?.addEventListener('click', () => _deckGridScale(id, 0.5));
  _d(id, 'grid-double')?.addEventListener('click', () => _deckGridScale(id, 2));
  _d(id, 'grid-32')?.addEventListener('click', () => _deckGridScale(id, 1.5));
  _d(id, 'grid-23')?.addEventListener('click', () => _deckGridScale(id, 2 / 3));
  _d(id, 'grid-tap')?.addEventListener('click', () => _deckGridTap(id));
  _d(id, 'grid-left')?.addEventListener('click', (e) => _deckGridNudge(id, e.shiftKey ? -0.001 : -0.005));
  _d(id, 'grid-right')?.addEventListener('click', (e) => _deckGridNudge(id, e.shiftKey ? 0.001 : 0.005));
  _d(id, 'grid-one')?.addEventListener('click', () => _deckGridSetOne(id));
  _d(id, 'grid-reset')?.addEventListener('click', () => _deckGridReset(id));

  _deckSetTempoRange(id, _decks[id].tempoRange);
}

/* ── Public: show / hide the deck panel via the scan-bar toggle ────────── */
function deckSetPanel(open) {
  const panel = document.getElementById('deck-panel');
  if (!panel) return;
  panel.classList.toggle('deck-active', open);
  document.body.classList.toggle('deck-open', open);
  document.getElementById('deck-toggle-btn')?.classList.toggle('is-active', open);
  if (open) { _decks.a.dirty = _decks.b.dirty = true; _deckKick(); }
}
function deckTogglePanel() {
  const panel = document.getElementById('deck-panel');
  deckSetPanel(!(panel && panel.classList.contains('deck-active')));
}
window.deckTogglePanel = deckTogglePanel;
window.deckSetPanel = deckSetPanel;

/* ── Init ─────────────────────────────────────────────────────────────── */
function _deckInit() {
  const panel = document.getElementById('deck-panel');
  if (!panel) return;
  _deckInitOne('a');
  _deckInitOne('b');
  DeckMixer.bindControls(panel);

  document.getElementById('deck-close-btn')?.addEventListener('click', () => deckSetPanel(false));
  document.getElementById('deck-zoom-in')?.addEventListener('click', () => _deckSetZoom(_deckZoomIdx - 1));
  document.getElementById('deck-zoom-out')?.addEventListener('click', () => _deckSetZoom(_deckZoomIdx + 1));

  // The panel's height varies with the window; the track list above it follows.
  if (typeof ResizeObserver === 'function') {
    new ResizeObserver(() => {
      document.body.style.setProperty('--deck-panel-h', panel.offsetHeight + 'px');
      _decks.a.dirty = _decks.b.dirty = true;
      _decks.a.overview = _decks.b.overview = null;
      _deckKick();
    }).observe(panel);
  }

  // Drop a library track onto a deck half, or its close-up waveform, to load it there.
  ['a', 'b'].forEach((id) => {
    [document.getElementById('deck-half-' + id), _d(id, 'zoom-wrap')].forEach((target) => {
      if (!target) return;
      const half = document.getElementById('deck-half-' + id);
      target.addEventListener('dragover', (e) => {
        if (!e.dataTransfer || !e.dataTransfer.types.includes('text/fg-track')) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
        half?.classList.add('deck-drop-hover');
      });
      target.addEventListener('dragleave', () => half?.classList.remove('deck-drop-hover'));
      target.addEventListener('drop', (e) => {
        e.preventDefault();
        half?.classList.remove('deck-drop-hover');
        const trackId = e.dataTransfer?.getData('text/fg-track');
        if (!trackId) return;
        const meta = (window.leTrackMeta?.(trackId)) || {};
        // Dropping onto a deck that is playing out loud would cut the mix dead,
        // so a dropped track loads cued, not playing, unless the deck was idle.
        deckLoadTrack(trackId, meta, id, { play: !_decks[_deckOther(id)].playing });
      });
    });
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', _deckInit);
} else {
  _deckInit();
}
