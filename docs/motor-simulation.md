# Canonical motor simulation

## Scope and ownership

`frc.robot.sim.motor` is optional reusable infrastructure, not a change to the
competition robot's simulation architecture. Existing subsystem `*IOSim` classes,
Robot/RobotContainer wiring, swerve, scripted-match logic, replay, vendordeps and
deployment configuration are unchanged. Do not attach this adapter to a motor
already advanced by another physics simulation. There is no global registry,
implicit clock, automatic Driver Station enable, or application enable feed.

The caller creates, configures, commands and closes the `TalonFX`. The adapter
never closes or changes configuration on that device. Construction is rejected
outside simulation **before** `getSimState()` is accessed. Use one update owner
per motor and call the helper/display from one thread.

## API contract

```java
TalonFXMotorSim.builder(TalonFX motor)
    .withMomentOfInertia(double kgMetersSquared)
    .withGearRatio(double motorRotationsPerMechanismRotation)
    .withMotorCount(int count)
    .build();

void update(double seconds);
double getMechanismPositionRotations();
double getMechanismVelocityRps();
void temporaryLoad(double voltageScale, int ticks);

new MotorSimulationDisplay(String name);
void update(double mechanismPositionRotations, double mechanismVelocityRps);
void close();
```

The first block is a signature summary, not a copy-paste program.

- The plant is a **Kraken X60 FOC** gearbox, using WPILib's
  `DCMotor.getKrakenX60Foc(count)` and `LinearSystemId.createDCMotorSystem`.
  This is not a configurable model of every motor compatible with a TalonFX.
- Defaults: mechanism inertia **0.001 kg m²**, gear ratio **1**, motor count **1**.
  The mechanism-shaft inertia is not rotor inertia. A reduction of 5 means five
  motor rotations per mechanism rotation, and is passed to WPILib as 5.
- Builder values are copied into each built model. `build()` requires finite
  positive inertia and gear ratio, and positive integer motor count. A null motor
  is rejected. The count represents mechanically coupled, identically driven
  motors; this adapter only writes the supplied device's rotor sensors.
- `update(seconds)` requires finite positive elapsed seconds; invalid calls leave
  physics and temporary-load duration unchanged. A conventional caller uses 0.020.
  The helper reads the real simulated device's motor voltage and writes raw rotor
  position and velocity as **mechanism state × gear ratio**. Talon sensor ratios
  are separate controller configuration and must not be applied a second time.
- The supply follows `RobotController.getBatteryVoltage()`; the helper does not
  write the robot battery or implement battery sag. Another owner may use
  WPILib `BatterySim` if the overall simulation needs a battery model.
- `temporaryLoad(scale, ticks)` replaces the active attenuation for the next
  `ticks` successful updates, then returns to unscaled voltage. Scale must be
  finite in **[0, 1]** and ticks nonnegative. Zero ticks cancels; zero scale
  removes drive voltage, not existing kinetic energy. Invalid calls do not
  replace an active load. This is a disturbance hook, **not physical load torque**.

## Display contract

`MotorSimulationDisplay` keeps the SJC-style rotating octagon, cyan midline and
velocity bar. It accepts **mechanism/output** values, never raw rotor signals.
The name must be nonnull and nonblank; use a distinct stable name for each display.

Publication under `SmartDashboard/<name>`:

| Entry | Meaning |
|---|---|
| `.type` | `Mechanism2d` |
| `position/arm/angle` | mechanism rotations × 360 degrees |
| `position/arm/side1/.../side8` | octagonal outline ligaments |
| `velocity/bar/length` | absolute mechanism rps / 120 |
| `velocity/bar/angle` | +90 for nonnegative velocity, -90 for reverse |
| `PositionRotations` | named unwrapped mechanism position |
| `VelocityRps` | named signed mechanism speed |

Inputs must be finite. `close()` releases the mechanism/ligament publishers and
sendable registration; it is idempotent. Updates after close are rejected. The
last numeric dashboard samples may remain available. The display does not own a
motor, physics model, or NetworkTables instance. Large velocities may extend the
bar outside the one-unit canvas; the numeric speed remains unscaled.

## Removed families and migration

A source-wide caller scan found no consumers outside the following nine files;
the full project still compiles and tests after their removal:

- `sim/{PhysicsSim,TalonFXSimProfile,SimProfiles}.java`
- `sim/sjc/{PhysicsSim_SJC,TalonFXSimProfile_SJC,MotorSim_Mech_SJC}.java`
- `lib/MotorSim/{PhysicsSim,TalonFXSimProfile,MotorSim_Mech}.java`

Paths above are relative to `src/main/java/frc/robot/`.

