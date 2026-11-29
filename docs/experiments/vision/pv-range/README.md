---
id: VIS-pv-range
title: PhotonVision range — how far each camera setting sees tags, and how accurately
area: vision
date: 2026-11-03            # written; each run of it is attempts/<date>/
status: planned             # planned | running | analyzed | decided
decision: pending
robot_code: a build with the VISION_RAW_RESULT_LOGGING and VISION_TRIG_SOLVE_FALLBACK experiment switches
logs: logs/<run date>/ (the runner records each run's log in attempts/<date>/manifest.json)
analysis: analyze.py → attempts/<date>/results.json (+ data/<run>/ extract)
raw_notes: notes/<run date>/notes.md
---

# PhotonVision range: how far each camera setting sees tags, and how accurately

## In short

A finer camera image (lower decimate, or higher resolution) costs Pi CPU and results/s. It is only
worth that if it **sees tags further away or measures them more accurately**. This experiment parks
the robot at tape-measured distances from one tag (2, 4, 6, 8 m straight on; 4 and 6 m at about 45°)
and compares four camera settings at each spot.

**Not run yet. It is fully automated** with the experiment runner: you place the robot on each tape
mark, type the two tape distances when asked, and press enable and disable. The runner sets the
cameras, checks them, sets the robot-code switches, notices enable/disable and fetches the log.

```bash
cd tools/exprunner
python -m exprunner doctor ../../docs/experiments/vision/pv-range/runs.toml   # is everything ready?
python -m exprunner run    ../../docs/experiments/vision/pv-range/runs.toml   # 24 runs; stop and resume any time
python -m exprunner finish ../../docs/experiments/vision/pv-range/runs.toml   # cameras + switches back to before
cd ../..
python docs/experiments/vision/pv-range/analyze.py                             # run it before leaving the robot
```

Needs: LogBench running (VS Code task `LogBench`), the laptop on the robot network, robot code
with both switches deployed and running. About 24 × (10 s enabled + setting change), plus moving
the robot six times: roughly 30-40 minutes.

## The runs

One run = one position × one setting: about **10 s enabled in teleop, sticks untouched**, robot
standing still. Both cameras use the same setting in a run.

| Position | Where (camera lens to tag centre) | Setting order | What it checks |
|---|---|---|---|
| D2 | 2 m, straight on | S0 S1 S3 S2 | Close range; every setting should be ~100% |
| D4 | 4 m, straight on | S1 S2 S0 S3 | |
| D6 | 6 m, straight on | S2 S3 S1 S0 | Where we expect the settings to separate |
| D8 | 8 m, straight on (or as far as the space allows) | S3 S0 S2 S1 | Edge of range |
| A4 | 4 m, about 45° to the tag | S0 S1 S3 S2 | Viewing angle |
| A6 | 6 m, about 45° | S2 S3 S1 S0 | Viewing angle at range |

Run ids are `<position>-<setting>`, e.g. `D6-S2`. **The setting order is a balanced Latin square**
(Williams design): over D2-D8 every setting runs once in each slot and follows every other setting
once, so slow drift at a position (battery, Pi temperature, the robot settling) doesn't line up with
one setting. A4 and A6 use two rows that are each other's reverse.

**The first run at each position** tells you to move the robot to that tape mark and asks for the
tape distance from **each camera's lens to the tag centre**, in metres (blank if that camera can't
see the tag). The numbers are stored in `manifest.json` with the run (`recorded`). The other runs
at that position say "don't move or touch the robot". Keep **only the one tag in view** of each
camera, so PhotonVision's distance is the distance to that tag.

Typed a wrong number? Put the right one in `attempts/<date>/tape.toml`; it wins over the manifest:

```toml
[D4]
left_tape_m = 4.03
right_tape_m = 4.05
```

## The settings

All with Low Latency Mode off, threads 8, exposure 80, gain 25 (the same as the crossover
experiment). The runner sets the camera mode and decimate directly over PhotonVision's web socket
and confirms them from the Pi publisher, so no separate pipelines are needed.

| | Camera mode | Decimate | Why |
|---|---|---|---|
| S0 | 800x600 @100 | 3 | Baseline: the 10-27 recommendation |
| S1 | 800x600 @100 | 2 | The competition setting (runs at the full 100/s) |
| S2 | 800x600 @100 | 1 | Finest image at 800x600 (~67 results/s on 11-07) |
| S3 | 1280x800 @100 | 2 | Higher resolution (~63 results/s on 11-07) |

S2 and S3 are known not to keep up with the camera (frame pacing, 11-07). They are in anyway: the
question here is whether they see further or measure better, and the analysis reports throughput
next to it.

