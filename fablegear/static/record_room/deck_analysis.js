/* ════════════════════════════════════════════════════════════════════════
   FableGear — record_room / deck_analysis.js
   Pure audio analysis for the live decks: real waveform data, an onset
   envelope, a beat-grid fit and a fallback tempo estimate.

   Everything here works on plain typed arrays (no DOM, no Web Audio), so it
   runs unchanged under node for the tests in dev/tests/js/deck_analysis_check.js.

   Scope note: this is NOT a second Iron. The library's BPM (Iron's, or
   Rekordbox's) stays the tempo of record. The deck only needs two things the
   library does not store — where the first beat falls, and a tempo fine enough
   that two synced decks do not drift over a five-minute mix — so `fitGrid`
   searches a narrow window around the library value. `estimateBpm` is used
   only when a track has no BPM at all, and the deck labels that as an estimate.
   ──────────────────────────────────────────────────────────────────────── */
const DeckAnalysis = (() => {
  const TARGET_FPS = 200;        // analysis frames per second (5 ms)
  const LOW_HZ = 180;            // low / mid crossover
  const HIGH_HZ = 2500;          // mid / high crossover
  const CHUNK = 262144;          // samples per slice between yields

  function _onePole(hz, sampleRate) {
    return 1 - Math.exp(-2 * Math.PI * hz / sampleRate);
  }

  /* Reduce decoded audio to per-frame data.
     channels: Float32Array[] (1 or 2), sampleRate: Hz.
     opts.yieldFn: async () => void, awaited between slices so a deck that is
     already playing (its audio callback shares this thread) keeps running.
     Returns { fps, n, duration, peak, low, mid, high, onset }. */
  async function analyze(channels, sampleRate, opts) {
    const yieldFn = (opts && opts.yieldFn) || null;
    const left = channels[0];
    const right = channels.length > 1 ? channels[1] : null;
    const total = left.length;
    const hop = Math.max(1, Math.round(sampleRate / TARGET_FPS));
    const fps = sampleRate / hop;
    const n = Math.floor(total / hop);
    const peak = new Float32Array(n);
    const low = new Float32Array(n);
    const mid = new Float32Array(n);
    const high = new Float32Array(n);

    const a1 = _onePole(LOW_HZ, sampleRate);
    const a2 = _onePole(HIGH_HZ, sampleRate);
    let lp1 = 0, lp2 = 0;
    let frame = 0, inHop = 0;
    let pk = 0, sl = 0, sm = 0, sh = 0;

    for (let start = 0; start < n * hop; start += CHUNK) {
      const end = Math.min(n * hop, start + CHUNK);
      for (let i = start; i < end; i++) {
        const x = right ? (left[i] + right[i]) * 0.5 : left[i];
        lp1 += a1 * (x - lp1);
        lp2 += a2 * (x - lp2);
        const lo = lp1, mi = lp2 - lp1, hi = x - lp2;
        const ax = x < 0 ? -x : x;
        if (ax > pk) pk = ax;
        sl += lo * lo; sm += mi * mi; sh += hi * hi;
        if (++inHop === hop) {
          peak[frame] = pk;
          low[frame] = Math.sqrt(sl / hop);
          mid[frame] = Math.sqrt(sm / hop);
          high[frame] = Math.sqrt(sh / hop);
          frame++; inHop = 0; pk = 0; sl = 0; sm = 0; sh = 0;
        }
      }
      if (yieldFn && end < n * hop) await yieldFn();
    }

    return { fps, n, duration: total / sampleRate, peak, low, mid, high,
             onset: onsetEnvelope(low, mid, high) };
  }

  /* Onset strength per frame: the rise in log-compressed band level, with the
     low band counted double so the grid locks to kicks rather than hi-hats. */
  function onsetEnvelope(low, mid, high) {
    const n = low.length;
    const out = new Float32Array(n);
    let pl = 0, pm = 0, ph = 0;
    for (let i = 0; i < n; i++) {
      const l = Math.log1p(100 * low[i]);
      const m = Math.log1p(100 * mid[i]);
      const h = Math.log1p(100 * high[i]);
      const d = 2 * Math.max(0, l - pl) + Math.max(0, m - pm) + Math.max(0, h - ph);
      out[i] = i === 0 ? 0 : d;
      pl = l; pm = m; ph = h;
    }
    return out;
  }

  const _BINS = 96;   // phase bins per beat

  // Fold the onset envelope over one beat period. Returns the smoothed
  // histogram's peak position (fraction of a beat) and how sharp it is.
  function _fold(onset, fps, bpm, hist) {
    const periodFrames = fps * 60 / bpm;
    hist.fill(0);
    let sum = 0;
    for (let i = 0; i < onset.length; i++) {
      const v = onset[i];
      if (v <= 0) continue;
      const ph = i / periodFrames;
      let b = ((ph - Math.floor(ph)) * _BINS) | 0;
      if (b >= _BINS) b = _BINS - 1;
      hist[b] += v;
      sum += v;
    }
    if (sum <= 0) return { phase: 0, sharp: 0 };
    let best = -1, bestV = -1;
    for (let b = 0; b < _BINS; b++) {
      const v = hist[(b + _BINS - 1) % _BINS] * 0.25 + hist[b] * 0.5 + hist[(b + 1) % _BINS] * 0.25;
      if (v > bestV) { bestV = v; best = b; }
    }
    // Parabolic interpolation around the peak bin for sub-bin phase.
    const l = hist[(best + _BINS - 1) % _BINS], c = hist[best], r = hist[(best + 1) % _BINS];
    const den = l - 2 * c + r;
    const off = den !== 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (l - r) / den)) : 0;
    return { phase: ((best + 0.5 + off) / _BINS + 1) % 1, sharp: bestV / (sum / _BINS) };
  }

  /* Fit a constant-tempo beat grid.
     bpm: the tempo to trust (library value, or a manual correction).
     opts.refine: half-width of the tempo search as a fraction (default 0.004,
       i.e. ±0.4%); 0 keeps bpm exactly and only finds the phase.
     Returns { bpm, firstBeat (seconds, 0 <= firstBeat < one beat), barOffset
     (which of the first four beats is beat 1), confidence }. */
  function fitGrid(analysis, bpm, opts) {
    const { onset, fps, low } = analysis;
    if (!(bpm > 0) || !onset || !onset.length) return null;
    const refine = opts && opts.refine != null ? opts.refine : 0.004;
    const hist = new Float32Array(_BINS);

    let bestBpm = bpm;
    let best = _fold(onset, fps, bpm, hist);
    const base = best;
    if (refine > 0) {
      // Coarse pass across the window, then a fine pass around the winner.
      const coarse = refine / 20;
      let cand = bpm, candFit = best;
      for (let k = -20; k <= 20; k++) {
        if (k === 0) continue;
        const b = bpm * (1 + k * coarse);
        const f = _fold(onset, fps, b, hist);
        if (f.sharp > candFit.sharp) { candFit = f; cand = b; }
      }
      const centre = cand;
      for (let k = -10; k <= 10; k++) {
        if (k === 0) continue;
        const b = centre * (1 + k * coarse / 10);
        const f = _fold(onset, fps, b, hist);
        if (f.sharp > candFit.sharp) { candFit = f; cand = b; }
      }
      // Only move off the trusted tempo for a clear gain; a flat score means
      // the track has no steady pulse to measure against.
      if (candFit.sharp > base.sharp * 1.05) { best = candFit; bestBpm = cand; }
    }

    const beatSec = 60 / bestBpm;
    const firstBeat = best.phase * beatSec;

    // Bar phase: the beat-of-four that carries the most low-band energy.
    const acc = [0, 0, 0, 0];
    const count = Math.floor((analysis.duration - firstBeat) / beatSec);
    for (let k = 0; k < count; k++) {
      const f = Math.round((firstBeat + k * beatSec) * fps);
      let v = 0;
      for (let j = f; j < f + 6 && j < low.length; j++) if (j >= 0) v = Math.max(v, low[j]);
      acc[k & 3] += v;
    }
    let barOffset = 0;
    for (let i = 1; i < 4; i++) if (acc[i] > acc[barOffset]) barOffset = i;

    return { bpm: bestBpm, firstBeat, barOffset, confidence: best.sharp };
  }

  /* Fallback tempo estimate for tracks with no BPM in the library.
     Autocorrelation of the onset envelope over 60–200 BPM, folded into the
     88–176 range. Half/double and 2:3 errors are possible; the deck offers
     one-press fixes for exactly those. Returns 0 when nothing periodic shows. */
  function estimateBpm(analysis) {
    const { onset, fps } = analysis;
    const n = onset.length;
    if (n < fps * 8) return 0;
    let mean = 0;
    for (let i = 0; i < n; i++) mean += onset[i];
    mean /= n;
    const minLag = Math.floor(fps * 60 / 200);
    const maxLag = Math.ceil(fps * 60 / 60);
    const acf = new Float32Array(maxLag * 2 + 2);
    for (let lag = minLag; lag <= maxLag * 2; lag++) {
      let s = 0;
      for (let i = lag; i < n; i++) s += (onset[i] - mean) * (onset[i - lag] - mean);
      acf[lag] = s / (n - lag);
    }
    let bestLag = 0, bestV = 0;
    for (let lag = minLag; lag <= maxLag; lag++) {
      const v = acf[lag] + 0.5 * acf[lag * 2];
      if (v > bestV) { bestV = v; bestLag = lag; }
    }
    if (!bestLag || bestV <= 0) return 0;
    const l = acf[bestLag - 1], c = acf[bestLag], r = acf[bestLag + 1];
    const den = l - 2 * c + r;
    const off = den !== 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (l - r) / den)) : 0;
    let bpm = fps * 60 / (bestLag + off);
    while (bpm < 88) bpm *= 2;
    while (bpm >= 176) bpm /= 2;
    return bpm;
  }

  // Time (seconds) of the beat nearest to `sec` on a grid.
  function nearestBeat(grid, sec) {
    const beatSec = 60 / grid.bpm;
    return grid.firstBeat + Math.round((sec - grid.firstBeat) / beatSec) * beatSec;
  }

  // Position within the beat at `sec`, as a fraction 0..1.
  function beatPhase(grid, sec) {
    const p = (sec - grid.firstBeat) * grid.bpm / 60;
    return p - Math.floor(p);
  }

  return { analyze, onsetEnvelope, fitGrid, estimateBpm, nearestBeat, beatPhase };
})();

if (typeof window !== 'undefined') window.DeckAnalysis = DeckAnalysis;
if (typeof module !== 'undefined' && module.exports) module.exports = DeckAnalysis;
