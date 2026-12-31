# Iron research log (consolidated, living document)

**If you are a Claude instance picking up work on `iron/` (tempo or key detection): read
this whole file before touching `iron/tempo.py`, `iron/dsp.py`, `iron/beats.py`, or
`iron/api.py`.** It replaces `docs/ANVIL_IRON_STATUS.md` (2026-08-20 snapshot),
`docs/IRON_HANDOVER_2026-08-24.md` (same-day, earlier session), and `docs/iron/RESEARCH.md`
(a third, independently-started log — folded in at §7) as the single up-to-date research
record — all three are kept for archaeology but are superseded by this file. Add your own
findings to this file (append, don't delete — see "How to add to this doc" at the bottom)
rather than starting a new dated handover doc; that's exactly the fragmentation this file
exists to stop. Multiple same-day sessions have independently produced real, non-
overlapping findings on the same code before any of them knew about the others — that gap
is what this file is for. `CLAUDE.md` points here; if you find yet another stray research
doc that isn't listed above, fold it in the same way rather than leaving a fourth copy.

**Repo location: work in `~/FableGear`.** If you're in a `.claude/worktrees/...` path or a
`Downloads/FableGear-main` copy, that's a separate clone — none of this history is there.

---

## 0. Why Iron and Anvil exist at all

`iron/` (tempo + key detection) and `anvil/` (audio-file tag I/O) are clean-room, in-house
replacements for functionality the app currently gets from **essentia** (AGPL-3.0 /
commercial dual-licensed), **librosa**'s tempo fallback, and **mutagen** (GPL-2.0) — all
copyleft licenses that are a real risk for a for-sale, closed-source app. Both packages are
independent implementations of published, non-proprietary methods (see each module's
docstring for citations), not ports of any dependency's internals.

**Superseded 2026-10-10 / 2026-10-14:** this paragraph is the original 2026-08 state. Iron
and Anvil have since been wired in (§16-§17), essentia was removed in v1.2.0 (§29), and
`waveform_generator.py` still uses librosa. Work on `iron/`/`anvil/` now DOES affect the
shipping app. The original text follows for history.

*Original:* neither package was wired into the live app; every caller still used
mutagen/essentia/librosa.

---

## 1. Current status (callouts dated up to 2026-12-31; body text from 2026-08-27)

> **2026-12-31 (Anvil concurrent writes):** two writers on one file no longer drop each other's tags:
> a per-file hold, a changed-source check before the rename, and a retry. See §33.
> **2026-12-31 (Quench keeps tags; real-library run):** Quench lost tags on 5 of 5 real files it
> rewrote (the whole ID3 chunk on WAV, Serato cue and grid frames on MP3/AIFF). It now has ffmpeg write
> audio only and carries the original's metadata over byte for byte (`anvil/carry.py`). The same run
> put Iron's tempo at 11 of 11 on house/techno and 0 of 6 on drum and bass against Rekordbox. See §34.

> **2026-12-31 (Anvil Ogg, tool review):** an Anvil tag write on Ogg no longer re-pages audio: header
> pages are rebuilt, audio pages are copied as they stand. The old re-paging stamped moved pages with
> the wrong granule position and ffmpeg decoded 1,024 frames short. A review of all three tools found
> more, none fixed yet: Quench wipes tags on WAV and drops Serato frames on MP3, and Iron's BPM is
> 0.05-0.35 off on perfect click tracks. See §32.

> **2026-10-20 (key net, USB export, Quench → DB):** key detection is now a small tonic-equivariant net
> fitted on 29,291 Rekordbox-analysed tracks: **61.6% -> 63.4% exact on 3,000 untouched tracks**
> (146 fixed / 94 broken, McNemar p = 0.001), chosen by a rule declared before the untouched set was
> scored; the previous linear model stays as `detect_key_linear`. Tempo is unchanged; a fresh 3,000-track
> hold-out gives 83.0% exact / 92.4% within 4% (no regression; matches SS21's whole library). §26.3 is
> resolved: FableGear writes the DeviceSQL `export.pdb` CDJ-3000 firmware 3.2x reads, plus OneLibrary and
> matching ANLZ, from `export-onelibrary` and the Record Room export (deck test still pending). Quench's
> loudness now persists to `fg_loudness`. See §31.

> **2026-10-14 (key window, later):** the key is now read from the WHOLE track (up to 10 min) instead of the
> tempo body window, with weights refitted on whole-track chroma: **60.8% -> 62.2% exact** on 1,998
> untouched tracks (120 fixed, 92 broken, p = 0.063, so borderline alone), and +1.8 points out-of-fold on
> 5,295 training tracks (p = 7e-5). Costs about 0.3 s per track. Octave-aware views, time-segment views and a
> nonlinear scorer added at most about one point and were not shipped. See SS28.
>
> **2026-10-14 (key model):** key detection is now a multi-view learned model (`iron.key.detect_key`),
> **60.4% exact vs 55.3%** for the SS18 profile detector on an untouched 998-track Rekordbox-analysed set
> (fixes 111, breaks 60, McNemar p = 0.0001); +3.9 points on a second 999-track set and +3.0 / +2.7 on
> rb200 / mixed150. Confidence is now a probability. The SS18 detector stays as `detect_key_profile`.
> Reference is Rekordbox's analysis, not human truth. See SS27, and note SS27.5 contests part of SS23.2.
>
> **2026-10-14 (v1.2.0 wiring):** essentia is removed from the app entirely (code, health
> probe, optional requirement). The old normaliser is now the third in-house tool, **Quench**
> (`quench/`), and Forge runs Iron, Anvil and Quench together, each skipping what the file
> already carries; Quench's default mode is Passive from PR #217 (it was Off before). librosa
> and mutagen remain as logged fallbacks for BPM/key and tags, but librosa is also still used
> for waveform decoding and the USB first-beat estimate, and mutagen is still the general
> metadata reader (§29.2). No detector output changed. See §29.
>
> **2026-10-13 (Record Room integration):** Iron (analyse) and Anvil (tag write) are now
> Record Room track actions, persisting to the FableGear DB. USB export still does not carry
> key/BPM to Pioneer hardware: a decision is pending (§26.3).
>
> **2026-10-09 update -- read §16 first.** On branch `iron-unified` the tempo detector is the
> `iron-tempo-rebuild` design (multi-onset + tempo prior): **91.3% MIREX / 80.5% exact** on a
> stratified real set (anvil-line Iron: 72.5% / 55.7% on the same tracks), so the tempo
> history in §2-§15 below describes the replaced algorithm. Beat-grid output got its first
> real-music validation and two real fixes (§16.2). Key detection (28-33% exact) is now the
> weakest output. Iron-as-primary-BPM wiring arrived with the merge and still needs user
> sign-off (§16.1).
>
> **2026-10-10:** FableGear now runs on Iron (BPM + key) and Anvil (tags) -- signed off.
> Beat 1 is found by counting back from the first real kick: downbeat_offset 54% within
> 25 ms / 75.5% within 50 ms of Rekordbox (was 13% / 22.5%). See §17.
>
> **2026-10-10 (candidate discriminator):** choosing among Iron's own octave/compound-meter candidates
> from audio evidence gave no held-out gain (n=600 hold, 11 breaks / 0 fixes for the dev-selected rule).
> Iron's detector is unchanged. See §22 before trying this family again.
>
> **2026-10-10 (BPM mismatch pass):** the 87.8% within-4% BPM figure on the 2,000-track
> DB run is real but is NOT an accuracy measure of Iron: the 4% window is ~5 BPM at 125,
> the ground-truth tags cluster on 30 values, and Iron matched none of the 225 disagreements
> in a way that points at an Iron octave bug. See §19 before quoting any BPM accuracy.
>
> **2026-10-10 (later):** Key detection rebuilt -- whitened 36-bin chroma, tuning
> correction, harmonic summation, profiles learned from the owner's library: **62.5% / 49.3%
> exact** on rb200 / mixed150 (was 28.5% / 33.3%; production librosa path on the same sets:
> 45.5% / 32.7%); with the owner-approved minor bias, 65.0% / 56.7%. Iron key now beats the
> librosa fallback. See §18.
>
> **2026-10-10 (key audit):** no key change shipped. The 2,000-track run's 19% "agreement" is
> against file-tag keys (none Rekordbox-analysed) and partly a harness normalisation bug; the
> shipped detector reproduces exactly on rb200 (65.0%) and mixed150 (56.7%). Four candidate
> fixes (discriminative profiles, tonal-frame selection, per-frame normalisation, segment
> voting) did not beat it on held-out sets. See §23.

**Anvil**: functionally complete. ID3v2.3/2.4 (MP3/WAV/AIFF), Vorbis comments (FLAC/OGG),
and MP4/M4A ilst tags all implemented, tested against real files, and cross-validated
against mutagen for read/write round-trips. Not a currently active area of research —
`docs/ANVIL_IRON_STATUS.md` has the implementation detail if you need it.

> **2026-10-10 (benchmark):** a repeatable Iron / Essentia / Rekordbox harness is in
> `scripts/benchmark_key_bpm_vs_rekordbox.py`. First baseline on the same 50 full tracks: BPM
> Iron 100% exact vs Essentia 96%, both 100% MIREX; key Iron 64% vs Essentia 54%. Small n, and
> Rekordbox is the reference, so it is not an independent truth. See §25 before quoting these.

**Iron tempo**: three independent accuracy problems have been found across sessions, on
different real-music samples. Read all three — they are not the same bug, and a fix for one
is not guaranteed to fix another:

1. **The 2:3 compound-meter ("disco cluster") problem** — §2 below. **LARGELY ADDRESSED as
   of 2026-08-28 (§12, confirmed at scale in §13.1)**: §2.4's long-open `energy_flux` fix is
   merged and is now `detect_tempo`'s PRIMARY onset feature. Validated at 400-track scale:
   **60.7% → 74.5% MIREX (+13.8 points)**, with 2:3 errors falling from 13.1% to 7.8% of all
   wrong answers and the Disco bucket reaching 91.7%. Largest single accuracy gain in this
   log. (The n=40 "90%" figure in §12 was optimistic — 74.5% is the real-scale number.)
2. **The half-time bias problem** — §3 below. §3's own "next step" list is now **superseded
   by §8**: multiband scoring and a cyclic-tempogram octave correction (two of that list's
   candidate directions) have since been implemented and validated; a third candidate
   (DP transition-penalty variance) was tried and reverted for a new, distinct reason — see
   §8.2-§8.4. The specific list in §3 is kept for history but should not be read as current.
3. **A large-scale (996-track), genre-diverse, non-Rekordbox-sourced benchmark** — §8.1/§8.6
   — surfaces real, still-largely-unexplained error (43.7% of wrong answers don't fit any
   clean octave/compound-meter ratio at all). This is the current largest open problem, not
   covered by any fix above.

**Open question, still not tested**: does the §2.4 `energy_flux` onset feature swap
interact with (help, hurt, or duplicate) §8's multiband scoring and cyclic tempogram? Nobody
has tried combining or comparing them yet — see §8.7.

**A candidate technique for the §2 disco-cluster problem that still hasn't been tried**: the
kick-onset-interval ("four-on-the-floor") gate from §7.2 — still not ported.

**Iron key**: no longer purely an unaddressed gap — see §8.5. A CQT-based chroma
(`iron.dsp.chroma_cqt`) is now in production use in `iron/key.py`, validated at real,
meaningful improvement (see §8.5 for numbers). The segment-wise/window gaps flagged in §7.4
remain unaddressed.

**Both `iron/tempo.py`'s default search range (`bpm_min`/`bpm_max`) and `_GENRE_BANDS`
changed this session** — see §8.6 for what changed and the validated real-world impact.

**A concurrent same-day session (§9) stratified-benchmarked the same 996-track-class real
data by BPM band, genre, and track length** — the direct answer to "does it work outside
house" is now known: **DnB/dubstep were never actually the weak spot** (§9.3 — a benchmark-
harness bug, §9.2, made them look that way; corrected, 140-180 BPM is the *best*-performing
range in the whole benchmark). The real, still-unaddressed genre-conditional gap is the slow
end, <100 BPM (§9.3, consistent with §3). **Before trusting any future run of
`scripts/benchmark_iron_genre_diverse.py`, check its printed `bpm range=[...]` header is
`[60.0, 180.0]`** (pass `--bpm-min 60 --bpm-max 180` explicitly) — the script's own CLI
defaults don't inherit `iron.tempo`'s tuned default and silently reproduce pre-§8.6 behavior
otherwise (§9.2).

**§11: the best result found in ANY experiment this whole day is a "tiered" architecture —
cheap single grab first, escalate to a 3-window consensus only when confidence is low —
82.5% MIREX on a 40-track (20 house + 20 disco) test, beating every single-window,
naive-multi-window, and stacked-technique variant tried. It is NOT wired into `iron/
tempo.py`'s production pipeline** — still a diagnostic script (`scripts/
experiment_four_techniques.py` / `experiment_stack_order.py`), not a merged change.
Porting it into production, and fixing `detect_tempo`'s confidence metric (shown in §11.4 to
be poorly calibrated once any stage moves the answer to a different octave — a real,
confirmed blocker on stacking further gains) are the two clearest next steps. A third
attempt at cross-period onset-alignment scoring (`dsp.grid_alignment_score`) failed for a
third, structurally distinct reason — see §11.6 before trying a fourth variant of that idea.

---

## 2. The 2:3 compound-meter ("disco cluster") problem

### 2.1 What it is

On a 130-track real Rekordbox-verified set (75-160 BPM range, `bpm_min=75, bpm_max=160`
passed to `detect_tempo`), Iron's baseline accuracy was:

| | exact (±0.6 BPM) | within 1% | MIREX (±4%) |
|---|---|---|---|
| Iron (spectral_flux, current production) | 69.2% | 70.8% | 70.8% |
| essentia (live, same sample) | 93.1% | 96.9% | 98.5% |
| librosa (live, same sample) | 18.5% | 43.8% | 89.2% |

(Key detection, same sample: Iron 18.5% exact match vs Rekordbox, librosa 24.6% — a
separate, still-open, still-unaddressed gap. Not investigated further this session.)

Of Iron's disagreements, ~29 tracks (concentrated in disco/soul/nu-disco edit-pack
material — "Audiowhores" edits, "That's Not An Edit" comps, "Word Of Mouth" white labels)
shared a specific, consistent pattern: Iron's answer was almost exactly **2/3 of the true
tempo** (ratio ≈ 0.665-0.668), not a clean octave (0.5x/2x) error. This is a genuine
metrical ambiguity, not a bug: these tracks' rhythm section genuinely supports both a
"fast" 3-feel reading and a "slow" 2-feel reading of the same pulse train (a real compound-
meter/hemiola pattern common in disco/soul), and Iron's autocorrelation-plus-harmonic-sum
scoring (see `iron/tempo.py`'s module docstring) has no mechanism to prefer one over the
other — both readings share overlapping harmonic content.

### 2.2 What was tried and failed (all reverted, all documented in code — do not re-attempt
blind, read the cited docstring first for exactly why each failed)

1. **Compound-meter harmonic-credit weighting** — adding a term to `_harmonic_score` in
   `iron/tempo.py` giving asymmetric credit for 1.5x-related lags. Reverted: didn't flip the
   target case (both candidates share too much overlapping harmonic content for an
   across-the-board weight to separate them) and broke an existing synthetic regression
   test. See the docstring on `_harmonic_score` in `iron/tempo.py`.
2. **DP beat-tracking cross-period comparison** — using `dsp.track_beats`'s path score to
   compare candidate periods directly. Reverted: a real, confirmed bias toward faster
   periods (more beat slots in a path = more chances at favorable alignment, independent of
   whether the period is musically real) that survived both raw and baseline-corrected
   normalization, and broke several already-correct synthetic cases in a full sweep. See
   the docstring on `dsp.track_beats`. `track_beats` itself is still used, but only as a
   validated single-period phase-locking primitive (and now also by `iron/beats.py`'s
   downbeat/meter detection, §4) — never for cross-period comparison.
3. **Gemini's low-band gate** (external AI proposal, first round) — tested directly against
   real data, did not hold up. Not committed; not documented further since it's a dead end,
   not a partial win.

### 2.3 What was tried and kept (real, validated, conservative, currently in production)

- **Genre-band padding + full-range rival scan** (Pass 2 in `detect_tempo`) — fixed the
  original octave-halving bug this investigation started from. Validated at scale, held up
  through everything since.
- **Breakdown-duration bar-fit** (Pass 4 in `detect_tempo`, using
  `dsp.find_breakdown_duration`) — a narrow, strictly-gated structural-convention check
  (breakdown/bridge length should land near a conventional bar count — 8/16/32 — for the
  true tempo). Fixes at least one concrete real case, deliberately conservative (one-sided
  tight/loose gate, not "whichever is closer"), doesn't move the aggregate number much on
  its own. See the long Pass 4 comment in `iron/tempo.py` for the exact gating logic and
  why a naive comparison was rejected.
- **Body-window decoding** (`iron/api.py`'s `_pick_body_window` — analyze roughly 1/3
  through to 90% of the track, not a fixed window from 0:00) — built so Pass 4 would have a
  real mid-track breakdown to find. Unplanned bonus: nearly doubled key-detection accuracy
  too (10.0% → 18.5%) despite no change to key-detection logic, presumably because the
  track body is more harmonically representative than an intro.
- **Long-baseline tempo stability check** (`iron.analyze(..., verify_stability=True)`,
  `iron/api.py::_check_stability`) — projects the found BPM forward to where beats
  32/64/128/256/512 should fall and re-derives tempo from scratch there. Not a fix for the
  disco-cluster problem (empirically tested: window-stability showed <0.5 BPM variance
  across whole tracks in the cluster, ruling out "it's actually a mid-track tempo change" as
  the explanation) — its real value is telling a DJ-mix/live-recording file apart from an
  ordinary track, validated on a real 1-hour DJ mix that genuinely changes tempo partway
  through.

### 2.4 The energy_flux finding (2026-08-24, same day as this doc — NOT YET MERGED)

External AI review (see §2.5) converged on citing Zapata, Davies & Gómez (2014) — the
actual published mechanism behind essentia's `RhythmExtractor2013(multifeature)` — as a
blueprint: essentia doesn't pick a single onset-detection feature, it runs ~5 independent
ones (complex spectral difference, energy flux, mel-band spectral flux, beat-emphasis,
modified-information-gain spectral flux) and selects by cross-feature beat-sequence
agreement, not by a single global periodicity ranking.

As a diagnostic (not yet a production change), two of those independent features were
implemented and tested — see `scripts/experiment_energy_flux_onset.py` for the exact code:

- **`energy_flux`**: broadband RMS-energy novelty, no per-bin log compression — coarser,
  magnitude-only, structurally different from `dsp.onset_envelope`'s log-magnitude spectral
  flux.
- **`complex_domain_flux`**: complex-domain onset detection (Duxbury/Bello) — predicts each
  STFT bin's next value from constant-magnitude + constant-phase-increment, scores the
  deviation. Sensitive to phase discontinuities spectral flux ignores entirely.

**Step 1 — pairwise diagnostic** (does the feature favor the correct answer over the known-
wrong rival, on the specific ambiguous lag pair, using the existing `_harmonic_score`):

| | disco cluster (n=29) | control, already-correct (n=25) |
|---|---|---|
| spectral_flux (current) | 21% correct | 76% correct |
| **energy_flux** | **93% correct** | **96% correct** |
| complex_domain | 69% correct | 92% correct |

**Step 2 — full pipeline swap**: `dsp.onset_envelope` monkeypatched to `energy_flux`,
every existing pass in `detect_tempo` (harmonic-sum, genre-band, breakdown bar-fit) run
completely unchanged on top of it, across the full 130-track real set:

| | exact | within 1% | MIREX |
|---|---|---|---|
| spectral_flux (current) | 69.2% | 70.8% | 70.8% |
| **energy_flux swap** | **77.7%** | **86.9%** | **88.5%** |

Net change: **31 tracks fixed, 8 regressed** (net +23 correct, 90→113 of 130 under MIREX
tolerance). The 8 regressions cluster in "That's Not An Edit" and "Word Of Mouth" material
— not yet root-caused.

**This is real and validated, but not merged.** `energy_flux` isn't just "differently
biased" the way a genuine multi-feature-*agreement* mechanism would predict — it's outright
more accurate than spectral_flux on both groups, which is a bigger and different claim than
what was being tested for. Two ways to proceed, neither attempted yet:

1. **Straight swap** — replace `dsp.onset_envelope` with `energy_flux` in `iron/tempo.py`,
   accept the 8 regressions for the net +23 gain. Simple, but doesn't investigate whether
   the 8 regressions have a fixable cause first.
2. **Real multi-feature arbitration** — keep spectral_flux as the primary signal, add
   energy_flux as an independent second vote, only override on disagreement + margin
   (closer to the actual Zapata/essentia mechanism, and to how Pass 4 is already gated in
   this codebase). More work, needs its own validation pass, but might recover the 8
   regressions that a straight swap accepts as a cost.

Either way, before merging: (a) look at the 8 regression tracks specifically to understand
why energy_flux fails them, (b) re-run the full synthetic suite
(`tests/test_iron_tempo.py`, `tests/test_iron_dsp.py`) to make sure nothing there breaks,
(c) run `scripts/experiment_energy_flux_onset.py --feature energy_flux` against the §3
150-track genre-diverse sample too, since that sample's failure mode (half-time bias) might
or might not be the same underlying issue.

### 2.5 External AI collaboration

Multiple rounds of proposals from Gemini, Perplexity, and ChatGPT ("Caelum") were solicited
and evaluated against real data rather than accepted on faith — a brief was drafted
instructing them to ground proposals in real failure data and cite published research only
(no invented techniques), with a mandatory falsifiable validation plan attached to any
suggestion. First-round proposals (including Gemini's low-band gate, §2.2) failed direct
validation. Second-round responses from all three independently converged on the same
citation (Zapata, Davies & Gómez 2014) and the same recommended experiment
(multi-feature agreement) — which is what §2.4 above actually tested, with a genuinely
positive real result. If soliciting further external help: the pattern that worked was
"here is the real failure data, here is what we've already tried and why it failed, propose
something citable and falsifiable" — not an open-ended "how would you fix this."

---

## 3. The half-time bias problem

Found on a **different, genre-diverse, unconstrained-BPM-range 150-track sample** (jazz
standards, acoustic rock, disco, funk, hip-hop mixed with house/techno — not the disco-
cluster-heavy, BPM-constrained sample in §2), drawn live from the same
`~/Library/Pioneer/rekordbox/master.db`:

| | Iron | essentia (live, same sample) | librosa (historical, 12,687 tracks) |
|---|---|---|---|
| exact (±0.6 BPM) | 42.0% | 83.0% | 13.4% |
| within 1% | 48.0% | 88.4% | 36.8% |
| MIREX (±4%) | 50.0% | 92.5% | 90.7% |

The striking number: **Iron's MIREX (50.0%) is far below librosa's historical MIREX
(90.7%)** — with n=150 that gap is far outside sampling noise, and needed explaining.

**Wrong hypothesis, tested and disproven**: genre-band correction (tuned around DJ/EDM
tempo clusters) actively hurting on this more genre-diverse library. An ablation
(`scripts/ablate_genre_bands.py` — same 150-track sample, `detect_tempo` run twice per
track, once normally and once with `tempo._in_genre_band` monkeypatched to always return
`True`) showed the opposite:

| | band ON (current) | band OFF |
|---|---|---|
| exact | 42.0% | 21.3% |
| within 1% | 48.0% | 23.3% |
| MIREX | 50.0% | 24.7% |

Disabling genre-band correction **roughly halves every metric** (42 tracks fixed, only 4
broken by having it on — 10.5:1 net positive). **Genre-band correction is load-bearing, not
the problem — do not remove or weaken it without a fresh ablation showing net-negative on
whatever's actually broken.**

**Actual root cause**: Iron's raw Pass-1 pick (before any correction) systematically lands
at **~0.5x the true tempo** on real music outside the 7 hand-picked genre bands (mostly
slower soul/jazz/funk). Genre-band correction fixes a lot of these by coincidence — doubling
a raw half-time miss back into a defined band — but only for tracks whose true tempo falls
inside one of the bands. Mechanism: in `_harmonic_score`, a half-time candidate's lag sits
at exactly half the true tempo's lag, so the true tempo's own strong autocorrelation peak
looks like the half-time candidate's "2nd harmonic" and lends it undeserved credit — real
music's richer harmonic content (bass, snare, offbeat elements) exposes this far more than
the synthetic kick+hi-hat test fixtures do.

Also surfaced: a rare secondary bug where Pass 2's octave correction changes `chosen_lag`
before Pass 4 (breakdown bar-fit) runs, and Pass 4 then lands somewhere worse than it would
have on the original lag pick. Affects 4 of 150 tracks in this sample (`Turquoise Hexagon
Sun`, `No Clue`, `Pansit Acid`, `Rennie Foster - FREE EDITS` — see
`scripts/ablate_genre_bands.py`'s per-track output for exact numbers). Not urgent given the
10.5:1 overall ratio, but a real Pass 2 → Pass 4 interaction worth a look eventually.

**Next step, not yet attempted** (two candidates, not mutually exclusive — and now a third,
per §2.4's open question):

1. Strengthen the half-time penalty in `_harmonic_score` directly — needs a term
   distinguishing "this candidate's multiples are real periodicities of its own pulse
   train" from "this candidate's 2nd harmonic happens to be a different, stronger
   fundamental."
2. A continuous log-Gaussian tempo prior (not box-shaped like genre bands) biasing against
   implausibly slow picks when a faster candidate scores comparably — could catch true
   tempos falling between/outside the current 7 bands (this sample has plenty: jazz
   ballads, slower funk/soul).
3. **Test whether §2.4's energy_flux swap also fixes this** — same underlying mechanism
   (log-magnitude spectral flux's harmonic-credit-leakage) could plausibly be at fault for
   both the half-time bias here and the 2:3 ambiguity in §2, but this has NOT been tested on
   this sample yet. Do this first — it's nearly free (the script already exists) and might
   make (1)/(2) unnecessary or at least sharpen what's left to fix.

**Before/after any change to Pass 1/2, run**:
```bash
pytest tests/test_iron_tempo.py tests/test_iron_dsp.py tests/test_iron_beats.py -v
```
(the synthetic BPM sweep + documented 190 BPM xfail must stay green), then re-run
`scripts/ablate_genre_bands.py` and `scripts/live_compare_iron_essentia.py` on the same
`--seed 42` sample to measure real impact before declaring victory.

---

## 4. Beat-grid / meter detection (`iron/beats.py`)

Built and committed (`755bf5d`): `downbeat_offset` (beat-grid anchor) and `time_signature`
(4/4 vs 3/4) detection, opt-in via `iron.analyze(want=(..., "downbeat_offset"))`. Built on
`dsp.track_beats` (validated phase-locking primitive, §2.2) plus a new `dsp.band_energy`
(kick-band accent feature, `_KICK_BAND_FMAX = 120.0` Hz in `iron/api.py`).

Two real bugs found and fixed during development (not just tuning):
- `track_beats`'s DP penalty is scale-dependent and was "double-timing" (locking onto both
  kicks and the hi-hats between them) when fed `onset_envelope`'s raw units — fixed by
  normalizing to unit scale before tracking.
- Sampling the kick-band accent feature at the phase-locked frame missed the actual
  transient — broadband flux peaks ~150-200ms *after* a percussive transient's true attack
  (an STFT-windowing artifact for transients spanning several hops), landing in the decay
  tail instead. Fixed with `_accent_strength`'s backward local-max search.

**Validated on synthetic fixtures only** (`tests/test_iron_beats.py`, a BPM sweep) — **not
yet validated against real music.** Do not claim real-music accuracy for this feature
without running `scripts/benchmark_iron_beats.py` against real ground truth first (see
`beat_this` note below).

**License research done alongside this** (8 external tempo/beat-tracking projects reviewed
for technique + license against Iron): `madmom`'s pretrained RNN/DBN models are
**CC-BY-NC-SA — a hard commercial blocker**, same problem class as essentia's AGPL, ruled
out entirely. `beat_this` (CPJKU) has MIT code AND MIT published weights — the cleanest
license found — but is used **only as an offline validation oracle, never a runtime
dependency** (user's explicit call). `scripts/benchmark_iron_beats.py` implements this
(needs `pip install beat-this`, dev-only, not in any requirements file). Two techniques were
read from published methods and clean-room reimplemented (never copied): BTT's
(Beat-and-Tempo-Tracking, Krzyzaniak) cumulative beat-strength tracking, and
loop-tempo-estimator's tatum-hypothesis idea (scoring small-integer groupings by onset
alignment) — neither has been built into `iron/` yet, flagged as available technique if
needed.

A 15,000+-track USB drive (`Passport`, containing Rekordbox's binary `USBANLZ` beat-grid
export — genuine CDJ-grade ground truth, materially better than the `beat_this`-oracle
approach) was not mounting as of the session that investigated this. If it's available now:
`pyrekordbox` (already a dependency) has ANLZ-parsing support — check its `anlz` module —
and the five paths flagged as worth checking were `/Volumes/Passport/PIONEER/Master/share/
PIONEER/USBANLZ`, `/Volumes/Passport/.Spotlight-V100`, `/Volumes/Passport/DJMT_PIONEER`,
`/Volumes/Passport/FableGear Archive/Reports`, `/Volumes/Passport/
FableGearToolAudit_20260504_140402` (the last two may contain reusable prior audit
findings).

---

## 5. Things NOT to re-litigate

- essentia as a runtime dependency or fallback (§29, 2026-10-14). It is AGPL-3.0 on a
  for-sale app, Iron measured better than it on Rekordbox ground truth (§25), and its wheel
  coverage meant most installs never had it. Removed in v1.2.0; `requirements_optional.txt`
  says why it must not come back. Benchmark scripts may still import it for comparison runs.
- Genre-band correction is net-positive on real, genre-diverse data (10.5:1, §3). Don't
  remove or weaken it without a fresh ablation showing net-negative on whatever's actually
  broken.
- Compound-meter harmonic-credit weighting, DP cross-period comparison using
  `dsp.track_beats`' raw/normalized *score* for octave disambiguation, and Gemini's low-band
  gate (§2.2) are all tested, failed, and reverted — don't re-attempt any of them unchanged;
  read the cited docstring for exactly why each one failed before trying a variant.
- DP transition-*penalty-variance* (not the same thing as the score comparison above — see
  §8.4) was also tried, for octave disambiguation, and reverted: broke 9/12 synthetic
  regression cases by flipping to exactly half-tempo. Root cause is specific to
  `dsp.track_beats`' search window scaling with the candidate period — a wrong, slower
  candidate's wider window lets the tracker silently phase-lock onto the true, faster
  rhythm's own spacing while still being scored against the wrong target period, producing
  deceptively *low* variance. `dsp.track_beats_with_penalty_variance` itself is fine and
  still used for its original, narrower purpose (self-consistency of a path at an
  already-known-correct period) — just not for this cross-period comparison, at least not as
  tried. See the long comment in `iron/tempo.py` where this pass used to live.
- `dsp.interleave_gap_ratio` (§13.3) — a FOURTH cross-period attempt, and the one that
  finally implemented §11.6's own suggested "penalize the gaps" mechanism. It works cleanly
  on synthetic fixtures (0.06-0.19 vs 0.75-0.91 separation) and **collapses on real audio**
  (fixes 3 of 30 real failures), because real music has offbeat content everywhere so the
  in-between slots are never empty. **Four structurally different versions of "compare
  candidate periods by onset-position alignment" have now failed. Don't try a fifth without
  a mechanism outside that family — and validate on REAL audio, since synthetic fixtures
  demonstrably cannot falsify this class of idea.**
- Removing the cyclic-tempogram pass (§13.2) — a small-sample ablation said it was a free
  win (+12.5% slow, +2.5% control at n=152); the full 400-track benchmark said it costs
  **5.7 points MIREX** (68.8% vs 74.5%). Reverted. Never accept a pass-ablation result from
  a convenience subset without confirming on the full stratified benchmark.
- Per-bucket slices of `benchmark_iron_genre_diverse.py` output are NOT safe to reason from
  without deduplicating and spot-checking tags (§13.4): 13% of that sample is redundant
  copies, and the `<85` BPM bucket in particular contains a 5x-duplicated Chicago house
  track mis-tagged at 83 BPM that Iron detects correctly and is scored as failing.
- `dsp.grid_alignment_score` (§11.6) — a THIRD cross-period comparison attempt, designed
  specifically to dodge the two failure modes above (no adaptive search window, median not
  sum), and it still failed, for a third and different reason: a half-tempo candidate's
  sparser grid positions are a strict subset of the true period's own, so it can score equal
  to or (confirmed on a real fixture) *higher* than the true period. The primitive itself is
  correct and kept for other uses; don't use it for T vs T/2 vs 2T disambiguation. All three
  attempts at "does this candidate's predicted positions line up with onset energy" have now
  failed — don't try a fourth variant of that same idea without a genuinely different
  mechanism (e.g. explicitly penalizing gaps a sparser candidate leaves unexplained).
- Naive multi-window combining (plain majority vote, average-everything fallback) measurably
  underperforms the best single window (§11.2) — the specific bugs (order-dependent tie
  handling, meaningless octave-blended averages) are fixed by confidence-weighted clustering
  with a highest-confidence fallback, not by more windows alone.
- Stacking log_gaussian + genre_prior + tiered sequentially, in any of its 6 orderings,
  underperforms running tiered alone (§11.4) — 75.0% vs 82.5% on the same 40 tracks, even
  after fixing the chain to genuinely share information (informed-tiered still didn't
  recover the loss). Root cause is `detect_tempo`'s confidence metric being miscalibrated
  once an earlier stage moves the answer to a different octave, not the stacking mechanics —
  don't re-attempt stacking without fixing confidence calibration first.
- `beat_this` stays offline/dev-only — explicit user choice over adding it as a runtime
  dependency.
- `madmom` is out — CC-BY-NC-SA models, incompatible with a for-sale app.
- `iron/beats.py`'s `time_signature`/`downbeat_offset` output is validated on synthetic
  fixtures only. Don't claim real-music accuracy for it without running
  `scripts/benchmark_iron_beats.py` (or real ANLZ ground truth) first.
- Beat-grid timing tests must assert *timing* (within an analysis frame), not just "within
  half a beat" -- that looser tolerance is how a 70 ms latency and a 100% off-beat lock both
  shipped (§16.2). Don't loosen `test_detect_beat_grid_downbeat_is_on_time_not_just_near_a_beat`.
- For tempo/beat ground truth, a freshly imported Rekordbox library (current `FolderPath`s)
  plus its ANLZ `PQTZ` grids beats filename-matching against a stale `master.db` -- read a
  snapshot copy (db + `-wal` + `-shm`), never the live file while Rekordbox is running (§16).
- ~~Neither Iron nor Anvil is wired into the live app~~ -- superseded 2026-10-10: the user
  signed off and `audio_processor.process_file` now runs on Iron + Anvil (§17.3).
  `waveform_generator.py` still uses librosa.
- DnB/dubstep (140-180 BPM) is not a real weak spot — §9.3 showed the opposite (140-180 is the
  *best*-performing BPM range once the benchmark harness's range bug, §9.2, is corrected).
  Don't re-investigate a DnB-specific fix off a benchmark run's raw numbers without first
  checking that run used `--bpm-min 60 --bpm-max 180` explicitly (§9.2's gotcha).
- Judging BPM by a ±4% tolerance on the 2,000-track DB run (§19): that window is ~5 BPM at
  125 and the tags are 30 distinct values. Report ±1% and exact too, and check against
  Rekordbox's own BPM before calling any change a win or a loss.
- Kick-isolated inter-onset-interval tempo (§7.2's idea) was tried twice against real
  syncopated-genre tracks — global threshold, then an adaptive local-mean threshold — and
  both underperformed Iron's existing whole-track answer badly (§15: 20% vs Iron's 45%),
  with the SAME specific bogus BPM value appearing across unrelated tracks both times. That
  rules out the peak-picker as the cause. Don't try a third peak-picker variant without
  first validating `dsp.onset_envelope_multiband`'s kick band directly against a real
  continuous-bassline track — the problem is suspected to be upstream of peak-picking.
- Choosing among Iron's own octave/compound-meter candidates from audio evidence (kick ACF, kick
  or snare grid strength, backbeat ratio) with a dev-tuned switch rule (§22, 2026-10-10). No rule
  beat Iron on dev, and the dev-selected rule breaks 11 held-out tracks Iron gets right and fixes
  none. Single-feature argmax is far worse than Iron (44-48% vs 93.8% within 4%). Don't re-run this
  family on these features; a new attempt needs a different mechanism, tested on held-out Rekordbox
  labels and the owner's ear checks.
- **Key: a discriminatively trained profile model (24-candidate conditional logit over the
  §18 chroma) — §23.2.** Train-CV rose (55.9% vs 54.1%), held-out did not (rb200 64.0% vs
  65.0%, mixed150 50.7% vs 56.7%): it over-predicts minor (97-99%). Don't retry without a
  prior that matches the test library.
- **Key: frame-level tweaks to the §18 chroma — §23.3.** Dropping the quieter half of frames
  adds fifth errors (rb200 56.5%, mixed150 48.7%). Unit-normalising per-frame chroma and a
  4-segment majority vote are within noise or worse on both sets. Don't re-attempt these as
  stated.
- **Key: judging the 2,000-track run's "19% exact" as a detector accuracy — §23.1.** It is
  measured against file-tag keys, none Rekordbox-analysed, with a Camelot/letter-name
  comparison bug. Re-measure before drawing any conclusion.

- **Key: single-view tweaks to the SS18 detector -- SS27.3.** Whitening-variant swaps (envelope width,
  threshold, compression), a bass-band chroma blended into the score, k sub-profiles per mode, and a
  bass-energy tie-break between fifth-related candidates were all run with the choice made by
  training-set CV; none of the CV-selected configurations beat the shipped detector on held-out data.
  The bass pitch class names the reference tonic only 33-39% of the time (full detector 54-65%).
- **Key: CONTESTED -- SS23.2 rejected "a discriminatively trained profile model"; SS27.4-27.5 show the
  multi-view version of it works.** Both are true: the single-view model reproduces SS23.2's pattern
  (SS27.4 sensitivity B), the four-view model is ahead on every held-out set. Do not cite SS23.2 alone
  as a reason not to train key weights; do not use a single view.

- **Key: octave-band chroma views, first/second-half and thirds chroma views, and a nonlinear
  (24-hidden-unit, rotation-equivariant) scorer -- SS28.2.** All CV-selected on 2,795-5,295 tracks: octave
  and segment views add 0-0.6 points (inside noise); the net adds about 1 point for about 1.3k parameters
  per copy, and 0.2 on the untouched set. Not shipped; a *beat-aligned* segment version is untested.
- **Key: reading only the tempo body window -- SS28.3.** The whole track agrees with Rekordbox 1.8 points
  more often out-of-fold (5,295 tracks, p = 7e-5). SS10's "no gain from whole-track decoding" was about
  tempo; do not carry it over to key.

- **Key: SS28.2's "the nonlinear net is about one point, not worth shipping" -- superseded by SS31.3.**
  That was true at 2,795-5,295 training tracks; at 29,291 the net is +1.7 on an untouched 3,000 (p = 0.001)
  and shipped. Conversely, do not expect more data to lift the *linear* form: refitted on the same 29k it
  gained 0.4 (not significant).
- **Key: half-track chroma views (SS28.2, re-tested at 17-29k in SS31.3).** Still no gain for either family.
- **Tempo: SS20.9's backbeat-ratio doubling rule.** Not re-run in SS31.4 because SS22 already rejected that
  feature family on held-out data; a new attempt needs the SS19.9 convention decision and ear labels
  (`~/FableGearTestbed/results/tempo_earcheck.json` holds 91 candidates).
- **USB export: "Rekordbox writes only a partial export.pdb (57 of 413 tracks)".** A pre-fix reader
  artifact; the untouched export holds all 413 (dev/docs/devicesql_export_writer.md §6.1).
---

## 6. Tools available for continuing this work

- `scripts/experiment_energy_flux_onset.py [--feature energy_flux|complex_domain|
  spectral_flux]` — §2.4's diagnostic; swaps the onset feature and runs the real
  end-to-end `detect_tempo` pipeline against a Rekordbox ground-truth JSON.
- `scripts/live_compare_iron_essentia.py --sample N --seed S` — Iron vs essentia, live,
  same sample, same ground truth, drawn fresh from `master.db`.
- `scripts/ablate_genre_bands.py --sample N --seed S` — genre-band on/off ablation with
  per-track ratio-bucket diagnostics (`~0.5x`, `~2x`, etc.) and a HELPED/HURT/neutral
  breakdown. Reusable for testing any future Pass 1/2 change, not just genre bands.
- `scripts/benchmark_key_bpm_vs_rekordbox.py --manifest ... --engines iron,essentia` — §25: the
  repeatable Iron / Essentia / Rekordbox BPM + key harness (manifest format in its docstring).
- `scripts/benchmark_iron_tempo.py` — the original, simpler Iron-only benchmark against
  Rekordbox ground truth.
- `scripts/benchmark_iron_beats.py` — beat-grid/downbeat validation against `beat_this` as
  ground truth (needs `pip install beat-this`).
- `anvil_iron_test_tracks/` (gitignored, real audio + real Rekordbox-diffed ground truth,
  local to this machine only) — the 130-track disco/soul set behind §2's numbers, plus
  `rekordbox_fresh_comparison.json` (per-track iron/essentia/librosa results) and
  `rekordbox_fresh_ground_truth.json` (the ground-truth input every script above expects at
  its default `--ground-truth` path). Not reproducible from a fresh clone — rebuild by
  diffing a Rekordbox `master.db` snapshot before/after analyzing a fresh batch of tracks in
  Rekordbox itself (see git history around commit `9376103` for the exact before/after
  diffing approach used the first time).
- `scripts/benchmark_iron_key.py --rekordbox-db PATH [--sample N] [--seed S]` — Iron's key
  detector vs. Rekordbox `KeyName` ground truth, live A/B against the pre-CQT linear-chroma
  path in the same run (monkeypatches `key.dsp.chroma_cqt` to `key.dsp.chroma`), so library
  drift between separate runs can't confound the comparison. §8.5.
- `scripts/benchmark_iron_genre_diverse.py --root PATH [--count N] [--scan-limit N]
  [--bpm-min X] [--bpm-max Y] [--workers N] [--out results.jsonl]` — genre-diverse tempo +
  key benchmark that reads ground truth straight from each file's own embedded tags (Anvil
  for bpm/key, mutagen for genre), not from any Rekordbox database. **Use this, not a
  Rekordbox DB, whenever a database's `FolderPath` records might be stale relative to the
  actual files on disk** — see §8.1 for why this exists and what it found. Round-robin
  samples across genre buckets so no single dominant genre crowds out a fixed-size sample;
  folder-level scan parallelism with an early stop (`--scan-limit`, default `count * 6`)
  rather than walking an entire library; per-track analysis has an overall timeout
  (`--out` writes results incrementally, so a run that times out or gets killed doesn't lose
  completed work). §8's 996-track before/after numbers came from this script.

- `scripts/experiments/key_lab_extract.py` / `key_lab.py` / `key_lab_exp.py` / `key_lab_logit.py` /
  `key_lab_live.py` -- the SS27 key lab: cache bin-resolved spectra once, then run chroma / profile /
  model experiments offline (seconds), and check the production detectors on the same audio. Usage in
  each file's docstring; reproduce blocks in SS27.9 and SS28.8 (`key_lab_extract.py --window whole`).

All `--seed`-taking scripts default to `--seed 42` for reproducibility, except
`scripts/experiments/key_lab_extract.py` (SS27), which defaults to `--seed 20261014`: that is the seed that
produced the published SS27 manifests (`rbfresh`, `train2`, `confirm`), so changing it draws different tracks.

---

## 7. Folding in `docs/iron/RESEARCH.md` (2026-08-25)

A third research doc, `docs/iron/RESEARCH.md`, was started independently of this file and
never merged in — `CLAUDE.md` had an unresolved merge conflict pointing different sessions
at different docs (this file vs. `docs/iron/RESEARCH.md`), which is exactly the
fragmentation this file exists to prevent. `CLAUDE.md` is fixed to point here only. The rest
of this section folds in `docs/iron/RESEARCH.md`'s findings that aren't captured anywhere
above; the file itself is left in place for archaeology, per this doc's own convention for
superseded docs.

### 7.1 — Analysis-window bug: already landed, no further action needed

`docs/iron/RESEARCH.md` documented a real bug — `audio_processor.py`'s librosa/key decode
path (`_load_audio_ffmpeg`) anchored its `ANALYSIS_DURATION`-second window at 0:00,
disproportionately analyzing a track's beatless/sparse intro instead of a representative
slice, while essentia's `MonoLoader` reads the whole file with no such cap. **Confirmed
landed on this branch**: `audio_processor.py` has `_analysis_window_start()`, which centers
the window in the track (falling back to 0.0 for tracks shorter than the window), and
`_load_audio_ffmpeg` calls it. No open work item here — noted only so nobody re-diagnoses
or re-fixes it.

### 7.2 — TypeScript Iron prototype review: what's ported, what isn't

A separate session reviewed a TypeScript prototype of Iron's tempo detection (built by
another tool, "Grok", as a browser-based lab — not part of this repo) and verified its
5-pass pipeline by running its own test suite and instrumenting it directly against its
synthetic fixtures (not just reading the code). Cross-checking against the current
`iron/tempo.py` on this branch:

- **Genre-band octave correction** and **breakdown-duration bar-fit** (the prototype's
  passes 2 and 3) are **already implemented** in `iron/tempo.py` (`_GENRE_BANDS`,
  `_in_genre_band`, the breakdown-duration bar-fit logic) — apparently arrived at
  independently, since neither `iron/tempo.py` nor its docstrings reference the prototype.
  Consistent with this file's own §1 note that genre-band correction is validated
  net-positive (10.5:1, §3).
- **The kick-onset-interval ("four-on-the-floor") gate** (the prototype's pass 5) is **not
  yet ported**. It isolates a kick envelope via a time-domain ~120 Hz lowpass + energy flux
  (deliberately not STFT bins — a clave hit's high-frequency content leaks into low STFT
  bins but doesn't survive a real lowpass), takes inter-onset-intervals between kick peaks,
  and only trusts the result when gated (CV < 0.12, ≥8 peaks, 0.8–1.2 "kicks per beat").
  It switches the tempo pick only when gated AND either a 2:3 rivalry with the broadband
  pick, or the two picks disagree by >4%. This targets the same disco/soul 2:3
  clave-vs-kick failure mode as this file's §2 "disco cluster" problem, from a different
  angle (isolating the kick in the time domain rather than changing the onset-envelope
  feature) — a candidate worth testing alongside, or instead of, the §2.4 energy_flux fix,
  not yet attempted here.
- **A documented gotcha for whoever ports the kick-IOI gate**: `kicksPerBeat` looks like a
  literal per-beat kick count from its name, but algebraically reduces to
  `(lastPeak − firstPeak) / windowLength`, a "peak coverage" ratio — it only works because
  the `bpm` in its denominator is the *post-octave-fold* value, so it's actually
  `peakCoverage / 2^k` where `2^k` is however many octave-doublings the fold applied. This
  was mis-diagnosed as a bug and then corrected in the same session after empirical
  verification against the prototype's own fixtures (disco/house cases give ~0.96–0.96,
  hip-hop/waltz correctly give ~0.44/~0.21, well outside the [0.8, 1.2] gate). If you port
  this gate, verify it the same way — instrument it against real fixtures — rather than
  trusting a paper derivation, per the lesson learned here.
- Two lower-priority implementation notes from that review, unaddressed either way: the
  prototype's kick lowpass is a gentle 1-pole IIR (6 dB/octave) rather than a steeper
  filter, and a bounds check in its breakdown pass only tests one side of the range. Neither
  was verified against real audio either way.

### 7.3 — Not independently validated against real ground truth

The TypeScript prototype review above verified internal consistency (its own tests pass,
its own fixtures behave as expected) — it does **not** constitute validation against the
12,687-track Rekordbox ground truth in §1, and neither does the analysis-window fix in
§7.1. Don't cite either as accuracy evidence; use the benchmark scripts in §6 for that.

### 7.4 — Open gap: key detection has no segment-wise handling

Unlike tempo, `iron/key.py` has had no dedicated research session. Two gaps flagged by the
prototype review, both still true as of this fold-in (checked against current
`iron/key.py`, which has no segment/window logic of its own — it consumes whatever chroma
`iron.dsp.chroma()` hands it):

- Key detection shares `audio_processor.py`'s decode path with the tempo fallback, so it
  inherits whatever windowing behavior that path has (see §7.1 — this specific inheritance
  is now less bad post-fix, since the window is centered rather than anchored at 0:00, but
  it's still one fixed window rather than anything key-detection-specific).
  `iron.dsp.chroma()` itself has no window-selection logic — it takes whatever audio it's
  given.
- Chroma is averaged over the entire analysis window with no segment-wise handling, so a
  track that modulates key mid-song gets a single blended, likely-wrong answer. Nobody has
  scoped how common this is in a real DJ library or what a fix would look like.

Neither gap has an owner or a next step beyond "worth investigating" — flagged here so it
isn't lost, not because a fix is in progress.

---

## 8. Multiband/cyclic-tempogram tempo scoring, CQT key chroma, BPM range widening (2026-08-27)

All work below happened in one session, on `~/FableGear`'s `anvil` branch, working tree
uncommitted as of this writing (check `git log`/`git status` for current state — don't
assume this landed in a commit just because it's written up here).

### 8.1 New ground-truth methodology: read tags directly, don't trust a Rekordbox DB's FolderPath

`/Volumes/Passport/PIONEER/Master/master.db`'s `DjmdContent.FolderPath` records point at a
`/Volumes/Passport/DJMT_Library/...` folder structure that **does not exist on this drive**.
The drive's real ~1.2TB of music lives at `/Volumes/Passport/DATABASE/...`, organized
differently (different folder layout, different filenames — no `Artist: Title.mp3` colon
convention, no per-letter subfolders). This is why a naive "does this FolderPath exist"
check found only 63 of 23,505 valid-BPM `master.db` rows (and only 1,066 of 63,114 total
rows) — not because the files are missing, but because the database's own path records are
stale relative to how the drive is laid out now. **If you hit a suspiciously low
existing-file count against this (or any) Rekordbox DB, check for this before concluding the
files are gone** — `find <drive> -iname "<a known artist name>"` a few levels deep is a
fast sanity check.

The fix used here: sidestep Rekordbox entirely. `scripts/benchmark_iron_genre_diverse.py`
(§6) reads ground-truth `bpm`/`initial_key` straight from each file's own embedded tags via
`anvil.read_fields()`, and genre via `mutagen`'s easy-tags API (`TCON`/genre; `anvil`'s own
`TrackFields` has no genre field, so this is the one place `mutagen` is used directly in this
session's work — read-only, benchmarking-only, not a runtime dependency change). This is
strictly more robust for any future large-scale validation: it works regardless of which DJ
software's database is current, or whether one even exists for a given folder.

**Caveat, not resolved**: embedded ID3 BPM tags are a different, less-audited ground-truth
source than Rekordbox's own analyzed BPM — some fraction may be stale, rounded, or wrong at
the source (pre-tagged by whoever assembled a given corner of the library, not necessarily
Rekordbox-verified). The 996-track exact-match number in §8.6 (14.9%) is notably lower than
every prior Rekordbox-sourced sample in this doc (18.5%-69.2% depending on sample) — some of
that gap is plausibly Iron performing worse on a broader, more genuinely diverse sample, but
some could be ground-truth noise from this new source. Not disentangled. Whoever investigates
further should spot-check a sample of disagreements by ear before trusting the exact-match
number as a precise measurement, though the *within-1%*/*MIREX*/wrong-rate numbers (looser
tolerances) are far more robust to a few degrees of ground-truth rounding noise and are the
more trustworthy part of §8.6's before/after comparison.

### 8.2 Multiband onset scoring (Klapuri 2003) — validated, kept

`iron.dsp.onset_envelope_multiband()`: independent log-magnitude spectral flux computed per
frequency band (kick/sub-bass, bass, mid, high — see the function's own docstring for exact
Hz ranges), rather than one summed broadband signal. `iron.tempo._combined_score()` folds
each band's own harmonic-sum score in alongside the existing broadband one
(`_MULTIBAND_WEIGHT = 0.5`), used throughout Pass 1 and Pass 2's candidate scoring. This is
the "genuinely independent second onset-detection feature" `_harmonic_score`'s own docstring
already flagged as the unsolved direction for the §2 disco-cluster problem — an
implementation of that direction, not a port of essentia's actual multifeature ensemble.

Confirmed genuinely active on real audio, not a no-op: flipped the raw Pass-1 winner on 3 of
63 tracks in a live check against Passport's `DATABASE/` sample. Net effect on final accuracy
is folded into the combined §8.6 before/after number, not measured in isolation.

### 8.3 Cyclic tempogram octave correction (Grosche & Müller) — validated, kept

`iron.dsp.cyclic_tempo_strength()`/`cyclic_tempo_class_lookup()`: pools a track's own
autocorrelation strength across every octave of a candidate's tempo class
(`log2(bpm) mod 1`) into one octave-invariant curve, independent of `_GENRE_BANDS`. Wired in
as a new Pass 2b in `detect_tempo`, gated the same conservative way as the rest of the
pipeline — a rival must pool decisively more tempo-class evidence (`_CYCLIC_MARGIN = 1.3`)
AND still carry a real share of the current pick's raw score (`_RIVAL_THRESHOLD`, same guard
Pass 2 uses) before it can override the current pick.

**Why this exists alongside `_GENRE_BANDS` rather than replacing it**: §3 already
established genre-band correction is net-positive load-bearing (10.5:1, don't remove per
§5). But §3 also documented its real gap — it only helps a track whose true tempo falls
inside one of the 7 hand-picked bands; everything else (slower soul/jazz/funk, mostly) "gets
no help and stays wrong." The cyclic tempogram is derived from the track's own signal, not
an external genre-tempo assumption, so it still has something to say about exactly those
tracks. Not independently ablated against §3's 150-track sample specifically — its
contribution, like §8.2's, is folded into §8.6's combined number.

### 8.4 DP transition-penalty-variance — tried and reverted, distinct new failure mode

Attempted as a further octave-disambiguation pass (a genuinely different comparison signal
than the raw/normalized DP *score* comparison §2.2 already documents as reverted — this used
the *variance* of per-step transition penalties along a phase-locked path, not its summed
score). Broke 9 of 12 synthetic regression cases in `tests/test_iron_tempo.py`, **all**
flipping to exactly half the true tempo. Root-caused, not a tuning-margin problem:
`dsp.track_beats`' search window scales with the *candidate* period
(`search = period * search_multiple`). At a wrong, doubled-period candidate, that window is
wide enough for the DP tracker to silently phase-lock onto the TRUE, faster rhythm's own
beat spacing while still being scored against the wrong (doubled) target period — producing
a uniformly-wrong-by-a-constant-ratio path, which is deceptively *self-consistent* (low
variance) precisely because it's consistent, not because it's correct. Measured on the 174
BPM synthetic fixture: variance 2.97 at the true tempo (genuine irregularity from competing
kick/hi-hat onsets) vs. 0.002 at the wrong half-time candidate.

Reverted — see the long comment in `iron/tempo.py` where this pass used to live, and §5.
`dsp.track_beats_with_penalty_variance` remains as a tested primitive for its original,
narrower purpose (self-consistency of a path at an already-known-correct period); it just
isn't valid for this specific cross-period comparison as attempted. A fix would need a
search window that doesn't scale with the (possibly wrong) candidate period — not attempted.

### 8.5 CQT-based chroma for key detection — validated, kept, first real accuracy number

`iron.dsp.chroma_cqt()`: a log-frequency-binned pseudo-CQT (large `n_fft=16384`, triangular
weight split across each FFT bin's 1-2 nearest semitone centers by log-frequency distance) —
not a literal per-bin variable-kernel direct CQT (Brown & Puckette 1992); see the function's
own docstring for why that distinction is deliberate (time resolution doesn't matter for a
whole-track-averaged chroma vector, so a single high-resolution STFT gets the same
frequency-resolution fix at a fraction of the cost a real per-bin kernel sweep would take).
Fixes a real, measurable defect in `dsp.chroma()`'s linear-Hz bins: at `n_fft=4096`/
`sr=22050`, FFT bin width (~5.4 Hz) is wider than a semitone's spacing at 55 Hz/A1 (~3.3 Hz),
so adjacent low bass semitones can share or straddle the same bin. `iron/key.py`'s
`detect_key()` now calls `chroma_cqt()` in place of `chroma()`; `dsp.chroma()` itself is
unchanged and still used by its own tests.

**First real accuracy number for `iron/key.py` against real ground truth** (previous numbers
in this doc, §2.1 and §7.4, were either unaddressed or from a different, smaller sample):
`scripts/benchmark_iron_key.py`, 300-track Rekordbox-sourced sample, live A/B in the same
run —

| | exact Camelot match |
|---|---|
| CQT chroma (current) | **31.3%** (n=300) |
| linear chroma (pre-CQT, live ablation) | 19.7% (n=300) |
| Iron pre-CQT, historical (§2.1, different 130-track sample) | 18.5% |
| librosa `chroma_cqt`, historical | 24.6% |

The live ablation's 19.7% lines up with the historical 18.5% closely enough to cross-validate
the A/B methodology itself. CQT chroma now beats even the old librosa reference number that
used to be the thing to catch up to. Still low in absolute terms — most tracks are still
wrong — and the §7.4 segment-wise/windowing gaps are completely unaddressed by this change;
it's a chroma-extraction fix, not a fix to `key.py`'s per-track handling.

### 8.6 BPM search range narrowed to 60-180 + new low-band genre coverage — validated

Two related, user-directed changes, both now live in `iron/tempo.py`/`iron/api.py` defaults
(check current source for exact values — this is a snapshot, not the source of truth):

- `detect_tempo`'s default `bpm_min`/`bpm_max` narrowed from (30.0, 300.0) to (60.0, 180.0)
  (mirrored in `iron/api.py`'s `_BPM_MIN`/`_BPM_MAX`).
- `_GENRE_BANDS` gained a new lowest band, `(60.0, 85.0)` (downtempo/slow hip-hop/R&B/soul
  ballads) — previously the lowest band started at 85.0, leaving genuinely no genre-band
  coverage at all below it.

**Validated with a real before/after on the same 996-track genre-diverse sample** (§8.1's
methodology, `scripts/benchmark_iron_genre_diverse.py --root /Volumes/Passport/DATABASE
--count 1000 --seed 42`, only `--bpm-min`/`--bpm-max` differing between runs):

| | exact | within-1% | MIREX | wrong (>4% off) |
|---|---|---|---|---|
| before (30-300, old bands) | 14.1% | 30.1% | 48.2% | 51.8% |
| after (60-180, new low band) | 14.9% | 33.7% | **60.7%** | **39.3%** |

A real, broad gain — MIREX +12.5 points, wrong-answer rate -12.5 points, held across nearly
every genre bucket with ≥10 tracks (e.g. Disco 45.0%→85.0% MIREX, R&B 48.0%→80.0%, Punk Rock
63.3%→83.3%, Alternative 52.4%→81.0% — full per-genre table in
`iron_1000_baseline.log`/`iron_1000_afterfix.log`, not committed to the repo, regenerate via
the command above if needed). Two small-n genre buckets (n≈11-18) dipped slightly — within
noise at that sample size, not a clear regression.

**Exact-match barely moved (14.1%→14.9%)** — this change mainly gets answers into the right
ballpark, not pinpoint-precise. Error-ratio breakdown of wrong answers shifted:

| | 2x | 0.667x | 1.5x | 0.5x | "other" (no clean ratio) |
|---|---|---|---|---|---|
| before | 22.9% | 14.0% | 7.8% | 5.6% | 44.2% |
| after | 16.1% | 9.0% | 10.2% | **11.5%** | 43.7% |

2x and 0.667x (compound-meter) errors both dropped as a share of remaining wrong answers.
**0.5x (half-time) errors rose, both as a share and in absolute count (29→45 of 996
tracks)** — a real, if modest, side effect, not chased further. Plausible mechanism, not
confirmed: narrowing to 60-180 (a 3x span, ~1.58 octaves) gives §8.3's cyclic tempogram less
than 2 full octaves of evidence to pool for tempo classes near the range's edges, weakening
its disambiguation there specifically. **"Other" (no clean octave/compound-meter ratio) is
unchanged at ~44% of wrong answers, still the single largest bucket** — these are the
genuinely hard, unexplained remaining cases; nothing in this session's work touched them.

### 8.7 Open question, unchanged from before this session: does `energy_flux` (§2.4) interact with §8.2/§8.3?

Nobody has tested this. §2.4's `energy_flux` onset feature (broadband RMS-energy novelty, no
log compression) and §8.2's multiband scoring (per-band log-magnitude flux) are structurally
different techniques both aimed at overlapping parts of the octave/compound-meter ambiguity
problem — they could compound, conflict, or be redundant. Whoever picks this up next should
run `scripts/experiment_energy_flux_onset.py` against this session's code (with §8's changes
already in place) before assuming either way, same as §1 already flagged before this session
started.

---

## 9. Stratified genre/BPM-band/length benchmarking, a benchmark-harness range gotcha, and a real DnB reversal (2026-08-27)

A separate same-day session from §8, working concurrently on the same branch (see §0's note
on multiple sessions — this one collided with §8's session mid-edit but composed cleanly;
check `git log`/`git status` before assuming either landed). Starting point: the user asked
for §8.6's before/after methodology to be extended so a random sample's genre/BPM composition
can't hide a genre-conditional weak spot — "a random sample that lands mostly house tells you
nothing about whether DnB/trap actually works, which is exactly the population the old
hardcoded fold range got wrong."

**This is the same methodology `docs/iron/RESEARCH.md` §7 already specified** (a plan
written by an earlier, sandboxed session with no real audio access, on the then-separate
`iron/testing-theory` branch, merged into `anvil` after the fact — see that section's own
2026-08-27 update note). Two things that plan called for were NOT carried out here and
remain genuinely open: **per-stratum wall-clock timing**, and a per-stratum **"found
nothing" (undetected) rate** — `_tempo_accuracy()`/`_key_accuracy()` silently drop `None`
results from their denominator rather than reporting how often that happens per bucket.
Whoever picks this up next should add both rather than re-deriving them from scratch — the
stratification/bucketing infrastructure below already has everything needed to slot them
in. The plan also scoped this as extending `benchmark_iron_tempo.py`/`benchmark_iron_beats.py`
directly rather than a new script; §9.1 below explains why that wasn't followed (a real,
undiscoverable-without-real-hardware Rekordbox path-staleness problem, not a rejection of
the scoping).

### 9.1 Stratified sampling + two error breakdowns, added to `scripts/benchmark_iron_genre_diverse.py`

`_stratified_sample()` replaces the old genre-only round robin with three nested levels —
BPM bucket (outer), genre (middle), track-length bucket (inner), each round-robinned via a
new generic `_round_robin()` helper — so a thin BPM population (DnB, hardcore) can't get
crowded out by a dominant one (house) the way flat random or genre-only sampling can. Verified
offline before running against real audio: a synthetic 500-house/15-DnB/10-trap pool produced
a 60-track sample containing *all 15* DnB and *all 10* trap tracks, not a proportional (and
much smaller) share.

Two new breakdown functions answer "what kind of wrong" instead of just "wrong or not":
`_tempo_error_breakdown()` classifies each MIREX-wrong estimate by its ratio to the true BPM
(half-time, double-time, 2:3, 3:2, or "genuinely wrong" — no clean ratio), and
`_key_error_breakdown()` classifies each wrong key by Camelot relationship to the true key
(relative major/minor — same number, other letter; adjacent perfect-fifth neighbor — same
letter, number ±1; or random). Both new BPM/length buckets and both breakdowns are reported
per-run, not just in aggregate, matching §8.6's own "genre-conditional, not one forced
aggregate yes/no" instruction.

### 9.2 A benchmark-harness gotcha: `--bpm-min`/`--bpm-max` don't inherit `iron.tempo`'s new tuned default

`scripts/benchmark_iron_genre_diverse.py`'s own CLI flags default to `30.0`/`300.0` —
unrelated to `iron.tempo.detect_tempo`'s default, which §8.6 narrowed to `60.0`/`180.0` this
same day. A run without `--bpm-min 60 --bpm-max 180` passed explicitly silently reproduces
the OLD, pre-§8.6 search behavior, not current production behavior. **A first 500-track run
made exactly this mistake** (below) — its `bpm range=[30.0, 300.0]` header is the tell to
watch for in any future run's output before trusting its numbers as representative of the
current tuned system. Worth fixing (default the script's own flags to match, or at least warn
when they diverge from `iron.tempo`'s default) but not done here — flagging instead so nobody
re-loses this hour figuring it out again.

**A concrete symptom this caused**, found while auditing individual tracks: three otherwise
unrelated real tracks (a Coldplay track, a Lifesavas hip-hop track, and three near-duplicate
copies of an "Africanism All Stars" a cappella file) all independently detected the exact same
**287.11 BPM** — a value only reachable at all when the search range extends toward 300. Not
root-caused further (didn't chase why 287.11 specifically is an apparent attractor at the wide
range's upper edge — worth a look if the wide range is ever a real use case again), but
excluding it entirely by using the tuned 60-180 default made every instance of it disappear
(§9.3's `--bpm-min 60 --bpm-max 180` re-run below has zero of them).

### 9.3 Same 500 tracks, wide range vs. tuned range — DnB was never the problem; the wide default was

Both runs used the **identical 500-track stratified sample** (`--replay-jsonl` on the first
run's `--out` JSONL, so this isolates just the BPM-range effect, same technique as §8.6):

| BPM bucket | n | wide (30-300) MIREX | tuned (60-180) MIREX | delta |
|---|---|---|---|---|
| <85 (downtempo/slow hip-hop) | 74 | 29.7% | 24.3% | **-5.4** |
| 85-100 (hip-hop/trap) | 74 | 39.2% | 40.5% | +1.3 |
| 100-118 (downtempo/halftime) | 73 | 49.3% | 57.5% | +8.2 |
| 118-130 (house) | 75 | 61.3% | 68.0% | +6.7 |
| 130-140 (techno) | 62 | 61.3% | 77.4% | +16.1 |
| 140-160 (dubstep/halftime DnB) | 75 | 54.7% | **82.7%** | **+28.0** |
| 160-180 (drum & bass) | 48 | 39.6% | **68.8%** | **+29.2** |
| 180+ (hardcore/gabber) | 19 | 47.4% | 47.4% | 0 |
| **Overall** | 500 | 48.0% | **58.6%** | +10.6 |

(Key accuracy: 40.6% in both runs, identical to 3 significant figures — expected, `--bpm-min`/
`--bpm-max` only affects tempo detection, and this is a useful sanity check that the replay
correctly reused ground truth.)

**The 160-180 (drum & bass) bucket's apparent weakness in the wide-range run (39.6%, the
worst-performing bucket, and the one that looked like it validated the user's original "does
DnB actually work" concern) was almost entirely a wide-search-range artifact, not a real
genre-specific weakness.** With the tuned range, 160-180 jumps +29.2 points to 68.8% — now
*better* than house (68.0%) — and 140-160 becomes the single best-performing bucket in the
whole benchmark at 82.7%. 180+ (hardcore) is unchanged because its ground-truth BPMs (185,
199, 215...) sit right at or past the tuned range's own ceiling — a known, accepted,
documented tradeoff (§8.6: "a track genuinely faster than 180 BPM can no longer be found at
all with these defaults... by construction"), not a new finding.

**What's real and NOT fixed by the range change**: the slow end. `<85` got slightly *worse*
(-5.4) and `85-100` barely moved (+1.3) — consistent with, and not contradicting, §3's
already-documented half-time bias problem, which specifically affects slower genres outside
the hand-picked bands. The tempo error breakdown shifted accordingly: "genuinely wrong" (no
clean octave ratio) dropped from 116→87 tracks (44.6%→42.0% of what's wrong) and 2:3
compound-meter roughly halved (34→17) — consistent with §9.2's artifact values no longer
being reachable — while 3:2 rose in share (11.9%→16.9%). **Conclusion for whoever reads this
next: don't chase a DnB-specific fix. The user's original stratification concern was correct
methodology and worth doing, but on this data it surfaced a benchmark-harness bug, not an
algorithmic gap — the real remaining genre-conditional gap is the slow end (<100 BPM), already
covered by §3.**

### 9.4 A separate, real ground-truth-quality problem in `DATABASE/`'s 160-180 BPM population

Independent of §9.2/§9.3: manually auditing individual wide-range-run failures in the 160-180
bucket found several whose *genre* tag (Soul, Oldies, R&B, Soundtrack) makes clear they are
not remotely drum & bass — e.g. a James Brown ballad tagged `215` BPM (Iron detected `104.16`,
almost exactly half), a Michael Jackson/Paul McCartney duet tagged `162` (Iron detected
`234.91`), Elvis' "An American Trilogy" tagged `172`. The pattern in several of these (Iron's
answer landing near exactly half the tag) is consistent with the *embedded tag itself* being
double the track's real tempo, not an Iron miss — this is a real BPM-tag-quality issue
specific to some corner of this library's non-Rekordbox tag data, separate from (and probably
compounding) §8.1's already-documented caveat about embedded-tag ground truth being less
audited than Rekordbox's own analysis. Also found in the same audit: a single Coldplay track
("A Rush of Blood to the Head") tagged `144` against a well-known real tempo of ~72 BPM (same
double-tag pattern), and one file with a **13-second duration** — clearly a corrupt/truncated
fragment, not a fair test case at all. Not systematically quantified (how much of the library
this affects, or whether it's confined to particular source folders) — flagged for whoever
wants a cleaner ground-truth signal from this specific drive next, not fixed here.

### 9.5 Two real bugs fixed in the benchmark harness itself (not `iron/`)

Both were `concurrent.futures.ProcessPoolExecutor.shutdown(wait=False, cancel_futures=True)`
calls in `scripts/benchmark_iron_genre_diverse.py` leaking multiprocessing semaphores at
process exit (`UserWarning: resource_tracker: There appear to be N leaked semaphore objects`),
which was also causing a nonzero exit code on fully successful runs with completely valid
output — confirmed by hand-reconstructing a 20-track run's full report from its own printed
numbers, which matched exactly, despite the run being reported as "failed."

- The analyze-phase pool (in `main()`): `wait=False` was unconditional, even though by the
  time that `finally` block runs on the normal-completion path every future is already
  done — there was nothing left to avoid waiting for. Fixed by tracking whether the
  known-stuck-worker `TimeoutError` path actually fired, and only using `wait=False` then;
  the far more common clean-completion path now uses `wait=True`, which returns immediately
  in that case while properly joining workers.
- The scan-phase pool (in `_scan_candidates()`): `wait=False` was leaking on nearly every real
  run, not just an edge case — `scan_limit` is reached (by design) long before the full
  10,000+-folder tree is scanned, so there were always genuinely-still-running orphaned
  workers left behind when the old all-at-once-submission loop broke out early. Fixed by
  submitting folders in small batches (`workers * 2` at a time) instead of all up front, so
  the loop only ever stops between batches, once the in-flight batch has actually finished —
  making a plain `wait=True` at the end always correct and fast, with no early-stop tradeoff
  lost.

Both fixes verified with a real end-to-end run returning exit code 0 with full, correct
output. Neither change affects `iron/`'s detection behavior — benchmark-tooling-only.

---

## 10. Whole-track decoding: tried, measured, reverted (2026-08-27)

§9's own body was decoded with §8's same-day whole-track-decode change in place (`iron.
analyze()` decoded the entire file instead of the ~90-240s "body window" described in
§8.6/earlier sections). That change is **reverted as of this section** — `iron/api.py` is
back to windowed decoding (`_pick_body_window`, `_BODY_START_FRACTION`/`_BODY_END_FRACTION`/
`_MAX_BODY_SECONDS`), and `iron/tempo.py`'s Pass 4 is back to its narrow `exclude_frac=0.03`
override, which only makes sense paired with pre-trimmed body-window audio (see that
override's own comment for why — it was switched to `find_breakdown_duration`'s 0.15
default alongside the whole-track change, and both had to revert together, not
independently).

**Why**: the §9.3 same-500-track wide-vs-tuned-range comparison was run on whole-track-
decoded audio. Compared against §8.6's windowed-decode 996-track number at the same tuned
60-180 range:

| | sample | decode | MIREX |
|---|---|---|---|
| §8.6 | 996 tracks | windowed (body) | 60.7% |
| §9.3 | 500 tracks | whole-track | 58.6% |

Different sample sets, so not a perfectly clean before/after, but close enough (within ~2
points on comparable-methodology samples) to read as **no measurable accuracy gain from
decoding the whole track** — full-track decoding was not confirmed to fix or worsen
anything relative to the windowed approach at the metric level. Against that null result,
the real, measured cost was substantial: single-track timing went from ~4.7s (windowed) to
~21.6s (whole-track) on the same file — roughly 4-5x, and scaling with each file's actual
length rather than a bounded cap, meaning the cost is far worse than 4-5x on a genuinely
long DJ-mix/compilation file. **Not a good trade** — reverted on that basis, not because
whole-track decoding was found to be wrong or broken.

**What this does NOT settle**: whether whole-track decoding helps on the SPECIFIC failure
modes it was originally motivated by (a real mid-track breakdown falling outside whatever
body window got picked — see §8.6's docstring rationale) even if it doesn't move the
aggregate MIREX number. Nobody has looked at whether the set of tracks that changed answer
between windowed and whole-track decoding is enriched for "breakdown was outside the body
window" cases specifically, versus just random noise. If revisited, that's the more targeted
question to ask rather than re-testing aggregate accuracy again blind.

`§9`'s stratified-sampling script improvements, error-pattern breakdowns, ground-truth-
quality findings (§9.4), and harness bug fixes (§9.5) are all independent of this revert and
remain as described — only the decode-window behavior itself reverted.

---

## 11. Fixed-window/multi-pass experiments, external AI consultation rounds 2-3, and a third failed cross-period comparison attempt (2026-08-27/28)

All work in this section is exploratory diagnostics (throwaway `scripts/experiment_*.py`
files, not production changes) run against real audio from `/Volumes/Passport/DATABASE`,
using the §8.1 tag-based ground-truth methodology throughout. Nothing in this section is
wired into `iron/tempo.py`'s actual `detect_tempo()` pipeline yet — see §11.6.

### 11.1 Fixed-window position/duration sensitivity

A single short (2-6s) window's start position matters far more than its duration, and the
effect is genuinely track-dependent, not a fixed universal rule:

- A single 6s grab at a fixed `start=45s` hit **73.8% MIREX on n=1975** (`scripts/
  experiment_fixed_window.py`) — the best single-window number found. But `start=120s` on
  the same methodology (different n=400 sample) only reached 53-58% MIREX — a large,
  real drop, not noise.
- A deep-dive on two "easy" tracks (a Chic disco classic, a steady house track) found
  **20/20 MIREX-correct at every one of 20 positions swept across the full track** — no
  weak zone at all for either. A deep-dive on Stevie Wonder's "Sir Duke" (real horn
  arrangement, a bridge/solo section) found **9/20**, with a clean split: front half
  (12-102s) 7/9 correct, back half (114-227s) 2/11 correct, including a confidently-wrong
  (`conf=1.00`) compound-meter miss. **Position sensitivity is real but track-structure-
  dependent** — a steady groove is robust everywhere; a live-arrangement track has a real
  danger zone wherever its structure gets complex (a solo, a bridge), which isn't a fixed
  time offset across tracks.
- Duration alone, holding position fixed: at a proportional `start=13.18%` (the median
  fraction that the historically-good 45s represented across the n=1975 population,
  computed directly from that run's actual per-track durations), 6s and 8s tied at
  **85% MIREX on n=20**, both clearly ahead of 4s (75%). Not yet re-tested at larger n.

### 11.2 Multi-window combining: naive fails, confidence-weighted-with-good-fallback works

- **Naive majority vote across 4 fixed grabs (45/90/180/240s) underperformed the best
  single position** (66.6% combined vs 71.8-72.5% for the two best individual positions,
  n=377-400). Root cause: numeric-tolerance clustering has no way to prefer the *correct*
  cluster in a common 2-vs-2 octave split (picks whichever cluster is found first, a coin
  flip), and the "nothing agrees" fallback averaged unrelated values into a meaningless
  blend.
- **Fixing both flaws** (confidence-WEIGHTED clustering, and falling back to the single
  highest-confidence grab instead of a blind average) genuinely worked: a 3-pass
  proportional-position (10%/35%/60%) combiner beat all three of its own individual passes
  (65.0% combined vs 58-60% each, n=100).

### 11.3 Four techniques tested individually (external AI consultation, round 2): tiered wins clearly, energy-window loses clearly

Tested individually (not stacked) on 20 house (homogeneous, `Corduroy Mavericks`) + 20 disco
(diverse artists, genuinely harder) tracks, `scripts/experiment_four_techniques.py`:

| technique | house MIREX | house time | disco MIREX | disco time |
|---|---|---|---|---|
| log_gaussian (smooth prior, generic center=120) | 70.0% | 0.34s | 70.0% | 0.26s |
| energy_window (scan for highest-onset-energy window) | 75.0% | **1.55s** | **60.0%** | **1.56s** |
| genre_prior (track's own genre tag as expected-center, gated) | 70.0% | 0.16s | 70.0% | 0.18s |
| **tiered** (cheap grab first, escalate to 3-window consensus only if low confidence) | **90.0%** | 0.21s | **75.0%** | 0.41s |

**tiered is the clear winner on both sets** — best accuracy, and fast because it only pays
for the expensive escalation when it needs to (escalated 2/20 house, 8/20 disco — sensible,
since disco is the harder set). **energy_window is a clear loser** — most expensive of the
four (4-7x the others) AND worst accuracy on disco. Scanning for the highest-RMS/onset-
energy window does not reliably find clean rhythmic content; it likely grabs loud-but-
confusing moments (a horn stab, a vocal ad-lib) rather than a genuinely periodic beat. Don't
pursue "smart window selection via loudness" further without a fundamentally different
energy/rhythm-density measure than raw onset-envelope sum.

### 11.4 Stacking log_gaussian + genre_prior + tiered: order doesn't matter, but stacking underperforms tiered alone

Chained sequentially (each stage takes the previous stage's (bpm, confidence) and may
override it — same architecture as `detect_tempo`'s own Pass 1→2→2b→4), all 6 possible
orderings of the 3 techniques were tested on the same 40 tracks (`scripts/
experiment_stack_order.py`):

**All 6 orderings produced the exact same accuracy: 30/40 (75.0%).** Order genuinely does
not matter for this specific implementation — all three techniques operate on the same
small octave-neighbor candidate set drawn from one shared autocorrelation, and converge to
the same final pick regardless of which one evaluates that set first.

**But stacking (any order) underperforms tiered running alone**: 75.0% (30/40) stacked vs.
**82.5% (33/40) for tiered solo**. Tried fixing this by making tiered's escalation
genuinely INFORMED (`scripts/experiment_informed_tiered.py`) — including the upstream
refined (bpm, confidence) as an actual vote in the 3-window consensus, instead of
discarding it and starting fresh. **This did not help** — still 75.0% (30/40), and slightly
slower (0.50s vs 0.31s mean). Root cause: `detect_tempo`'s existing confidence metric
(autocorrelation strength at the winning lag, relative to the signal's own peak) is not
well-calibrated once an earlier stage has already moved the answer to a different octave —
a wrong octave-neighbor can carry deceptively high confidence under this metric (octave-
related lags share harmonic content by construction), which lets a wrong answer either
skip tiered's escalation check entirely (false-positive "confident") or corrupt the
consensus vote with inflated weight. **Confidence calibration, not the stacking mechanism
itself, is the real blocker** — matches what all three external AI consultations
independently flagged (§11.5) before this was confirmed empirically.

**Conclusion for whoever picks this up next: tiered alone (82.5%, n=40) is the best result
found across all of today's experiments.** Don't re-attempt naive stacking of these three
specific techniques without first fixing confidence calibration.

### 11.5 External AI consultation, rounds 2-3, and cross-referencing against what's already tried

Gemini, Caelum ("ChatGPT"), and Grok were independently asked (a) whether file format
(MP3 vs AIFF) would help — all three agreed it would not (the error signature, median 1.9%/
mean 24.2%/"within 10%"≈"within 4%", is the textbook signature of octave/compound-meter
misinterpretation, not audio-quality degradation) — and (b) for algorithmic suggestions
given that diagnosis. All three converged heavily on: multi-window consensus (already built,
§11.2-§11.3), calibrated multi-factor confidence instead of peak-height-only (motivated
independently by all three, then confirmed as the real blocker by §11.4's empirical result),
harmonic/octave candidate-lattice expansion (already effectively what `_GENRE_BANDS`'/
cyclic-tempogram's octave-ratio scanning already does), and a rigid beat-grid/onset-
alignment check to discriminate between octave candidates (§11.6 — tried, failed).

None of the three had visibility into this project's own history or licensing constraints:
Gemini suggested integrating BeatNet/madmom, both already evaluated and rejected
(`docs/IRON_TEMPO_RESEARCH.md` — madmom's models are CC-BY-NC-SA, a hard commercial
blocker); all three suggestions to add DP-based beat-alignment scoring for octave
disambiguation re-derived an approach already tried and reverted twice in this exact
codebase before today (`dsp.track_beats`'s raw score, `track_beats_with_penalty_variance`)
— see §11.6 for the third attempt and why it also failed. **Lesson for future consultation:
external review is valuable for diagnosis and for surfacing techniques not yet tried, but
cross-reference every specific suggestion against this doc before implementing — multiple
independent AI systems converging on the same idea is not evidence that idea hasn't already
been tried and falsified here.**

### 11.6 `dsp.grid_alignment_score` — a third failed attempt at cross-period comparison, and why it's structurally different from the first two

Built specifically to dodge both documented failure modes of the two earlier attempts: a
RIGID (non-adaptive, no DP search window) fixed comb of predicted beat positions, scored by
the MEDIAN (not sum) of onset-envelope energy near each position — median has no length
bias (a candidate's score doesn't grow just because its grid has more positions), and a
fixed comb has no adaptive search window for a wrong candidate to exploit.

**Empirically falsified within minutes** by direct comparison on `test_iron_tempo.py`'s own
realistic fixture (kick + off-beat hi-hat + bar-level accent, 128 BPM): the half-tempo
candidate scored *higher* than the true period (11.96 vs 11.17) — this metric would
actively prefer the wrong answer, not merely fail to help. Confirmed the mechanism on a
bare (unaccented) pulse train too: true-period and half-tempo scored *identically* (20.67
vs 20.67), while double-tempo was correctly rejected (0.0).

**Root cause, structurally different from the first two failures**: a half-tempo
candidate's sparser grid positions are a strict SUBSET of the true period's own grid
positions on a regular pulse train — every predicted position for 2T is also a predicted
position for T. Neither of the two design choices that fixed the earlier attempts' failure
modes (no adaptive search, median not sum) addresses this — it's a different, more
fundamental problem: **"does the sparser candidate's grid land on real content" cannot by
construction disfavor a slower candidate, because its grid is never wrong about *where*
content is, only about *how much* of the real rhythmic structure it's missing.** A fix
would need to explicitly penalize the *gaps* a sparser candidate leaves unexplained
relative to a denser one, not just reward hits — not attempted here.

`dsp.grid_alignment_score` is kept as a tested primitive (correct for what it measures) but
explicitly NOT validated for octave/cross-period comparison — see its own docstring. It may
still have a legitimate narrower use (beat-grid confidence at an already-decided period,
the same validated-narrower-purpose spirit as `dsp.track_beats` itself) — not explored here.

**Updated tally of cross-period comparison attempts in this file, all reverted, all for
different reasons**: `dsp.track_beats`'s raw score (§2.2 — length bias), `dsp.
track_beats_with_penalty_variance` (§8.4 — adaptive search window let a wrong candidate
re-lock onto the true rhythm), `dsp.grid_alignment_score` (this section — sparser grid is a
strict positional subset of the denser one). **Don't attempt a fourth without a genuinely
different mechanism than "does this candidate's predicted positions line up with onset
energy" — all three variants of that idea have now failed.**

---

## 12. energy_flux merged as the PRIMARY onset feature — the largest single accuracy gain measured to date (2026-08-28)

**§2.4's `energy_flux` finding, open and unmerged since 2026-08-24, is now merged.** This is
the change §1 flagged as "the one piece of what essentia has that Iron has already proven it
can close, and just hasn't shipped."

### 12.1 What changed

`dsp.energy_flux()` is now a real `iron/dsp.py` primitive (ported from
`scripts/experiment_energy_flux_onset.py`, where it had only ever existed as a diagnostic
monkeypatch), with its own unit tests. `iron/tempo.py`'s `detect_tempo` now builds its
primary onset envelope from `dsp.energy_flux` instead of `dsp.onset_envelope`.

`dsp.onset_envelope` is unchanged and still used by `iron/beats.py` and by
`dsp.onset_envelope_multiband` (which computes its own per-band spectral flux internally).
**Multiband deliberately stays SPECTRAL flux** — that keeps it a genuinely independent second
opinion on the primary energy-flux signal, rather than the same feature computed twice.

### 12.2 The additive-vs-swap finding — this is the important methodological result

`energy_flux` was **first** wired in as an ADDITIVE weighted vote (`_ENERGY_FLUX_WEIGHT`,
alongside broadband + multiband), on the reasoning that this session had repeatedly found
gated/combined evidence beating unconditional replacement (§11.4, §11.6, Pass 5's revert).

**That reasoning was wrong here, and the additive form measured as doing literally nothing:**

| energy_flux additive weight | single 2s grab | tiered |
|---|---|---|
| 0.0 (i.e. not merged at all) | 32/40 | 33/40 |
| 0.5 | 32/40 | 33/40 |
| 2.0 | 32/40 | 33/40 |

Identical at every weight — not one track changed. On the full body-window decode the same
sweep moved exactly one track (29→30/40) at weight ≥2.0.

**The full swap, by contrast, is the single largest accuracy gain measured in this entire
research log:**

| config (full body-window decode, production `detect_tempo`) | house (n=20) | disco (n=20) | ALL (n=40) |
|---|---|---|---|
| pre-merge (spectral_flux primary) | 75.0% | 70.0% | 29/40 (72.5%) |
| energy_flux as ADDITIVE vote (w=0.5) | 75.0% | 70.0% | 29/40 (72.5%) |
| **energy_flux as PRIMARY (merged)** | **85.0%** | **95.0%** | **36/40 (90.0%)** |

**+25 points on disco** — the exact 2:3 compound-meter material §2 documents as Iron's
hardest, long-standing failure mode. Independently consistent with §2.4's original 130-track
validation (70.8% → 88.5% MIREX on a full-pipeline swap).

**Lesson worth generalizing**: "gated/combined beats unconditional override" — genuinely
validated three times this session for *octave-flipping corrections* (Pass 5, stacking,
grid-alignment) — **does not transfer to choosing an input FEATURE.** A correction pass
overrides a decision the rest of the pipeline already reasoned about, so gating it is
protective. An onset feature is the evidence the pipeline reasons *from*; supplementing it
with a weighted vote just lets the weaker feature keep outvoting the better one, since both
are scored by the same downstream machinery. Don't soften this back into an additive term
without re-running that A/B.

### 12.3 One measured, documented precision tradeoff

The 90 BPM synthetic fixture regressed from within-2% to ~2.5% off (`92.29` vs `90`). It is
**not** an octave/compound-meter error and stays inside MIREX's 4% tolerance. Verified
non-systematic by sweeping the whole fixture set: every other tempo lands within 0.6% (most
under 0.4%), i.e. energy_flux is generally *more* precise, with this one outlier. Cause is
lag quantization specific to that tempo — at SR=22050/hop=512 (~43.07 fps), 90 BPM's true
period is 28.71 frames, almost exactly between integer lags 28 and 29, and energy_flux's
coarser (non-log-compressed) peak shape makes the sub-frame parabolic fit less able to
recover it than log-magnitude spectral flux was.

Handled by splitting 90 BPM out of the strict 2% sweep into its own explicitly-documented
3%-tolerance test (`test_detect_tempo_90bpm_known_quantization_outlier`) rather than widening
the whole sweep's tolerance, which would silently mask a real regression at any other tempo.

### 12.4 Still open

- **Larger-scale re-validation.** The n=40 result above is strong but small, and the two
  20-track sets are each somewhat artist-homogeneous (the house set is nearly all Corduroy
  Mavericks). A 400-track genre-diverse run was started; whoever picks this up should check
  `scripts/benchmark_iron_genre_diverse.py` numbers before treating 90% as a stable figure.
- **§8.7's question is now partly answered**: energy_flux does NOT merely duplicate §8.2's
  multiband scoring — it composes with it (multiband stays spectral, energy_flux is primary,
  and the combination measures at 90% where multiband-on-spectral alone measured 72.5%). Not
  yet ablated the other way (energy_flux primary WITHOUT multiband).
- Everything in §11 (tiered architecture, confidence miscalibration) is unaffected by this
  change and still open — §11's `tiered` experiments predate this merge and would need
  re-running on top of it to know whether its +1-track gain still holds.

---

## 13. energy_flux confirmed at scale; a pass ablation that was WRONG at small n; a fourth failed cross-period attempt; and real ground-truth contamination (2026-08-28)

### 13.1 §12's energy_flux merge holds up at 400-track scale

`scripts/benchmark_iron_genre_diverse.py --count 400 --bpm-min 60 --bpm-max 180`:

| | before energy_flux (§8.6, n=996) | **after (n=400)** |
|---|---|---|
| exact | 14.9% | **20.5%** |
| within-1% | 33.7% | **38.0%** |
| MIREX | 60.7% | **74.5%** |

**+13.8 points MIREX at real scale** — the n=40 90% figure in §12 was optimistic, but the
gain itself is large and real. Mechanism confirmed: 2:3 compound-meter errors fell from
13.1% of wrong answers (§9.3) to 7.8%, and the Disco genre bucket now scores 91.7% MIREX.

### 13.2 Per-pass ablation — and why its headline conclusion was WRONG

`scripts/experiment_ablate_slow_tempo.py` toggles each correction pass independently
(sharing one decode per track), scored on a SLOW set (true <85 BPM, n=32) and a CONTROL set
(true >=85, n=120):

| ablation | slow | control |
|---|---|---|
| production default | 12.5% | 67.5% |
| no Pass 5 (core-range tie-break) | 9.4% (-3.1) | 64.2% (-3.3) |
| no cyclic tempogram | 25.0% (+12.5) | 70.0% (+2.5) |
| no low-band special case | 34.4% (+21.9) | 54.2% (-13.3) |
| no genre band | 12.5% (0.0) | 67.5% (0.0) |

**The "remove the cyclic tempogram, it's a free win" conclusion this suggested is FALSE.**
Re-running the full 400-track genre-diverse benchmark with `_CYCLIC_MARGIN = inf` gave
**68.8% MIREX vs 74.5% with it — a 5.7-point LOSS.** Reverted; cyclic stays.

Why the ablation misled: its CONTROL set was just the first 120 rows of the JSONL, not a
representative or genre-stratified slice, and its SLOW set (n=32) is both tiny and heavily
contaminated (§13.4). **Methodological rule for this codebase, learned the hard way here:
never accept a pass-ablation result from a convenience subset — confirm any proposed
removal against the full stratified benchmark before touching production.**

What the ablation DID establish reliably:
- **Pass 5 (core-range tie-break) is net-positive** — ablating it hurts both populations
  (-3.1 slow, -3.3 control). The gated design from §11 works; leave it on.
- **Pass 2's genre-band rival search never fires on this population at all** (exactly 0.0
  delta on both sets) — the raw picks are already inside a band, so the search is skipped.
- **The low-band special case (`_in_low_band`) is a genuine tradeoff, not a free win**:
  +21.9% slow but -13.3% control. Removing it is not an option as-is; it would need a
  discriminator that can tell a genuine slow track from a half-time alias (§13.3 tried and
  failed to build one).

### 13.3 `dsp.interleave_gap_ratio` — a FOURTH failed cross-period attempt, and the first to fail only on real audio

§11.6 closed by naming the one mechanism the three prior failures all lacked: they only ever
REWARDED grid hits, so none could disfavor a slower candidate whose grid is a strict subset
of a faster one's. The unexplored fix was to **penalize the gaps** — look only at the
positions a faster candidate predicts that the slower one does NOT cover, and ask whether
anything is actually there.

Built as `dsp.interleave_gap_ratio` (mean onset energy at fast-only positions / mean at
shared positions). **On synthetic fixtures it works beautifully and exactly as designed:**

| fixture comparison | ratio | verdict |
|---|---|---|
| half-time vs TRUE (faster is real) | 0.75 - 0.91 | correct |
| TRUE vs 1.5x rival (slower is real) | 0.06 - 0.19 | correct |

A clean, wide separation — the discrimination the three earlier attempts could never achieve.

**On real audio it collapses: of the 30 wrong slow-track detections, it would correct only 3.**
Real music has offbeat content essentially everywhere (syncopation, hi-hats, bass movement,
vocal phrasing), so the "in-between" slots are never actually empty the way they are in a
sparse synthetic pulse train — measured ratios on real failures clustered around 0.8-1.3
where the synthetic equivalent scored 0.06-0.19.

**This is the fourth documented failure of cross-period onset-alignment comparison, and the
first that passes synthetic testing and fails only on real music** — a distinct and worth-
remembering failure mode from the previous three (all of which could be caught synthetically).
One known synthetic false positive was also observed (a 174 BPM fixture vs its 1.5x rival
scored 1.40, because the fixture's rigidly periodic offbeat hi-hat populates the 3:2 grid's
in-between slots). The primitive is kept, tested, and documented — it is NOT wired into
`detect_tempo` and should not be used for octave disambiguation.

**Standing guidance now stronger than §11.6's**: do not attempt a fifth variant of "compare
candidate periods by how their predicted positions line up with onset energy." Four
structurally different versions of that idea have now failed. Any future attempt needs a
mechanism outside that family entirely, and must be validated on REAL audio before being
believed — synthetic fixtures demonstrably cannot falsify this class of idea.

### 13.4 Real ground-truth contamination in the slow bucket — the "<85 BPM catastrophic failure" is partly not Iron's fault

The `<85` bucket's 12.5% MIREX looked like a severe algorithmic gap. Inspecting the actual
files shows it is substantially a DATA problem, compounding §9.4's already-documented
embedded-tag quality issues:

- **`Tyree - Acid Over` appears 5 times in the 32-track bucket, all tagged 83 BPM.** It is a
  famous 1988 Chicago ACID HOUSE record; its real tempo is ~125. Iron detected 124.6-126.2
  on every copy. **Iron is correct and the ground-truth tag is wrong** — those 5 rows are
  scored as failures.
- **DJ Funk "Gold (20th Anniversary)" tracks tagged 65-70 BPM** — ghetto house, genuinely
  ~130-160. Iron detected 130-188.
- More duplicates: `Happy Feet` x2, `72 to 79` x2.

**Quantified duplication across the whole 400-track sample**: 91 rows (22.8%) belong to a
duplicate group; 52 rows (13.0%) are redundant copies. Deduplicating by
(normalized-title, bpm) moves the headline only slightly — **74.5% -> 73.3% MIREX** — so the
overall benchmark number is sound. But a 32-track sub-bucket where one track supplies 5
copies is badly distorted, and **no conclusion should be drawn from a per-bucket slice of
this benchmark without deduplicating and spot-checking tags first.**

### 13.5 Still open

- The genuine slow-tempo gap, separated from the tag noise above, is still unquantified. A
  clean measurement needs a deduplicated, tag-audited slow-track set — which does not exist
  yet and is the prerequisite for any further work on `_in_low_band`.
- `tiered` (§11.3/§11.4) re-tested on top of energy_flux now scores **37/40 (92.5%) at
  ~0.96s/track vs the production full-body-window decode's 36/40 (90.0%) at ~3.55s** on the
  40-track set — better AND ~3.7x faster, with its gain over a single grab growing from +1
  track (pre-energy_flux) to +6. Still NOT ported into production; still needs validation at
  400-track scale before it should be.
- energy_flux is also **~7x cheaper** than the spectral flux it replaced (0.046s vs 0.339s
  per track); decode (ffmpeg, ~3.0s) now dominates total cost, and the multiband pass
  (0.366s) is the largest remaining compute term inside `detect_tempo`.

---

## 14. Live 3-way comparison (Iron/librosa/Rekordbox, essentia historical) at n=1000+200, and a numba segfault fixed (2026-08-29)

User-directed: run Iron, essentia, and librosa side by side on ~1000 real tracks sampled by
"grab the first folders you come across, skipping duplicates" (deliberately not stratified,
unlike §9), reporting timing/hangups/scale-degradation alongside accuracy. Extended
`scripts/live_compare_iron_essentia.py` (previously Iron-vs-essentia-BPM-only, random
sample, no timing aggregation) into a real 3-engine harness: natural-directory-order
sampling with dedup, per-engine SIGALRM wall-clock timeouts, a Rekordbox-stored-value bonus
column (via master.db cross-reference), and a `--format-stratified` mode for a guaranteed
N-per-extension comparison.

### 14.1 essentia could not be run live on this machine — confirmed unfixable, not just unset

Three independent install paths all failed: no pip wheel for macOS x86_64/Python 3.13, pip
source build fails (`IndexError` in essentia's own legacy `setup.py`, incompatible with
modern setuptools), and neither `conda-forge` nor essentia's own `mtg` conda channel has an
osx-64 build available at all. This is a real environment gap, not a "didn't try" gap — all
essentia numbers in this section are the pre-existing historical reference (§1,
`requirements_optional.txt`, 12,687-track corpus), not live results.

### 14.2 A real, reproducible segfault found and fixed: librosa's beat tracker + numba on this Python

`audio_processor._detect_bpm()` (librosa's `beat_track`) was **segfaulting on every real file
tested**, not raising a catchable exception — confirmed via `python -X faulthandler`, which
traced it to `numba/np/ufunc/gufunc.py` inside a JIT-compiled function called from
`librosa/beat.py`'s `__last_beat` (`numba 0.62.1` + `Python 3.13.2`). This means the librosa
*fallback path* this codebase actually depends on when essentia is unavailable was silently
broken in this venv before this session. `iron.dsp.chroma`-based key detection
(`_detect_key`) was unaffected (doesn't touch the crashing gufunc), so live librosa key
comparison was possible even before the fix.

Fixed by `pip install "numba==0.61.2"` (pulled `llvmlite==0.44.0`, `numpy==2.2.6` as
dependencies) — confirmed fixed on 3 different real files, and Iron's full synthetic test
suite re-run clean afterward (71 passed, 1 xfailed) to confirm the numpy downgrade didn't
regress Iron itself. **Whoever next sets up this venv from a clean `pip install -r
requirements.txt` should check whether `numba` still resolves to an incompatible version by
default** — this may need pinning in `requirements.txt` or `requirements_optional.txt`
rather than being a one-off fix, since it will silently recur for anyone who reinstalls.

A separate, secondary characteristic (not a bug): numba JIT-compiles on first call, so the
*first* track any given worker process handles pays a real ~8s one-time cost, dropping to
~0.5s for every track after in that same (reused) worker. Confirmed directly (same file,
timed twice in-process: 7.83s cold, then 0.53s warm on a different file same process).
Visible in §14.4's scale-degradation numbers as librosa getting *faster* over the run, not
slower — an artifact of warm-up amortizing, not genuine improvement with scale.

### 14.3 The headline numbers, and why librosa's are misleading

n=1000, embedded-tag ground truth, `bpm range=[60.0,180.0]` for Iron (its own tuned
default), librosa via the real production fallback path (`_load_audio_ffmpeg`'s 90s centered
window + `_detect_bpm(fix_octaves=True)`, exactly as production actually calls it):

| | Iron | librosa (live) | essentia (historical) |
|---|---|---|---|
| BPM exact (0.6) | 17.5% | 83.2% | 91.4% |
| BPM within 1% | 35.6% | 83.2% | 94.8% |
| BPM MIREX (4%) | 67.1% | 84.3% | 98.3% |
| Key exact (Camelot) | 32.5% | 62.2% | n/a (no essentia key path in this codebase) |
| avg wall-clock/track | 5.65s | 5.78s | (no live data) |
| errors / hangups | 0 / 0 | 0 / 0 | (no live data) |

**librosa's BPM numbers are a methodological artifact, not evidence it's suddenly better
than Iron.** `_detect_bpm(fix_octaves=True)`'s `_fold_octave` doesn't detect the correct
octave — it unconditionally folds the raw `beat_track` output into a hardcoded `[76,152)` by
repeated doubling/halving, regardless of whether that's musically correct. 90.8% of this
real library's embedded BPM tags already fall inside that exact range (unsurprising for a DJ
library), so the fold "succeeds" on most tracks by construction. Splitting the sample on
this exposes it directly:

| | n | Iron MIREX | librosa MIREX |
|---|---|---|---|
| true_bpm inside [76,152) | 908 | 69.4% | 90.4% |
| true_bpm outside [76,152) | 92 | **44.6%** | **23.9%** |

On the ~9% of tracks the fold structurally cannot rescue, Iron is nearly 2x more accurate.
That split is the fairer read of actual detection quality. Iron's unsplit 67.1% also lines
up with its own already-documented range on other large, non-curated real samples this week
(§9.3: 60.7%, §13: 74.5%) — it is not an outlier; librosa's number was.

**Open question for whoever wants to chase this**: should Iron adopt an *unconditional*
"when genuinely uncertain, prefer the conventional DJ tempo range" tie-break as a final
fallback layer, given real libraries skew this hard toward [76,152)? This is different from
`_GENRE_BANDS` (evidence-gated, only overrides on a decisive rival) — it would be a blind
prior, the same trade `_fold_octave` makes. Not attempted here; flagged as a real, if
philosophically uncomfortable, option worth a validated experiment rather than dismissing on
principle.

### 14.4 Timing, hangups, and scale — none of it moved

- Zero errors, zero hangups, zero track-level timeouts across all 1200 tracks analyzed
  (1000 + a 100 MP3/100 AIFF `--format-stratified` follow-up) after §14.2's fix.
- Scale-degradation (first 500 vs. second 500 tracks, by original scan-encounter order, not
  completion order): Iron +0.39s (flat), librosa -1.11s (faster, not slower — §14.2's numba
  warm-up amortizing, not real degradation). **Neither engine slows down as the batch grows**
  — this directly answers docs/iron/RESEARCH.md §7.4's "wall-clock time... matters for real
  library-scan UX" ask, at least for the 1000-track scale tested here.
- Format (100 MP3 vs. 100 AIFF, guaranteed-stratified): accuracy identical within noise for
  both engines (Iron 67.0% MIREX both formats; librosa 88.0% MP3 vs. 87.0% AIFF). Timing
  nearly identical too (librosa 4.88s MP3 vs. 4.15s AIFF — AIFF's lack of lossy-decode
  overhead is a small, not dominant, effect). **Format doesn't meaningfully change either
  engine's accuracy or speed** on this drive.
- Rekordbox bonus column (this drive's `master.db` cross-referenced by resolvable
  `FolderPath`): 247/1000 tracks had a stored key (37.7% exact-Camelot match against the
  embedded tag), but **0/1000 had a stored BPM** — this library slice has essentially no
  Rekordbox BPM-analysis history, confirming and extending §9's own "only 63 of ~1066
  DATABASE-resolvable files have ANY stored Rekordbox BPM" finding. "Rekordbox" is not a
  usable BPM data point for this drive/sample; don't re-attempt without first checking
  coverage the way this section did.

---

## 15. Kick-isolated inter-onset-interval tempo: tried twice (global then adaptive threshold), reverted both times (2026-08-29)

User-directed follow-up to §14's finding that Iron's tempo detection has a real, still-open
weak spot on syncopated/human-played genres (hip-hop, R&B, soul, funk) — specifically
motivated by two of the segmented-vote experiments in this same session landing on
consistently, confidently WRONG answers on hip-hop tracks regardless of window size,
suggesting a structural scoring problem rather than a sampling one. §7.2's kick-isolated
IOI idea (isolate the 20-150Hz kick/sub-bass band, take inter-onset-intervals between kick
peaks, use the median as a tempo candidate) was the most concrete untried technique already
flagged in this doc for exactly this failure mode — tested standalone here (not wired into
`iron.tempo`'s decision logic), against 20 real tracks split 12 syncopated-genre / 8
straight-time-genre, run in the same 4s-sample-every-15s segmented structure validated
earlier in this session.

**Both attempts underperformed Iron's existing whole-track answer, badly, including on the
syncopated genres this was meant to help:**

| | n | Iron (existing) | Kick-IOI, global threshold | Kick-IOI, adaptive threshold |
|---|---|---|---|---|
| Overall | 20 | **9/20 (45%)** | 4/20 (20%) | 4/20 (20%) |
| Syncopated (hip-hop/R&B/soul/funk) | 12 | **6/12 (50%)** | 2/12 (17%) | 2/12 (17%) |
| Straight-time (house/techno/electronic) | 8 | 3/8 (38%) | 2/8 (25%) | 2/8 (25%) |

**Attempt 1 — global threshold** (`env.mean() + env.std()` over the whole 4s window,
matching §7.2's own description): a specific bogus value, **143.55 BPM, appeared as the
answer for 4 of 20 completely unrelated tracks** (a hip-hop instrumental, a James Brown
funk track, and two different techno tracks) — not a real musical coincidence, a peak-
picker artifact. Diagnosis: a global mean+std threshold has no notion of "this just rose
above where it recently was" — on continuous/legato low-end content (a walking bass line,
a sustained bass note, common in exactly the funk/soul/R&B genres this was meant to help)
it either fires on gentle natural fluctuation or misses everything, producing a spurious
near-regular spacing that reflects the threshold statistics, not the audio.

**Attempt 2 — adaptive local-mean threshold** (Dixon 2006, "Onset Detection Revisited": a
frame must exceed `1.5x` its own local ~1s-neighborhood mean, not one global number,
plus an absolute floor relative to the segment's own peak to suppress near-silence — an
independent implementation of a published, non-proprietary method): **same overall
accuracy, same specific 143.55 BPM artifact still appearing 4 times** across a different
subset of tracks. This is the important negative result, not the accuracy number alone —
an adaptive threshold should have killed a pure "global statistics on noise" artifact, and
didn't. That rules out the threshold *scheme* as the root cause. The more likely
explanation, not yet confirmed: the problem sits one level deeper, in
`dsp.onset_envelope_multiband`'s kick-band (20-150Hz) spectral flux itself — a sustained/
continuous bass note can produce its own periodic energy ripple from the STFT's frame-to-
frame structure (an artifact of analysis parameters, not rhythmic content), and no amount
of peak-picking sophistication fixes a feature measuring the wrong thing at the source.

**Don't re-attempt a third peak-picker variant on top of the same feature.** Two
structurally different threshold schemes converged on the same failure mode and the same
specific artifact value — that's the signature of a problem upstream of peak-picking, not
a tunable parameter in it. Whoever picks this up next should first validate
`onset_envelope_multiband`'s band[0] output directly against a real continuous-bassline
track (plot it, don't just consume it) before trying another peak-picker on top of it. The
kick-isolated IOI *idea* itself isn't ruled out by this — only these two implementations of
it are.

**Standalone scripts, not committed** (scratchpad, per this session's "quick smoke test"
scope — not production code, not run at validated scale):
`kick_ioi_experiment.py` (whole-track version) and `kick_ioi_segmented.py` (the 4s/15s
segmented version both attempts above used, adaptive-threshold version is what's in that
file currently).

---

## 16. Rebuilt tempo merged, first real-music beat-grid validation, two beat bugs fixed (2026-10-09)

Branch `iron-unified` (local; not pushed at time of writing). Ground truth for everything
below is **Rekordbox 7's own analysis**, read from a snapshot copy of a fresh local
`~/Library/Pioneer/rekordbox/master.db` (re-imported 2026-10-09, so `FolderPath`s are current)
and its `share/PIONEER/USBANLZ` ANLZ files (`pyrekordbox.anlz`, `PQTZ` beat grids) -- the
CDJ-grade ground truth §4 asked for. Test sets and harnesses live outside the repo in
`~/FableGearTestbed/` (`harness/iron_real.py`, `harness/build_rb_set.py`, results JSON):
**rb200** = the first 200 unique tracks Rekordbox analysed (196 are 118-130 BPM house -- an
easy set for tempo, not a stratified one), **mixed150** = 150 tracks stratified by BPM band
and genre, ground truth from the older Passport `master.db` matched by filename + size.

### 16.1 `iron-tempo-rebuild` (2026-10-02, a separate session) replaced `iron/tempo.py`

A session nobody here had visibility of rebuilt the detector on a branch cut from `main`
(not from `anvil`): five onset functions (full/low/mid/high-band log-mel flux + HFC) ->
8 s windowed autocorrelation -> harmonic-sum -> summed, with a log-normal tempo prior
(centre 125 BPM, sigma 0.6 octave) instead of genre bands; search range back to 30-300.
Its claim (91.7% exact / 95.0% 1% / 96.3% MIREX, n=300, Rekordbox ground truth) was **not
taken on trust -- re-measured independently** here:

| Tempo | exact | within 1% | MIREX |
|---|---|---|---|
| rebuild, mixed150 | **80.5%** | 87.9% | **91.3%** |
| anvil-line Iron (§12-§15 state), same 150 | 55.7% | 65.1% | 72.5% |
| rebuild, rb200 | 100% | 100% | 100% |

Results are tag-independent (identical with all tags stripped). Weak spots on mixed150:
160-180 BPM 55% MIREX (n=11), <85 BPM 1/5. Tuning-set overlap with these test sets can't be
ruled out (the rebuild's 250-track dev split wasn't saved). **The rebuild's tempo is now the
production detector on `iron-unified`, which makes much of §2-§15 history for the
algorithm it replaced** -- `_GENRE_BANDS`, Pass 5, `_in_genre_band` no longer exist, and the
`scripts/experiment_*`/`ablate_*` scripts that poke those internals are stale (kept, not run).

Merge choices: `iron/tempo.py` + `tests/test_iron_tempo.py` from the rebuild; everything else
(CQT key chroma §8.5, `iron/beats.py`, stability checks, Anvil FLAC/MP4/OGG) from `anvil`.
Verified after merge: tempo numbers identical to the rebuild, key identical to `anvil`
(mixed150 33.3%, rb200 28.5% exact Camelot).

The rebuild also **wired Iron in as the primary BPM path** in `audio_processor.process_file`
(Iron -> essentia -> librosa) and `health.py`. §5 says that needs explicit user sign-off; it
came through the merge on a local branch only. **Not yet signed off -- decide before this
reaches `main`.**

`iron/dsp.py`'s `multi_onset_envelopes` (from the rebuild) emits divide-by-zero / overflow /
invalid `RuntimeWarning`s from `mag @ bank.T` on every track. Checked on 40 real tracks:
output is always finite. Consistent with numpy 2.2.6 on Apple Accelerate BLAS raising
spurious FP flags in matmul -- left unsilenced deliberately so a real overflow would still
show.

### 16.2 Beat-grid output validated against real music for the first time -- two real bugs

Before this section `iron/beats.py` had only synthetic validation (§4). Against rb200's ANLZ
grids, Iron's beats were **not** usable: 0.7% of tracked beats within 25 ms of a Rekordbox
beat (worse than chance). Per track the error was a tight constant (IQR 13 ms, drift 6 ms)
in two clusters half a beat apart (median -77 ms and +163 ms). Two independent causes:

1. **Frame-time latency.** `frame_signal` doesn't centre frames; frame k is timestamped at
   its window start, and a sharp attack's flux peaks when it sits ~0.75 * n_fft into the
   Hann window (steepest slope) -- so frame times run 0.75 * 2048 / 22050 = 69.7 ms early.
   Synthetic click: 63 ms early; real: 77 ms. Fixed by `dsp.onset_latency_seconds()`, added
   where frame indices become times (`detect_beat_grid(onset_latency_s=...)`, passed by
   `api.analyze`). Tempo unaffected.
2. **Off-beat lock.** `dsp.track_beats` follows broadband spectral flux, which a noise-burst
   hi-hat dominates over an ~80 Hz kick: **100% off-beat on `tests/test_iron_beats.py`'s own
   kick+hat fixture at every tempo**, 79/149 real tracks. Fixed by `_prefer_kick_phase`:
   same period, choose between the tracked grid and its half-beat shift by kick-band energy
   in a narrow (+-1/8 beat) symmetric window. A phase choice, not a cross-period comparison
   (§5's four failures don't apply).

**Correction to §4 (inferred, not proven):** §4 says broadband flux peaks "~150-200 ms
*after*" a transient, motivating `_accent_strength`'s half-period backward search. The
measurements here show frame times run *early*, and the tracker sat on the off-beat hat --
half a beat (~234 ms at 128 BPM) after the kick, so a backward search from the tracked
frame found the kick. Most likely §4 was seeing the off-beat lock and the backward search
compensated for it. Left in place (it still serves downbeat-class scoring), but now that
beats land on kicks it deserves a fresh look.

Why the existing tests missed both: `test_detect_beat_grid_with_accent_env_finds_the_true_downbeat`
allows half a beat of error -- loose enough that off-beat + 70 ms early *passed*. New
`test_detect_beat_grid_downbeat_is_on_time_not_just_near_a_beat` requires one analysis
frame (23.2 ms) and asserts the uncompensated path runs early, so it can't pass vacuously.

| rb200, inside Iron's analysis window | before | after |
|---|---|---|
| Iron beats within 25 ms of a Rekordbox beat | 0.7% | **67.1%** |
| median beat error | 134 ms | **16 ms** |
| tracks locked to the off-beat | 79/149 | ~1/25 |
| downbeat (bar position) within 25 ms | 0% | 27.0% |

### 16.3 Still open (beat grid)

- **Which beat is "1"** is right ~35% of the time (chance 25%). `_detect_downbeat_class` on
  kick-band accents isn't discriminating on real house.
- **Back-projection to t=0.** `downbeat_offset` is folded from a window ~1/3 into the track
  using Iron's own BPM; 0.05 BPM of error is ~40 ms over 100 s. Full-file on-beat accuracy is
  25.5% vs 67.1% in-window. Anchoring near t=0 (a short second window) is the obvious fix.
- Residual per-track bias ~-10 ms median (fixture: ~+6 ms over-correction) -- within one
  frame; not chased.

### 16.4 Key, and Anvil findings from the same pass

- **Key is now the weakest Iron output**: 28.5-33.3% exact vs librosa's measured 62% (§14).
  Misses cluster rather than scatter: on rb200, 22 whole-tone-up minor->minor and 19
  same-root wrong-mode (parallel major). Not investigated yet.
- **Anvil, 200-file write torture on copies** (`harness/anvil_torture.py`; mp3/aiff/aif/wav/
  flac/m4a, no OGG on the drive): 199/199 clean -- decoded audio bit-identical (ffmpeg md5,
  or chunk hashes where ffmpeg can't decode), values read back by Anvil and mutagen,
  unrelated tags/art preserved, idempotent, `force=False` respected, clear and ID3 v2.3/v2.4
  pinning correct. Mutation-tested (the harness catches a flipped audio byte, a flipped chunk
  byte and a deleted tag). Open: (a) Anvil rewrites another tool's `TXXX:EnergyLevel` (Mixed
  In Key) as `TXXX:ENERGYLEVEL` -- reads are case-insensitive, writes rename; (b) FLAC BPM is
  written as `127.84` while ID3/MP4 get integer + precise companion; (c) a file truncated by
  811 bytes is refused on read as well as write; (d) writing to a Finder-locked (`uchg`) file
  fails safely but raises a bare `PermissionError`, not an `AnvilError`.

---

## 17. Beat 1 by counting back from the top; meter drift fix; FableGear wired to Iron + Anvil (2026-10-10)

### 17.1 Which beat is "1": count back to 0:00, take the first real kick

User's idea: club tracks run in 16-32 beat loops -- lock onto the first couple of loops and
count back in 4/4. Tested on rb200 (Rekordbox ANLZ downbeats), first 60 s, beats on the kick
(§16.2), judged only on tracks whose beats were on-grid:

| rule for beat 1 | correct within 25 ms |
|---|---|
| loudest kick class (shipping rule) | 35.0% |
| 4/8/16-beat phrase contrast (6-band beat features) | 37.4% |
| beat 0 of the grid counted back to 0:00 | 61.8% |
| **first beat with a real kick, grid counted back to 0:00** | **64.2%** |

The finding that made it work: `dsp.track_beats` does not place the first beat or two of a
window (first tracked beat ~0.5 s on tracks whose first kick -- Rekordbox's beat 1 -- is at
~0.06 s), so the grid must be extended back by whole periods before choosing. Phrase contrast
lost because four-on-the-floor intros barely change bar to bar. Shipped as
`beats._extend_to_start` + `_first_kick_class` behind `detect_beat_grid(window_is_track_start=
True)`; `api.analyze` now finds the beat grid in a 60 s window from 0:00
(`_BEAT_GRID_SECONDS`) instead of the mid-track body window, which also removes most of the
back-projection drift §16.3 flagged.

Production `iron.analyze` on rb200, `downbeat_offset` vs Rekordbox: **13.0% -> 54.0% within
25 ms, 22.5% -> 75.5% within 50 ms**; full-file on-beat 25.5% -> 62.5%. Caveat: Rekordbox may
itself use a "first beat is 1" convention, so part of this is agreement with its convention;
for DJ-ready tracks that convention is usually musically right.

### 17.2 Meter: a kickless intro and slow drift both read as 3/4

Counting back to 0:00 put kickless intros into the accent signal, and a step's
autocorrelation falls off with lag, so lag 3 beat lag 4 (synthetic: 3/4 at 0.82 confidence).
Separately, 43/200 real house tracks read as 3/4 even before that: a slow build lifts every
small lag (median r3 0.75, r3 - r4 only 0.11). Fixes: meter is judged from the first real
kick onward (`_music_start`), and each candidate is scored by how far its lag stands out from
its neighbours (`r[k] - (r[k-1] + r[k+1]) / 2`), which cancels drift. Real: 43 -> 12 false
3/4 calls. Downbeat accuracy did not move with it (54.0% / 75.5% vs 54.0% / 76.5%). A first
version of the drift test passed on the old code -- its fixture carried a bar accent real
house doesn't have; rewritten with equal kicks so it fails old / passes new.

### 17.3 FableGear runs on Iron + Anvil (user sign-off 2026-10-09/10)

`audio_processor.process_file`: one Iron pass for BPM AND key (`_analyze_iron`; fallbacks
only for the empty half: BPM essentia -> librosa, key librosa); tag reads/writes via Anvil,
mutagen only as a logged fallback for containers Anvil refuses; if Anvil refuses to READ a
file, mutagen is tried before anything is reported unreadable (those strings can quarantine a
file). New `ProcessResult.key_source` / `tag_backend`. Real run on 400 copies: Anvil 399 /
mutagen 1, Iron BPM+key on all 390 decodable files, 389/390 values read back, BPM 96.3%
MIREX vs Rekordbox (n=350), 0.97 s/file. Accepted trade-off: Iron key 28-33% exact vs
librosa 62%. Anvil fixes from §16.4 landed first: other tools' TXXX/freeform spellings kept;
OS refusals raise `anvil.WriteFailed` (an `AnvilError` and an `OSError`).

### 17.4 Still open

- Key detection (now live): next step is EDM-specific key profiles (Faraldo et al. 2016,
  "Key Estimation in Electronic Dance Music") -- check `edmkey`'s licence before reading its
  code; the profiles themselves are published in the paper.
- 12/200 house tracks still read as 3/4.
- ~20 points between the 25 ms and 50 ms downbeat numbers is beat-timing precision in the
  first 60 s (61.5% of tracks have >=80% of early beats on-grid vs 67% mid-track).
- Anvil: FLAC BPM decimal vs integer convention; MP4 cover art not read (art stays on mutagen).

## 18. Key detection rebuilt: whitening, tuning, harmonics, learned profiles (2026-10-10)

### 18.1 Scoring fix first

`scripts/benchmark_iron_genre_diverse.py::_key_accuracy`'s `exact` divided by *detected*
tracks only, which would flatter a detector that declines hard tracks. It now also
reports `exact_of_total` and `mirex_weighted` (exact 1.0, fifth 0.5, relative 0.3, parallel
0.2; fifths counted both directions) over every track with truth. `_classify_key_error`
gained a `parallel` class. Every earlier saved run had 0 undetected and 0 crashes, so the old
28.5% / 33.3% figures were already over the full sets.

### 18.2 What the reference keys actually are

- **rb200**: all 200 are Rekordbox 7 analyses (`Analysed = 105`).
- **mixed150**: keys from the old Passport master.db -- 179/200 have `Analysed = 0` in the
  current Rekordbox DB, and 131/189 disagree with what Rekordbox 7 now says. A second
  reference from a different source, not a Rekordbox one.
- **Library-wide**: 51,148 tracks carry a key with `Analysed = 0` (read from a file tag,
  written by some other tool); only ~13.9k are Rekordbox-analysed. Anything trained or scored
  on "Rekordbox keys" must filter `Analysed != 0`.

So "accuracy" here means agreement with Rekordbox (rb200) or with older tag keys (mixed150),
not with human annotation. A small ear-checked set would be the next step up.

### 18.3 Method and selection discipline

Training set: 800 seeded-random Rekordbox-analysed tracks from Passport (798 usable; 1 empty
file), disjoint from rb200 and mixed150, deduped by (size, length); 82% minor; genre mix is
the owner's real library (jazz, house, soul, untagged...), not EDM only. Each track decoded
once in Iron's own body window; several whole-track 36-bin/octave log spectra cached
(`~/FableGearTestbed/harness/key_features.py`), then a 540-config x 2-profile grid scored
offline (`key_eval.py`). **Every choice made by 5-fold cross-validation on the training
set only**; rb200/mixed150 never tuned on. Sanity check: the offline replica of the old
detector scored 28.5% on rb200 -- identical to the live number.

Faraldo et al. 2016 (ECIR) was the starting point, but only its abstract was readable
(the open-access copy sits behind a bot wall); `edmkey` code has no licence and its Essentia
fork is AGPL (see IRON_TEMPO_RESEARCH.md). So the profiles are **learned from our own data**
-- the abstract's own "profiles from corpus analysis" idea, applied to this library.

### 18.4 Ablation (exact Camelot match; each row adds one step)

| step | train-cv | rb200 | mixed150 |
|---|---|---|---|
| old: power CQT chroma, KS profiles | 32.8% | 28.5% | 34.0% |
| + learned profiles | 36.3% | 35.5% | 38.7% |
| + spectral whitening (per-frame, 1-octave envelope) | 45.9% | 43.5% | 46.7% |
| + band 55-3500 Hz (was 55-5000) | 49.9% | 63.0% | 48.7% |
| + tuning correction (+-1/3 semitone) | 50.5% | 59.0% | 48.7% |
| + harmonic summation (4, decay 0.6) | **51.0%** | **62.5%** | **49.3%** |

Whitening and learned profiles carry most of the gain. Tuning and harmonics are within noise
(train-cv SE ~1.8 pts; rb200 ~3.4 pts) but cheap and principled (vinyl rips run off A440);
kept as the cross-validated winner. The KS profile with whitening alone: 38.8% train-cv --
the profile matters.

Live end-to-end (`iron_real.py`, full `iron.analyze`): rb200 62.5% exact / 68.5% MIREX,
mixed150 49.3% / 59.7% -- identical to offline. Tempo, downbeat and Anvil hand-off unchanged
(0 crashes, 350/350 hand-offs verified), 0.9 s/track. Production librosa key path
(`audio_processor._detect_key`) on the same sets: 45.5% / 32.7%. (The "librosa 62%" quoted
in §14/§17 was a different n=1000 tag-key sample, not comparable.)

Mode: Rekordbox calls 84-91% of these tracks minor; the old detector called 35-45% major.
Parallel-mode errors on rb200 fell from 20 to 1.

### 18.5 Considered and NOT shipped: a minor prior

Adding a constant to the minor scores raises every number (rb200 65.5%, mixed150 59.3% at
+0.12) but by betting on the library's minor share -- at +0.12 it calls 96% of rb200 minor.
That would hurt a major-heavy library. Left at 0; a decision for the owner if wanted.

**Update, same day -- owner chose to ship it.** Picked by training CV like everything else:
the CV gain plateaus at +0.08..+0.15 (54.1-54.6% vs 51.0% at 0), so `_MINOR_BIAS = 0.08`,
the smallest value on the plateau. It predicts 77% minor against the training library's
82%, so it isn't over-betting; cost is true-major tracks right 54% -> 42%. Held-out: rb200
65.0%, mixed150 56.7% (offline). Applied only to choosing the winner; the reported
confidence is still the plain Pearson correlation.

### 18.6 Still open

- Random (unrelated-key) misses remain the largest class: 46/200 rb200, 33/150 mixed150.
  Candidates: whitening envelope width/threshold (only one setting cached), per-segment
  key (modulation/breakdowns -- §7.4), a stricter tonal-frame selection (drop drum-only frames).
- Profiles are fitted to Rekordbox 7's labels on this one library; retrain recipe is in
  the testbed harness. Major profile rests on 141 tracks.
- `scripts/benchmark_iron_key.py` A/B now compares against the pre-§18 detector (it used
  to patch `dsp.chroma_cqt`, which `key.py` no longer calls).
- `dsp.chroma_cqt` / `dsp.chroma` stay (tests + scripts use them) but no longer feed key.

---

## 19. The 2,000-track "BPM octave mismatch" run: what the 225 disagreements are, and why the 4% metric is not a fair test here (2026-10-10)

Task: categorize Iron's remaining BPM disagreements against the DB tag on the 2,000-track
genre run (`FableGearTestbed/results/iron_db_2000.jsonl`, 1,847 with a tag), fix whatever is
Iron's fault, report before/after agreement. **Outcome: no Iron change made, because no
disagreement was shown to be Iron's fault.** Evidence below; every claim is labelled.

### 19.1 Before (reproduced exactly from the run's own log)

`match 1622/1847 = 87.8%` within 4%. Reproduced by `scripts/categorize_iron_bpm_mismatches.py`.
Iron gave no BPM on 0 tracks and raised no `iron_errors` on any track.

### 19.2 The disagreements, by ratio class (demonstrated, counts from the run)

| class | n | where | ground-truth tag values | Iron values |
|---|---|---|---|---|
| 3:2 | 110 | 102 Orphaned, 8 Corduroy Mavericks | **83 (88)**, 86 (12), 81 (8) | ~125-129 |
| 2x | 62 | 58 Orphaned, 4 Corduroy | **63 (38)**, 62 (11), 66 (4) | ~126 |
| other | 23 | Orphaned | 99 (12), 103 (5), 96 (2) | ~120-125 |
| 2:3 / 3:4 / 4:3 / half | 30 | Orphaned | 172 (18), 152, 117, 89, 86, 185, 199 | mixed; 14 of 30 at conf < 0.2 |

The 3:2 cluster is almost entirely tags at 2/3 of Iron's answer (83 ≈ 125 × 2/3) and the 2x
cluster almost entirely tags at 1/2 of it (63 ≈ 126 / 2). That is what a compound-meter or
half-time tag error would look like, so these are **inferred to be tag-side**, not proven:
no independent BPM was available for those files (see 19.3). Half of the 30 rows in the
2:3 / 3:4 / 4:3 / half group have Iron confidence below 0.2 (14/30), so there the detector
itself was unsure. Those are the only rows where Iron's own uncertainty points at Iron.

### 19.3 Independent check against Rekordbox beat grids (demonstrated, small n)

`/mnt/project-files/USBANLZ` (412 Rekordbox exports) gave a PQTZ beat grid for 332 parsed
files via the repo's ANLZ parser. 37 of them share a file name with a track in this run:

- Iron within 4% of Rekordbox on **37/37**.
- The DB tag within 4% of Rekordbox on **36/37**.

None of the 37 is in the 3:2 or 2x clusters, so this check says nothing about the 83/63
tags. The Passport drive holding the 2,000 files is not mounted on the device, so Rekordbox's
own analysed BPM for those tracks could not be read. **That is the decisive missing check.**

### 19.4 Why the 87.8% headline overstates Iron on this sample (demonstrated)

- Constant-BPM baseline: predicting 124.7 for every track scores **74.3%** within 4% on the
  same tracks; predicting 125 scores 74.2%. Iron's 87.8% is well above that, but the 4%
  window is about 5 BPM at 125, and 82% of tags sit in 115-132.
- Tighter bands on the same answers: **within 1% = 39.4%; exact (±0.6 BPM) = 12.3%**.
- Ground truth has only 30 distinct values: 123.0 (1,012 tracks), 129.0 (358), 117.0 (151),
  83.0 (89), 63.0 (38). Iron's own outputs cluster the same way (125.05, 126.05, 124.0).
- The ±0.6 band is 12.3% here, while §16 measured 80.5% exact on Rekordbox's own rb200. The
  gap is almost entirely ground-truth quality, not a change in Iron between runs.

Confidence does not separate the bad cases from the good: median `bpm_conf` is 0.52 for
within-4% answers and 0.51 for the rest. So the confidence number cannot be used to flag them.

### 19.5 Rekordbox's own BPM for the same files (demonstrated, 2026-10-10 follow-up)

The owner mounted `/Volumes/Passport/PIONEER`. `master.db` (a 245 MB snapshot, staged read-only)
was opened with `pyrekordbox`'s `Rekordbox6Database`. Joined to the run by file name (`FileNameL`,
which is more reliable than the stale `FolderPath`, §8.1). Only rows with `Analysed != 0` count
as Rekordbox ground truth. Result on the **1,210 run tracks Rekordbox analysed**:

| | n | Iron within 2% of Rekordbox | DB tag within 2% of Rekordbox |
|---|---|---|---|
| all analysed | 1,210 | **1,155 (95.5%)** | 805 (66.5%) |
| tag 83/63/86 class (3:2 and 2x) | 121 | 120 (99%) | 0 |
| tag "other" (99/103/96) | 15 | 12 | 0 |

**Withdrawn pending re-check (see §20.1).** This table came from the 1,210-track filename join, which is not reproducible. The 83/63 tag-error conclusion below is not confirmed until the exact-path 1,993-track reference is compared the same way.

Claimed in the original analysis, now unverified: the 83 and 63 tags are wrong: for example "Video Games" (tag 83,
Rekordbox 125, Iron 125.05) and "Only Gurl (1)" (tag 63, Rekordbox 126, Iron 126.05). §19.2's
inference was correct. The 211 "match" tracks where Iron agrees with Rekordbox but the tag does
not are also tag errors that the 4% metric had been hiding.

The 55 analysed tracks where **Iron** misses Rekordbox by more than 2% are the real Iron-side
residual: 2:3 (10), half (6), 4:3 (3), 3:4 (2), and 34 "match" cases that fall within 4% of the
tag but not of Rekordbox. These are 4.5% of analysed tracks, mostly low-confidence, and are the
candidate set for any future detector work. Not yet examined by hand.

Caveats: Rekordbox's analysed BPM is the reference here, not ear-checked truth, and it may share
Rekordbox's own convention (§17.1). Matching by file name can pick the wrong row when names repeat;
only the first matching row was used. Rows with `Analysed = 0` (no Rekordbox BPM) are excluded.

Reproduce: `scripts/categorize_iron_bpm_mismatches.py` for the classes, plus a `pyrekordbox` join on
the `master.db` snapshot (the join is not yet in the repo).

### 19.6 What was NOT changed, and why

- **No edit to `iron/tempo.py`.** Every octave-oriented change in §2, §3, §5, §8.4 and §13.3
  was tried against a real ground truth and failed or regressed. With no Rekordbox-verified
  Iron error in front of us, a tempo change would be a guess that could cost the validated
  §12/§13 gains. §5's rule applies: do not change the detector without a validated failure.
- The only Iron-attributable candidates are the ~30 low-confidence 2:3 / half / 3:4 rows.
  They are too few and too mixed (Sound Effects, a few 170s techno tags) to justify a change.
- The ratio classifier is now a script (`scripts/categorize_iron_bpm_mismatches.py`), so the
  split above can be regenerated from any run.

### 19.7 What would settle it (next steps)

1. DONE in §19.5: Rekordbox confirms the 83/63 tags are wrong. Remaining: hand-check the 55
   Iron-vs-Rekordbox residuals, mostly 2:3 and half-time, for a real Iron octave pattern.
2. Re-run the benchmark on a Rekordbox-analysed set (rb200-style, or the 1,210 above) and report exact / ±1% /
   ±4% together. Never headline the ±4% number alone for a population clustered in 115-130.
3. Retag or exclude the `Orphaned Tracks` tags, since Rekordbox disagrees with them on the 83/63 files. That is a library
   decision for the owner, not a change to Iron.

Not a re-litigation of §2-§18: it does not revisit any octave method, only the metric.

### 19.8 The 55 Iron-side residuals, hand-grouped against Rekordbox (2026-10-10 follow-up)

All 55 are Rekordbox-analysed tracks where Iron is more than 2% from Rekordbox's BPM (§19.5).
Grouped by Iron/Rekordbox ratio. Rekordbox's value is the reference, so these are evidence of a
Rekordbox disagreement, not verified truth.

| group | n | Iron | Rekordbox | what it looks like |
|---|---|---|---|---|
| ratio ~0.5 (half-time) | 19 | 82-91 | 164-181 | Breakbeat, jungle, DnB and ragga-soul (xtc, sour, Untz labels). Iron halves; the tag is often ~86-89 too, so the tag repeats Iron's error. |
| ratio ~0.667 (2:3) | 21 | 110-118 | 165-177 | The same 170s breakbeat/DnB population, one step further off. Tags are split: 117 and 172 are both seen. |
| ratio ~1.3-2.2 (Iron too fast) | 12 | 120-170 | 75-93 | Acapellas, hip-hop and slow breaks. Iron is at 1.3x-2x Rekordbox. Some Rekordbox values here are themselves doubtful (e.g. 77 and 80 on tracks Iron puts at 150-160). |
| ratio 0.94-1.02 (small drift) | 3 | | | Within ~6%. Not octave errors. |

**Key finding:** on this population, Iron's real octave errors cluster at 165-180 BPM, not at the
slow end. That conflicts with §9.3 ("140-180 is the best range"). §9.3 measured a different set
(its DATABASE sample), so the two are not contradictory, but DnB and jungle are a real weak spot
for Iron in this library, and §9.3's conclusion should not be carried over without a check.

**Why this is not yet a fix:** the existing tempo prior is centred at 125 BPM with sigma 0.6
octaves. Both 87 and 175 sit about 0.5 octaves from that centre, so the prior is nearly neutral
between the true tempo and its half. The half-time choice comes from harmonic-sum scoring, which
is the mechanism §3 and §8 already studied. Any change here is a detector change, so it needs the
full 1,210-track Rekordbox check and the synthetic suite before it can be called a win (§5). It has
not been attempted.

**Next steps, in order:**
1. Confirm the half-time group by ear or with an independent source on a few tracks, since
   Rekordbox is the only reference used here.
2. Decide whether a 160-185 BPM-aware candidate (a kick-band check at the doubled tempo) is worth a
   validated experiment. Measure it on the 1,210 Rekordbox tracks and rb200, and report exact,
   within 1%, within 4%, plus the half/double count.
3. Leave the 1.3-2x slow-acapella group alone until the Rekordbox values for those tracks are checked:
   the reference itself looks doubtful there.

### 19.9 Ear check of the 165-180 BPM residuals: the "error" is partly a convention (2026-10-10)

Marshall (the owner) ear-checked six half-time and six 2:3 tracks from §19.8, all drum-and-bass or
jungle. Result (ear, not measurement):

- **Half-time, 5 of 6** (e.g. vital_elements-sound_clash, Wisdom_PN): the drum pattern is correct at
  Rekordbox's ~175 BPM. Iron's ~87 is the felt dance tempo, not the pulse. Dancers hear it at half
  time; the rhythm is still ~175.
- **Half-time, Papa T Good and Bad (Master)_PN**: Iron's 89.9 is correct; Rekordbox's 180 is wrong.
  So the Rekordbox reference has a labelled error in this group too.
- **2:3, all 6** (e.g. the 02-phantasy_and_shodan track, Pain_PN): Rekordbox's ~175 is correct, and
  Iron's ~116-117 is wrong. 117 is neither the drum pulse nor the felt tempo.

**What this means**

1. Two different questions are being scored as one. "Felt tempo" (~87) and "drum pulse" (~175) are
   both real for DnB. For beatmatching, the drum pulse is what a DJ needs. Rekordbox uses it here.
2. The 2:3 group (~117) is a real Iron error by either convention.
3. The §19.8 "Iron-side residuals" are therefore a mix of a convention choice (half-time) and a
   detector error (2:3), with one Rekordbox error (Papa T) in the reference.
4. The 16-bar kick check (§20.3) did not separate the groups, which fits this: both are drum-and-bass
   patterns with similar kick spacing. A kick cue cannot tell the felt tempo from the drum pulse.

**Open decisions (product, not measurement)**

- Which convention should FableGear report for 160-185 BPM drum-and-bass: the drum pulse (Rekordbox,
  beatmatch-safe) or the felt tempo? Recommended: the drum pulse, since a DJ reads it against other
  tracks.
- If the drum pulse is the target, the fix is a 160-185 BPM octave choice that picks the faster
  pulse. §20.4's kick-strength cue does not separate the two, so it would need a different cue (for
  example the hi-hat/snare pattern at the faster period). Not tested.

Not verified beyond the six ear checks per group. Do not treat this section as a new accuracy number.

## 20. The 55-residual follow-up, half-time kick check, and a 160-185 BPM candidate (2026-10-10)

Task (from the coordinator, branch `claude/project-thread-1uoi65`): (1) run the branch's `iron.analyze`
on the Iron-vs-Rekordbox residuals; (2) check whether the half-time readings are a real kick pulse;
(3) test a doubling candidate for 160-185 BPM as a standalone script, without changing `iron/`.
All numbers below are demonstrated by the files named; interpretation is labelled.

### 20.1 Correction to §19.5: the Rekordbox population is not reproducible from the Passport `master.db`

§19.5 says the 1,210 run tracks Rekordbox analysed came from `/Volumes/Passport/PIONEER/Master/master.db`.
I could not reproduce that. Matching the 2,000-track run by exact path (then file name) and `Analysed != 0`:

| Rekordbox source (snapshot copied to scratch, read-only) | run tracks matched and analysed |
|---|---|
| `/Volumes/Passport/PIONEER/Master/master.db` (Oct 2) | **73** (all within 2% of Iron's old run) |
| `master.backup.20261002.db` (same content) | 73 |
| local Rekordbox 7 `~/Library/Pioneer/rekordbox/master.db` (12:53, Oct 10) | **1,993** (paths match `/Volumes/Passport/DATABASE/...`) |

The local Rekordbox 7 database is the one used for everything below. It is the only source that
analysed these files at their current paths. §19.5's 1,210 and 55 are therefore **superseded** by
1,993 and 64 on that reference. The class mix is similar (§19.8 had 19/21/12/3; this gives 20/21/19/4).
Rekordbox 7 analysis is still in progress, so the count will keep rising.

### 20.2 Step 1: current `iron.analyze` on the residuals

- Current branch code over all 1,993 Rekordbox-analysed tracks: 0 crashes, 0 without a BPM.
  Within 2% of Rekordbox: **1,929 / 1,993 (96.8%)**. The old run gave identical BPM values for every track.
- Residuals (Iron more than 2% from Rekordbox): **64**, the same set as the old run.
  Per-track rows: `FableGearTestbed/results/residuals55.jsonl` (64 rows; the name is kept from the request).
  Groups: ratio ~0.5 (half-time) 20; ratio ~0.67 (2:3) 21; Iron 1.2-2.3x Rekordbox 19; small drift 4.
- Full run: `FableGearTestbed/results/iron_current_rb_analysed.jsonl`.

### 20.3 Step 2: kick-onset spacing over a 16-bar section, in Rekordbox beats (numbers only)

Method: Rekordbox PQTZ grid from the ANLZ file, a 64-beat window starting on a bar-1 downbeat near 40%
into the track, 40-120 Hz band-pass, rectified positive-difference onsets, refractory 0.6 beat.
Script kept outside the repo (scratch). Output: `FableGearTestbed/results/halftime_kicks16bar.jsonl`.

| group | n | kick onsets per 64 beats (median, range) | median interval (beats) | modal interval | intervals at 2 beats | on the RB grid as-is (±0.1 beat) |
|---|---|---|---|---|---|---|
| half-time (Iron 0.45-0.55 x RB) | 20 | 66 (23-82) | 0.83 | 0.75 beat in 18 of 20 | 0 in 10 of 20 tracks, else 0.02-0.16 | 0.31 |
| control (Iron within 2%, RB 160-185) | 9 | 58 (47-79) | 0.93 | 1.0 in 5, 0.75 in 4 | 0 in 5 of 9 tracks, else 0.02-0.12 | 0.31 |

Reading: the kick-band onsets show no sustained 2-beat pulse in the half-time group (the 2-beat share is
similar to the controls), and the density is the same as in the controls. The detector is not discriminating tempo class: the 0.75-beat mode
probably comes from 16th-note percussion in the band rather than kicks alone (inferred, not checked by ear or by stem). So this measurement does **not**
settle whether the half-time readings are real. It is a weak test, and I have not tuned it.

### 20.4 Step 3: candidate, double when 2b is 160-185 and the doubled period is kick-strong

Script: `scripts/experiments/candidate160_185.py` (new, not committed; `iron/` untouched).
Rule, per track with Iron candidate b:
- Only when 160 <= 2b <= 185 (b = 80-92.5). Kick-band envelope (40-120 Hz, 200 frames/s).
- U = max over phase of mean envelope on Iron's beat grid. O = mean envelope at the between-beat
  positions of the doubled grid (the new positions doubling adds).
- Literal rule: double when O > U. Tolerant sensitivity: double when O >= 0.8 U.
- Note: the doubled grid's own phase-max mean is always <= U (it averages the two sub-grids), so the
  literal "doubled period beats undoubled" can only be read as the between-beat test above.

Population 1,993 (the Rekordbox-analysed run tracks, §20.1). Exact = within 0.6 BPM.

| | exact | within 1% | within 4% | doubled | half |
|---|---|---|---|---|---|
| before (current code) | 94.63% (1,886) | 96.29% | 96.89% (1,931) | 3 | 20 |
| after, literal O > U | 94.58% (1,885) | 96.24% | 96.84% (1,930) | 4 | 20 |
| after, tolerant O >= 0.8 U | 94.83% (1,890) | 96.49% | 97.09% (1,935) | 7 | 12 |

Per track (`FableGearTestbed/results/candidate160_185.json`):
- Literal: 1 track doubled, and it is correct already (Gold Digger, Iron 88.35 vs Rekordbox 88.3, O/U 1.05). Net -1.
- Tolerant: 12 doubled. 8 half-time errors are fixed (e.g. Lady Saw "One Night", Iron 87.55 -> 175.1 vs Rekordbox 175.0).
  4 correct tracks are broken (Chill Vibes x2 at 91 -> 182; Circulation 86 -> 172; Gold Digger 88 -> 177). Net +4.

Verdict: the literal rule does not help. The tolerant form gains +4 net on 1,993 tracks, from 29
in-range candidates, and the 0.8 threshold was not tuned on held-out data. The rule cannot separate
a correct 86-91 BPM track from a half-time track of 172-182 BPM with this cue. Not a candidate for
`iron/` on this evidence.

### 20.5 What would settle it

1. A second kick detector that is not sensitive to 16th-note percussion (e.g. a transient-onset
   detector gated on the kick's pitch-drop or a drum-separated kick stem). Re-run 20.3 with it.
2. Hand-checking two or three half-time tracks by ear, which §19.8 step 1 still lists and this pass did not do.
3. Re-running 20.1 once the Rekordbox 7 analysis finishes, to bring the population toward the full library.

### 20.6 Decision: canonical reference

Owner confirmed (2026-10-10) that the local Rekordbox 7 reference (1,993 analysed run tracks, §20.1) is
the canonical population for future Iron-vs-Rekordbox checks, rather than the Passport `master.db`
(73 matches). Re-run 20.1 when the Rekordbox 7 analysis finishes, and record the new count as a dated note.

### 20.7 Ear check by the owner (2026-10-10): Rekordbox is right on the sampled residuals, except Papa T

Owner listened to six half-time and six 2:3 residuals (§20.2 list). These are drum and bass, which people
dance to at half time, so the faster reading is the rhythm.
- Half-time sample, 5 of 6 (Rekordbox about 172-176): Rekordbox correct, Iron (about 0.5x) is a tempo-class error.
  Sampled: vital_elements-sound_clash, vital_elements-sound_boy, 02-infiltrata-voodoo_skull-xtc,
  02-unknown_artist-funky_house-xtc, Wisdom_PN.
- Papa T Good and Bad (Master)_PN: Iron 89.9 is correct; Rekordbox 180.0 is wrong. Neither candidate rule
  doubles this track (O/U 0.49, §20.4), which fits.
- 2:3 sample, 6 of 6: Rekordbox correct (about 173-177); Iron (about 0.667x, 115-117) is wrong.

What this changes:
- The "half-time" and "2:3" groups in §20.2 are real Iron octave errors on this sample, not Rekordbox errors.
  This matches §19.8's "Key finding" that Iron's real errors cluster at 165-180 BPM.
- The owner's ear is stronger evidence than the kick-band check in §20.3, which could not discriminate
  tempo class.
- The tolerant candidate's 8 fixes are plausible on this sample. Its 4 breaks (Chill Vibes x2, Circulation,
  Gold Digger, all at 86-91 BPM in Iron's favour) have not been ear-checked, and they are the open question
  for §20.4.
- Papa T is a case where Rekordbox is wrong. Any future Iron-vs-Rekordbox metric should list it as an
  Iron-correct exception, not as an Iron error.

### 20.8 Owner check of the four tolerant breaks, and a genre check (2026-10-10)

- Owner ear-checked Chill Vibes (two files), Circulation and Gold Digger: all slow tracks, correct at about
  86-91 BPM. The tolerant rule (§20.4) therefore breaks four correct readings, so it is rejected as it stands.
- Of the owner's six sampled half-time tracks (§20.7), none was doubled by either rule: O/U was 0.49-0.67
  for all six, below the 0.8 tolerance. The rule's 8 fixes are different tracks and have not been ear-checked.
- Genre labels in the Rekordbox 7 DB do not carry the signal. Residuals are "Other" (half 15, 2:3 18,
  fast 11) or unlabelled (5, 3, 5, plus the drift 4). None of the 64 residuals is labelled Drum & Bass. A
  genre prior therefore needs tagging first. Tagging the library correctly (through Anvil or Rekordbox) is a
  prerequisite, not a free fix.
- A sound-structure path is the other option: fast hi-hat (16th/8th) density plus a tom pattern, as a
  feature to separate DnB from other genres at the same BPM. Not yet built or measured.

### 20.9 Backbeat cue on the 1,993 (2026-10-10): the backbeat ratio carries a signal; snare distance and density do not

Script: `scripts/experiments/backbeat_cue.py` (new, uncommitted; `iron/` untouched). Output:
`FableGearTestbed/results/backbeat_cue1993.json`. Five files failed to open (libsndfile), and are excluded:
12 Could This Be Magic_PN, TG017 Mista Spliff Twista (2 files), Unknown Michael R Jr. Smack That Jazz (2 files).

- Backbeat ratio: mean snare-band (1-5 kHz) onset strength on the between-beat positions of Iron's grid,
  divided by strength on Iron's beat positions. Snare on 2 and 4 at the doubled tempo gives a ratio above 1.
- Whole-library medians by Rekordbox class: half 1.035, 2:3 1.001, fast 0.941, ok 0.995. No separation.
- Snare distance and density as implemented do not measure snares. In 1-5 kHz the detected hits are at
  0.5 Iron beats and about 8 per bar, which is eighth-note hi-hat. Changing the band to 150-300 Hz or 2-4 kHz
  does not help. With a 0.8-beat refractory period, hits sit at about 1.0 beat and about 3.3 per bar across
  every genre tested, including a 124 BPM track. So neither feature separates the half-time class.
- In-range candidates (29 tracks, 2b in 160-185), backbeat ratio >= 1.0 doubles 13: 10 correct
  (of 19 half-time truths, counting owner ear labels from §20.7-§20.8), 3 false (Papa T, which the owner's
  ear says is Iron-correct; Circulation; identity-throttle). Population 1,988 (five unreadable files
  excluded): exact 1,882 -> 1,891, within 4% 1,927 -> 1,936. The tolerant candidate (§20.4) gave +4 on the
  1,993; this gives +9 on 1,988, against the same reference.
- Sensitivity: ratio >= 1.2 doubles 4 (exact +2); ratio >= 1.5 doubles 3 (exact +1). The 1.0 cut sits at
  both classes' medians, so the result is fragile.

Verdict: the backbeat ratio is the only cue here with an in-range signal. It is in-sample: the 29 tracks
were the diagnostic set and no held-out check was run. The threshold is not validated, and the cue still
fires on correct 85-91 BPM tracks. Snare distance and density need a real snare or hi-hat detector before
they can be tested. Not a candidate for `iron/` on this evidence.

## 21. Full refresh: current Iron on all 20,096 Rekordbox-analysed tracks (2026-10-10)

Reference is the Rekordbox 7 row matched by exact path (snapshot copy of `master.db` + wal + shm; the live file was not
opened). Script: `scripts/testbed/refresh_rb_bench.py` (`snap`, `run`, `score`). Results:
`FableGearTestbed/results/rb_refresh_iron.jsonl` and `rb_refresh_iron_summary.txt`. Iron is the current branch code,
run in place on the Passport files (no copies, no writes), `iron.analyze(want=bpm, initial_key)`.

### 21.1 Population

- 70,227 DB rows; 49,549 not qualifying (no BPM, key, or Analysed flag); 1 qualifying file missing; 581 duplicate
  byte-and-length copies skipped (same rule as `live_collect.py`).
- **20,096 tracks**, all on Passport. Note: this is far more than the "several hundred" the refresh was expected to add.
  Rekordbox has been analysing the whole library, not just the sets we had. The list is still growing.
- Overlap with earlier sets: rb200 200/200, live 300 set 296/300, the 1,993 set 1,965/1,993.

### 21.2 Results (demonstrated, n = 20,096, 0 crashes, 25 undetected for BPM and 15 for key)

| Metric | Value |
|---|---|
| BPM exact (within 0.6 BPM) | 81.3% |
| BPM within 1% | 87.3% |
| BPM within 4% (MIREX-style) | 92.9% |
| Key exact (of detected) | 55.2% |
| Key MIREX-weighted (of all with truth) | 65.0% |

Key errors by class: random 4,077; adjacent fifth 2,909; relative major/minor 1,180; parallel 833.

By population:

| Set | n | BPM exact |
|---|---|---|
| rb200 | 200 | 100.0% |
| live 300 | 296 | 94.3% |
| the 1,993 set | 1,965 | 94.7% |
| all other analysed tracks | 17,808 | 79.6% |

So the earlier ~95% figure holds on the sets Iron was already measured on. The 17,808 newly analysed tracks are harder,
and most are unlabelled "Other" genre. Accuracy in 2,000-track blocks in file order runs from 42.8% to 95%, so the
mix of the library matters more than any single run.

### 21.3 BPM misses (>4%), n = 1,423, grouped by detected/true ratio

| Class | Count |
|---|---|
| no clean ratio (other) | 362 |
| double (2x) | 290 |
| 2:3 | 268 |
| half (1/2) | 243 |
| 4:3 | 197 |
| 3:2 | 52 |
| 3:4 | 11 |

The "other" group is not a single failure. Examples: 77 -> 169 (2.2x), 86 -> 158 (1.8x), 156 -> 125 (0.8x),
118 -> 146 (1.24x). They look like genuinely wrong tempos on hard material, not octave folds. Only the named ratio
classes are octave or compound-meter errors.

### 21.4 Owner-ear golden labels against both detectors (11 of 12 labels are in the snapshot)

- Rekordbox: 9 of 11 match (5 drum-and-bass at 172-176, Phantasy and Pain at 173-177, both Chill Vibes at 91).
  Misses: Papa T (Rekordbox 180, owner 89.9) and Circulation (Rekordbox 127, owner 86-91).
- Iron: 3 of 11 match (both Chill Vibes files and Papa T). It reads the drum-and-bass tracks at ~86-88 (half-time),
  Phantasy and Pain at ~117 (two-thirds), and Circulation at 127.6, which contradicts the owner's Circulation label.
- Gold Digger is not in the snapshot.

This is the same disagreement as §19.9: the drum-pulse convention (Rekordbox) and the felt-tempo convention (Iron on
the half-time group) are both scored as errors here. The 2:3 group (~117) is a real Iron error under either convention.

### 21.5 What this does NOT show

- Rekordbox's percentage cannot be measured against itself: its BPM and key are the reference here. The golden set
  is the only independent check, and it is 11 tracks.
- Ground truth is Rekordbox's own tags, not a human label, so the 20,096-track numbers measure agreement with
  Rekordbox. The §21.4 check is the only place the owner's ears are involved.
- The §20.4 tolerant 160-185 rule is not applied to this run; it stays rejected (§20.9).

### 21.6 Still open

- Circulation: resolved. The owner confirmed the 86-91 golden label was for a different track with a similar name, not
  "Circulation Controlled Mayhem" (127.6 by Iron, 127.37 by Rekordbox; the file's pulse is 127-132 by autocorrelation).
  The row was removed from `docs/iron/golden/iron_golden_labels.jsonl`.
- The 17,808 newly analysed tracks: a stratified sample with labels would say whether the 79.6% reflects the detector
  or the material. Not yet done.
- Key: 55% exact on the full population against the 65% MIREX-weighted; the adjacent-fifth class (2,909) is the largest
  near-miss group and is worth a targeted look.

## 22. Candidate-tempo discriminator: audio-only evidence for choosing among Iron's own candidates (2026-10-10)

Question (owner, relayed to this thread): can Iron decide when its BPM is an octave or compound-meter
alias, using only audio evidence, with no Rekordbox or genre/Anvil tag input? Rekordbox BPM is used
only to label rows, and the owner's ear labels are reported separately.

**What "accuracy" means here, stated plainly.** There is no ground truth in this file except the owner's
ear labels (`docs/iron/golden/iron_golden_labels.jsonl`, 11 rows, 10 matched in the refresh set). Every other
number here is agreement with Rekordbox 7's analysed BPM: a reference, not truth, and wrong on some
tracks the owner has checked (§19.9, §20.7 Papa T). Independent signal checks (ACF peaks, grid
regularity, backbeat ratio, ratio analysis) are evidence about the audio, not labels.

### 22.1 Method (pre-declared before any result)

- Population: `FableGearTestbed/results/rb_refresh_iron.jsonl` (the §21 run, 20,096 Rekordbox-analysed
  tracks). Split dev/hold by `sha1(rb_id)` parity, 600 random tracks each (seed 42), disjoint from the
  golden rows.
- Candidates: Iron's pick b times {1, 2, 1/2, 3/2, 2/3, 4/3, 3/4}, kept if within 55-200 BPM.
- Features, from a 45 s window at one third into the track, decoded via `iron.api._decode`:
  kick-band (40-120 Hz) ACF at the candidate period; kick grid strength (best phase, mean over grid
  points, over whole-window mean); snare-band (1-5 kHz) grid strength; backbeat ratio on Iron's grid
  (doubled candidate only).
- Extraction: `scripts/experiments/bpm_discriminator.py extract` (committed with this section; no rule
  search in the repo). Rule search: `FableGearTestbed/harness/bpm_disc_eval.py` (outside the repo, so
  rejected rules are not committed).
- Rule family: score = weighted sum of dev-standardised features; switch from b only if the best
  candidate beats b by a margin; optional backbeat gate on doubling. 70 configs. Selected on dev
  within-4% (tie-break: fewer switches), then reported once on holdout.

### 22.2 Results (n = 600 dev, 600 hold; demonstrated, from `bpm_disc_eval.py`)

| | dev exact / within 1% / within 4% | hold exact / within 1% / within 4% |
|---|---|---|
| Iron (current code) | 82.8 / 89.3 / 93.8 | 82.0 / 88.8 / 93.8 |
| dev-selected rule (grid only, margin 1.5) | 80.8 / - / 91.3 | 80.2 / - / 92.0 (11 switches) |

- **No config in the 70-config grid beat Iron on dev** (best 91.3% vs 93.8%). The dev-selected rule
  breaks 11 holdout tracks that Iron gets right and fixes 0.
- Single-feature argmax over candidates (no rule, no margin), within 4%: ACF 48.2% dev / 44.3% hold;
  kick grid 20.2% / 22.8%; snare grid 20.0% / 23.3%. Each breaks hundreds of Iron-correct tracks, which is
  the octave bias §3 and §19 describe: the sparser candidate's grid is a strict subset (§11.6, §13.3).
- Among Iron-wrong tracks whose true tempo is one of the candidates (26 dev, 28 hold), argmax ACF picks the
  truth 5/26 and 10/28; snare 6/26 and 10/28; grid 7/26 and 4/28. Chance among about five candidates is
  roughly 20%, so this is weak, not usable.
- Owner ear labels (not used for tuning, no row switched by the chosen rule): Iron correct on 4 of 10
  (both Chill Vibes files, the third Chill Vibes row, Papa T). Iron wrong on 6 (vital_elements x2, Wisdom,
  infiltrata, funky_house at about 86-88 for truth 172-176; Pain at 117 for truth 173-177). The DnB rows
  do not show the doubled candidate (about 172-175) ranking first on any feature.
- Not matched: "Gold Digger" (not in the snapshot) and "02-phantasy_and_shodan" (the file is named
  `02-phantasy_and_shodan-you_are_all_alone-xtc`, so the exact-stem rule misses it). Both are still open.

### 22.3 Verdict and what this does NOT show

- Iron's detector is **unchanged**. The held-out result does not clear the bar (no gain, and breaks on the
  slow tracks §20.8 protects, e.g. Chill Vibes at 86-91). §5 applies.
- This is the grid and backbeat family that §11.6, §13.3 and §20.9 already covered. The ACF feature is the
  one Iron's harmonic sum already uses. So this is a re-test on a larger, held-out sample, not a new
  mechanism. It confirms that family's failure at n=600 rather than extending it.
- Sample size is modest: 37 Iron-wrong tracks per half, so the holdout has about 28 candidates in reach. A
  one-track change moves within-4% by about 0.17 points. At this n the standard error on Iron's ~94%
  is about 1 point (95% interval about +/-2). Iron and the rule are scored on the same tracks, so the
  paired break/fix counts (11 breaks, 0 fixes) are a more useful comparison than the two absolute rates.
- The owner's ear labels are 10 rows, and 6 of them are the same DnB pattern. Nothing here generalises
  beyond that population.
- What would change the answer: a feature that actually separates felt tempo from drum pulse (the §19.9
  convention question, which is a product decision, not a measurement), or a larger ear-labelled set of
  Iron-wrong tracks, which is the first thing to collect.

### 22.4 Still open

- Decide the convention (felt tempo or drum pulse) for 160-185 BPM DnB before choosing any target (§19.9).
- Ear-label about 30 Iron-wrong tracks drawn from the holdout set, so any future rule has a labelled
  target beyond the current 10.
- Fix the golden matching for "02-phantasy_and_shodan" (suffix) and add "Gold Digger" once it is on disk.

## 23. Key failure-pattern audit, the 2,000-track run, and held-out tests of four fixes (2026-10-10)

Scope: the task "fix Iron key-detection mismatches". Everything below is measured; nothing is
shipped. Evidence labels: **demonstrated** = measured on the named set; **inferred** = a
reading of the numbers, not checked by ear.

### 23.1 The 2,000-track run is not a detector accuracy number

*(The BPM side of this same run is §19; this section is the key side.)*

`FableGearTestbed/results/iron_db_2000.jsonl` (first 2,000 rows of the FableGear DB; 0
crashes). Reported by the harness as "KEY vs DB tag: exact 355 (19.2%)" of 1,847.

- **Bug in the harness, demonstrated.** `iron_db.py` compares Iron's Camelot output to the DB
  `key` string as raw text. The DB mixes Camelot (`8A`, 1,748 rows) with note names (`Am`,
  75 rows in this set), so those 75 can never match. Normalised to Camelot: **396 / 1,823 =
  21.7%**. Patch the comparison in `iron_db.py`; this was not edited here (testbed file).
- **The reference is not Rekordbox, demonstrated.** `fg_content.in_rekordbox` is 0 for all
  2,000 rows, so these are file-tag keys — the population §18.2 says is not reliable.
- **Error mix against those tags, demonstrated (n=1,823):** random 52.1%, fifth 16.5%,
  parallel 6.6%, relative 3.1%, exact 21.7%. Iron predicts minor 85% of the time; the tags
  are 76% minor.
- **Unknown, not verified:** which detector revision produced this run. The harness reads
  `~/Documents/FableGear`, which was not connected. The connected Mac checkout is at
  `1840750`, before the §18 key code. Confirm the revision before using this run as a
  "before" number.

Conclusion (inferred): this run cannot say whether Iron or the file tags are wrong on the
52% "random" rows. Next step is a Rekordbox-analysed subset (`Analysed != 0`) or ear-checks.

### 23.2 Discriminative key profiles: rejected

Model: 24 candidates (tonic x mode), score = W_mode · roll(chroma, −tonic) + bias, trained
with softmax cross-entropy on the §18 chroma (`train.json`, n = 798). Chroma is centred and
unit-normalised first, as Pearson does; without that the minor template won every track.
Regularisation and bias-learning were chosen by 5-fold CV on train only.

| | train-CV exact | rb200 | mixed150 | rb200 minor predicted |
|---|---|---|---|---|
| shipped (§18, minor bias 0.08) | 54.1% | **65.0%** | **56.7%** | 91% |
| discriminative, λ=1e-4, no bias learned | **55.9%** | 64.0% | 50.7% | 99% |

Held-out is worse on both sets. Mixed150's 76% minor is over-predicted at 97%. Demonstrated;
the mechanism (a free prior learned from an 82%-minor train set) is inferred.

### 23.3 Frame-level variants on the shipped chroma: rejected

Per-frame whitened 270-bin spectra were decoded once from the testbed audio, using Iron's
own body window and production `key.detect_key`. Rebuilding the whole-clip chroma from those
frames reproduces the shipped output exactly (65.0% / 56.7%), so the comparison is like for
like. Candidates were written down before results were checked.

| variant | rb200 exact | mixed150 exact | fifth (rb200 / mixed) |
|---|---|---|---|
| shipped | **65.0%** | **56.7%** | 10.0% / 15.3% |
| F1: top 50% of frames by energy | 56.5% | 48.7% | 21.0% / 21.3% |
| F1: top 75% of frames by energy | 66.5% | 55.3% | 10.5% / 16.7% |
| F2: 4-segment majority vote (ties → whole) | 65.0% | 54.7% | 8.0% / 16.7% |
| F3: per-frame unit-norm chroma, summed | 63.5% | 57.3% | 13.0% / 16.0% |

No variant wins both sets; the top-75% row is +1.5 / −1.4, inside the noise (SE about 3.4
and 4 points). The top-50% result is informative: discarding the quieter half of frames
roughly doubles fifth errors, so the fifths depend on how the full track's energy is weighted
(inferred from a single cut). Not wired anywhere.

### 23.4 Where the errors are, on the shipped detector

On rb200 (65.0% exact), the 35% of misses split as: random 22.0%, fifth 10.0%
(almost all "ref tonic → detected a fifth above", 15 of 20), relative 2.0%, parallel 1.0%.
On mixed150 (56.7%): random 16.7%, fifth 15.3%, parallel 6.0%, relative 5.3%.

Confidence carries signal (demonstrated): rb200 tracks with confidence ≥ 0.8 are 85% exact
and make up 60% of the set; ≥ 0.6 is 73% on 84%. On mixed150 the same thresholds give 65%
and 61%. A display flag at low confidence looks worthwhile; it does not change the answer.

### 23.5 Essentia comparison: not run in §23 (superseded by §24)

Essentia was not available when §23 was written. §24 runs it on the same audio.

### 23.6 What would settle the open questions

1. Confirm which detector revision produced `iron_db_2000.jsonl`, then re-run it with the
   Camelot-normalised comparison, restricted to Rekordbox-analysed rows.
2. Ear-check ~20 random-miss tracks from rb200 to split Iron errors from reference errors.
3. Only then try a new mechanism. The untested levers are per-track bass/tonic-triad
   features (needs a new decode pass) and a confidence gate. Frame-energy weighting,
   segment voting and learned priors have now failed on held-out data.

---

## 24. Essentia vs Iron key on identical audio (follow-up to §23, 2026-10-10)

Essentia 2.1b6 installed in the working container from PyPI and run as a **development
oracle only**. Essentia is AGPL-3.0 / commercial; it must not become a runtime dependency
(CLAUDE.md, §0). The testbed sandbox is aarch64 with no Essentia wheel, so the comparison
ran in the container.

Method: a 60 s mono 22.05 kHz excerpt from one-third into each track (the same body start
Iron uses), cut on the owner's machine with ffmpeg. Iron = `iron.key.detect_key` on the
excerpt (current code, so not the same 240 s window as §18's 65.0%). Essentia =
`KeyExtractor` with each built-in profile. Truth = Rekordbox KeyName (rb200) or the older
mixed150 keys. No tuning on these sets.

| detector | rb200 exact (n=200) | mixed150 exact (n=150) |
|---|---|---|
| **Iron (60 s excerpt)** | **63.0%** | 49.3% |
| Essentia edma | 55.0% | 48.7% |
| Essentia bgate | 48.5% | **52.0%** |
| Essentia shaath | 51.5% | 48.7% |
| Essentia krumhansl | 43.5% | 45.3% |
| Essentia temperley | 20.5% | 32.7% |

Reading (demonstrated on these sets, not significance-tested): Iron is ahead of every
Essentia profile on rb200, by 8 points over edma. On mixed150, Essentia bgate is ahead by
2.7 points, inside the SE (about 4 points), so no clear winner there. Picking the best
Essentia profile per set would be selecting on the test set, so the table shows all of them.

Failure pattern: Essentia edma has more parallel errors on mixed150 (14.7% vs Iron's 5.3%).
Iron has more fifth errors on mixed150 (18.0% vs 13.3%).

Still open: a paired test (McNemar) and a second library before "beats Essentia" is claimed.
The 2,000-track run still lacks Rekordbox-analysed truth (§23.1).

**Harness fix applied (same day).** `iron_db.py` on the testbed now maps DB keys to Camelot
before comparing (`to_camelot`, 0 unmapped). Re-scored on the existing 2,000 rows: exact
407 / 1,847 = **22.0%** (was 19.2%). Iron was not re-run. Still file-tag truth, so this is
not a detector accuracy number.

---

## 25. Repeatable Iron vs Essentia vs Rekordbox benchmark, and the first baseline (2026-10-10)

Goal from the project brief: a repeatable harness that scores Iron, Essentia and Rekordbox on
key and BPM against the same ground truth, so each tuning change can be measured. Rekordbox is
the reference here, not a third engine: its values are the truth, so "match Rekordbox" means
agreement with them. Labels: **demonstrated** = measured in this session; **inferred** = read from
the numbers, not separately tested.

### 25.1 What was built

- `scripts/benchmark_key_bpm_vs_rekordbox.py`: one harness, one manifest, every engine on the same
  audio. Engines: `iron` (`iron.analyze`, production defaults) and `essentia` (BPM:
  `RhythmExtractor2013(method="multifeature")`, the call `audio_processor._detect_bpm_essentia`
  makes; key: `KeyExtractor(profileType="edma")`). **The Essentia key path is not in production.**
  The app's key path is Iron, with `audio_processor._detect_key` (librosa) only as the fallback when Iron returns
  no key (§17.3), so Essentia is a reference comparator, not part of the app.
- Scoring: BPM exact (±0.6), within 1%, MIREX 4%, and misses classed as double / half / 3:2 / 2:3 /
  other so octave and compound-meter errors show up. Key: Camelot exact plus the §18.1 MIREX weights
  (exact 1, fifth 0.5, relative 0.3, parallel 0.2). Declined tracks count as misses in
  `exact_of_total`.
- `tests/test_benchmark_key_bpm_vs_rekordbox.py`: 22 tests of the scoring rules (no audio needed).
  The harness was smoke-tested end to end on synthetic audio. Essentia is imported only by this
  dev script, never by the app; it is not added to any requirements file.
- Resumable JSONL output, `--summary-out` JSON, and a `--limit` for quick runs. The summary is
  computed over tracks where every requested engine produced a row, so engines compare on the same
  tracks.

**`iron_db.py` was not reused as the benchmark.** It lives in the owner's testbed
(`~/FableGearTestbed/harness/`), not in the repo. It is Iron-only, and its own docstring says the
DB's BPM and key are old tag values, not ground truth. Its last run (`results/iron_db_2000.log`,
87.8% BPM and 19.2% key agreement with those tags) should not be cited as accuracy. The new harness
borrows its resumable-JSONL and process-pool pattern.

### 25.2 Ground truth used

- **rb200**: 200 tracks Rekordbox 7 analysed (BPM and `KeyName` from its own analysis). Mostly
  118-130 BPM house, so BPM is saturated on it (see 25.4). Audio lives on the owner's device
  (`FableGearTestbed/rb200/pristine`), not in the repo.
- **mixed150**: 150 `source=rekordbox` rows from the testbed `manifest.json`. BPM and keys come from
  the older Passport `master.db` (§16, §18.2), so this is a weaker reference than rb200.
- **full50**: the first 50 rb200 tracks in every 4th position (by manifest index). This is the set
  both engines ran on at full length. It's the fair comparison.
- **excerpt50**: 60-second mono clips from the middle of the same 50 tracks. Built first, to get
  Essentia's output on the same audio when Essentia couldn't run on full files. It turned out to
  mislead (25.3).

### 25.3 Results (demonstrated)

Summaries are committed under `docs/iron/benchmarks/` (aggregate only; no per-track titles or paths).

**full50, same 50 full tracks, both engines (fair comparison):**

| metric | Iron | Essentia |
|---|---|---|
| BPM exact (±0.6) | **100%** (50/50) | 96% (48/50) |
| BPM MIREX (4%) | **100%** | **100%** |
| BPM octave / compound misses | 0 | 0 |
| Key exact (Camelot) | **64%** (32/50) | 54% (27/50) |
| Key MIREX-weighted | **0.716** | 0.642 |
| mean s/track (4 workers, Linux) | 2.36 | 7.4 |

Essentia's key errors: 10 "other", 7 fifths, 4 relatives, 2 parallels. Earlier runs (excerpts)
also showed it calling C minor on 11 of 50 tracks, 6 wrong; not investigated further.

**rb200, Iron only, full tracks (n=200):** BPM exact 100% (200/200); key exact 65.0% (130/200),
MIREX-weighted 0.708. Matches the §18 headline (65.0%), so the number is reproduced, not new evidence.

**mixed150, Iron only, full tracks (n=150):** BPM exact 80.0%, within 1% 87.3%, MIREX 90.7%
(4 double, 4 half, 1 2:3, 4 misses, 5 MIREX-only, 1 no output). Key exact 56.7%, MIREX-weighted
0.671. Close to §16.1 (80.5% / 91.3% MIREX, a slightly different count) and equal to §18.5 (56.7%).

**excerpt50 (60 s clips), both engines:** Iron BPM exact 96% / MIREX 96%; Essentia BPM exact 88% /
MIREX 100%. The two Iron misses are gross: track 144 at 82.3 BPM vs 123.5 (a 2:3 error) and track
196 at 166.7 vs 123.0. **On the full tracks, Iron gets both right** (123.05 and 123.05). So the
clip protocol causes those misses; they are not a fault of Iron on full tracks. Essentia's
excerpt result is also on clips, so the excerpt table cannot be used to rank the two engines.

### 25.4 Caveats

- **Rekordbox is not checked against an independent truth.** No human-annotated set exists here.
  "Matches Rekordbox" is agreement with Rekordbox's values; whether Rekordbox itself is right is
  unknown.
- **rb200 can't separate the engines on BPM** (100% exact for Iron; mostly 118-130 BPM house, §16.1).
  Only mixed150 and full50 show tempo differences, and full50 is 50 tracks.
- **n=50 is small.** A 95% interval on 64% key accuracy is roughly ±13 points. The key gap on full50
  (10 points, 5 tracks) and Essentia's two BPM misses are suggestive, not conclusive.
- **Essentia is only measured on 50 tracks.** The sandbox that could install Essentia had no audio;
  the device's Linux VM had no Essentia wheel (its pip index blocked it). So there is no full-library
  Essentia number, and mixed150 has no Essentia run at all.
- **Essentia is a reference comparator, not part of the app.** The app's key path is Iron (§17.3, §18); librosa runs
  only as the fallback when Iron returns no key. The librosa figures from §18 (45.5% / 32.7% on rb200 / mixed150,
  versus Iron's 62.5% / 49.3% on the same sets) describe the previous key path. The Essentia key here is a new
  reference, chosen because it is the one the owner named.

### 25.5 Where this leaves the goal (inferred from the numbers above)

- **BPM:** on full50, Iron matches Essentia at MIREX (100% each) and beats it on exact (100% vs 96%).
  That supports "Iron ≥ Essentia on BPM" on this sample. It does not support "beats Essentia" on a
  larger, stratified set until mixed150 or a larger full-track set is run for both. The weakest
  real tempo population is mixed150 (MIREX 90.7%: 4 halves, 4 doubles, 4 misses).
- **Key:** Iron beats the Essentia key path on full50 (64% vs 54%). The previous key path
  (librosa, §18) is far below both. This is the strongest result in this section, with the n=50 caveat.
- **Rekordbox:** the goal "match or beat Rekordbox" cannot be checked with this ground truth, because
  Rekordbox is the ground truth.

### 25.6 Reproduce

```
python3 scripts/benchmark_key_bpm_vs_rekordbox.py --manifest <set>/manifest.json \
  --audio-dir <set>/pristine --engines iron,essentia --workers 4 \
  --out results/bench.jsonl --summary-out results/bench_summary.json
```

The `--audio-dir` override is needed when the manifest's `path` points at a machine that doesn't
hold the audio. Essentia needs `pip install essentia` (dev-only; check the license before any runtime
use, §0 and the tool catalog). Results are resumable: rerun the same command to fill in missing rows.

### 25.7 Next steps (not done here)

1. Run both engines on the 150-track mixed set, full-length, on a machine that has Essentia and the audio.
   This is the test that actually bears on "beats Essentia on tempo".
2. Diagnose Iron's full-track 2:3 and half-tempo misses on mixed150 (§2, §8.1 applied to this set).
3. Iron is now the app's key path, so this table already reflects what ships. Add librosa as a third engine
   only if a comparison with the previous key path is still wanted.


---

## 26. Record Room integration: Iron and Anvil as library actions, and the USB gap (2026-10-13)

Workflow and plumbing, not detector accuracy. No Iron tempo or key output changed.

### 26.1 Audit of main against the five integration requirements (demonstrated from code)

- **Record Room access: was missing.** Tag Tracks ran only from Chop Shop (`static/chop_shop/runners.js`).
- **Persist to the FableGear DB: demonstrated on the Chop Shop path** (`cli.py` `_persist_process_results` → `bulk_set_analysis`).
- **Anvil tags from DB data: was missing.** File tags were written only from the in-memory detector result (`audio_processor.py` `_write_tags`).
- **Data follows the track in playlists: demonstrated inside the DB** (playlists reference `content_id`; `duplicate_content` copies bpm and key).
- **USB output readable by Pioneer hardware: missing in the Record Room.** `helpers.py` `_run_export` reads the Rekordbox DB, writes `PIONEER/Master/master.db`, and passes neither BPM nor key to `add_content`. Hardware readability of that layout is not verified; the code's own note in `_detect_pioneer_drive_layout` says it is not a standard Rekordbox export.

### 26.2 What changed

- `routes_player.py`: `POST /api/library/tracks/<id>/analyze` runs `audio_processor._analyze_iron` (Iron only, no librosa fallback) and persists through `bulk_set_analysis`. A missing value keeps the stored one. Reads the audio file, never writes it.
- `routes_player.py`: `POST /api/library/tracks/<id>/tags` writes the database's BPM and key into the file's tags through `audio_processor._write_tags` (Anvil, with its mutagen fallback). It is the only Record Room action that writes an audio file, and it is explicit and refused for tracks with no analysis.
- `static/record_room/context_menu.js`: two track menu items, "Analyse BPM & key (Iron)" and "Write BPM & key to file tags".
- `tests/test_record_room_iron_anvil.py`: 8 tests on temp fixtures, with Iron and `_write_tags` stubbed. No real Rekordbox DB or Passport drive touched.

### 26.3 Still open (decision needed, not implemented)

- **USB export carrying key and BPM.** The options are (a) route the Record Room export through `OneLibraryWriter` (`fablegear_database/onelibrary_writer.py`, which writes `bpmx100` and key, plus ANLZ via `PioneerExporter.export_track_anlz`), which is the CLI `export-onelibrary` path, or (b) pass BPM and key into `add_content` on the `master.db` layout. Option (a) is recommended. Hardware readability of either is not verified by any test in this repo.

## 27. Key: a multi-view learned model replaces the profile detector (2026-10-14)

Task (from the coordinator, branch `iron-key-profiles`): improve and measure Iron's key accuracy, with
the Faraldo et al. 2016 EDM profiles as the suggested direction. Labels: **demonstrated** = measured in
this section on the named set; **inferred** = a reading of the numbers; **unknown** = not tested.

**Conflict with the brief, flagged.** The brief names Faraldo-style corpus profiles as the candidate. SS17.4
planned that and SS18 already did it (profiles learned from the owner's Rekordbox-analysed library, the
paper's own "profiles from corpus analysis" idea). The paper's full text is still behind the repository's
access wall (a fetch of the UPF record returned "Access Denied"; I did not try to get around it), so no
profile values came from it, and `edmkey` was not opened. The work below starts from the SS18 detector as
the thing to beat.

### 27.1 Data, labels and the selection rule

| set | n | label source | role |
|---|---|---|---|
| `train` | 798 | Rekordbox 7 analysis (`Analysed != 0`) | the SS18 training set |
| `train2` | 1,997 | same | extra training data (added in this section) |
| `rb200` | 200 | Rekordbox 7 analysis | held-out (SS16/18/23) |
| `mixed150` | 150 | older Passport `master.db` tag keys (SS18.2) | held-out; a different, weaker reference |
| `rbfresh` | 999 | Rekordbox 7 analysis | held-out; new, seeded, disjoint from all of the above |
| `confirm` | 998 | Rekordbox 7 analysis | **untouched until the configuration was frozen** |

`train2`, `rbfresh` and `confirm` were drawn (seeded) from the 20,096-track Rekordbox-analysed population
of SS21, excluding any track whose path, or file size, appears in another set, and one copy per
(size, length). Up to three files per set (none in rb200 or mixed150) failed to decode and are excluded. **Ground truth is
Rekordbox's own key, not a human label** (mixed150: older tag keys). Everything below measures agreement
with those references, and the model is fitted to agree with Rekordbox 7 on this library.

Rule: view set, regularisation and minor shift are chosen by 5-fold CV on the training sets only; held-out
sets are scored for the CV-selected configuration of each family; `confirm` is scored once, after freezing.

**Disclosure:** the multi-view idea (27.4) was first tried in a one-off probe on the 798-track set, and that
probe printed held-out numbers for its CV-selected configuration (rb200 66.5%, mixed150 58.0%, rbfresh
58.7%) before the search grid below was fixed. I then widened the grid, added `train2`, and created
`confirm` precisely so that the headline number does not depend on sets I had already looked at.

Checks that the lab measures the real detector (demonstrated): the cached log-frequency spectra equal
`dsp.whitened_log_spectrum` to 6e-8; the offline replica of the then-shipped detector (now
`detect_key_profile`) agrees with the live code on 80 of 80 tracks; relearning the SS18 profiles from `train` returns the shipped
constants to four decimals; and, at the end, the production `iron.key.detect_key` reproduces the offline
model's counts exactly on all four held-out sets.

### 27.2 Baseline, same session (SS18 profile detector, production code, `detect_key_profile`)

| set | n | exact | fifth | relative | parallel | whole-tone-up minor | weighted MIREX |
|---|---|---|---|---|---|---|---|
| rb200 | 200 | 130 (65.0%) | 20 (10.0%) | 4 (2.0%) | 2 (1.0%) | 6 (3.0%) | 0.708 |
| mixed150 | 150 | 85 (56.7%) | 23 (15.3%) | 8 (5.3%) | 9 (6.0%) | 2 (1.3%) | 0.671 |
| rbfresh | 999 | 540 (54.1%) | 150 (15.0%) | 54 (5.4%) | 38 (3.8%) | 21 (2.1%) | 0.639 |
| confirm | 998 | 552 (55.3%) | 153 (15.3%) | 58 (5.8%) | 36 (3.6%) | 18 (1.8%) | 0.654 |

"Fifth" = same mode, tonic a fifth or fourth away (both directions, as in SS18.1); "whole-tone-up minor" =
both minor, detected tonic two semitones above the reference, counted inside "other". The SS18 numbers
reproduce (65.0% / 56.7%). Detector accuracy on its own training set is 54.8% and on `train2`, which its
profiles never saw, 54.9%: the shipped detector is not overfit, it has reached the ceiling of its
feature family.

Error structure on `rbfresh` (demonstrated): the reference key is the detector's top choice 54.1% of the
time, top two 71.3%, top three 78.3%. The largest single class is minor-to-minor with the tonic a fourth or
fifth away (140 of 999: the i/iv/v confusion), where the two keys differ by one note of the scale.
Confidence carries signal (66% exact at >= 0.8, 26-37% below 0.7).

### 27.3 Mechanisms tried on the single-view chroma (all rejected; SS23-style discipline)

Families were declared first, each with a CV grid on `train` (n = 798); held-out numbers are for the
CV-selected configuration only (exact: rb200 / mixed150 / rbfresh; baseline 65.0 / 56.7 / 54.1):

| family | CV-selected | train CV (baseline 54.1) | held-out |
|---|---|---|---|
| whitening variants (envelope 0.5/1/2 oct, threshold, sqrt/square, no whitening) | 1-oct, threshold 0.25, minor bias 0.12 | 55.3 | 57.0 / 53.3 / 54.3 |
| bass-band chroma blended into the score (3 bands, 3 weights) | 55-400 Hz, weight 0.25 | 53.9 | 60.0 / 52.7 / 54.1 |
| k sub-profiles per mode (k = 1..4) | k = 1 (= baseline) | 54.1 | 65.0 / 56.7 / 54.1 |
| bass-energy tie-break between fifth-related top-2 candidates | margin 0.02, 55-260 Hz | 54.0 | 64.5 / 54.7 / 54.5 |

None beats the baseline on held-out data. Larger bass weights make fifth errors *worse*. Direct check: the
strongest bass pitch class equals the reference tonic only 33-39% of the time (rbfresh 37.5% in
55-165 Hz, 38.8% in 55-260 Hz), against 54-65% for the full detector, so bass is a weak, only partly
independent cue (demonstrated). k = 3 sub-profiles lowers fifth errors (14.5% to 13.3% CV) but not exact
matches. Kept in the code base: nothing; the lab scripts reproduce each row.

### 27.4 What worked: a tonic-equivariant linear model over several whitening views

Score of (tonic t, mode m) = sum over views g of `W[m, g] . roll(chroma_g, -t)` + `b[m]`, each view's
12-bin chroma made zero-mean and unit-norm, one shared weight vector per mode, softmax over the 24 keys,
fitted by L2-regularised cross-entropy (L-BFGS). Parameters: 2 x 12 x views + 2 (98 for four views).
Views searched (5 view sets, 4 regularisation strengths, 4 minor-logit shifts) by 5-fold CV on
`train + train2` (n = 2,795):

| view set | best CV exact |
|---|---|
| `w1` (the SS18 view only) | 57.2% |
| `w1, w05, w2` (whitening envelopes 1, 0.5, 2 octaves) | 58.2% |
| **`w1, w05, w2, mag` (+ raw magnitude), lam 0.03, minor shift -0.25** | **58.4% (selected)** |
| + bass band | 58.0% |
| + two more whitening variants | 58.2% |

Frozen configuration: four views, lam 0.03, minor shift -0.25. **Held-out results, run through the
production code** (`scripts/experiments/key_lab_live.py`; before = `detect_key_profile`, after =
`detect_key`):

| set | n | exact before -> after | fifth | relative | parallel | whole-tone-up minor | weighted MIREX | fixed / broke, McNemar p |
|---|---|---|---|---|---|---|---|---|
| rb200 | 200 | 65.0% -> **68.0%** | 20 -> 20 | 4 -> 2 | 2 -> 3 | 6 -> 7 | 0.708 -> 0.736 | 9 / 3, p = 0.15 |
| mixed150 | 150 | 56.7% -> **59.3%** | 23 -> 21 | 8 -> 6 | 9 -> 6 | 2 -> 4 | 0.671 -> 0.683 | 13 / 9, p = 0.52 |
| rbfresh | 999 | 54.1% -> **58.0%** | 150 -> 116 | 54 -> 47 | 38 -> 33 | 21 -> 31 | 0.639 -> 0.658 | 90 / 51, p = 0.0013 |
| **confirm** | 998 | 55.3% -> **60.4%** | 153 -> 139 | 58 -> 43 | 36 -> 33 | 18 -> 19 | 0.654 -> 0.693 | **111 / 60, p = 0.0001** |
| pooled | 2,347 | 55.7% -> 59.9% | | | | | | 223 / 123, p = 8e-8 |

Bootstrap 95% intervals on the exact-match gain: rb200 +3.0 [0.0, +6.5], mixed150 +2.7 [-3.3, +8.7],
rbfresh +3.9 [+1.5, +6.2], confirm +5.1 [+2.6, +7.6]. The two small sets are not significant alone; all
four move the same way. The predicted-minor share is 94 / 83 / 86 / 88% against a true 91 / 84 / 85 / 86%.
The one class that grows is whole-tone-up minor on `rbfresh` (21 -> 31); on `confirm` it is flat
(18 -> 19), so I read it as noise plus a small trade, not a new failure mode (inferred).

**Sensitivity runs, post hoc and labelled as such (the selection above was already frozen):**

- A. Same search, trained on the original 798 tracks only: selected the same view set; rbfresh 57.6%
  (p = 0.0055), rb200 67.5%, mixed150 60.0%. The gain does not need the extra training data.
- B. Single view (`w1` only) on `train + train2`: rbfresh 57.7% (p = 0.0030) but **rb200 62.5% and
  mixed150 54.7%, both below the baseline**. The extra views are what make the gain hold across sets.

### 27.5 CONTESTED FINDING: SS23.2 rejected a discriminatively trained key model

SS23.2 trained the same kind of model on one chroma view (798 tracks, a learned mode bias) and it lost
on held-out sets (rb200 64.0% vs 65.0%, mixed150 50.7% vs 56.7%). Sensitivity B reproduces that pattern
for one view: it gains on the in-distribution `rbfresh` and loses on the two small sets. The four-view
model does not. The point of conflict is therefore *single view* versus *several whitening views*, plus a
minor shift chosen by CV rather than learned freely; it is not "discriminative training fails". SS23.2's
conclusion stands for what it tested. (Inferred: the extra views add information about which spectral
peaks are narrow and which are broad that one whitening width throws away. Not isolated further.)

### 27.6 What changed in the code

- `iron/dsp.py`: new `whitened_log_spectra` (one STFT and log-frequency map, a row per whitening envelope
  width plus optionally the raw magnitude); `whitened_log_spectrum` is now its one-octave row and is
  unchanged in output.
- `iron/key.py`: `detect_key` is the model; the weights are 98 numbers in the file (fitted by this repo's
  own code on the owner's library). `detect_key_profile` is the SS18 detector, kept for A/B
  benchmarks. **Confidence is now the winning key's softmax probability** (0..1), not a Pearson
  correlation: on `confirm`, accuracy is 23% below p = 0.3 (n = 86), 48% at 0.3-0.5 (369), 69% at 0.5-0.7
  (328), 83% at 0.7-0.9 (198), 88% above 0.9 (17). Nothing in the app thresholds on it (checked).
- `scripts/benchmark_iron_key.py`: its "old detector" arm now routes to `detect_key_profile`; without that
  it would have silently compared the new model with itself.
- Tests: a 24-key synthetic triad test (every major and minor triad must come back as exactly that key;
  mutation-checked: a one-semitone rotation or a major/minor swap fails 24 of 24), dsp tests for the new
  function, and baseline/probability/shape tests. Runtime is about 0.14 s per 240 s clip against 0.13 s
  (indicative: other jobs were running).

### 27.7 What this does NOT show

- It does not show the model is closer to the music. Both detectors are scored against Rekordbox's key,
  and the model is fitted to agree with Rekordbox 7 on this library. There is still no ear-checked key
  set; collecting about 30 tracks where the two detectors disagree would be the next step.
- **Decision for the owner:** the training labels are Rekordbox 7's key output on the owner's own library
  (as in SS18). No Rekordbox code or weights are used. If that is not acceptable for the for-sale app, the
  labels can be replaced by ear-checked keys; the lab rebuilds in minutes.
- One library, one reference, one seed per set. rb200 and mixed150 are too small to confirm the gain by
  themselves. The regularisation optimum (0.03) is at the edge of the grid searched.
- Detection of modal or ambiguous-tonic music (the i/iv/v group) improved but did not go away: fifth errors
  are still 10-14% of tracks.

### 27.8 Still open

1. Ear-check ~30 detector disagreements to split model errors from reference errors.
2. Per-segment or chord-sequence evidence for the i/iv/v confusion (global chroma cannot see which chord is
   "home"); SS23.3's segment vote failed on the old detector, a model-level version is untested.
3. Retrain when Rekordbox's analysis of the remaining ~50,000 tracks finishes; re-run `key_lab_logit.py`.
4. The beat-timing session (`fabledharbinger-fd`) works in `iron/beats.py`; this change does not touch it.

### 27.9 Reproduce

```
export PYTHONPATH=<worktree>   # iron is not installed in the venv
python scripts/experiments/key_lab_extract.py sets  --out-dir D            # manifests: train, rb200, mixed150, rbfresh
python scripts/experiments/key_lab_extract.py extra train2  --out-dir D --n 2000
python scripts/experiments/key_lab_extract.py extra confirm --out-dir D --n 1000
for s in train rb200 mixed150 rbfresh train2 confirm; do
  python scripts/experiments/key_lab_extract.py extract --manifest D/$s.json --out D/$s.npz --workers 5; done
python scripts/experiments/key_lab.py baseline --lab D                     # offline replica + live check
python scripts/experiments/key_lab_exp.py --lab D --out D/exp.json         # SS27.3 families
python scripts/experiments/key_lab_logit.py --lab D --out D/logit.json --confirm --export D/model.json
python scripts/experiments/key_lab_live.py --manifest D/confirm.json --out D/live_confirm.json
```

Aggregate results: `docs/iron/benchmarks/2026-10-14_key_model_vs_profiles.json`. Per-track files stay in
`~/FableGearTestbed/keylab/` (outside the repo).

## 28. Key: read the whole track, and what else was tried (2026-10-14)

Task (from Marshall): after the SS27 model, mix and match options from the Mixed In Key / Platinum Notes
research and find a direction that improves the status quo. Labels: **demonstrated** = measured here on
the named set; **inferred** = a reading of the numbers; **unknown** = not tested.

**Outcome in one line.** The one lever that moved the numbers is *how much of the track the key is read
from*: the whole track (up to 10 minutes) instead of the tempo body window agrees with Rekordbox's key
about 1.4-1.8 points more often. Everything else tried (octave-aware views, time-segment views, a
nonlinear scorer) added at most about a point and was not shipped. The gain is real but small, and on the
untouched sets alone it is borderline (p = 0.06); the stronger evidence is out-of-fold (SS28.3).

### 28.1 Where the idea came from (and what the Platinum Notes research did not give us)

Platinum Notes (Mixed In Key's file-repair tool) is not a key detector: public sources describe loudness
levelling, clipped-peak repair (peaks above -0.1 dB), a limiter and a pitch correction of about 3-10
cents per lossless file (batch totals in the 2013 DJ TechTools review; 0 for MP3). Its catalog entry is in
`docs/IRON_TEMPO_RESEARCH.md`. 288 of the 1,997 fresh tracks used here are `_PN` files; Iron's key
accuracy on them is 58.3% against 59.3% for the rest (SS27 model, body window; demonstrated, within noise),
so pitch-corrected files are not a problem for Iron. Nothing in the tool tells us how to detect keys. The
whole-track idea is our own inference from two facts: Rekordbox (the reference) analyses whole files, and
Mixed In Key's key detector reportedly moved from one global chroma to beat-aligned segments (v5) and a
full-range "piano roll" (v6) (vendor coverage, unverified). The inference that Rekordbox keys the whole
file is **unknown**: it was not checked against Rekordbox itself.

### 28.2 Mix and match on the cached spectra (all CV on train + train2, n = 2,795; baseline 58.4%)

| idea | best CV exact | verdict |
|---|---|---|
| octave-band chromas as extra views (3 bands, 6 bands, bands only) | 58.4-58.9% (6 bands: 58.6; w1 + 6 bands only: 57.9) | no gain (SE about 0.9) |
| first-half / second-half and thirds chromas as extra views | 58.1-58.4% | no gain |
| bands + halves together | 59.0% | +0.6, inside noise |
| rotation-equivariant 1-hidden-layer net (24 hidden units, linear skip) | 60.0% | +1.6 at n = 2,795 |
| same net, 48 / 96 hidden units | 59.6 / 59.3% (lighter regularisation: 58.2 / 57.6%) | overfits beyond about 24 units |
| same comparison at n = 5,295: linear 59.1%, net 59.8-60.1%, 3-seed net average 60.2% | | edge shrinks to about +1 |

The net is rotation-equivariant (twelve tonics share weights) and has about 1.3k parameters per copy, so
shipping it would mean thousands of constants or a data file for about one point. On the untouched set it
beat the linear model by only +0.2 (SS28.4). **Not shipped.** Octave-aware and segment views are cheap to
reproduce with the lab and look closed for a linear model; a *beat-aligned* segment version (Mixed In Key
v5) is untested, it needs a new extraction with the beat grid.

### 28.3 The window experiment (demonstrated)

Whole-track spectra were extracted for every set (the lab's `--window whole`, from 0:00, up to 600 s;
`window` in `key_lab_extract.py`). Because each cache keeps 8 time segments, other windows can be emulated
offline. Same frozen four-view linear model, trained on 800 tracks per window, exact match % on rb200 /
mixed150 / rbfresh / pooled (1,349 tracks):

| window | rb200 | mixed150 | rbfresh | pooled |
|---|---|---|---|---|
| whole track (0-8 of 8) | 66.0 | 60.7 | 61.1 | **61.7** |
| no intro (1-8) | 70.0 | 60.7 | 60.2 | 61.7 |
| no outro (0-7) | 69.0 | 60.0 | 59.6 | 61.0 |
| middle (2-6) | 67.0 | 62.0 | 57.2 | 59.2 |
| body-like (3-7) | 67.0 | 60.7 | 56.9 | 58.8 |
| first half / second half | 63.5 / 66.5 | 58.0 / 58.7 | 57.0 / 57.1 | 58.0 / 58.6 |
| first third / last third | 57.0 / 62.5 | 55.3 / 55.3 | 57.1 / 55.1 | 56.9 / 56.2 |

Accuracy rises with the amount of audio, whichever part is used (inferred: more frames average out
the chord changes and drum-only passages). This table was the exploration that found the idea, so it is
**not** an independent test. The independent evidence: on all 5,295 training tracks, same tracks and same
five folds (window was not tuned on these folds), out-of-fold exact match is **59.1% (body) -> 60.9%
(whole)**, 326 fixed / 231 broken, McNemar p = 6.6e-5.

Cost (indicative, the Mac was busy): decode + spectra + fold is about 0.68 s per track for the whole track
against 0.38 s for the body window. Decoding at 11 kHz gives chroma identical to 22 kHz (correlation
1.0000) and saves little (0.61 s), so it was not adopted.

### 28.4 Held-out results through the production code

`scripts/experiments/key_lab_live.py`: SS18 detector and the SS27 model (frozen weights,
`docs/iron/benchmarks/key_model_ss27_weights.json`) on the tempo body window, and the new production path
`iron.analyze` (whole-track key window, refitted weights). All arms are scored over every row, an
undetected key counting as a miss. Exact match %, SS27 -> now (SS18 for context):

| set | n | role | SS18 | SS27 -> now | fifth | relative | parallel | whole-tone-up minor | weighted MIREX | fixed / broke (p) |
|---|---|---|---|---|---|---|---|---|---|---|
| confirm2 | 998 | untouched | 57.0 | 60.7 -> **62.0** | 132 -> 126 | 38 -> 34 | 32 -> 31 | 19 -> 21 | 0.691 -> 0.700 | 56 / 43 (0.23) |
| confirm3 | 1,000 | untouched | 55.0 | 60.8 -> **62.3** | 112 -> 109 | 46 -> 44 | 26 -> 29 | 22 -> 23 | 0.683 -> 0.697 | 64 / 49 (0.19) |
| **pooled untouched** | 1,998 | | | 60.8 -> **62.2** | 244 -> 235 | 84 -> 78 | 58 -> 60 | 41 -> 44 | 0.687 -> 0.698 | **120 / 92 (0.063)** |
| rbfresh | 999 | seen (idea found here) | 54.1 | 58.0 -> 62.1 | 116 -> 114 | 47 -> 36 | 33 -> 32 | 31 -> 27 | 0.658 -> 0.695 | 68 / 27 (3e-5) |
| rb200 | 200 | seen | 65.0 | 68.0 -> 66.0 | 20 -> 22 | 2 -> 0 | 3 -> 5 | 7 -> 11 | 0.736 -> 0.720 | 8 / 12 (0.50) |
| mixed150 | 150 | seen, weaker reference | 56.7 | 59.3 -> 59.3 | 21 -> 20 | 6 -> 7 | 6 -> 8 | 4 -> 3 | 0.683 -> 0.685 | 10 / 10 (1.0) |
| all held-out | 3,347 | | | 60.3 -> 62.2 | 401 -> 391 | 139 -> 121 | 100 -> 105 | 83 -> 85 | 0.681 -> 0.698 | 206 / 141 (0.0006) |

Bootstrap 95% interval on the exact-match gain: untouched pooled [0.0, +2.8] points; all held-out
[+0.8, +3.0]. `confirm2` and `confirm3` were drawn after the configuration was frozen from CV and were not
looked at before; `rbfresh`, `rb200`, `mixed150` were all seen while exploring, so only the first two are
a clean test. The untouched gain (+1.4) is consistent in both sets but not significant at 5% on its own.
rb200 moves the wrong way by 2 points (4 net tracks of 200; inferred noise, not shown to be). Retraining
helps a little beyond the window: refitting the weights on whole-track chroma is worth about +0.2 over
re-using the SS27 weights on whole tracks (evaluated offline: 62.1 against 61.5 on confirm2, 62.4 against
62.7 on confirm3; no real difference). Confidence (probability) on the untouched sets, accuracy by bin:
22% below 0.3 (n = 148), 46% at 0.3-0.5 (661), 67% at 0.5-0.7 (620), 86% at 0.7-0.9 (510), 88% above 0.9 (59).

### 28.5 What changed in the code

- `iron/api.py`: the key is decoded separately from 0:00, up to `_KEY_MAX_SECONDS` = 600 s, the same way the
  beat grid already decodes its own window. Tempo and the beat grid keep the body window. A key-only call
  now skips the body decode. A failed key decode is recorded as an error and does not lose the tempo.
- `iron/key.py`: weights refitted on 5,297 whole-track Rekordbox-analysed tracks (lam = 0.03, minor shift
  0.0, both chosen by 5-fold CV); same four views and scoring as SS27.
- Lab: `key_lab_extract.py --window whole`, `key_lab_logit.py --suffix _whole --confirm ...` (regenerates the
  shipped weights exactly, checked), `key_lab_live.py` with the three arms.
- Tests: four `api.analyze` decode tests (whole track from 0:00, 10-minute cap, tempo keeps the body
  window, a key decode failure keeps the tempo); the 24-key triad test passes on the new weights.

### 28.6 What this does NOT show

- It does not show closer-to-the-music keys, only closer to Rekordbox's. Still no ear-checked set.
- The untouched evidence alone is borderline (p = 0.063, interval touches 0). Treat +1.4 points as the
  expectation, +1.8 (out-of-fold) as supporting, and 0 as not excluded.
- Tracks longer than 10 minutes use their first 10 minutes only (a DJ mix would still be best handled
  separately); a track shorter than the body window behaves as before.
- A model fit on whole-track chroma depends on the library mix. One library, one reference.
- Cost: about +0.3 s per track for the key decode (indicative).

### 28.7 Still open

1. Beat-aligned segment evidence (Mixed In Key v5): needs the beat grid in the extraction.
2. The nonlinear net: +1 point at 1.3k parameters per copy; revisit only with a cheap way to ship weights.
3. Check the assumption that Rekordbox keys the whole file (e.g. by feeding it excerpts), and an ear check
   of about 30 disagreements (list given in chat on 2026-10-14).
4. Retrain on whole tracks when more of the library is Rekordbox-analysed.

### 28.8 Reproduce

```
export PYTHONPATH=<worktree>
python scripts/experiments/key_lab_extract.py extra train3 --out-dir D --n 2500     # likewise confirm2, confirm3 (1000)
for s in train train2 train3 rb200 mixed150 rbfresh confirm2 confirm3; do
  python scripts/experiments/key_lab_extract.py extract --manifest D/$s.json --out D/$s.npz --workers 4
  python scripts/experiments/key_lab_extract.py extract --manifest D/$s.json --out D/${s}_whole.npz --workers 4 --window whole; done
python scripts/experiments/key_lab_logit.py --lab D --out D/logit_whole.json --train train,train2,train3 \
    --suffix _whole --only "S3" --confirm confirm2,confirm3 --export D/model_whole.json
python scripts/experiments/key_lab_live.py --manifest D/confirm2.json --out D/live2_confirm2.json
```

Aggregate results: `docs/iron/benchmarks/2026-10-14_key_whole_track.json`.

## 29. v1.2.0 wiring: Quench as the third tool, essentia removed, Forge runs all three (2026-10-14)

Plumbing and packaging, not detector accuracy. No Iron tempo, key or beat output changed.

### 29.1 What changed (demonstrated from code; PRs #216, #217)

- **Quench** (`quench/`): the loudness normaliser that lived in `audio_processor.py` is now a
  package shaped like `iron/` and `anvil/`: `measure()` (ffmpeg loudnorm, EBU R128, optional
  window), `plan_gain()` (true-peak-capped; a boost is reduced to the headroom that exists and
  never inverted into a cut), `apply_gain()` (ffmpeg `volume` with per-container recipes in
  `quench/codecs.py`, output verified by ffprobe, `.bak`-guarded swap) and `level()` (the whole
  decision for one file, with `skip_reason` in {in_tolerance, no_headroom, unsupported_format}).
  `audio_processor` keeps its historical private names as delegations; Re-Factor shares the
  codec recipes. The Normalize preview measures its 20 s windows through `quench.measure`. The
  MP3 output check moved from mutagen to ffprobe, so Quench has no tag library underneath it.
- **essentia removed**: fallback code, `_essentia_available`, the health-check probe, the
  optional requirement, and the setup/launch/wizard mentions. Detector order is now Iron, then
  librosa (logged) — `bpm_source` is `"iron" | "librosa"`.
- **Forge runs all three by default** (PR #217; before it Quench defaulted to Off): the Quench mode select defaults to Passive (level only
  files outside the target), the same skip-what-exists rule BPM and key already used; the
  rewrite confirm dialog is unchanged. Card and run titles read "Forge — Iron, Anvil & Quench".
- Tests: `tests/test_quench_api.py` (13) pins the package; the essentia tests became
  Iron-primary / librosa-fallback tests; `tests/test_quench_wiring.py` pins the Passive default.

### 29.2 Still open (unchanged by this section)

- librosa is still a hard requirement: fallback BPM/key, the waveform generator's decode of
  non-soundfile formats, and `estimate_first_beat_ms` for the USB export grid (§17: Iron's beat 1
  measured 54%/75.5% within 25/50 ms vs librosa's 60%/72%, so not swapped). Demoting librosa to
  optional needs those three callers moved to Iron/ffmpeg first.
- mutagen is still the general metadata reader (scanner, renamer, organizer, de-duplicator,
  player routes) and Anvil's read fallback; Anvil has no MP4 cover-art read.
- §26.3 (USB export carrying key and BPM) is unchanged.

## 30. Repository split: the app in fablegear/, everything else in dev/ (2026-10-16)

Layout only. No detector, tag or loudness code changed.

- Every runtime file moved under `fablegear/` (so `iron/` is now `fablegear/iron/`, and so on);
  tests, this doc, the benchmark and experiment scripts, and the icon build inputs moved under
  `dev/`. **Paths cited in §0-§29 are pre-split**: read `iron/api.py` as `fablegear/iron/api.py`,
  `scripts/...` as `dev/scripts/...`, `docs/...` as `dev/docs/...`, `tests/...` as `dev/tests/...`.
- The installer ships `git archive HEAD:fablegear` only; the payload dropped from 22 MB to 17 MB
  (the 3.9 MB icon source art and the .iconset intermediate no longer ship). Installed layout is
  unchanged. `dev/tests/test_payload_boundary.py` enforces the split.
- Benchmark scripts put `fablegear/` on `sys.path` themselves; run them from anywhere as before,
  e.g. `python dev/scripts/benchmark_key_bpm_vs_rekordbox.py`.
- `downloader.py` (dead since the phone companion split) moved to `dev/legacy/`, and `yt-dlp` was
  dropped from `fablegear/requirements.txt`.

## 31. Forge results reach the stick and the database; key at scale; a fresh tempo hold-out (2026-10-20)

Task (from Marshall): Iron, Anvil and Quench must all write to both the database and the file, survive
a USB export, and be recognised in the USBANLZ folder Pioneer gear reads; improve Iron's BPM and/or key
accuracy first if possible. Branch `forge-usb-device-library`. Labels as in §27: **demonstrated**,
**inferred**, **unknown**.

### 31.1 Audit: who writes where (demonstrated from code)

| tool | file | FableGear DB | USB stick |
|---|---|---|---|
| Iron (BPM, key) | via Anvil tags | `bulk_set_analysis` (Forge, Record Room) | **was missing** for CDJ-3000 fw 3.2x: no `export.pdb` (§26.3) |
| Anvil (tags) | yes | DB values written back to tags (Record Room), tags filled into the DB (Forge) | n/a |
| Quench (loudness) | yes (levelled audio) | **was missing**: nothing persisted | the levelled audio is what gets copied |

### 31.2 What changed (demonstrated; tests named)

- **USB: §26.3 resolved by building the DeviceSQL writer.** `fablegear/chop_shop/devicesql_writer.py`
  writes `export.pdb` / `exportExt.pdb`. All four committed Rekordbox files round-trip byte for byte;
  encoders reproduce Rekordbox's own row bytes. `cli.py export-onelibrary` writes it by default beside
  OneLibrary, from one pass, so the pdb track rows, `/Contents` audio and `PIONEER/USBANLZ` ANLZ paths
  agree; the Record Room export writes the same stick onto a blank drive (or a FableGear stick), with
  FableGear's analysis (Iron's BPM/key) winning over Rekordbox's. Full record and the remaining unknowns:
  `dev/docs/devicesql_export_writer.md` §6. Tests: `test_devicesql_writer.py`, `test_device_export_cli.py`,
  `test_record_room_device_export.py`.
- **ANLZ as Rekordbox writes it**: both cue lists in every DAT/EXT (empty when none, byte-identical to
  Rekordbox's), hot cues first, PCOB in EXT, and Rekordbox's tag order in all 412 tracks of the
  ground-truth export. PVBR, PQT2, PSSI still not written.
- **Quench → DB**: `fg_loudness` (LUFS and true peak as the file now is, target, gain applied when
  Quench rewrote it), persisted by `_persist_process_results` beside Iron's BPM/key. Schema 1.2.0,
  auto-migrated on open. Tests: `test_quench_persistence.py`.
- OneLibrary `bitrate` is kbps now (it was bits per second, 320000 for a 320 kbps MP3).

**Not shown:** no deck has loaded a FableGear-only stick yet (deck tests A and B).

### 31.3 Key: five times the training data, and the net SS28 left on the table

SS27.8 and SS28.7 both said to retrain once Rekordbox finished analysing the library. It has: a snapshot
of the local Rekordbox 7 `master.db` (copied with wal and shm; the live file was not opened) gives
**57,245** unique Rekordbox-analysed tracks whose files exist (one per (size, length)), against the
20,096 of SS21. New, seeded, disjoint sets (path and file size) from that pool:

| set | n | role |
|---|---|---|
| `confirm4` | 3,000 (all decoded) | **untouched**: drawn first, scored once after the selection was frozen |
| `train4` | 11,998 (2 failed to decode) | training |
| `train5` | 11,996 (4 failed to decode) | training |

Whole-track spectra (`key_lab_extract.py --window whole --variants w1,w05,w2,mag`; the `--variants`
and `pool` options are new) for 27,000 tracks took 78 minutes with 6 workers.

**Method, declared in `dev/scripts/experiments/key_lab_scale.py`'s docstring before any untouched number
existed.** Pools T0 = the shipped model's 5,297 tracks, T1 = T0 + train4 (17,295), T2 = T1 + train5
(29,291). Two families over the shipped four whole-track views (optionally plus the same views on each
half of the track): the linear model of SS27, and a tonic-equivariant net, score(t, m) = W[m] . x_t +
v[m] . tanh(A x_t + c) + b[m], with one hidden layer of H units shared by all twelve tonics. 7 linear +
18 net configurations (H 24/48/96, lam 0.01/0.03/0.1), each scored on a fixed, seeded 20% validation
split of its pool. The candidate = the best validation configuration on T2, refitted on all of T2 with
three seeds (logits averaged). **Ship rule:** >= +1.0 point on `confirm4` over the shipped detector
with McNemar p < 0.01, and no loss on `confirm2 + confirm3` pooled. Checks before the run: analytic
gradient equals finite differences (relative error 2e-9); the offline replica of the shipped detector
agrees with live `iron.analyze` on 40 of 40 `confirm4` files.

Validation exact-match by pool (demonstrated; full table in the benchmark JSON below):

| pool | shipped detector | best linear | best net (config) |
|---|---|---|---|
| T0 (5,297; val 1,059) | 60.9 (in-sample) | 60.8 | 61.9 (H 48, lam 0.1); noise level, SE about 1.5 |
| T1 (17,295; val 3,459) | 61.5 (partly in-sample) | 61.7 | 63.3 (H 24, lam 0.01) |
| T2 (29,291; val 5,858) | 61.0 (partly in-sample) | 61.4 | **62.6 (H 24, lam 0.03): selected** |

Half-track views never helped the linear model and helped the net only at the most regularised setting.

**Untouched and held-out results** (exact match with Rekordbox's key; fixed / broken against the shipped
detector, McNemar p):

| set | n | shipped (SS28 linear) | **selected net** | fixed / broke, p | same linear form refitted on T2 |
|---|---|---|---|---|---|
| **confirm4 (untouched)** | 3,000 | 61.6 | **63.4** | **146 / 94, p = 0.001** | 62.0 (p = 0.36) |
| confirm2 | 999 | 62.1 | 63.5 | 53 / 39, p = 0.17 | 62.1 |
| confirm3 | 1,000 | 62.3 | 65.2 | 61 / 32, p = 0.004 | 62.5 |
| rbfresh | 999 | 62.1 | 62.7 | 31 / 25, p = 0.50 | 62.4 |
| rb200 | 200 | 66.0 | 67.0 | 11 / 9, p = 0.82 | 68.0 |
| mixed150 (older tag keys) | 150 | 59.3 | 58.0 | 5 / 7, p = 0.77 | 62.0 |

**Ship rule: PASS** (+1.73 points on `confirm4`, p = 0.00095; +43 tracks on `confirm2 + confirm3`).
Reading (inferred): more data alone does nothing for the linear form (+0.4, not significant); the net
needed it -- at SS28's 2,795-5,295 tracks it was within noise of the linear model, at 17-29k it is
ahead on every large set. mixed150 moves 2 tracks the wrong way against a weaker reference; not
significant, and noted rather than explained.

**Shipped** (`fablegear/iron/key.py`, weights generated into `fablegear/iron/key_net_weights.py` by
`dev/scripts/experiments/key_lab_export_weights.py`; 3 seeds x 1,322 numbers, float32, base64, 24 KB):
`detect_key` is the net; the SS28 linear model stays as `detect_key_linear`, the SS18 detector as
`detect_key_profile`. Verified after the switch (demonstrated): the float32 weights reproduce the
evaluated numbers offline (63.37 / 63.46 / 65.20 on confirm4 / confirm2 / confirm3); live `iron.analyze`
equals the offline prediction on 200 of 200 `confirm4` files; the 24-key synthetic triad test passes; a
new tonic-equivariance test (rolling the views rolls the logits) is mutation-checked (a wrong roll
direction fails 24 of 24 equivariance and 20 of 24 triad cases). Scoring costs about 0.04 ms per track.
Confidence calibration on `confirm4` (accuracy by probability bin): 28% below 0.3 (n 180), 39% at
0.3-0.5 (735), 57% at 0.5-0.7 (779), 81% at 0.7-0.9 (931), 96% above 0.9 (375); confirm2 and confirm3
are within a few points of these.

**What this does NOT show.** Agreement with Rekordbox 7, not closeness to the music; still no
ear-checked key set. One library. The training labels are Rekordbox's analysis (the SS27.7 decision for
the owner still applies). Fifth-related confusions remain the largest error class.

### 31.4 Tempo: a fresh hold-out, and why the detector is unchanged

`dev/scripts/experiments/tempo_holdout.py`: 3,000 seeded tracks from the 37,224 Rekordbox-analysed tracks
that no earlier tempo benchmark used (the SS21 20,096 excluded by path and file size), current Iron,
read only. **83.0% exact (<= 0.6 BPM), 88.4% within 1%, 91.5% within 2%, 92.4% within 4%** (0 crashes,
3 without a tempo) -- in line with SS21's whole-library 81.3 / 87.3 / 92.9, so no regression; the 96.8%
of SS20 is the curated 1,993 set. Misses beyond 2% (255): other 79, half 61, 2:3 40, 4:3 35, double 32,
3:2 6, 3:4 2. By Rekordbox BPM: 160-180 holds 92 (56 half, 30 2:3, 6 other) and 80-100 holds 75
(29 4:3, 21 double, 23 other).

No tempo rule was tried: the one cue with an in-range signal (SS20.9's backbeat ratio) belongs to the
family SS22 rejected on held-out data (11 breaks, 0 fixes), and SS5 says not to re-run it without a new
mechanism. What SS22.4 asks for is human input: the felt-tempo vs drum-pulse convention for 160-185 BPM
drum and bass (SS19.9), and ear labels. The hold-out yields a ready list for that:
`~/FableGearTestbed/results/tempo_earcheck.json` (91 Iron-wrong tracks at Rekordbox 160-185 BPM, read at
half or 2:3, with an empty `owner_label` field).

### 31.5 Reproduce

```
cp ~/Library/Pioneer/rekordbox/master.db{,-wal,-shm} SNAP/          # a snapshot, never the live file
python dev/scripts/experiments/key_lab_extract.py pool --snapshot SNAP/master.db --out ~/FableGearTestbed/refresh2/tracks.json
for s in confirm4:3000 train4:12000 train5:12000; do
  python dev/scripts/experiments/key_lab_extract.py extra ${s%%:*} --out-dir D --n ${s##*:} --pool ~/FableGearTestbed/refresh2/tracks.json
  python dev/scripts/experiments/key_lab_extract.py extract --manifest D/${s%%:*}.json --out D/${s%%:*}_whole.npz \
      --window whole --variants w1,w05,w2,mag --workers 6; done
python dev/scripts/experiments/key_lab_scale.py --lab D --out D/scale_T0T1.json --pools T0,T1 --scan-only
python dev/scripts/experiments/key_lab_scale.py --lab D --out D/scale_T2.json --pools T2 --export D/scale_model.json
python dev/scripts/experiments/key_lab_export_weights.py D/scale_model.json
python dev/scripts/experiments/tempo_holdout.py sample --pool ~/FableGearTestbed/refresh2/tracks.json \
    --exclude ~/FableGearTestbed/refresh/tracks.json --n 3000 --out M.json
python dev/scripts/experiments/tempo_holdout.py run --manifest M.json --out R.jsonl
python dev/scripts/experiments/tempo_holdout.py score --run R.jsonl --earcheck E.json
```

Aggregate results: `dev/docs/iron/benchmarks/2026-10-20_key_scale_and_tempo_holdout.json`. Per-track
files stay in `~/FableGearTestbed/` (outside the repo).

## 32. Anvil Ogg: audio pages are no longer re-paged; findings from a three-tool review (2026-12-31)

Labels as in §27: **demonstrated**, **inferred**. Everything here was run in a cloud session with ffmpeg
6.1.1 on Linux and synthetic audio only; no real music and no ffmpeg 9.x was available.

### 32.1 Anvil Ogg (fixed in this change)

- **Demonstrated:** `ogg.write_comments` re-packed every packet into new pages (255 segments each) and
  gave each new page the granule position of the ORIGINAL page its last packet sat on. On a 30 s Vorbis
  file 32 pages became 8; the first audio page claimed sample 269,312 where its packets end at 260,096;
  ffmpeg decoded 1,321,984 frames instead of 1,323,008. The old test compared only the shared PCM
  prefix, so it passed.
- This is also the `test_rewrite_preserves_decodable_audio[vorbis_file]` failure that appeared when the
  macOS runner moved from Homebrew ffmpeg 9.0.2 to 9.1 (**inferred**: 9.1 was not available here to
  confirm the same cause; the PR's CI run is the check).
- **Fix:** only the header pages are rebuilt. Audio pages are copied as they stand; their sequence
  numbers (and CRCs) shift only when the header page count changes. A file whose header packets share
  a page with audio, or that holds more than one logical stream, is refused with `UnsupportedFormat`
  (the app then falls back as it does for any container Anvil declines).
- Tests: exact PCM equality replaces the prefix comparison; new tests pin every audio page's flags,
  granule, segment table and body across a write that grows the comment packet to 150 KB and one that
  shrinks it again. The new tests fail on the old code (6 of 15) and pass on the new.

**Review follow-up, same day.** Three edge cases from review of the change are now pinned by tests:
a second beginning-of-stream page (a chained file that reuses the serial number) is refused like a
second serial; that check runs before packets are assembled, so a mixed file is `UnsupportedFormat`
and not `CorruptHeader`; and a stream with no audio pages keeps the end-of-stream mark on its last
header page.

### 32.2 Review findings not yet acted on (all demonstrated unless marked)

- **Quench, WAV:** six fields written by Anvil, then `quench.level`: Anvil reads back none. AIFF and
  FLAC keep all six. Forge writes tags before it levels, so a levelled WAV ends the run untagged.
  `test_quench_formats.py` checks WAV bit depth only.
- **Quench, MP3:** a rewrite drops POPM and GEOB (Serato Markers2, Serato BeatGrid), turns COMM into a
  TXXX, and re-encodes a 128 kbps file at 320 kbps (4.8 MB to 12.0 MB). An Anvil write on the same file
  keeps every frame, so Anvil can carry the original tag block across the rewrite.
- **Iron tempo precision:** on 240 s synthetic kick+hat tracks Iron reads 125.00 as 125.05, 127.84 as
  127.60, 140.00 as 139.70 (median error 0.1 BPM, max 0.35). A whole-window coherent comb fit around
  the chosen tempo recovered all nine test tempos to within 0.002 BPM and beat phase to 3-8 ms. That is
  a refinement at an already-decided tempo, not a §5 cross-period comparison. Not tried on real music.
- **Iron beat grid:** with the true BPM supplied, `detect_beat_grid` put beat 1 15-38 ms late on four of
  five synthetic tempos (23.2 ms frames; `dsp.track_beats` rounds the period to whole frames). Perfectly
  even 4/4 kicks read as 3/4 at 119.3, 121.1, 125.0, 127.1, 131.4 and 133.7 BPM, the tempos whose period
  in frames ends in about 1/3 or 2/3, and as 4/4 at 120, 123, 124, 126 and 128. **Inferred:** this is a
  cause of §17.4's remaining false 3/4 calls.
- **Anvil safety:** `atomic_write` runs the read-back check after `os.replace`, so a failed check leaves
  the new file in place. `read_fields`/`write_fields` load the whole file (542 MB peak for a 106 MB WAV).
- Full write-up with the ranked list: the project's "Anvil, Iron and Quench review" document.

## 33. Anvil: two writers on one file no longer lose each other's tags (2026-12-31)

**Problem (demonstrated).** Every Anvil write reads the whole file, merges, and replaces it
(`anvil/safety.py`). Two writers that both read before either replaced each built from the same old
bytes, and the later replace dropped the earlier writer's fields without an error. With the
protections below switched off, `dev/tests/test_anvil_concurrent_writes.py` fails on every run:
seven threads, or seven processes, each writing one field to one MP3, leave fewer than seven fields.

**Fix: three layers, in `anvil/safety.py` and `anvil/api.py`.**
1. `exclusive(path)`: a lock per path inside the process, plus an advisory `flock` on the file for
   other processes (the app and a CLI run). After getting the flock it checks the inode still
   matches the path, because the previous holder replaced the file, and takes it again if not.
2. `atomic_write(expected=file_stamp)`: the stamp (inode, size, mtime ns) is taken before the
   read; if the file no longer matches just before the rename, `SourceChanged` is raised and
   nothing is replaced. This is the backstop for writers that ignore the lock (Rekordbox, the
   mutagen fallback, a filesystem that refuses flock).
3. `write_fields` / `clear_fields` start over from the new contents on `SourceChanged`, up to
   three times, then let it escape.

**Alternatives weighed.** Lock only: no help against a writer that is not Anvil, and flock is
unreliable on exFAT and network volumes. Stamp check only: closes the lost update but leaves a
narrow window between the check and the rename, and makes ordinary contention retry-heavy (with
the lock off and the check on, the tests still fail some runs). Both together cover each other.

**Not covered (inferred, not tested).** A non-Anvil writer landing in the instant between the stamp
check and the rename; a filesystem whose mtime is coarse and whose inode numbers are synthesized
(exFAT), where a same-size rewrite inside one mtime tick would pass the stamp. A nested
`write_fields` on the same path from inside a checkpoint callback would deadlock; nothing does that.

### 33.1 Review follow-up (2026-12-31)

- **The process lock moved off the audio file.** It was a `flock` on the file being written. That
  file is replaced by every write, so the lock died with the old inode before verification and
  the checkpoint ran, and a volume that refuses `flock` (exFAT, a network share) left other
  processes unguarded. It is now a `flock` on one of 256 small files under `~/.fablegear/locks/`
  (temp folder as fallback), chosen by a hash of the real path, held for the whole
  read-merge-write-verify-checkpoint. Two paths that share a lock file only wait for each other.
  Supersedes layer 1 above and removes the inode re-check.
- **`force=` given as a generator** was spent by the first field it was checked against (older
  than this change) and by the first attempt of a retry. `write_fields` now freezes it once.
- **Still open, by choice.** No timeout on the lock wait. A nested write to the same path from a
  checkpoint callback deadlocks (nothing does it). The stamp check still cannot see a same-size
  rewrite inside one mtime tick on exFAT, nor a non-Anvil writer in the instant before the rename.
  No lock on a platform without `fcntl` (Windows; the app is macOS only today). A CLI run under a
  different HOME than the app would use a different lock folder; the stamp check still applies.
## 34. Quench: a levelled file keeps its tags; first run of all four tools on real library files (2026-12-31)

Sections 32 and 33 are in two other open pull requests of the same day (Anvil Ogg paging, Anvil
concurrent writes); the number here leaves room for them.

### 34.1 What was run

24 tracks copied from the owner's library (55,258 files: 47k MP3, 6.4k AIFF, 1.2k DRM m4p, 237 WAV,
96 m4a, 70 WMA, 33 FLAC) into a scratch folder on his Mac, ffmpeg 9.0.2. Every tool ran on copies;
all 24 originals matched their sha256 afterwards. Rekordbox values came from a copy of his
master.db, matched by relative path (18 of the 24 were analysed there).

### 34.2 Quench lost tags on every file it rewrote (demonstrated, 5 of 5) -- fixed here

- WAV: the whole ID3 chunk gone. `-write_id3v2` is an AIFF muxer option; on WAV it does nothing.
- MP3: all Serato GEOB frames (cues, beat grid, overview), UFID and COMM gone; ID3v2.4 came back as
  v2.3; multi-value TXXX cut to the first value.
- AIFF: Serato GEOB, WPUB, WOAF, TDRL gone. FLAC: `comment` renamed `description`, seek table gone.
- Cause: ffmpeg parses tags into a key/value dictionary and writes a new tag from it. No flag
  changes that, so the fix does not ask ffmpeg to carry tags at all.

**Fix.** `anvil/carry.py::carry_metadata(original, rewritten)` takes the audio from ffmpeg's output
and every other byte from the original: the ID3v2 block and ID3v1 trailer on MP3; every chunk but
the format and sample chunks on WAV/AIFF (ID3, bext, cue, LIST, MARK, unknown chunks, original
order); every metadata block but STREAMINFO, the seek table and padding on FLAC. `quench.apply_gain`
now maps audio only (`-map 0:a:0 -map_metadata -1`), carries the metadata onto the temp file,
verifies it again with ffprobe, and only then swaps. A carry-over that fails raises `RewriteFailed`
and the original stays.

Alternative rejected: tuning ffmpeg flags (`-id3v2_version 4`, a WAV-specific option). It cannot
keep frames ffmpeg has no name for, and it would have to be re-proven on every ffmpeg release.

Side effect found by the new tests: with `-c:v copy`, a cover image ffmpeg could not parse made the
whole rewrite fail ("dimensions not set"). ffmpeg no longer sees the cover, so that file now levels.

Tests: `dev/tests/test_quench_keeps_tags.py` builds MP3, WAV, AIFF and FLAC with the frames above and
asserts the non-audio bytes are identical after a rewrite, the gain was applied, and lossless files
keep their sample count. 6 of its 8 tests fail on the old `apply_gain`.

Not carried: a FLAC seek table (it indexes the old frames; ffmpeg does not write one). Not tested on
ffmpeg 9.x in this change; the Linux run was ffmpeg 6.1.1.

### 34.3 Found on the same run, not fixed here (all demonstrated on those 24 tracks)

- **Quench rewrites for gains that do not matter.** With the true-peak cap it re-encoded a 320k MP3
  for +0.63 dB (wanted +3.36), a WAV for +0.32 dB, an AIFF for +0.12 dB. `MIN_GAIN_DB` is 0.1. A
  lossy generation for an inaudible change that still lands 2.5 to 8 LUFS short of the target. **Changed in the
  same pull request:** `MIN_GAIN_DB` is now 1.0, the skip is reported as `gain_too_small` (distinct from
  `no_headroom`), and `force=True` still applies a smaller gain. The value is easy to change.
- **An MP3 re-encode moves the audio in time** by the encoder delay unless the player honours the
  LAME header; one MP3 came back 0.04 s shorter. Cue points and beat grids are stored in time, so
  this matters for exactly the files whose tags are now kept. A lossless MP3 gain (rewriting each
  frame's global_gain field, 1.5 dB steps, no re-encode) would avoid it. Not built; speculative
  until measured.
- **Iron tempo vs Rekordbox:** right on 11 of 11 house and techno tracks; wrong on 6 of 6 drum and
  bass (four at two-thirds, 114.9-116.8 against 171.7-175.2; two at half, 87.6) and doubled on one
  1920s jazz track (155.4 vs 77.9, confidence 0.04). These are the 2:3 and half-time errors of §2 and
  §3, still present on this library's drum and bass; no new cause shown. On 6 house tracks Iron read X.05 where Rekordbox read X.00.
- **Iron key vs Rekordbox:** exact 10 of 18, a fifth away 2, different 6. Meter read 3/4 on two 4/4
  tracks.
- **Anvil:** agreed with mutagen on 23 of 23 readable files; after a write the decoded audio was
  bit-identical on 20 of 20 decodable files and every existing frame, chunk and cover was kept. It
  keeps the file's old modified time, and it writes tags into files that cannot be decoded (DRM
  m4p, an encrypted AIFF) without checking.
- **Forge `process_file`** leaves no checkpoint or backup of its own; that lives in the batch runner.

### 34.4 Review follow-up (2026-12-31)

Demonstrated by tests in `test_quench_keeps_tags.py` and `test_quench_api.py`:

- An MP3's tags stacked at the end of the file (APEv2, Lyrics3 v1 and v2, ID3v1, in any combination)
  are carried too. 34.2 kept only ID3v1, so levelling removed the others.
- A WAV that keeps its samples in a `LIST`/`wavl` chunk is refused: carrying that list would leave
  the old audio in the file beside the new.
- `apply_gain` compares the source's inode, size and modification time before ffmpeg starts and
  just before the swap. If something else rewrote the file meanwhile, the levelled copy is dropped
  and the file is left as it now is.
- `level()`'s `skip_reason` is one of `in_tolerance`, `no_headroom`, `gain_too_small`,
  `unsupported_format` (this supersedes the three-value list in §29). `no_headroom` is now only
  reported when the true-peak cap is what removed the boost.

Still open (the first is now closed), none new in this change:

- **Loudness tags went stale; now dropped.** ReplayGain fields, `MP3GAIN_*` items, `R128_*` gains and
  ID3's `RVA2`/`RVAD` frames describe the audio before levelling, and main carried them through ffmpeg's
  tag copy. Quench now calls `carry_metadata(..., drop_loudness=True)`: those are removed from the ID3
  tag (MP3, WAV, AIFF), from an MP3's APEv2 tag and from FLAC comments, and nothing else is. A file with
  none of them is still carried byte for byte. Not covered: a `bext` chunk's loudness fields, and an
  ID3v2.2 tag (Anvil cannot parse it, so it is carried as it stands).
- RF64 WAV and a FLAC with an ID3v2 tag in front are refused (the file is left unchanged and the
  result carries an error), where main re-encoded them and lost tags.
- The carry-over holds both files in memory. A file too large for that fails cleanly
  (`RewriteFailed`, original untouched); a streaming version is not written.

- **Flagged ID3 frames (review, 2026-12-31).** Anvil serialises frames with zero flags, so dropping a
  loudness frame from a tag that also holds a compressed, encrypted or grouped frame would have
  left that frame unreadable. Such a tag is now carried as it stands, stale loudness values included.

## How to add to this doc

Append a new dated section (`## N. <short title>`) rather than editing existing sections'
conclusions — if you disprove something above, add a note pointing at it rather than
silently rewriting history, the same discipline this file's own §2.2/§3 already follow. Keep
the "Current status" (§1) and "Things NOT to re-litigate" (§5) sections up to date as the
two sections most likely to be read and not the rest.
