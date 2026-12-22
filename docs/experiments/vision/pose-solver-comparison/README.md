---
id: VIS-pose-solver-comparison
title: Does a heading-based single-tag solver beat lowest-ambiguity, and is full-result logging cheap enough to leave on?
area: vision
date: 2026-11-29
status: planned               # planned | running | analyzed | decided
decision: pending
robot_code: feature/experiment-attempts @ (fill in from RealMetadata/GitSHA after the first run)
logs: logs/<MM-DD>/ (gitignored); each run's log is in attempts/<date>/manifest.json
analysis: analyze.py → attempts/<date>/results.json
raw_notes: notes/<MM-DD>/notes.md
---

# Single-tag pose solvers, and the cost of logging every result

## In short

When a camera sees only one tag, the robot's 2026 code takes PhotonVision's **lowest-ambiguity** pose. One tag gives
two possible poses, and at a distance the wrong one sometimes wins: the pose jumps. PhotonLib has two solvers that use
the robot's gyro heading instead of guessing: **trig solve** (`PNP_DISTANCE_TRIG_SOLVE`) and **constrained solvePnP**.
This experiment logs every PhotonVision result in full, replays the logs with all solvers side by side, and also runs
trig solve on the robot against the 2026 fallback. It also measures what full-result logging costs, so we know whether
it can stay on at competitions. **Not run yet.**

## What we're testing

1. **Is a heading-based solver more accurate on single tags than lowest-ambiguity?** In replay, each tag of a
   multi-tag frame is solved alone and compared with that frame's multi-tag answer (leave-one-out), by distance. *(L1, C)*
2. **Does it stop the pose jumping?** In replay, how often consecutive single-tag answers jump (a flip), and how noisy
   each solver is on the same frames. *(L1, C)*
3. **Does trig solve on the robot help, or at least not hurt, the robot's own pose?** C1 (trig solve) against C0
   (lowest-ambiguity), interleaved. *(C0a, C1a, C0b, C1b)*
4. **Is full-result logging cheap enough to leave on?** Loop time and log size, on against off. *(L0a, L1a, L0b, L1b)*

**Decision rules, written before the data.** `analyze.py` applies them and prints the verdict
(`results.json` → `summary.decisions`).

Adopt `VISION_TRIG_SOLVE_FALLBACK` (keep trig solve, then make it the default) only if all of these hold:

| Check | Pass if | Why |
|---|---|---|
| **LOO accuracy** | TrigSolve's median xy error at 2–6 m is lower than LowestAmbiguity's (both cameras pooled) | 2–6 m is where we shoot from and where single tags are common; under 2 m both are good |
| **LOO gross errors** | TrigSolve's share of errors > 0.5 m at 2–6 m is lower than LowestAmbiguity's (its ambiguity-flip share) | the point of the change is to stop the big wrong answers |
| **Replay flips** | MultiTagElseTrig's single-tag flip rate is not higher than Robot2026's, on each camera | the same, on whole runs rather than leave-one-out |
| **Robot noise** | On each camera, C1's noise after 1 s (raw estimates) is not worse than C0's by more than the C0a/C0b gap | the replay could miss something on the robot (heading lag, timing); a change within run-to-run noise is no change |

If Constrained wins instead, that is the next experiment (it has no robot switch yet).

Leave `VISION_RAW_RESULT_LOGGING` on (move it to `FeatureSwitches`, default on) only if all of these hold:

| Check | Pass if | Why |
|---|---|---|
| **Loop time** | ReadInputs + ProcessInputs per camera goes up by less than 0.3 ms per loop (L1 mean minus L0 mean) | two cameras: 0.6 ms, 3% of the 20 ms loop. The roboRIO is already 72–84% busy ([loop overruns](../../roborio/loop-overruns/README.md)), so more than that is a real cost |
| **Log size** | Raw-result bytes, both cameras, under 6 MB per minute enabled | that is about the whole log's enabled rate on 11-17 (6.0 MB/min): at most doubling the log keeps a match log small enough to pull between matches |
| **Slow loops** | the share of slow loops (> 20 ms) goes up by no more than the L0a/L0b gap | the logging happens off the main thread partly (AdvantageKit's writer); this catches the cost that the two timers miss |

If it fails, it stays off by default and is switched on only for experiments (the [range experiment](../pv-range/README.md) does that).

### Words used here

- **Single-tag / multi-tag result**: a camera frame that saw one AprilTag / two or more. With 2+ tags PhotonVision
  solves the pose on the Pi (MultiTag); with one tag the robot picks a fallback.
- **Ambiguity, flip**: one square tag seen from a distance looks almost the same from two different poses. PhotonVision
  returns both with an ambiguity score; lowest-ambiguity takes the better-scoring one, which is sometimes wrong: the pose
  flips. Here a **flip** is two consecutive answers at most 50 ms apart that differ by more than 0.25 m or 10°.
- **Trig solve** (`PNP_DISTANCE_TRIG_SOLVE`): uses the tag's distance and angle in the image plus the gyro heading.
  No ambiguity, but it trusts the gyro.
- **Constrained solvePnP**: solves the pose from the tag corners with the heading held near the gyro's. Needs the
  camera's intrinsics.
- **Robot2026, MultiTagElseTrig, MultiTagElseConstrained**: what the robot would get: the multi-tag answer when there
  is one, else the named single-tag solver. Robot2026 is today's code.
- **Leave-one-out (LOO)**: on a frame with 2+ tags, solve each tag on its own and compare with the frame's multi-tag
  answer. Shows how far a single-tag solver lands from the all-tags answer, at that tag's distance.
- **Jitter, noise after 1 s**: as in the [crossover experiment](../pv-crossover-odometry/README.md) (same code):
  how far each estimate wanders from a smooth curve through its neighbours, and that divided by √(results/s).
- **Availability**: share of results for which a solver gave an answer.
- **L / C runs**: L = logging cost pair (raw logging off = L0, on = L1); C = the robot's fallback (C0 = lowest-ambiguity,
  C1 = trig solve), all with raw logging on.

