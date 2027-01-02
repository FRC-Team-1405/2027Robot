# A few spare minutes: current paired-camera checks

Status: source-checked run cards, not newly executed hardware tests. Current rig reported by the operator: ThriftyCam + Arducam, both mounted and sharing one coprocessor. No distance ladder or camera swap is required for the first two cards.

## Pick a card

- **No time for motion:** stationary paired-camera health capture. Rough operator budget: 5 minutes if the robot and logging already work.
- **Safe auto space available:** three unchanged `CircleFacingTag_Tag10` repeats. Rough operator budget: 5–10 minutes once ready; not a setup-time guarantee.
- **Want automated settings selection:** NOT ready for this rig. Adapt the old plans and validate readback/analysis first; do not run the old two-Arducam plans unchanged.
- **Need absolute accuracy / maximum range:** use the [guided paired-range session](paired-range/README.md) with tape-measured placements. It preserves the current mixed-camera settings and saves a per-camera report; hardware verification is still pending. These quick checks do not replace it.

## Which baseline is actually finished?

- The **November 17 two-Arducam resolution crossover** has a recorded eight-run result in [its README](pv-crossover-odometry/README.md). Do not redo that whole experiment merely because the new-camera result is missing.
- The **current ThriftyCam + Arducam side-by-side baseline** has a guided capture plan, but no committed hardware attempt/report was found in the reviewed experiment records. Previously reported December 5 pilot logs remain unverified and should be recovered first if available. Otherwise capture a fresh baseline below, with exact log/windows and build/settings provenance.
- The **November 29 ThriftyCam bench sweep** is recorded but compromised by heat/restarts; it is not a valid paired baseline. The old robot-session and two-Arducam range instructions are historical, not launchers for this shared-Pi setup.

## Gate once before either capture

1. Record the deployed Git SHA and any local changes. Check that the running build includes the
   [paired-camera transforms](../../../../src/main/java/frc/robot/subsystems/vision/VisionConstants.java).
2. Both physical cameras are producing plausible poses with their own calibration and measured transform; active resolutions match their calibrations. Record physical camera → logical name → actual Pi mapping, active settings, and software/build identity. Keep both cameras active on their shared processor.
3. A known tag is visible. For the auto, tag 10 and the active field layout must match its real location; the robot's pose must already be credible. Do not use the auto to discover whether geometry is correct.
4. Close browser video streams. Keep recording/streaming policy and settings unchanged across repeats. Confirm a `.wpilog` is actually being written and can be fetched with LogBench.

If geometry is uncertain, a stationary recording can still diagnose it, but label it diagnostic: do not score a camera winner or enable a pose-driven auto.

## Stationary tag 10 check

Keep the robot parked and disabled. Run the doctor command below. Verify the physical cameras by
covering each lens in turn and watching which feed goes dark. Check the active mode and calibration
in PhotonVision. Verify any image rotation in the pipeline against the calibration and mount convention.

| PhotonVision name | Device on RightPi | Calibration | X, Y, Z from robot origin (inches) | Roll about forward X |
|---|---|---|---|---|
| LeftCam | ThriftyCam | 1600 × 1304 | 2, −6.75, 29.25 | 180° |
| RightCam | Arducam | 1280 × 800 | 2, −8.5, 29.25 | −90° |

Both mounts are on the robot's right. The table records the current software assumptions. Confirm the
optical centers, zero pitch and yaw, and the sign of the Arducam roll on the robot. In WPILib, −90°
roll maps camera left to robot down. This correction assumes the inverted pose was recorded
with +90° and unchanged PhotonVision image rotation. With a 29.25-inch mount, a 180° error
can put the robot origin at twice that height (1.486 m).

After deploying, open LogBench → Health Check → Live robot with both cameras seeing tag 10.
Check for fresh poses, Z near 0 m, roll near 0°, and accepted poses on both cameras. Leave
the boundary filter enabled. If RightCam still reads upside down, verify the deployed build,
camera identity and PhotonVision image rotation before changing the transform again.

1. Confirm the physical tag size, height and orientation. The deployed
   [field layout](../../../../src/main/deploy/2026-rebuilt-welded.json) puts tag 10 at
   (12.519, 4.035, 1.124) m with zero rotation. A practice tag elsewhere changes the absolute field pose.
