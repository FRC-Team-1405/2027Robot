# To-do

## Uncategorized
TODO items that need to be categorized

## A few spare minutes at the robot

Start with [quick paired-camera run cards](docs/experiments/vision/quick-paired-camera-checks.md), not the distance ladder.
The current reported rig is a ThriftyCam + Arducam sharing one coprocessor; the old two-Arducam plans are not drop-in launchers.

- **Capture now, once the working build/logging and safety gates pass:** stationary paired health, or three unchanged
  `CircleFacingTag_Tag10` repeats. No camera swaps or 2/4/6/8 m setup. These provide health/motion consistency evidence,
  not absolute accuracy or a proven camera winner. Save exact settings, build, log and windows; inspect with LogBench.
- **Software preparation still needed:** hardware verification of the [repeat plan](docs/experiments/vision/paired-circle/runs.toml) and a one-command paired report; then a small automatic settings
  shortlist. Reuse the runner/analyzer primitives, verify actual camera/Pi mapping, preserve per-camera supported modes,
  check restoration and bind logs to runs. This work is **not blocked by range testing**. The circle auto exists;
  the fully packaged mixed-camera comparison does not yet.
- **Tape-referenced paired range/accuracy:** use the [guided paired-range session](docs/experiments/vision/paired-range/README.md)
  for the current shared-RightPi rig, preserving each camera's settings. Two captures at each of 2/4/6/8 m, with tape prompts
  and a saved per-camera report. Offline-tested only until a hardware attempt is recorded. Additional uncalibrated modes still need setup.
- **No new robot run required initially:** locate/analyze the previously reported December 5 pilot logs and November 21
  loop-overrun logs. Their outcomes remain unverified until the files and deployed-build provenance are available.

## Experiments to run on the robot

The historical queue below mixes setup-heavy work and older-rig plans; use the quick cards above when time is short.
For a dedicated experiment session, follow its prerequisites. Each detail doc has the commands and what the result will mean. After every
robot experiment, run its `analyze.py` **before leaving the robot** and commit its attempt folder (`attempts/<date>/`: `manifest.json`,
`results.json` and `data/`, the small extract; the full logs stay out of git).

- **Left Pi Ethernet at 100 Mbit/s**: partly tested on 11-21 (cable swap, no change; both Pis then read 100). Needs a conclusion, see
  [attempt notes](docs/experiments/coprocessor/left-pi-link-speed/attempt1.md) and [detail](docs/experiments/coprocessor/left-pi-link-speed/README.md).
- **Pose-solver comparison**: trig solve vs lowest-ambiguity on single tags, and the cost of full-result logging.
  `python -m exprunner run ../../docs/experiments/vision/pose-solver-comparison/runs.toml`, then `analyze.py replay`.
  [detail](docs/experiments/vision/pose-solver-comparison/README.md)
- **Range experiment** (2 / 4 / 6 / 8 m): whether a finer image sees tags farther. Matters before spending
   effort on faster pipelines. Automated: `python -m exprunner run ../../docs/experiments/vision/pv-range/runs.toml`
   (from `tools/exprunner`). [detail](docs/experiments/vision/pv-range/README.md)
- **CAN bus debugger**: trace the CAN wire into `tools/logbench/server/can_wiring.toml`, then check that the page finds a break made on
   purpose, and what the monitor costs. [detail](docs/experiments/roborio/can-health/README.md)
- **roboRIO loop overruns**: the four runs (switch off, on, off, on) were recorded on 11-21 but not analyzed. Find the logs (not in `logs/` on this
   machine), run `analyze.py --manifest`, write up the result. [detail](docs/experiments/roborio/loop-overruns/README.md)
- **ThriftyCam on the robot (redo the 11-29 bench sweep)**: the bench Pi had no fan or regulated power, ran at 85-88 C and reset itself
   five times, so its numbers are not usable. At the robot: gate check, calibrate 1280x720 and 1600x1304 with the ChArUco board, then both
   sweeps with a tag in view. **Step-by-step: [robot-session.md](docs/experiments/vision/thriftycam-vs-ov9281/robot-session.md)** (about 2.5 h).
   Then the rest of [the experiment](docs/experiments/vision/thriftycam-vs-ov9281/README.md): range, `CircleFacingTag` with it in the Left
   slot, replay. Write `runs.toml` after this.
- **IMU vs wheels**: cost of the Pigeon logging, then dashes, spins, a push and a tilt run to set slip/hit/tilt thresholds.
   `python -m exprunner run ../../docs/experiments/drivetrain/imu-vs-wheels/runs.toml`. [detail](docs/experiments/drivetrain/imu-vs-wheels/README.md),
   [research](docs/odometry/imu-odometry-research.md)