## The runs

Run `CircleFacingTag_Tag10` with both cameras on RightPi, the same battery and only the Driver Station open.
Leave each camera at its calibrated settings. The runner records them and changes only the two robot-code switches.
Check the [device mapping](../../../../tools/exprunner/README.md#observing-cameras) and the replay calibration before starting.

| Run | VISION_RAW_RESULT_LOGGING | VISION_TRIG_SOLVE_FALLBACK | What it checks | Status |
|---|---|---|---|---|
| L0a | off | off | logging cost reference | not run |
| L1a | on | off | logging cost; replay | not run |
| L0b | off | off | logging cost reference, repeat | not run |
| L1b | on | off | logging cost; replay | not run |
| C0a | on | off (lowest-ambiguity) | robot A/B reference; replay | not run |
| C1a | on | on (trig solve) | robot A/B; replay | not run |
| C0b | on | off | robot A/B reference, repeat | not run |
| C1b | on | on | robot A/B, repeat; replay | not run |

### Before the session

- [ ] Robot code with both switches deployed (`ExperimentSwitches.java`); note the SHA
- [ ] `python -m exprunner doctor ...` passes (below)
- [ ] Same battery for every run; close every dashboard except the Driver Station

## Results

Not run yet.

### Verdicts

| Run | Compared with | Verdict (gain / loss / same) | Why (numbers) |
|---|---|---|---|

### What we learned

## Next experiment

- **Ground truth instead of the multi-tag proxy.** The [range experiment](../pv-range/README.md) records full results
  with the robot standing at tape-measured distances (2 / 4 / 6 / 8 m). Replaying those logs gives the same solver
  comparison against the true pose, not PhotonVision's multi-tag answer. Do that once both have run.
- If Constrained wins: a robot switch for it, and the same C runs.

## Reproduce

From `tools/exprunner`:

```
python -m exprunner doctor ../../docs/experiments/vision/pose-solver-comparison/runs.toml
python -m exprunner run    ../../docs/experiments/vision/pose-solver-comparison/runs.toml
python -m exprunner finish ../../docs/experiments/vision/pose-solver-comparison/runs.toml
```

Then from the repo root:

```
python docs/experiments/vision/pose-solver-comparison/analyze.py replay
```

That writes `attempts/<date>/replay.ps1`, one AdvantageKit replay per log with raw logging on. **Run it in a normal
terminal** (Gradle does not run from Claude's shell):

```
powershell -ExecutionPolicy Bypass -File docs/experiments/vision/pose-solver-comparison/attempts/<date>/replay.ps1
```

Each replay (`AKIT_LOG_PATH=<log> gradlew simulateJava`) writes `<log>_sim.wpilog` next to the log. Then:

```
python docs/experiments/vision/pose-solver-comparison/analyze.py                  # reads the logs, writes data/ and results.json
python docs/experiments/vision/pose-solver-comparison/analyze.py --from-extract   # the same from the committed data/ only
python docs/experiments/vision/pose-solver-comparison/analyze.py selftest         # checks the metrics on synthetic data
```

`analyze.py` stops (exit 2, nothing written) if any run's switches in the log differ from `runs.toml`.

| Run | Log | Replay log |
|---|---|---|
| (filled in after the session from manifest.json) | | |

---

## Background

<details>
<summary>Caveats</summary>

- **Leave-one-out is not ground truth.** The reference is PhotonVision's multi-tag answer from the same frame, which
  has its own error (a few cm at these distances, more at the edge of range). A single-tag solver that agrees with it
  is consistent, not proven right. The range experiment's logs give true ground truth (see Next experiment).
- **LOO only covers tags seen with others.** Frames with one tag in view are never scored by LOO; the replay flip rate
  and jitter cover those.
- **Check replay intrinsics per camera.** Constrained reprojects tag corners using the replay build's
  `VisionConstants`. Verify the camera identity and active resolution against that build (currently LeftCam
  1600x1304 and RightCam 1280x800). Doctor checks PhotonVision calibration availability only.
- **Trig solve depends on the gyro and timing.** The replay uses the heading the robot logged each loop
  (`Vision/Heading`), so it sees the same gyro the robot did; the C runs check it on the robot.
- **Heading jitter of trig solve and constrained** mostly reflects the gyro (the heading comes from it), so compare
  them on xy, not heading.
- **Flip thresholds**: on 11-17 (`akit_26-11-18_01-24-37`, two `CircleFacingTag` runs) the fused pose moved at up to
  2.3 m/s and turned at up to 90°/s (99th percentile; 150°/s at most), so in 50 ms the real pose moves under 0.12 m
  and 7.5°. A jump over 0.25 m or 10° in that time is not motion.
- **A/B on the robot is small.** Most CircleFacingTag frames see two tags (tags 9 and 10), where the fallback isn't
  used. The robot A/B can only show a difference on the single-tag share; `analyze.py` splits jitter by tag count.

</details>

<details>
<summary>What is logged and where</summary>

- Switches: `NetworkInputs/Tuning/ExperimentSwitches/VISION_RAW_RESULT_LOGGING` and `.../VISION_TRIG_SOLVE_FALLBACK`.
- Full results (switch on): inputs `Vision/<cam>/RawResultBytes` (PhotonLib packet bytes, concatenated) and
  `Vision/<cam>/RawResultByteLengths`. Cameras: `LeftCam`, `RightCam`.
- Heading: inputs `Vision/Heading/Valid`, `TimestampSec`, `HeadingRad`.
- Replay only (`PoseSolverComparison.java`, never on the robot), in the `_sim` log under
  `ReplayOutputs/PoseSolvers/<cam>/` (AdvantageKit writes replay outputs under `ReplayOutputs/`, not `RealOutputs/`):
  `TimestampsSec`, `TagCounts`, `BestTagDistanceMeters`, `<Strategy>/X|Y|HeadingRad` for MultiTag, LowestAmbiguity,
  TrigSolve, Constrained (NaN = no answer), and `Loo/TagId|TagDistanceMeters|Ambiguity|<Strategy>ErrXY|ErrHeading`.
- Cost: `RealOutputs/Timing/Vision/<cam>/ReadInputsMs`, `.../ProcessInputsMs`, `RealOutputs/Timing/VisionMs`
  (`LoopTimings`), `RealOutputs/LoggedRobot/FullCycleMS`, `UserCodeMS`, `LogPeriodicMS`. Log bytes are the sizes of the
  `RawResultBytes` records (header included) in the run's window.

</details>

<details>
<summary>How analyze.py computes each number</summary>

- **Window**: the runner's enable window from `manifest.json` (else the longest autonomous span).
- **Joining arrays**: AdvantageKit writes a value only when it changes, so arrays logged in the same loop are joined
  by each key's latest value at or before the driving record (hold last), not by matching timestamps.
- **Replay** (per run, camera, strategy): availability = share of results with an answer (all, 1 tag, 2+); jitter and
  noise after 1 s from the crossover experiment's `camera_metrics`/`local_jitter` (imported, not copied), plus jitter
  split by tag count; flips = consecutive answers ≤ 50 ms apart jumping > 0.25 m or > 10°, counted for pairs where
  both results are single-tag (and 2+), as a share of such pairs.
- **LOO**: median and p90 xy and heading error per single-tag strategy in 0–2, 2–4, 4–6, 6+ m (and 2–6 m, all),
  answered share, and the share of errors > 0.5 m (for LowestAmbiguity: the ambiguity-flip share). Pooled over all
  clean runs per camera and both cameras.
- **Robot A/B**: from the robot's log (no replay): crossover metrics on each camera's raw estimates, jitter of
  `Drivetrain/Pose`, accepted samples/s (`Vision/<cam>/AcceptedPoses`), share of the window in stretches of > 100 ms
  with no accepted sample (per camera and on either camera), and the Left-minus-Right comparison.
- **Cost**: mean and p95 of each timer, slow-loop share (`FullCycleMS > 20`), log MB/min overall and for the
  raw-result records.
- **Extract**: `data/<run>/real.json.gz` (raw estimates, fused pose, accepted counts, timers, record byte counts,
  switches and PhotonVision settings read from the log) and `sim.json.gz` (the replay's solver answers and LOO
  arrays). `--from-extract` reruns everything from these.

</details>
