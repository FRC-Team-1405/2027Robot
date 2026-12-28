# Experiments

*What to run next is the first section of [TODO.md](../../TODO.md). This folder is the record of the ones done.*

Write-ups of tests we run on the robot: one question, a few controlled runs, logs, numbers, and a
verdict. `notes/<date>/` is the lab notebook (rough, written during testing). This folder is the
cleaned-up record we can find and compare later.

## Layout

```
docs/experiments/
  README.md                  ← this index
  _template.md               ← copy this to start an experiment
  <area>/
    <slug>/                  ← the experiment: a question and a method. No date in the name.
      README.md              ← the write-up (front matter + sections from the template)
      runs.toml              ← the plan for the experiment runner (if it has one)
      analyze.py             ← script that produces every number in README.md from the logs
      attempts/
        YYYY-MM-DD/          ← one folder each time the experiment is run (-redo, -2 etc. if needed)
          manifest.json      ← what ran, which log, settings read back (written by the runner)
          data/              ← small extract committed from the logs
          results.json       ← analyze.py's output, so numbers can be diffed between attempts
      *.png                  ← plots/screenshots, if any
```

Use **Terminal → Run Task → Experiment Runner** or `python experiment.py` at the repo root.
Pick a plan, then run it or analyze a saved attempt. The [guide](../../tools/exprunner/README.md#guided-session)
offers to resume a recent unfinished session, restores settings after robot runs and
runs the plan’s analyzer when one exists.

Running an experiment again is a new attempt, so a redo never overwrites or mixes with the earlier one. `python -m exprunner
run` continues the latest attempt if it is unfinished (and under 18 hours old), otherwise starts one named for today;
`--attempt NAME` picks one, `--redo` forces a new one. `analyze.py --attempt NAME` reads one (default: the latest).

Areas: `vision`, `coprocessor`, `roborio` (loop timing, CPU), `can`, `power` (battery,
brownout), `drivetrain`, `mechanisms`, `tools`. Add an area when the first experiment needs it.

## Conventions

- **"Next time on the robot, do X" should be an experiment plan.** If you catch yourself writing that, write a
  `runs.toml` for the experiment runner instead (`tools/exprunner`): the runner sets the cameras and robot-code switches,
  confirms them, notices enable/disable, fetches the log and records it, so nothing depends on remembering to flip
  something. Validating a change is the usual case: put it behind a switch in `ExperimentSwitches.java`, then run off /
  on / off / on with the same maneuver and compare. See `tools/exprunner/README.md`.

- **Commit a small extract, not the logs.** When an analysis reads a log, have it write just what it used
  (the series, the settings, the window) to `data/<run>/` as compressed CSV/JSON, and be able to run again from
  that alone (`--from-extract`). The crossover experiment's `analyze.py` is the example: about 100-200 KB per run.
- **Logs stay in `logs/`** (gitignored, too big for git). The write-up names each run's log file,
  and `analyze.py` reads them from there. Trim with the WPILog Janitor first, so scripts only see
  enabled time.
- **One question per experiment, one variable per run.** A run added mid-session gets a decimal
  ID (e.g. T5.1) and a line saying why.
- **Write for someone who has never read one.** "In short", "What we're testing" and "The runs"
  come first, in plain words, with a "Words used here" glossary. Source-code reading, option
  surveys and metric definitions go in a Background section at the end. Follow `_template.md`.
- **Write the setting into the run table before enabling.** PhotonVision and Pi settings are not
  in the robot log, so the notes are the only record.
- **Use the same maneuver for every run** (e.g. `CircleFacingTag`), or say why not.
- **Repeat small effects.** A difference that is smaller than the run-to-run noise needs at
  least two runs per setting, interleaved (A, B, A, B), so drift (battery, Pi temperature) hits both.
- **Every run gets a verdict** against a named reference: gain, loss or neutral, with the numbers.
- **Status** in the front matter: `planned` → `running` → `analyzed` → `decided`. `decided` means
  the code or config was changed (or deliberately left alone), and the change is linked.
- Bigger cross-cutting decisions that come out of an experiment go to `docs/adr/`. The PhotonVision
  experiments are summarized in
  [ADR 0002: what limits PhotonVision's results/s](../adr/0002-photonvision-throughput-limit.md).

## Index

| Date | Area | Experiment | Status | Result |
|---|---|---|---|---|
| 2026-10-27 | vision | [PhotonVision throughput vs resolution, decimate, fps, recorder](vision/pv-throughput/README.md) | analyzed | 800x600@120 dec 3 is best; heavier settings halve results/s; recorder (or a browser stream) costs frames |
| 2026-10-28 | vision | [PhotonVision frame pacing: Low Latency Mode, detector threads, streams](vision/pv-frame-pacing/README.md) | analyzed | Low Latency Mode was the whole cliff (11-03). 11-07: 800x600 @100 dec 2 is the only setting at full rate; @120 (112/s), dec 1 (67/s) and 1280x800 (63/s) fall short, because each camera handles one frame at a time |
| 2026-11-03 | vision | [PhotonVision range vs decimate and resolution](vision/pv-range/README.md) | planned | Does a finer image see tags further and more accurately? Stationary at 2–8 m |
| 2026-11-03 | roborio | [roboRIO loop overruns: what takes the 20 ms away](roborio/loop-overruns/README.md) | running | 11-07: roboRIO CPU 72–84% busy; not the dashboards, not extended vision logging; slow loops vary 4–20% between identical runs |
| 2026-11-11 | vision | [PhotonVision frame cost on the Pi (bench)](vision/pv-frame-cost/README.md) | analyzed | Bench matches the robot. 4 frames in flight give ~4x the frames/s (each frame ~11 ms later); grey decode saves 1.3-2.8 ms. Odometry benefit not shown: waits on the range experiment. First run of the experiment runner |
| 2026-11-17 | coprocessor | [Left Pi Ethernet link at 100 Mbit/s vs the Right Pi's 1000](coprocessor/left-pi-link-speed/README.md) | planned | Steady in every log since 11-07, no errors. Swap cable, port and path one at a time; `python -m exprunner link` says which end limits it |
| 2026-11-14 | vision | [Camera-setting crossover on the same autonomous](vision/pv-crossover-odometry/README.md) | analyzed | Same auto, setting A/B swapped between cameras, plus an A/A control. 11-17: 1280x800 ties on Left, better on Right only because Right is noisy at 800x600; stay at A |
| 2026-11-17 | vision | [ThriftyCam vs the OV9281 for AprilTags and odometry](vision/thriftycam-vs-ov9281/README.md) | planned | Four stages: bench (can the Pi use it?), stationary range, `CircleFacingTag` with it in one slot and the OV9281 as control, replay |
| 2026-11-29 | vision | [Single-tag pose solvers and full-result logging cost](vision/pose-solver-comparison/README.md) | planned | Trig solve / constrained solvePnP vs lowest-ambiguity in replay (leave-one-out, flips) and on the robot; is logging every result cheap enough to leave on? |
| 2026-11-29 | drivetrain | [IMU vs wheels: what the Pigeon adds to odometry](drivetrain/imu-vs-wheels/README.md) | planned | Logging built (`IMU_ODOMETRY_LOGGING`). Part A on 11-17: camera scatter 1–4 cm at every speed up to 2 m/s, so motion isn't limiting vision there. Runs: cost, dashes, spins, push, tilt |
| 2026-11-29 | drivetrain | [Odometry shootout: wheels, vision only, vision + IMU, hybrid](drivetrain/odometry-shootout/README.md) | planned | `OdometryShootout` auto driven on each pose source (closed loop), five shadow estimators with blackouts logged in every run (open loop), slip-aware vision trust A/B. Simulation: over a 1 s blackout wheels drift 9 cm, IMU 12 cm, nothing 2 m |
| 2026-11-10 | vision | [PhotonVision frame budget: detector threads and output drawing](vision/pv-frame-budget/README.md) | analyzed | Threads 3–8 all ~69/s at dec 1 (keep 8); drawing runs off the main thread and has no UI switch; decimate is the lever. B6 still open. |
| 2026-12-28 | roborio | [CAN monitor: does it find a break, and what does it cost?](roborio/can-health/README.md) | planned | not run yet |

### Earlier experiment docs (not yet moved into this layout)

| Area | Doc |
|---|---|
| vision | [vision-testing-protocol.md](../vision/vision-testing-protocol.md), [vision-ab-test-plan.md](../vision/vision-ab-test-plan.md), [two-orangepi-vision-ab-test.md](../vision/two-orangepi-vision-ab-test.md), [vision-log-analysis.md](../vision/vision-log-analysis.md) |
| roborio / can | [can-bus-load-ab-test.md](../performance/can-bus-load-ab-test.md), [console-load-ab-test.md](../performance/console-load-ab-test.md) |
