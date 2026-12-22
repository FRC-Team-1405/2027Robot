---
id: DRV-odometry-shootout
title: Odometry shootout — drive on wheels+vision, vision only, vision+IMU, or the slip-aware hybrid; which gets the robot to the right spot?
area: drivetrain
date: 2026-11-29
status: planned               # planned | running | analyzed | decided
decision: pending
robot_code: feature/vision-priorities-2027 @ (fill in from RealMetadata/GitSHA before the first run)
logs: logs/<date>/ (gitignored); each run's log is named in the attempt's manifest.json
analysis: analyze.py --attempt <date> → attempts/<date>/results.json
raw_notes: notes/<date>/notes.md
---

# Odometry shootout

## In short

Should the robot drop wheel odometry once it has four cameras, carry the pose between camera frames with the IMU
instead, or keep the wheels and use the IMU only to catch slips? This experiment answers that in two ways at once:

- **Closed loop:** the `OdometryShootout` auto drives a course of stops in front of tag 10 on one pose source per run.
  At each stop it holds still, and the cameras measure how far from the target corner it actually stopped.
- **Open loop:** every run also runs all five ways of estimating the pose side by side ("shadows"). Copies of them
  are starved of vision on a schedule, so every run also says how far each one drifts during a camera blackout.

**Not run yet.** The code builds and passes its tests, including a simulated robot (wheels 5% long, IMU with bias).
In that simulation, over a 1 s blackout at 2 m/s, the wheels drifted 9 cm, vision+IMU 12 cm and vision alone
1.96 m. Over 2 s it was wheels 16 cm, vision+IMU 33 cm.

## What we're testing

1. **Which pose source stops the robot closest to where it was sent?** Stop error per source, gentle lap and hard
   lap *(F, V, I, H runs)*.
2. **Is "vision only" safe to drive on?** Does it overshoot or fall back? `Shootout/Aborted`,
   `Odometry/DrivePoseSource` "stale" *(V runs)*.
3. **Between two good vision readings, did the wheels say the robot went where it went?** The interval test, and how
   often the wheels helped, hurt or pointed the wrong way *(every run)*.
4. **How far does each source drift in a camera blackout of 0.25, 0.5, 1 and 2 s?** Blackout copies *(every run)*.
5. **Does slip-aware vision trust help?** Stop error on the hard lap, SA0 vs SA1 *(SA runs)*.
6. **Does the slip detector fire on the hard lap's starts and stops and stay quiet on the gentle lap?** *(every run)*

A source **wins** if its median stop error on the hard lap is lower than the fused pose's by more than the
difference between F1 and F2 (the run-to-run noise), and it never aborts.
Slip-aware trust **passes** if hard-lap stop error with it on (SA1a, SA1b) is below both off runs (SA0a, SA0b), and
gentle-lap error doesn't get worse.

### Words used here

- **Pose source:** what the auto drives on. The fused pose is today's robot (wheels + gyro + vision, CTRE's
  estimator). The others are shadows chosen with a `DRIVE_ON_*` switch.
- **Shadow:** an alternative estimate computed from the same inputs, logged but not used (`ShadowEstimator`).
  `WHEELS` should match the fused pose; it checks the shadows are built right.
- **Blackout copy ("gapped"):** a second copy of each shadow, fed vision only on a schedule (1.5 s on, then 0.25,
  0.5, 1 or 2 s off).
- **Stop error:** where the cameras put the robot while it holds still at a corner (median of all raw camera
  estimates in that second), compared with the corner it was sent to.

## The runs

Camera setting A (competition). Every run: `IMU_ODOMETRY_LOGGING` on. The auto is `OdometryShootout`: start
2.5 m in front of tag 10, five corners at up to 3.5 m out and ±1.2 m to the side, first at 1.5 m/s and 2 m/s², then
at 3 m/s and 6 m/s².

| Run | Drives on | Slip-aware trust | Status |
|---|---|---|---|
| F1, F2 | fused (today) | off | to do |
| V1, V2 | vision only | off | to do |
| I1, I2 | vision + IMU | off | to do |
| H1, H2 | wheels, IMU during slip | off | to do |
| SA0a, SA0b | fused | off | to do |
| SA1a, SA1b | fused | on | to do |

## Results

Not run yet.

## Next experiment

- If vision + IMU or vision only wins: make it a real estimator (not a shadow), first behind a switch for the whole
  robot, and try again with the 2027 four-camera package.
- If the fused pose wins: keep it. Keep slip-aware trust if it passes. Re-tune the σ tables for the 2027 sample
  rate (P6 in the research).

## Reproduce

```
cd tools/exprunner && python -m exprunner run ../../docs/experiments/drivetrain/odometry-shootout/runs.toml
python docs/experiments/drivetrain/odometry-shootout/analyze.py --attempt <date>
python docs/experiments/drivetrain/odometry-shootout/analyze.py selftest
```

Any log with `IMU_ODOMETRY_LOGGING` on can be explored in LogBench's **Odometry** player (`?spec=odometry`); its
Compare page has the odometry metrics (`odo_*`, `slip_*`).

## Background

How the shadows and the slip detector work, and what each logged key means: [docs/odometry/README.md](../../../odometry/README.md).
Why an IMU can't carry position for long: [imu-odometry-research.md](../../../odometry/imu-odometry-research.md).