- **Odometry shootout** (after IMU vs wheels sets the slip thresholds): the `OdometryShootout` auto driven on the fused pose, vision only,
   vision + IMU and the slip-aware hybrid, then slip-aware vision trust off/on. Every run also logs all five shadow estimators with
   scheduled blackouts. [detail](docs/experiments/drivetrain/odometry-shootout/README.md), [hub](docs/odometry/README.md)
- **Frame-cost follow-up (bench)**: 2 workers x 2 threads. **Blocked on the range experiment**: only worth doing if finer images help.
   [detail](docs/experiments/vision/pv-frame-cost/README.md)

Parked: re-checking the Right camera at both resolutions (noisy at 800x600 on 11-17; [detail](docs/experiments/vision/pv-crossover-odometry/README.md)) and the camera-mount centreline reference ([detail](docs/vision/camera-mount-calibration-notes.md)); mount constants stay as they are (they match tape). Also parked: the automatic camera calibration ("spin and drive"). It didn't agree with the tape because the vision
it relies on isn't accurate enough; revisit after the camera-mount reference work. [detail](docs/vision/camera-autocal-plan.md)

## Robot software, 2027 preparation

- **Regenerate `TunerConstants` for the 2027 robot** (swerve geometry, wheel radius, module offsets). Odometry
  currently reads about 10% long against the camera, which points here. [11-14 camera work]
- **Settle the camera setup and put it in the code**: [ADR 0002](docs/adr/0002-photonvision-throughput-limit.md) says 800x600, decimate 2,
  Low Latency off, threads 8 (frame rate: see below); make `VisionConstants` intrinsics match. Revisit after the range experiment.
- **Update the field and game-specific code** (tag rankings, field size, autonomous length) when the 2027
  game is published. The `TODO(2027)` list is in [CLAUDE.md](CLAUDE.md).
- **Remove feature switches once they're validated.** New robot-code changes go behind a switch in `ExperimentSwitches.java` until their
  cost is measured; the ones waiting are marked `VALIDATE-THEN-REMOVE` (search for it). Now: `RIO_PROCESS_CPU_LOGGING`,
  `VISION_RAW_RESULT_LOGGING`, `VISION_TRIG_SOLVE_FALLBACK` [pose-solver comparison], `IMU_ODOMETRY_LOGGING` [imu-vs-wheels],
  `SLIP_AWARE_VISION_TRUST`, `DRIVE_ON_VISION_ONLY_POSE`, `DRIVE_ON_VISION_IMU_POSE`, `DRIVE_ON_HYBRID_POSE` [odometry shootout], `CAN_HEALTH_LOGGING` [can-health].
- **PhotonVision bottleneck: gated, not first** ([ADR 0003](docs/adr/0003-vision-priorities-2027.md)). At one camera per Pi, more
  results/s barely changes accuracy; it matters again with 2-3 cameras per Pi or if the range experiment favours finer images. Next:
  measure a Pi running 2 cameras (not built yet). Then grey decode, frames in flight, NPU region finding. Hub:
  [photonvision-bottleneck.md](docs/vision/photonvision-bottleneck.md).
- **Camera frame rate: prefer 800x600 @120, decimate 2.** The 11-07 R12 runs gave 112 results/s (vs 101 at @100), but every seventh gap was
  doubled and each result ~4 ms older, so it failed the old bar. Decide at which rate odometry is better (A/B on a real auto), not just results/s.
  (frame-budget B6, which this replaces; [frame-pacing](docs/experiments/vision/pv-frame-pacing/README.md))
- **Camera image settings (exposure, gain, brightness) are hand-picked, not measured.** Set by hand on 9-5 (auto exposure off, exposure 86, gain 25,
  brightness 0; later logs show 80 and 25); it looked better on AprilTag detection, anecdotally ([notes/09-05](notes/09-05/9-5.md)). Find out if a
  better setting is worth having with a few automated spot checks, or a known method. The runner can already set exposure and gain on the Pis,
  and the Pi publisher logs all of them each run.
- **Vision turn-rate weighting: try the gyro's ω instead of the wheels'** (the clockwise `abs` bug is fixed). [P3 in the IMU research](docs/odometry/imu-odometry-research.md)
- **Set the slip thresholds and the Pigeon mount yaw** from the imu-vs-wheels S runs (`SlipDetector`, `OdometryMonitor.IMU_MOUNT_YAW_DEG`,
  both `TODO(2027)`). [imu-vs-wheels]
