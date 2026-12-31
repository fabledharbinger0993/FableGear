/* ════════════════════════════════════════════════════════════════════════
   FableGear — record_room / deck_mixer.js
   Two-channel mixer for the live decks, plus the knob and fader controls it
   is played with.

   Signal path, per channel:
     deck → trim → low shelf → mid peak → high shelf → (meter) → channel fader
          → crossfader gain ┐
                            ├→ master level → limiter → (meter) → speakers
     other channel ─────────┘

   Runs entirely in the WebView's Web Audio engine: no network, no extra
   dependency. Headphone pre-listen is deliberately absent — it needs a second
   audio output, which a WebView does not offer.
   ──────────────────────────────────────────────────────────────────────── */
const DeckMixer = (() => {
  const EQ_CUT_DB = 26;      // full anticlockwise: -26 dB (close to a kill)
  const EQ_BOOST_DB = 6;     // full clockwise: +6 dB
  const TRIM_DB = 12;        // trim knob range: ±12 dB
  const SMOOTH = 0.012;      // seconds; parameter glide so moves never click

  const _state = {
    a: { trim: 0, low: 0, mid: 0, high: 0, fader: 1 },
    b: { trim: 0, low: 0, mid: 0, high: 0, fader: 1 },
    xfade: 0.5,
    master: 0.8,
  };
  let _g = null;   // audio graph, built on first use (needs a user gesture)

  /* ── Pure mappings (exported for tests) ─────────────────────────────── */
  function dbToGain(db) { return Math.pow(10, db / 20); }
  // EQ knob −1..+1 → dB. Asymmetric like a DJ mixer: deep cut, modest boost.
  function eqDb(v) { return v < 0 ? v * EQ_CUT_DB : v * EQ_BOOST_DB; }
  // Fader 0..1 → gain. Squared for an even-sounding throw.
  function faderGain(v) { const c = Math.max(0, Math.min(1, v)); return c * c; }
  /* Crossfader 0 (full A) .. 1 (full B) → [gainA, gainB]. Both channels are
     at full level through the middle and each fades out only on the far half,
     so a centred crossfader leaves the channel faders in charge. */
  function xfadeGains(x) {
    const c = Math.max(0, Math.min(1, x));
    const a = c <= 0.5 ? 1 : Math.cos((c - 0.5) * Math.PI);
    const b = c >= 0.5 ? 1 : Math.cos((0.5 - c) * Math.PI);
    return [Math.max(0, a), Math.max(0, b)];
  }

  /* ── Audio graph ─────────────────────────────────────────────────────── */
  function _channel(ctx, out) {
    const trim = ctx.createGain();
    const low = ctx.createBiquadFilter();
    low.type = 'lowshelf'; low.frequency.value = 220;
    const mid = ctx.createBiquadFilter();
    mid.type = 'peaking'; mid.frequency.value = 1000; mid.Q.value = 0.7;
    const high = ctx.createBiquadFilter();
    high.type = 'highshelf'; high.frequency.value = 3800;
    const meter = ctx.createAnalyser();
    meter.fftSize = 1024;
    const fader = ctx.createGain();
    const xf = ctx.createGain();
    trim.connect(low); low.connect(mid); mid.connect(high);
    high.connect(meter); high.connect(fader); fader.connect(xf); xf.connect(out);
    return { trim, low, mid, high, meter, fader, xf, buf: new Float32Array(1024) };
  }

  function _build(ctx) {
    const master = ctx.createGain();
    const limiter = ctx.createDynamicsCompressor();
    limiter.threshold.value = -1.5; limiter.knee.value = 0; limiter.ratio.value = 20;
    limiter.attack.value = 0.002; limiter.release.value = 0.12;
    const meter = ctx.createAnalyser();
    meter.fftSize = 1024;
    master.connect(limiter); limiter.connect(meter); limiter.connect(ctx.destination);
    _g = { ctx, master, limiter, meter, buf: new Float32Array(1024),
           a: _channel(ctx, master), b: _channel(ctx, master) };
    _applyAll(true);
    return _g;
  }

  function _setParam(param, value, instant) {
    if (instant) param.value = value;
    else param.setTargetAtTime(value, _g.ctx.currentTime, SMOOTH);
  }

  function _applyAll(instant) {
    if (!_g) return;
    const [xa, xb] = xfadeGains(_state.xfade);
    for (const id of ['a', 'b']) {
      const s = _state[id], ch = _g[id];
      _setParam(ch.trim.gain, dbToGain(s.trim * TRIM_DB), instant);
      _setParam(ch.low.gain, eqDb(s.low), instant);
      _setParam(ch.mid.gain, eqDb(s.mid), instant);
      _setParam(ch.high.gain, eqDb(s.high), instant);
      _setParam(ch.fader.gain, faderGain(s.fader), instant);
      _setParam(ch.xf.gain, id === 'a' ? xa : xb, instant);
    }
    _setParam(_g.master.gain, faderGain(_state.master), instant);
  }

  // Node a deck connects its audio to. Builds the graph on first call.
  function input(ctx, id) {
    if (!_g || _g.ctx !== ctx) _build(ctx);
    return _g[id].trim;
  }

  /* Set a control. name: trim | low | mid | high | fader (need id 'a'/'b'),
     or xfade | master (id ignored). */
  function set(name, id, value) {
    if (name === 'xfade' || name === 'master') _state[name] = value;
    else if (_state[id] && name in _state[id]) _state[id][name] = value;
    else return;
    _applyAll(false);
  }
  function get(name, id) {
    return (name === 'xfade' || name === 'master') ? _state[name] : _state[id][name];
  }

  // Peak level 0..1 for 'a', 'b' (after EQ, before the fader) or 'master'.
  function level(which) {
    if (!_g) return 0;
    const src = which === 'master' ? _g : _g[which];
    if (!src) return 0;
    src.meter.getFloatTimeDomainData(src.buf);
    let pk = 0;
    for (let i = 0; i < src.buf.length; i++) {
      const v = src.buf[i] < 0 ? -src.buf[i] : src.buf[i];
      if (v > pk) pk = v;
    }
    return pk;
  }

  // Meter throw: −48 dB .. 0 dB mapped to 0..1 (anything above 0 dB pins at 1).
  function levelToMeter(pk) {
    if (pk <= 0) return 0;
    return Math.max(0, Math.min(1, (20 * Math.log10(pk) + 48) / 48));
  }

  /* ── Knob / fader controls ───────────────────────────────────────────────
     Markup:  <div class="mx-knob"  data-mx="low"   data-deck="a" data-label="Low A"></div>
              <div class="mx-fader" data-mx="fader" data-deck="a" data-orient="v" data-label="…"></div>
     Each becomes an ARIA slider: drag (Shift = fine), arrow keys, wheel,
     double-click to reset. `data-min/max/default` override the −1..1/0 defaults. */
  function _bindControl(el, onInput) {
    const isKnob = el.classList.contains('mx-knob');
    const horiz = el.dataset.orient === 'h';
    const min = parseFloat(el.dataset.min ?? (isKnob ? '-1' : '0'));
    const max = parseFloat(el.dataset.max ?? '1');
    const def = parseFloat(el.dataset.default ?? (isKnob ? '0' : '1'));
    let value = def;

    el.setAttribute('role', 'slider');
    el.setAttribute('tabindex', '0');
    el.setAttribute('aria-valuemin', String(min));
    el.setAttribute('aria-valuemax', String(max));
    if (el.dataset.label) el.setAttribute('aria-label', el.dataset.label);
    if (!isKnob) el.setAttribute('aria-orientation', horiz ? 'horizontal' : 'vertical');
    el.innerHTML = isKnob ? '<span class="mx-knob-dot"></span>' : '<span class="mx-fader-slot"></span><span class="mx-fader-cap"></span>';

    function render() {
      const t = (value - min) / (max - min);
      el.style.setProperty('--mx-t', String(t));
      if (isKnob) el.style.setProperty('--mx-rot', (-135 + 270 * t) + 'deg');
      el.setAttribute('aria-valuenow', value.toFixed(2));
      el.classList.toggle('mx-at-default', Math.abs(value - def) < 1e-6);
    }
    function commit(v, silent) {
      const nv = Math.max(min, Math.min(max, v));
      if (nv === value && !silent) return;
      value = nv;
      render();
      if (!silent) onInput(value);
    }

    let drag = null;
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      el.focus();
      try { el.setPointerCapture(e.pointerId); } catch (_) { /* synthetic events */ }
      if (!isKnob) {
        // A fader jumps to where it is pressed, then follows the pointer.
        const r = el.getBoundingClientRect();
        const t = horiz ? (e.clientX - r.left) / r.width : 1 - (e.clientY - r.top) / r.height;
        commit(min + Math.max(0, Math.min(1, t)) * (max - min));
      }
      drag = { x: e.clientX, y: e.clientY, v: value };
      el.classList.add('mx-dragging');
    });
    el.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const r = el.getBoundingClientRect();
      const span = isKnob ? 140 : (horiz ? r.width : r.height);
      const moved = (isKnob || !horiz) ? (drag.y - e.clientY) : (e.clientX - drag.x);
      const fine = e.shiftKey ? 0.2 : 1;
      commit(drag.v + (moved / span) * (max - min) * fine);
    });
    const end = () => { drag = null; el.classList.remove('mx-dragging'); };
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', end);
    el.addEventListener('dblclick', () => commit(def));
    el.addEventListener('wheel', (e) => {
      e.preventDefault();
      commit(value + (e.deltaY < 0 ? 1 : -1) * (max - min) * 0.03);
    }, { passive: false });
    el.addEventListener('keydown', (e) => {
      const step = (max - min) * (e.shiftKey ? 0.01 : 0.05);
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { commit(value + step); e.preventDefault(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { commit(value - step); e.preventDefault(); }
      else if (e.key === 'Home') { commit(min); e.preventDefault(); }
      else if (e.key === 'End') { commit(max); e.preventDefault(); }
      else if (e.key === 'Delete' || e.key === 'Backspace') { commit(def); e.preventDefault(); }
    });

    render();
    return { set: (v) => commit(v, true), get: () => value };
  }

  // Bind every mixer control under `root` to the audio graph.
  function bindControls(root) {
    const handles = [];
    root.querySelectorAll('[data-mx]').forEach((el) => {
      const name = el.dataset.mx, id = el.dataset.deck || null;
      const h = _bindControl(el, (v) => set(name, id, v));
      h.set(get(name, id));
      handles.push(h);
    });
    return handles;
  }

  return { input, set, get, level, levelToMeter, bindControls,
           dbToGain, eqDb, faderGain, xfadeGains };
})();

if (typeof window !== 'undefined') window.DeckMixer = DeckMixer;
if (typeof module !== 'undefined' && module.exports) module.exports = DeckMixer;
