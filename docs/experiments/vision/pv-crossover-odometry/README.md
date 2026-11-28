---
id: VIS-pv-crossover-odometry
title: Does a higher camera resolution improve vision odometry enough to pay for the lost results/s? (same autonomous, settings swapped between the two cameras)
area: vision
date: 2026-11-14
status: analyzed              # planned | running | analyzed | decided
decision: pending
robot_code: beta @ (fill in from RealMetadata/GitSHA before the first run)
logs: logs/<date>/ (gitignored); name each run's log in runs.toml
analysis: analyze.py → results.json
raw_notes: notes/<date>/notes.md
---

# Higher resolution vs more results per second

## In short

At 800x600 (decimate 2) each camera gives 101 results per second. At 1280x800 (decimate 2) the Pis
manage about 63. The 1280x800 image has about 2.5x the pixels per tag, so each result *should* be
more precise, but there are fewer of them and each arrives about 10 ms later. This experiment asks
whether the better results make up for fewer results, **measured on the robot's own autonomous**.
The [bench test](../pv-frame-cost/README.md) showed that several frames in flight could
bring 1280x800 back to full rate; this tells us whether that is worth building.

How: run the same autonomous (`CircleFacingTag`) with one setting on each camera, then swap, so camera,
mount and path differences cancel. A third kind of run, both cameras on the same setting, shows how
different the two cameras are when nothing is changed.

**Run 2026-11-17** (all 8 runs, one log). Result in one line: **B (1280x800) does not clearly beat A
(800x600) on the Left camera (a tie once its lower rate is counted), and its big win on the Right camera is
mostly that the Right camera is unusually noisy at 800x600**, which the A/A control shows. See
[Results](#results).

## What we're testing

1. **Is a 1280x800 result more precise than an 800x600 one?** Compare each camera's own raw
   estimates, with the same camera on both settings. *(X1, X2)*
2. **Does the precision pay for the lost rate?** Averaging N independent results a second cuts noise by
   the square root of N, so 63/s needs results about 21% less noisy just to break even with 101/s
   (sqrt(63/101) = 0.79). We compute the noise left after one second of averaging, which weighs both.
   *(X1, X2)*
3. **Is the camera difference small compared with the setting difference?** *(AA)*

A setting **wins** if, on both cameras and in both crossover directions:

| Check | B wins if | Why |
|---|---|---|
| Noise after 1 s of averaging (`noise_per_sqrt_s_mm`) | lower than A by more than the A/A left-right gap | The number that weighs precision against rate |
| Longest gap, share of the run in gaps over 50 ms | not worse | A precise result that arrives rarely leaves odometry to drift |
| Latency | reported, not a pass/fail | B arrives ~10 ms later; the pose estimator corrects for capture time, but it is not free |

Write the numeric thresholds down **after the A/A runs and before looking at X1/X2**.

Caveats built into the numbers:

- **Jitter is not accuracy.** It measures scatter around a smooth curve, so it catches noise and
  timestamp jitter, but not a bias that depends on where the robot is (the few-cm errors seen in the
  camera calibration work; see [the notes](../../../vision/camera-mount-calibration-notes.md)). Such a bias does not
  average away, so rate cannot buy it back. The Left-minus-Right bias and scatter are reported to
  keep an eye on it.
- **Noise-per-sqrt(s) assumes frame-to-frame noise is independent.**
- **Raw estimates, not the fused pose.** The analysis uses each camera's raw estimates, logged before
  any filtering, so the robot's trust settings do not matter. The fused-pose effect (what the robot
  actually does with them) is a second step: replay the same logs through `simulateJava` with each
  setting's samples.

### Words used here

- **Setting A / B:** A = 800x600 @100, decimate 2, threads 8 (the competition pipeline). B = 1280x800
  @100, decimate 2, threads 8.
- **Crossover:** every setting runs on every camera, so a camera's mount, angle and Pi do not get
  mistaken for the effect of the setting.
- **A/A run:** both cameras on the same setting, to measure the difference between the cameras when
  nothing is being tested.
- **Jitter:** how far each estimate is from a smooth curve through its neighbours (a quadratic over
  +-0.12 s, leave-one-out). Needs no ground truth and works while the robot moves.
- **Results/s:** pipeline results the robot received per second.

## The runs

Same maneuver every run: `CircleFacingTag_Tag10` (the fixed-start orbit). Same exposure and gain on
both cameras (the 11-10 log shows exposure 80, gain 25; set both cameras the same in PhotonVision and
check). Same battery state as far as practical. Vision corrections stay **on** so the robot behaves
as in a match; the analysis does not depend on them.

| Run | Left camera | Right camera | Status |
|---|---|---|---|
| AA1, AA2 | A | A | done 11-17 |
| X1a, X1b, X1c | A | B | done 11-17 |
| X2a, X2b, X2c | B | A | done 11-17 |

**Order** (fixed shuffle, seed 1405): X1b, X1a, AA1, X2a, X1c, AA2, X2c, X2b. It is in
[runs.toml](runs.toml), which the experiment runner reads.