- **Re-tune vision σ for the 2027 sample rate**: each sample's pull doesn't depend on rate, so four cameras trust vision far more
  with no setting changed (heading especially). [P6 in the IMU research]
- **Decide on QuestNav** (Quest 3S, ~$300) as an independent second pose; check 2027 legality first. [P5 in the IMU research]
- **Rework the camera health score**: it began as a still-robot calibration indicator and is being stretched to more uses; not used right now
  ([ADR 0001](docs/adr/0001-camera-health-metric-gating-aggregation-and-range.md)).

## Robot maintenance and pit

- **Battery log sheet for the pit**, so each match log can be tied to a battery.
- **Driver Station on the radio's AUX 2 port** through a PoE splitter: confirm it's allowed.
- **Leftovers from the 11-07 and 11-10 sessions:** [notes/11-10/notes.md](notes/11-10/notes.md).

## Tools and infrastructure

- **Experiment runner**: used live on 11-14 and 11-21 (plus the new `exprunner link`); fix what the next session shows.
  [docs/tools/experiment-runner-plan.md](docs/tools/experiment-runner-plan.md), [tools/exprunner](tools/exprunner/README.md)
  - Menu: run `exprunner` with no arguments, pick the experiment, then the action (`doctor`, `run`, `analyze`, ...); add it to the VS Code tasks.
  - `analyze` as a runner action: runs the experiment's `analyze.py` if it has one.
  - Make a sound when it is ready for the next robot action, so you know it is waiting on you.
  - Check that the fetched log really contains the run; convert more experiments to robot plans; bench and robot sessions from one place.
- **Experiments: say what is done and what is next.** A finished section and an unfinished one must be labelled very clearly at the top of the
  experiment, with the exact command (and an `exprunner` command, when there is one) to start the next part.
- **LogBench: adopt a standard charting library** instead of hand-built charts (panning, zoom and the rest come with it). Pick one, move the
  charts over. Click-and-drag panning on the Vision Log and Battery Insights charts is part of this.
- **LogBench: connect to team 1405 by default** in the live Health Check; no typing the team number and clicking Connect.
- **LogBench usability**: battery insights progress indicator, fetch-and-trim in one step.
- **Make every time on a downloaded log agree** (UTC vs local across file names, metadata, LogBench, recordings).
- **Log more**: NetworkTables clients, and a vision-gap row in the Health Check.
- **Turn experiment `analyze.py` scripts into LogBench comparisons** where practical.
- **Tune the Health Check thresholds** (Pi network, roboRIO CPU and memory, radio bandwidth) once there's a real log with them; they're educated
  guesses. [`tools/logbench/server/health_checks.toml`]
- **LogBench: log its own live connects and disconnects, with the reason**, in its run log (why it reconnected every 2.4 s on 10-27 is unconfirmed).
- **Check the roboRIO CPU / memory, radio and Pi network rows** in the Health Check on an 11-07 log (from `18-22-17` on); no result was recorded.

## Coprocessor and hardware

- **Vision recorder: frame names don't sort in Windows Explorer** (`frame_{t_sec:.6f}.jpg`, no padding, `coprocessor/orangepi-vision-recorder.py:954`).
- **Vision recorder: no teleop or auto folders** in its output on the Pi.
- **Orange Pi temperature mismatch**: the publisher read 73 °C while PhotonVision showed 77 °C; find which thermal zone each reads.
- **Tick off step 1b** of `docs/coprocessor/orangepi-vision-recorder-setup.md` (`/FMSInfo` enabled bit: confirm no session starts while disabled).
- **Repeat the recorder on/off comparison** interleaved, with no browser streams over the radio, and see whether the recorder can read a lower-rate stream.

## Done

<details>
<summary>Done (newest first)</summary>

- Vision turn-rate weighting fixed for clockwise turns (`Math.abs` in `Vision.gaugeWeight`; plain bug fix, no switch) [IMU research P3]
- Bootstrap continues with a warning when the camera isn't activated in PhotonVision
- Repo reorganized (root trimmed, `docs/` grouped, zero-padded note and log folders)
- Experiment runner for robot runs
- Frame-cost bench on the Pi
- Camera mounts checked against tape
- LogBench fetch resumes growing logs
- Frame-budget experiment (keep threads 8)
- 11-07 robot session: re-bootstrap, frame pacing, loop overruns
- Laptop-side start-up wizard and per-robot config for Pi bootstrap
- Logging: PhotonVision settings, roboRIO CPU/memory/network, Pi bandwidth, camera mode fps
- `.wpilog` parser handles `string[]` entries
- Vision recorder manifest with per-frame timestamps

Older finished items are in `notes/09-22/todos.md`.

</details>