Every run also sets two robot-code switches: **`VISION_RAW_RESULT_LOGGING = true`**, so every
PhotonVision result is logged in full and the pose-solver comparison can use these tape-measured
runs as ground truth, and **`VISION_TRIG_SOLVE_FALLBACK = false`**, so the single-tag solver is the
2026 one in every run (a switch left on from another session can't change the estimates).

## What we're testing

1. **How far away does each setting still see the tag reliably?** Detection rate at each distance. *(D runs)*
2. **How accurate is it at range?** PhotonVision's distance vs the tape, and how much the pose
   jumps around while the robot stands still. *(all runs)*
3. **Does viewing angle change the answer?** Tags seen at about 45° are harder than straight on. *(A runs)*

A setting is **worth its CPU** at a position if, compared with S0 at the same position and camera,
**at least one** of these holds:

| Check | Better if |
|---|---|
| Detection rate | at least 10 percentage points higher, or S0 is under 80% and this one isn't |
| Distance error (median, vs tape) | smaller by at least 2 cm or 1% of the distance |
| Pose noise (standard deviation of x and y while still) | at least 25% lower |

The analysis also reports whether the setting **keeps up** (PhotonVision processes ≥ 90% of the
camera's frames), the frame-pacing check, so the cost is in the same table.

### Words used here

- **Setting (S0–S3)**: one PhotonVision camera configuration (camera mode + decimate).
- **Decimate**: how much PhotonVision shrinks the image before searching for tags. Lower = finer
  image = sees smaller (further) tags, costs more CPU.
- **Detection rate**: results with a pose ÷ frames PhotonVision processed (counted from the
  results' sequence ids). 100% means every processed frame found the tag.
- **Keeps up**: frames PhotonVision processed per second ÷ the camera's fps.
- **Distance error**: PhotonVision's camera-to-tag distance (`Vision/<cam>/RawAvgDistancesMeters`,
  median over single-tag results) minus the tape-measured one.
- **Pose noise**: standard deviation of the raw estimated x, y and heading while the robot doesn't
  move. With the robot parked, it would be zero for a perfect camera.

## Results

Not run yet. `analyze.py` prints, per run and camera: detection rate, results/s, frames as a share
of camera fps, median distance and its error vs tape, pose noise (x, y, heading), ambiguity
(single-tag results), PhotonVision latency; then each setting vs S0 at each position with the
checks above. It checks every run against the log itself: each camera's settings from the Pi
publisher, both switches, that raw result packets were logged, and that the odometry didn't move
more than 20 mm. Problems are printed under the run and kept in `results.json`.

## Next experiment

If a finer setting wins only beyond some distance, the next question is whether to switch
settings by distance (two pipelines and a robot-side switch), or to just accept the CPU cost.
The raw results logged here feed the pose-solver comparison.

## Reproduce

```bash
python docs/experiments/vision/pv-range/analyze.py                   # latest attempt, from the logs
python docs/experiments/vision/pv-range/analyze.py --from-extract    # from attempts/<date>/data/, no logs
python docs/experiments/vision/pv-range/analyze.py --attempt 2026-12-01
```

---

## Background

<details>
<summary><b>Why stationary, and why every setting at each position</b></summary>

When the robot is moving, the pose changes, so any variation in the estimate mixes the robot's
motion with the measurement's noise. Parked, any variation in the estimate *is* the noise, and the
true distance is a tape measure away. Running every setting at the same position, a few seconds
apart, means the lighting, the robot's placement and the Pi's temperature are the same for all of
them. Only the setting changes.

The 10-27 open question 2 asked for this test: "Higher resolution only earns its cost at range."

</details>

<details>
<summary><b>How the analysis reads the log</b></summary>

All runs of a session are usually in one log; each run's slice is its enable window from
`manifest.json` (robot time). Per camera it reads `Vision/<cam>/RawEstimatedPoses` with the
parallel `RawTimestampsSec`, `RawAvgDistancesMeters`, `RawAmbiguities`, `RawTagCountsPerResult`
and `RawTagIdsFlat` (AdvantageKit logs an input only when it changes, so each parallel array is
read as "the value in force at that record"), `SequenceIds` and `PipelineLatenciesMs`, and the
Pi publisher's `OrangePi/<Pi>/PhotonVision/<cam>/...` and `Video/video0/Mode` at the window start.
Ambiguity is only meaningful for single-tag results (multi-tag ones log -1). The log helpers are
imported from `../pv-crossover-odometry/analyze.py`.

Tested on 2026-11-29 against `logs/11-17/akit_26-11-18_01-24-37.wpilog` (a crossover session, not
a range run) with a hand-made manifest: the parsing, the setting and switch checks, the stillness
check, the extract and `--from-extract` all work. The ask-for-tape step is covered by the
exprunner tests. Not yet tried against real PhotonVision on a range session.

</details>
