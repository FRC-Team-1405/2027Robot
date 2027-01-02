# Paired-camera stationary distance ladder

**Status: no hardware results or measured range baseline yet.** Offline tests only; camera mapping,
calibration, installed build, logging and safe behavior still need checking on the real rig.
This is the measured-distance companion to the [current paired run cards](../quick-paired-camera-checks.md),
not the old `pv-range` two-Pi/four-setting sweep.

## What this captures

ThriftyCam + Arducam remain active together on **RightPi**, observed as `LeftCam` and `RightCam`.
Verify which physical camera owns each logical name; don't infer that from this document.
Nominal stations: **2, 4, 6, 8 m**, two consecutive stationary captures at each. The first capture
at each station asks for `left_tape_m` and `right_tape_m` separately; the unchanged repeat reuses them.
Neither station labels nor the other camera/fused robot pose are ground truth.

Use **one known-size AprilTag**, with the correct tag family, physical size and field layout in the
installed configuration. Record tag ID/size, lighting, physical/logical mapping, deployed SHA/local
diff and camera transforms in the attempt notes. Aim both cameras at that same tag, approximately
straight on; keep robot and tag fixed within a repeat pair. Measure **each camera lens to tag centre,
straight-line slant distance**, in metres (not bumper-to-wall distance or a horizontal floor mark).
Exact distances may differ from each other and from the nominal station. Keep both cameras running,
settings and recording policy unchanged, and close browser video streams.

The plan **writes no camera settings and no robot switches**. Each camera keeps its own mode,
exposure, gain, pipeline, calibration and current solver configuration; the runner snapshots settings,
resolves device mapping and flags drift. There is no `S0`, forced common resolution, deployment,
automatic enabling or moving auto. This compares the deployed systems, not isolated sensor quality.

## Operator commands

Use Python 3.11+ with `tools/exprunner/requirements.txt` installed in your environment. Have
[LogBench](../../../../tools/logbench/README.md) running with working robot-log fetching first.
Start at the repository root:

```sh
python -m pip install -r tools/exprunner/requirements.txt numpy
cd tools/exprunner
python -m exprunner check ../../docs/experiments/vision/paired-range/runs.toml
python -m exprunner doctor ../../docs/experiments/vision/paired-range/runs.toml
```

**Stop on any doctor failure.** Verify each camera's own active resolution has matching calibration,
and the geometry/build gates in the current run card. If device matching is ambiguous, use the
[runner mapping instructions](../../../../tools/exprunner/README.md#observing-cameras): add verified
`video_nodes` to this plan, never guess a shared-Pi `video0` mapping. No hardware check was performed here.

Only continue if the **already installed build is safe in teleop with untouched controls**, including
any default commands/mechanisms. Clear people from the robot, keep an operator at disable, and do not
deploy anything for this experiment. If enabling is not safe, stop; a disabled health capture is useful
but this guided plan/analyzer uses operator enable/disable windows and does not invent those times.

```sh
python -m exprunner run ../../docs/experiments/vision/paired-range/runs.toml
```

Follow the station prompts **while disabled**; measure both distances when asked. At each capture the
operator manually selects **teleop**, enables for **20–30 seconds**, leaves controls untouched, then
**disables**. Never select `CircleFacingTag` or another auto for this ladder. Move/reposition only between
stations, disabled and using normal safe handling. The runner observes enable/disable and fetches logs;
it neither selects DS mode nor guarantees zero motion. Disable immediately if anything moves unexpectedly.
If a camera stops producing poses at long range, still capture and keep that row: don't shorten the
ladder to hide failures. If time is short, first repeats only are a partial attempt, not two-repeat evidence:

```sh
python -m exprunner run ../../docs/experiments/vision/paired-range/runs.toml D2-R1 D4-R1 D6-R1 D8-R1
```

Use the printed attempt name to resume with `--attempt NAME`. Re-running a named run ID overwrites its
current manifest entry (history remains); don't silently move a station and retain its old tape answers.
Finish disabled, then analyze from the repository root:

```sh
python -m exprunner finish ../../docs/experiments/vision/paired-range/runs.toml
cd ../..
python docs/experiments/vision/paired-range/analyze.py
# Reproduce a specific attempt from its small extracts (no full logs required):
python docs/experiments/vision/paired-range/analyze.py --attempt NAME --from-extract
```

`finish` should say `nothing to restore`: this observe-only plan controls no fields. For missing logs,
retry `python -m exprunner fetch ../../docs/experiments/vision/paired-range/runs.toml --attempt NAME`
from `tools/exprunner`. To correct tape transcription, add `attempts/NAME/tape.toml`, e.g.
`[D2]` followed by `left_tape_m = 2.03` and `right_tape_m = 2.07`, then re-analyze.

## Outputs and limits

Each attempt gets `manifest.json`, `data/<run>/meta.json` plus per-camera `.csv.gz` extracts,
`results.json`, and a readable `report.md`. Raw `.wpilog`s remain local/gitignored.
The analyzer reuses `pv-range`'s log reader/extract format and basic metrics, **not its setting/S0 logic**.
Shared-Pi video nodes come from the run manifest, not a single-camera assumption.

- Detection is explicitly **raw-pose yield**: pose estimates / sequence-inferred processed frames.
  It cannot separate a tag not detected from a detected tag whose pose solve failed; no pose is labeled
  `no_raw_pose`, not automatically “no tag visible.” Missing sequence telemetry means unknown yield/throughput.
- Pose/s, received-result/s and inferred processed-frame/s are separate. Frame rate is not measured USB FPS.
  Pipeline latency excludes NT transport and robot-loop wait; it is not end-to-end age.
- Tape error is median single-tag distance minus that camera's tape distance. Multiple/unknown tags withhold
  tape error. Scatter is stationary raw robot-pose population standard deviation (at least five fresh poses),
  not accuracy; held-last timestamps don't count as new poses. Odometry motion >20 mm is flagged, not ground truth.
- Missing poses, absent cameras, unrun/failed captures, missing logs/tapes and drift remain visible. A zero
  pose count with absent telemetry is not proof of a measured zero detection rate. Review warnings before comparing.

**Do I redo the side-by-side baseline?** Not merely because this plan exists. Keep a valid unchanged paired
health/circle baseline; repeat after a meaningful rig/build/settings/scene change or to investigate failure.
An unmeasured baseline does not establish absolute range accuracy: this ladder supplies independent tape data.
No baseline result is claimed until the real logs, measurements and report are saved.

## Offline verification

From `tools/exprunner`: `python -m pytest tests/test_paired_range.py -q` → **7 passed**;
`python -m pytest -q` → **96 passed, 1 skipped**, with three existing websocket deprecation warnings.
The skip is the Java bench bundle (javac unavailable). `exprunner check` accepted all eight observe-only runs.
Fixtures are synthetic and temporary, never hardware results. Live doctor/run/finish were not executed.
