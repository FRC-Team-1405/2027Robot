# Paired-camera testing baseline

Use `main` for robot tests. Start with the [stationary tag 10 check](experiments/vision/quick-paired-camera-checks.md#stationary-tag-10-check).
The snapshot below records the branch tips reviewed against the previous main at `a88f10a`.
A branch with later commits needs a fresh review. No source branches were renamed or deleted.

| Branch | Reviewed tip | Status for testing |
|---|---|---|
| `docs/quick-robot-experiments` | `107879d` | Integrated. Use main for the additional roll and image-size fixes. |
| `feature/vision-priorities-2027` | `5539f07` | Integrated through the quick-experiments branch, including the paired-camera calibration. |
| `feature/odometry-imu` | `1f4398b` | Integrated. IMU logging, slip-aware vision trust and shadow drive options default off. |
| `feature/consolidate-motor-sim` | `4487577` | Already in main. |
| `akit-swerve-approach-b-partial-replay` | `2a7c506` | Shelved. A trial merge conflicts in RobotContainer. Review the change to drive-state reads and command timing separately from camera testing. See [replay research](logging/akit-swerve-integration.md). |
| `beta` | `343025a` | Shelved. Its only unique content is a student-authored repository link in two documents. |

Student work stays separate on `Fraziers_Intake`, `HevricksDoesntKnowHowToMakeAnIntake`,
`Intake.L`, `wesleysbranch` and `whatever_you_want_smth_abt_its_your_intake`.

## What changed for vision

The paired rig replaced the old wide, angled mounts in `89eb052`. That commit passed degree values
directly into a radians constructor. No later correction appeared in the reviewed branch histories.
Main now converts 180° and +90° explicitly, preserving the paired offsets. The +90° sign follows
the operator's provisional RightCam result. The pixel-offset weighting also recognizes 1600 × 1304.
The rig uses the `2027-paired` profile. The two-board profile remains available for the older plans.

## Offline results

- Gradle build on Temurin 17 passed all 61 tests, including the camera axes and shadow odometry.
  The noise-free PhotonVision simulation saw only tag 10. Both cameras recovered the robot position
  within 5 cm in 3D and heading within 2°. Rendering and estimation use the same assumed mounts.
  The test cannot verify the physical mounting, optical calibration or live image rotation.
- Experiment runner passed all 90 tests with the WPILib jars and JDK available.
- LogBench passed 38 tests across odometry, compare and compare export.
- Hardware deployment and live camera agreement remain unverified.