### Running it (the experiment runner does the settings, the log names and the bookkeeping)

LogBench running (VS Code task `LogBench`), laptop on the robot network, robot code running, the
Pi publisher running on both Pis. From `tools/exprunner` (first time: `python -m pip install -r
requirements.txt`):

```bash
python -m exprunner doctor ../../docs/experiments/vision/pv-crossover-odometry/runs.toml
```

```bash
python -m exprunner run ../../docs/experiments/vision/pv-crossover-odometry/runs.toml
```

```bash
python -m exprunner finish ../../docs/experiments/vision/pv-crossover-odometry/runs.toml
```

Then, from the repo root:

```bash
python docs/experiments/vision/pv-crossover-odometry/analyze.py
```

For each run `run` sets both cameras in PhotonVision, confirms the Pi publisher reports the new mode,
decimate and threads, asks you to **enable `CircleFacingTag_Tag10` and disable it when it stops**, fetches
the log through LogBench, and records it in `manifest.json` (including the robot-time window the robot was
enabled, so `analyze.py` scores exactly that part of the log). `finish` puts the cameras back to what they
were before. Stopping at any point is safe: run it again and it carries on. If PhotonVision's web socket
can't be reached, the runner tells you what to change in the UI and waits for the Pi to show it
(`--manual` does that from the start). Details: [the runner's README](../../../../tools/exprunner/README.md).

### Before the session

- [ ] Both cameras calibrated in PhotonVision at **1280x800** and 800x600. The 11-10 log lists both
      as calibrated (`CalibratedResolutions`); check the reprojection error in the PhotonVision
      calibration page, and that fx at 1280x800 is sensible compared with 800x600 (about 690).
- [ ] Robot code on this branch deployed (it makes the pixel-offset filter use the image size
      PhotonVision is actually running; at 800x600 it changes nothing).
- [ ] `doctor` says "all good".
- [ ] A fixed start spot taped, as `CircleFacingTag` starts from a fixed point anyway.

## Pilot: checking the analysis on existing logs (not a result)

Two 11-10 runs (same autonomous, both cameras, one run at decimate 2 / 101 per s, one at decimate 1 /
68 per s, **800x600** both): jitter was higher at the lower rate, 13.0 vs 7.1 mm on the left and 9.5
vs 8.1 mm on the right; noise after one second of averaging was 123% and 44% higher. Those runs were
not matched (different speed profiles, a different day's tuning), so this is only evidence that the
script runs end to end and that the metric moves the way you would expect when the rate drops. It
also hints that finer detail alone does not reduce jitter here: timestamp jitter (about 5 mm per ms of
error at 1 m/s) is part of it, which does matter for odometry.

## Results

### Attempt 2026-11-17 (the first one with numbers)

All 8 runs, planned order, one AdvantageKit log (`akit_26-11-18_01-24-37.wpilog`, robot never restarted),
robot code `c6882947889b` (branch `feature/experiment-attempts`, clean). Numbers are in
[attempts/2026-11-17/results.json](attempts/2026-11-17/results.json); the extract in `data/` recomputes them.

**What ran** (read from the log: the Pi publisher's `Video/video0/Mode` history against each enable window,
not from the notes). Every run matched what it asked for, and nothing changed during a run:

| Run | Left | Right | Window (robot s) |
|---|---|---|---|
| X1b, X1a, X1c | A | B | 282-302, 417-438, 798-819 |
| AA1, AA2 | A | A | 510-531, 928-950 |
| X2a, X2c, X2b | B | A | 677-697, 1219-1239, 1379-1408 |

Per setting, mean over runs (A: n = 5 per camera, B: n = 3 per camera):

| | Left A | Left B | Right A | Right B |
|---|---|---|---|---|
| Results/s | 100.9 | 62.3 | 100.9 | 61.4 |
| Latency (ms) | 16.8 | 28.8 | 16.8 | 29.1 |
| Jitter (mm) | 6.9 | 5.3 | **13.3** | 6.0 |
| Noise after 1 s of averaging (mm) | 0.68 | 0.67 | **1.32** | 0.76 |
| Longest gap (ms) | 16.9 | 24.2 | 15.3 | 32.0 |

Reading it:

- **Left: B is a tie.** Jitter is 23% lower, but 38% fewer results cancels it (noise after averaging 0.68 vs
  0.67 mm, -2%).
- **Right: B looks 42% better, but the control says why.** With both cameras on A, Right is 1.5-2.5x noisier
  than Left (AA1 1.69 vs 0.68, AA2 1.02 vs 0.67 mm), and Right on A varies 10-17 mm jitter from run to
  run. Right on B (6.0 mm) matches Left on B (5.3 mm). So something about the Right camera at 800x600 is
  noisy, and 1280x800 hides it. That is a camera/mount/calibration question, not proof that resolution
  helps in general.
- **The A/A gap (0.36 to 1.0 mm) is as big as the Right camera's gain (0.56 mm).** By this README's own
  rule (B wins only if it beats A by more than the A/A gap on both cameras), B does not win.
- **Latency +12 ms and longest gap up** (+43% Left, +110% Right, both still under 33 ms; no run had gaps over
  50 ms) are the cost of B.
- **Left-minus-Right bias is 13-21 mm** in every run, whatever the setting: a mount/calibration offset
  between the cameras, not noise. X2b has a longer window (28 s) and a closer orbit (1.5 m vs 1.7-1.8 m),
  so its numbers are the least comparable.

**A bug found on the way:** `analyze.py` first flagged 5 runs as camera-mode mismatches. It read each setting
from the *last* value in the log, which is the final run's; fixed to read the value in force at the start of each
run. The log history confirms all 8 runs were as asked.

### Verdicts

| Comparison | Verdict | Why (numbers) |
|---|---|---|
| B vs A on Left, noise after 1 s | Tie | 0.67 vs 0.68 mm; lower jitter is paid for by 38% fewer results |
| B vs A on Right, noise after 1 s | Better, but not trusted | 0.76 vs 1.32 mm, inside the spread of the A/A gap; Right is noisy at A |
| Longest gap | B worse | 24 / 32 ms vs 17 / 15 ms; still no dropouts |
| Latency | B worse (reported) | +12 ms |
| Overall | **Stay at 800x600 (A) for now** | No gain that clears the A/A gap on both cameras |

### Next

- Find out why Right is noisy at 800x600 (re-do the calibration at both resolutions, compare tag distance and
  angle; check focus). If fixing it brings Right A down to Left A, the whole difference disappears.
- A replay of these logs through the fused pose (second step above) before dropping B for good.
- Earlier attempt notes (2026-11-14) follow.

### Attempt 2026-11-14: the runner worked, the analysis found no numbers

What the manifest shows (all of it from the runner's own record):

- **All 8 runs completed**, in the planned order, each in about 90-130 s of wall clock (about 20-23 s of
  that is the enabled auto; the rest is changing settings, waiting for you, and the download).
- **Every setting was confirmed from the Pi publisher** before each run (mode, decimate, threads, exposure,
  gain, Low Latency), and **none drifted** during any run.
- The robot-time enable windows are recorded (319-339 s, 429-449 s, ... 1005-1026 s of the same log), so the
  runs can be cut out of one log exactly.

What went wrong: `analyze.py` found no estimates (`n = 0`) and no settings for any camera. **The log it was
given was `FRC_20261114_202608.wpilog`**, WPILib's own log, not the AdvantageKit `akit_*` log the analysis
reads. The runner picked "the newest file on the roboRIO", and the two logs flush at about the same time. Fixed:
the runner now prefers `akit_*`, and `analyze.py` also understands the `NT:/AdvantageKit/...` names an FRC log uses.
Re-running needs the right log (fetch the `akit_*` log from this session; the robot code was never restarted, so
all 8 runs are in it, at the windows above).

Second problem found in the manifest: the Pi **vision recordings were downloaded with every run**, and the list
grew by two sessions each time (2, 4, 6, ... 16). The log itself was the same file every time (the robot code
wasn't restarted), but each fetch re-downloaded all of it plus every recording so far, so each was bigger than the
last. Fixed: no recordings unless asked, and each fetch **resumes** (a log only grows at its end, so LogBench now
downloads just the bytes the robot wrote since the last fetch, after checking the copy it has is the start of the
same file). That keeps the safe "fetch after every run", at a few MB per run instead of the whole log again. The
manifest now records each fetch's size and time, so we can see this instead of guessing.

**Checked on 2026-11-17 against the logs saved in `logs/11-14/`:** the session's AdvantageKit log is not
among them. The folder has two `akit_*` logs (`akit_26-11-14_18-40-44`, 197 s, and `akit_26-11-14_19-11-27`, 188 s)
from earlier boots, and the `FRC_20261114_202608.wpilog` the runner fetched (122 KB, 1034 s, from this session) holds only
a few dozen entries and no enable/disable events. The runs sit at robot time 319-1026 s, so the log needed is one from
the same boot that lasts at least ~1035 s (about 90 MB at the rate these logs grow), written at about 20:25 UTC on 11-14.
It is on the roboRIO (LogBench's Fetch Bundle page lists it); the file name may carry an earlier time if the roboRIO's
clock hadn't synced when the robot code started.

**Keeping the data without the logs.** `analyze.py` now writes a small extract to `attempts/<date>/data/<run>/` as it reads a log
(each camera's raw estimates, the fused pose, the settings, the enable window; about 100-200 KB per run, gzipped).
Commit `data/` and the numbers can be recomputed, or new metrics added, without the full logs:
`python analyze.py --from-extract`.

## Next experiment

- If B wins on noise after averaging: try 2 workers x 2 threads on the bench (less added delay), then
  decide whether frames in flight are worth taking upstream.
- If B ties or loses: stay at 800x600 decimate 2; a faster pipeline would still need to beat the
  fused-pose effect, so replay first.
- Either way: a speed block (the same crossover at a higher orbit speed), where latency and rate
  matter more.
