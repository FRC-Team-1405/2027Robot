# Motor simulation integration — 2026-12-08

## Published state

PR [#10](https://github.com/FRC-Team-1405/2027Robot/pull/10) is merged into
`main` at `ba269ee9cd16ab719f9fba2708a3fc5a8246d21a`. Despite GitHub reporting
CONFLICTING beforehand, a fresh local three-way merge was clean, including the
renamed documentation. No manual conflict resolution or force push was used.
The helper API and migration guide are in [motor-simulation.md](motor-simulation.md).

The user requested propagation to branches created from main in the past two
weeks (2026-11-24 through 2026-12-08). GitHub CreateEvents directly confirm recent
creation of Fraziers_Intake, wesleysbranch, feature/odometry-imu and beta.
feature/vision-priorities-2027 and whatever_you_want_smth_abt_its_your_intake were
included conservatively from their recent unique history; their precise branch
creation times were not available in the returned events. The latter starts
from an older main ancestor despite its recent first unique commit. The older
akit-swerve-approach-b-partial-replay branch was left unchanged.

Main's integration commit was merged into all six branches, preserving every
original tip as an ancestor. Fresh fetch and exact remote SHA reads verified:

- `Fraziers_Intake`: `6145c869b94b966ccb6b0b3de6b2aa2a0743f221`
- `wesleysbranch`: `16a57af4536ed2a5aaa635f2909bb653ac02b7d6`
- `beta`: `343025a4f9e1f0f5fb045d038f68fa987a958825`
- `whatever_you_want_smth_abt_its_your_intake`: `cb9066afb39da4bd0f8047d580bf9165b8091410`
- `feature/vision-priorities-2027`: `5539f07427b1f427f8d35961da2718c547a297f7`
- `feature/odometry-imu`: `1f4398bf8334e04d52989ad8d8f7bbbefd7c002e`

## Verification and limitations

- Main's combined tree passed `bash ./gradlew build --console=plain` on Linux
  aarch64, Temurin JDK 17.0.21.1: 51 tests, zero failures/errors/skips, including
  12 motor/display tests against real HAL/CTRE natives. The initial foreground
  invocation timed out during setup; its complete retry passed.
- `beta`, `whatever_you_want_smth_abt_its_your_intake`,
  `feature/vision-priorities-2027`, and `feature/odometry-imu` passed
  `bash ./gradlew compileJava compileTestJava --console=plain` after merging.
  This is source compilation, not certification of each full test suite.
- Fraziers_Intake already fails compilation in FrazierNewIntake.java (lines 4,
  6 and 7). wesleysbranch already fails at wesleynewintake.java line 9.
  Actual baseline compile runs reproduced identical diagnostics before the
  merge; those source files were unchanged. Neither branch is build-green.
- An earlier odometry combined-tree full build reported a motor temporary-load
  assertion failure and a PoseSolverComparisonTest UnsatisfiedLinkError:
  photontargetingJNI is not supplied for this ARM host by the current vendordep.
  A later full build hung in native tests and timed out after 900 seconds.
  Neither attempt is a pass, and baseline full-suite equivalence was not
  established. Final branch compilation succeeded, but full odometry/vision
  runtime validation remains outstanding on a supported native host.
- No GUI validation, hardware deployment or motor operation was performed.

## Student update

Students already on an updated branch can run `git pull --ff-only` if their
local branch has no divergent commits. With local commits, fetch and merge the
matching `origin/<branch>` normally instead of resetting or force-pulling.
Import `frc.robot.sim.motor.TalonFXMotorSim` and optionally
`MotorSimulationDisplay`; follow the ownership and timestep contract in the
API guide. Availability does not automatically wire the helper into a student's
subsystem or replace the existing subsystem IO simulation.
