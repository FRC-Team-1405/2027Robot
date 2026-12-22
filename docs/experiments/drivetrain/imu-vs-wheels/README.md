---
id: DRV-imu-vs-wheels
title: What does the Pigeon's accelerometer and gyro add to odometry? (slip, hits, pushes, tilt; and the cost of logging it)
area: drivetrain
date: 2026-11-29
status: planned               # planned | running | analyzed | decided
decision: pending
robot_code: feature/vision-priorities-2027 @ (fill in from RealMetadata/GitSHA before the first run)
logs: logs/<date>/ (gitignored); each run's log is named in the attempt's manifest.json
analysis: analyze.py → attempts/<date>/results.json; analyze.py theory → theory.json
raw_notes: notes/<date>/notes.md
---

# IMU vs wheels

## In short

An IMU can't replace wheel odometry: double-integrating acceleration drifts metres within seconds (the research
is in [imu-odometry-research.md](../../../odometry/imu-odometry-research.md)). It can tell us **when the wheels
are wrong**: slips, hits, pushes, tilt. This experiment logs the Pigeon beside the wheels while the robot does
exactly those things, measures what the logging costs, and sets the thresholds for the follow-ups (slip-aware
vision trust, tilt gate, gyro turn rate for vision weighting).

**Not run yet.** The logging (`OdometryMonitor`, switch `IMU_ODOMETRY_LOGGING`) builds. `analyze.py` passes its
self-test, and part A already ran on the 11-17 log (below).

## What we're testing

1. **What does the logging cost?** Loop time and `Timing/OdometryMonitor`, off vs on. *(L0a–L1b)*
2. **Which way is the Pigeon mounted?** Fit the rotation from its X/Y onto the wheels'. Put it in
   `OdometryMonitor.IMU_MOUNT_YAW_DEG`. *(S1)*
3. **Do the IMU and wheels agree when nothing goes wrong, and disagree clearly when something does?** The
   acceleration residual during clean dashes (S1) vs pushes and wall hits (S3); the yaw-rate residual during
   spins (S2). Gives the event thresholds.
4. **How far does vision pull the pose away from the wheels**, per metre driven, in normal and abusive driving?
   *(all S)*
5. **How much does the robot tilt** riding over a piece, compared with sitting still? *(S4)*
6. **How fast does the gyro heading drift** compared with vision heading? *(all S)*

The logging **passes** if loop time on vs off differs by less than the off/off gap and `Timing/OdometryMonitor`
p99 < 0.2 ms.
An event detector is **usable** if, at one threshold, it flags every push/hit in S3 and fires during less than
1% of the S1 clean-dash time.

### Words used here

- **Wheels-only pose** (`Odometry/WheelOnlyPose`): wheels + gyro, no vision, restarted from the fused pose at each
  enable.
- **Acceleration residual**: |IMU acceleration − wheel acceleration| in the robot frame, m/s².
- **Yaw-rate residual**: gyro turn rate − the wheels' turn rate, deg/s.

## The runs

Competition camera setting; vision on. L runs: the `CircleFacingTag_Tag10` auto. S runs: teleop, robot still for
3 s at the start and end.

| Run | What changes | What it checks | Status |
|---|---|---|---|
| L0a, L0b | logging off | cost reference | to do |
| L1a, L1b | logging on | cost | to do |
| S1 | hard dashes fwd/back, left/right | mount yaw, clean-driving residual, slip on hard starts | to do |
| S2 | full-rate spins, spin while circling | yaw-rate residual, lever arm, vision at high ω | to do |
| S3 | pushed by hand 1 m (tape-measured), driven into a wall | push/hit detection; wheels-only error vs tape | to do |
| S4 | over a game piece / 2 cm board ×4 | tilt above rest; vision while tilted | to do |

## Results

### Part A on an existing log (2026-11-29, 11-17 session, logging switch didn't exist)

Raw camera estimates vs the fused pose, enabled time, after the best time alignment
(`attempts/2026-11-29/results.json`):

| Speed | LeftCam median / p90 | RightCam median / p90 |
|---|---|---|
| < 0.25 m/s | 0.9 / 5.9 cm | 0.2 / 1.6 cm |
| 0.25–1 m/s | 3.9 / 5.7 cm | 1.0 / 3.7 cm |
| 1–2 m/s | 3.0 / 4.8 cm | 1.4 / 4.8 cm |

By turn rate (0–2 rad/s) it's the same picture: 1–4 cm, with no clear growth. **Below 2 m/s and 2 rad/s, motion
doesn't visibly degrade vision.** The best alignment lags were +10 ms (Left) and −10 ms (Right). That 20 ms gap
between cameras is worth a look in the crossover/latency work.

## Next experiment

The [odometry shootout](../odometry-shootout/README.md), with the slip thresholds and mount yaw from these runs put
into `SlipDetector` and `OdometryMonitor.IMU_MOUNT_YAW_DEG` first. The turn-rate `abs` fix (P3) is done. The tilt
gate (P4) is low priority. Every run here also gets the shared odometry analysis (interval test, blackout drift,
slip summary) in its results.

## Reproduce

```
python docs/experiments/drivetrain/imu-vs-wheels/analyze.py selftest
python docs/experiments/drivetrain/imu-vs-wheels/analyze.py theory
python docs/experiments/drivetrain/imu-vs-wheels/analyze.py log logs/11-17/akit_26-11-18_01-24-37.wpilog --attempt 2026-11-29
```