For an independent consumer, replace a singleton registration/run pair with one
owned `TalonFXMotorSim` instance and an explicit timestep. Replace the misleading
`withRotorInertia` concept with **mechanism** `withMomentOfInertia`; recalculate
values if they really were measured at the rotor rather than merely mislabeled.
Feed the display with the canonical mechanism getters. No compatibility wrappers
or unused shooter/indexer configuration registry remain.

The old gravity/viscous voltage-offset approximation is intentionally **removed**,
not preserved as an advanced option. Its viscous sign could add energy, its 2 mΩ
lead resistance was incorrectly used like winding resistance, and some copies
omitted gearing at rotor feedback. The canonical plant uses WPILib's validated
DC motor/back-EMF model without custom gravity or mechanical friction. Tests
verify dissipative zero-drive behavior in both directions. For an actual gravity
arm or elevator, use the appropriate validated mechanism simulator rather than
reintroducing this approximation or treating voltage attenuation as torque.
Simulation alone does not establish safe hardware PID/current-limit tuning.

## Verification

Dependencies remain GradleRIO/WPILib **2026.2.1**, Phoenix **26.3.0**, and JDK 17.
On a supported desktop/native host with those dependencies available:

```sh
./gradlew clean build --console=plain
./gradlew test --rerun-tasks --console=plain
./gradlew test --tests 'frc.robot.sim.motor.*' --rerun-tasks --console=plain
SIM_HEADLESS=1 timeout 300 ./gradlew simulateJava --console=plain
```

The real Linux aarch64 native suite passes **49 tests**, including **12 canonical
helper/display tests** (10 physics/contract tests and 2 display tests), with zero
failures, errors or skips. The pre-change build passed its 37 existing tests.
Feature slices were exercised as compiling behavioral RED → GREEN cycles for
drive, gearing/configuration, validation, simulation guard, temporary load,
load validation, display publication/lifecycle, and battery supply. Additional
characterizations cover passive damping, replacement/cancellation, defaults and
builder snapshots.

Motor tests initialize real HAL and CTRE natives, use a real TalonFX and test-only
DriverStationSim enable/feed. The fixture disables current limits **in tests**
so the isolated plant comparisons are not conflated with asynchronous firmware
limiting. Timing tolerances account for Phoenix's background voltage updates.
Display tests inspect actual NetworkTables publication, not mocks or GUI images.

The full headless robot reaches `Robot program startup complete`; the continuous
process is intentionally terminated by timeout (exit 124), not reported as a
naturally terminating pass. The first shorter timeout stopped during jar assembly
and was not counted as startup verification. The existing robot emits stale-CAN
and loop-overrun warnings on this host. Compilation retains three existing
PhotonPoseEstimator removal warnings in `subsystems/vision/Camera.java`.
No GUI visual check, runtime hardware test, deployment, replay execution, commit
or push is implied by these checks.

## Intake branch integration verification

Merged `feature/consolidate-motor-sim` at `4487577` into
`HevricksDoesntKnowHowToMakeAnIntake` from its original tip `52b8b6b`.
The normal three-way merge completed without conflicts, preserving the intake
branch history. No changes were made to `RobotContainer.java` or `Suffering.java`.

Verification on Linux aarch64 with a portable Temurin JDK 17:

- The initial `bash ./gradlew build --console=plain` exceeded the tool timeout
  after dependency setup and reporting a compilation error; it is not a pass.
- `bash ./gradlew compileJava --offline --console=plain` completed with exit 1:
  `RobotContainer.java:268` calls `SufferingSquared.unfoldd(600, 30)`, while
  `Suffering.unfoldd` requires `(int speed, int beforePos, int afterPos)`.
  Both the call and signature already exist at the original branch tip.
- This pre-existing compilation blocker prevents the full test suite and robot
  startup verification. The earlier helper-test results above are historical,
  not a test pass for this combined branch. No hardware deployment or GUI check
  was performed. The intake implementation was deliberately left unchanged.

## Primary implementation references

- WPILib `LinearSystemId` source: https://github.wpilib.org/allwpilib/docs/release/java/src-html/edu/wpi/first/math/system/plant/LinearSystemId.html
- WPILib `DCMotorSim`: https://github.wpilib.org/allwpilib/docs/release/java/edu/wpi/first/wpilibj/simulation/DCMotorSim.html
- CTRE simulation contract and rotor-gearing example: https://v6.docs.ctr-electronics.com/en/stable/docs/api-reference/simulation/simulation-intro.html

The WPILib plant matrices use motor-side constants with gearing and mechanism
inertia; CTRE's example explicitly multiplies mechanism position/velocity by the
reduction before writing raw rotor feedback. The compiled/tested dependency
versions above, not a moving documentation version, define compatibility here.