2. For each camera inspect `Vision/<name>/RawTagIdsFlat`, `RawEstimatedPoses` and `RawAmbiguities`
   for fresh observations of tag 10. Compare simultaneous X, Y, heading and robot Z (near floor height)
   with each other and with the measured position. Check `AcceptedPoses` separately for filtering.
3. Repeat from a second parked position at an oblique angle. A single planar tag can give two plausible
   solutions, especially head-on. If the disagreement persists, save both sets of raw poses, settings
   and the log before changing a mount. Keep the circle auto off until the pose is credible.

## Card 1 — stationary shared-processor health

- Park securely with a tag in view of both cameras. Leave disabled if the installed build records camera inputs while disabled; verify the log rather than assuming it does. Do not enable merely to obtain telemetry.
- Capture roughly two minutes without changing camera settings or moving the robot/tag. Note the start/end times and scene. No tape-measured distances are needed for health/repeatability, but without them bias/accuracy remains unknown.
- Fetch the AdvantageKit log through LogBench; record the exact filename and time window with the settings/build identity in `notes/<date>/`.
- Inspect per-camera result availability, gaps, latency, raw pose scatter, accepted/rejected observations, and shared Pi temperature/load/restarts where logged. Flag missing telemetry rather than inferring it. Repeatedly held-last poses are not new results.

Value: reveals gross dropouts, unstable pose output, thermal/resource problems and partner-camera starvation. A short recording is not an endurance qualification. Once a valid baseline exists, repeat only after a meaningful change, on a new scene, or to investigate a failure.

## Card 2 — unchanged dynamic paired-camera baseline

- Select **`CircleFacingTag_Tag10`** in the auto chooser. It exists in `AutoCommands.java`; its registered implementation uses `CircleFacingTagCommand.atFixedStart(drivetrain, 10)`.
- Clear the whole positioning move and orbit, including robot footprint and a safety margin. The orbit is 5 ft in diameter; the reference centre is 1.75 m in front of the layout's tag 10. It may position for up to 4 s, then orbit for 17.6419 s, ramping to 1 m/s. Driver Station timing may truncate it: record the actual `CircleFacingTag/Phase` and enabled window, not the intended duration.
- Operator enables, watches the robot, and remains ready to disable. **This is not an unattended cleanup test.**
- Run three times with unchanged settings and comparable starts; save the log/window for each run immediately through LogBench. A single log may contain multiple runs; record each window explicitly. Do not confuse the positioning phase with the circle when comparing repeats.
- Compare both cameras' raw pose consistency, result and accepted-pose gaps, latency and repeatability during the same motion, plus shared processor health. Separate raw camera estimates, filtering/acceptance and fused robot pose.

Value: a moving baseline of the actual paired deployment and evidence of obvious motion-related failures. It cannot prove absolute trajectory accuracy, maximum range, or isolate sensor quality from optics/settings/mounting. Neither fused pose nor the other camera is independent ground truth.

## Run Card 2 with exprunner

From `tools/exprunner`, with the robot disabled and LogBench running, check the
[paired-circle plan](paired-circle/runs.toml).

```sh
python -m exprunner doctor ../../docs/experiments/vision/paired-circle/runs.toml
```

Verify both camera nicknames, reported modes and calibrations on RightPi. If the runner cannot
identify a video device, follow the [mapping instructions](../../../tools/exprunner/README.md#observing-cameras).
Only after the checks above pass, start the session.

```sh
python -m exprunner run ../../docs/experiments/vision/paired-circle/runs.toml
```

The runner watches operator enable/disable, captures settings and fetches logs for R1–R3. It leaves
both cameras unchanged. Review each window and any drift warnings in the attempt manifest.
The [pose-solver plan](pose-solver-comparison/runs.toml) uses the same rig and changes robot switches.
The crossover and range plans still deliberately vary resolution on the older rig.

Use LogBench for inspection. A combined paired report and automated settings shortlist remain future work.
Validate the mapping on hardware and record build, log identity and the actual circle phase before comparing runs.

### Offline verification

The runner suite passed 89 tests, including shared-Pi mode matching, calibration failures, ambiguous
devices, per-camera restoration, switch-only runs and local NetworkTables integration. The Java bench
bundle test skipped because javac was unavailable. All five vision plans passed `exprunner check`.
The pose-solver analyzer self-test passed with synthetic device mappings. Live device names,
calibrations, capture windows and robot behavior still need verification on the robot.
