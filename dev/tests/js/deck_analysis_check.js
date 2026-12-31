// Drives static/record_room/deck_analysis.js with synthetic audio whose tempo and
// first beat are known exactly.
// Usage: node deck_analysis_check.js <path-to-deck_analysis.js>   (exit 0 = all pass)
const path = require("path");
const DA = require(path.resolve(process.argv[2]));

const SR = 44100;
const failures = [];
function check(name, ok, detail) {
  if (!ok) failures.push(name + ": " + detail);
  console.log((ok ? "ok   " : "FAIL ") + name + " — " + detail);
}

// A drum loop: kick on every beat (louder on beat 1 of each bar), hat on the off-beats.
function drumLoop(bpm, firstBeat, seconds, opts) {
  const o = opts || {};
  const n = Math.floor(seconds * SR);
  const x = new Float32Array(n);
  const beat = 60 / bpm;
  let seed = 7;
  const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff) * 2 - 1;
  for (let k = 0; firstBeat + k * beat < seconds; k++) {
    const t0 = Math.floor((firstBeat + k * beat) * SR);
    const accent = (k % 4 === (o.barOffset || 0)) ? 1.0 : 0.6;
    for (let i = 0; i < 0.12 * SR && t0 + i < n; i++) {
      const t = i / SR;
      x[t0 + i] += accent * Math.sin(2 * Math.PI * (55 + 60 * Math.exp(-t * 40)) * t) * Math.exp(-t * 28);
    }
    const h0 = Math.floor((firstBeat + (k + 0.5) * beat) * SR);
    for (let i = 0; i < 0.03 * SR && h0 + i < n; i++) x[h0 + i] += 0.2 * rnd() * Math.exp(-i / SR * 150);
  }
  if (o.noise) for (let i = 0; i < n; i++) x[i] += o.noise * rnd();
  return x;
}

function circDiff(a, b, period) {
  let d = Math.abs(a - b) % period;
  return Math.min(d, period - d);
}

(async () => {
  // 1. Waveform data has the right shape and tracks the audio.
  {
    const x = drumLoop(120, 0.25, 20);
    const a = await DA.analyze([x], SR);
    check("frames", Math.abs(a.fps - 200) < 2 && Math.abs(a.n - 20 * a.fps) < 2, `fps=${a.fps.toFixed(2)} n=${a.n}`);
    const kickFrame = Math.round(0.25 * a.fps) + 2;
    const gapFrame = Math.round((0.25 + 0.3) * a.fps);
    check("peak follows audio", a.peak[kickFrame] > 0.5 && a.peak[gapFrame] < 0.05,
      `kick=${a.peak[kickFrame].toFixed(3)} gap=${a.peak[gapFrame].toFixed(3)}`);
    check("kick is low band", a.low[kickFrame] > a.high[kickFrame] * 3,
      `low=${a.low[kickFrame].toFixed(3)} high=${a.high[kickFrame].toFixed(3)}`);
  }

  // 2. Phase: first beat found within 10 ms across tempos and offsets, stereo input, with noise.
  for (const [bpm, fb] of [[120, 0.25], [128, 0.031], [174, 0.137], [87.5, 0.4], [140, 0.0]]) {
    const x = drumLoop(bpm, fb, 90, { noise: 0.02 });
    const a = await DA.analyze([x, x], SR);
    const g = DA.fitGrid(a, bpm);
    const beat = 60 / bpm;
    const err = circDiff(g.firstBeat, fb % beat, beat);
    check(`phase ${bpm}`, err < 0.010, `firstBeat=${g.firstBeat.toFixed(4)} want=${(fb % beat).toFixed(4)} err=${(err * 1000).toFixed(1)}ms`);
    check(`tempo kept ${bpm}`, Math.abs(g.bpm - bpm) < 0.02, `bpm=${g.bpm.toFixed(3)}`);
  }

  // 3. Refinement: a library tempo that is slightly off (the X.05-for-X.00 case) is pulled
  //    back, so two synced decks do not drift across a mix.
  for (const [truth, given] of [[126, 126.05], [174, 173.9], [128, 128.3]]) {
    const x = drumLoop(truth, 0.2, 240);
    const a = await DA.analyze([x], SR);
    const g = DA.fitGrid(a, given);
    const driftBeats = Math.abs(g.bpm - truth) / 60 * 240;
    check(`refine ${given}->${truth}`, driftBeats < 0.06, `bpm=${g.bpm.toFixed(4)} drift over 4 min=${driftBeats.toFixed(3)} beats`);
  }

  // 4. refine: 0 keeps the given tempo exactly (manual corrections must not be second-guessed).
  {
    const x = drumLoop(126, 0.2, 60);
    const a = await DA.analyze([x], SR);
    const g = DA.fitGrid(a, 126.05, { refine: 0 });
    check("refine off", g.bpm === 126.05, `bpm=${g.bpm}`);
  }

  // 5. Bar phase: the accented beat is reported as beat 1.
  for (const off of [0, 1, 2, 3]) {
    const x = drumLoop(124, 0.1, 60, { barOffset: off });
    const a = await DA.analyze([x], SR);
    const g = DA.fitGrid(a, 124);
    check(`bar offset ${off}`, g.barOffset === off, `got ${g.barOffset}`);
  }

  // 6. Fallback tempo estimate: right tempo or a clean octave of it, never garbage.
  for (const bpm of [100, 124, 140, 174]) {
    const x = drumLoop(bpm, 0.1, 60);
    const a = await DA.analyze([x], SR);
    const est = DA.estimateBpm(a);
    const g = DA.fitGrid(a, est, { refine: 0.02 });
    check(`estimate ${bpm}`, Math.abs(g.bpm - bpm) < 0.15, `est=${est.toFixed(2)} fitted=${g.bpm.toFixed(3)}`);
  }

  // 7. No pulse: silence and noise must not crash, and silence yields no tempo.
  {
    const a = await DA.analyze([new Float32Array(SR * 20)], SR);
    check("silence estimate", DA.estimateBpm(a) === 0, `est=${DA.estimateBpm(a)}`);
    const g = DA.fitGrid(a, 120);
    check("silence grid", g && g.bpm === 120 && Number.isFinite(g.firstBeat), JSON.stringify(g));
    check("no tempo", DA.fitGrid(a, 0) === null, "fitGrid(bpm=0) returns null");
  }

  // 8. Grid helpers.
  {
    const grid = { bpm: 120, firstBeat: 0.25 };
    check("nearestBeat", Math.abs(DA.nearestBeat(grid, 1.3) - 1.25) < 1e-9, String(DA.nearestBeat(grid, 1.3)));
    check("beatPhase", Math.abs(DA.beatPhase(grid, 0.5) - 0.5) < 1e-9, String(DA.beatPhase(grid, 0.5)));
    check("beatPhase before first beat", Math.abs(DA.beatPhase(grid, 0.0) - 0.5) < 1e-9, String(DA.beatPhase(grid, 0.0)));
  }

  // 9. The yield hook is awaited on long input (keeps the other deck's audio running).
  {
    let yields = 0;
    await DA.analyze([new Float32Array(SR * 30)], SR, { yieldFn: async () => { yields++; } });
    check("yields", yields >= 3, `yields=${yields}`);
  }

  if (failures.length) { console.error("\n" + failures.length + " failed:\n" + failures.join("\n")); process.exit(1); }
  console.log("\nall deck analysis checks passed");
})().catch((e) => { console.error(e); process.exit(2); });
