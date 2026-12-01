# Odometry: where the robot thinks it is

Start here. This page covers what we know about odometry, what is built, how to read it in a log, and how to add to
it. The deep research (physics, hardware, sources) is in [imu-odometry-research.md](imu-odometry-research.md).
The experiments are [imu-vs-wheels](../experiments/drivetrain/imu-vs-wheels/README.md) (thresholds, cost) and the
[odometry shootout](../experiments/drivetrain/odometry-shootout/README.md) (which source to drive on).

## In plain words

The robot finds its position three ways:

- **Cameras reading AprilTags:** accurate, but a little late and sometimes blind.
- **Counting wheel turns:** always there, but fooled whenever a wheel slips.
- **The gyro and accelerometer in the Pigeon:** the gyro is excellent at *which way we face*. The accelerometer is
  only good at noticing *jolts*. Turning it into position makes small errors snowball within seconds.

Today the cameras decide position, the gyro decides heading, and the wheels bridge the gaps between camera frames.
That's the right split. The improvement is to notice when the wheels are lying (slips, hits, pushes) and lean on
the cameras harder at those moments. The accelerometer can bridge the short gaps between frames almost as well as
the wheels, but it falls behind quickly over longer blind spells. Whether it is ever *better* on our robot is what
the shootout measures.

## Review: what this branch adds (2026-11-29)

Everything is off by default. Turning the logging on changes nothing the robot does; only the
`SLIP_AWARE_VISION_TRUST` and `DRIVE_ON_*` switches change behaviour, and `DRIVE_ON_*` only in the shootout auto.

| Layer | What | Where | Verified |
|---|---|---|---|
| Robot, fix | Clockwise turns now down-weight vision like counter-clockwise ones (`Math.abs`), no switch | `Vision.gaugeWeight` | builds; not run on the robot |
| Robot, fix | Log `Drivetrain/Speeds/vyMetersPerSecond` (old logs can't rebuild sideways motion without it) | `CommandSwerveDrivetrain.periodic` | builds |
| Robot, logging | Pigeon beside the wheels, wheels-only pose, slip signals | `OdometryMonitor`, `OdometrySensorsIO*` | builds; not run |
| Robot, logic | Slip detector: IMU vs wheels, gyro vs wheels, four modules vs one rigid body | `SlipDetector` | unit tests |
| Robot, logic | Five shadow estimators plus blackout copies | `ShadowEstimator`, `ShadowOdometry` | unit tests on a simulated robot |
| Robot, behaviour | Trust vision more for 0.5 s after a slip (σxy × 0.33) | `RobotContainer.correctOdometry`, switch `SLIP_AWARE_VISION_TRUST` | builds; needs the shootout |
| Robot, test auto | `OdometryShootout`: course of stops in front of tag 10, driven on the pose a `DRIVE_ON_*` switch picks | `OdometryShootoutCommand` | builds; **never driven: watch the first run** |
| Analysis | Interval test, blackout drift, slip summary (stdlib; one implementation) | `tools/logbench/server/core/odometry.py` | pytest on synthetic logs |
| LogBench | **Odometry** player (`?spec=odometry`): field with every estimate, slip, innovation, drift. Compare metrics `slip_*`, `odo_*` | `server/specs/odometry.py`, `server/core/odometry_metrics.py` | pytest; front end unchanged |
| Experiments | Shootout run plan and analysis; imu-vs-wheels analysis now also runs the shared odometry analysis | `docs/experiments/drivetrain/odometry-shootout/`, `.../imu-vs-wheels/analyze.py` | `exprunner check`, selftests |

**Not done / not verified:**

- Nothing has run in simulation (`simulateJava`) or on the robot.
- The slip thresholds and the Pigeon mount yaw are first guesses (`TODO(2027)`). The imu-vs-wheels S runs set them;
  run that experiment before the shootout.
- The run cost of the shadows hasn't been measured. It should be small: ten 2-D filters and about 30 logged values
  per loop. Timing is under `Timing/OdometryMonitor`, and imu-vs-wheels L0a–L1b measure it.
- Nothing is committed.

## Right and wrong uses of each sensor

| Sensor | Good for | Poor for | Why |
|---|---|---|---|
| **Cameras (AprilTags)** | Absolute position, whenever a tag is within ~4 m. Slowly correcting heading drift | The instant "now" (frames are 20–60 ms old). Anything while no tag is in view. Heading (noisy per frame) | Each frame is an independent fix, so errors don't build up. But frames come late and stop when tags leave view |
| **Wheels** | Motion between frames. Velocity for aiming and for the vision jump filter | Long blind spells (error grows ~1–3% of distance, ~10% today until the wheel radius is fixed). Slips, hits, pushes | They measure the carpet under the wheels, which is the robot's motion until a wheel loses grip |
| **Gyro (Pigeon yaw)** | Heading, all the time. True turn rate, even when the wheels scrub | Nothing in an FRC match. Drift is ~1–2° per match, and vision pulls it back | Rotation is measured directly; only a slow bias builds up |
| **Accelerometer (Pigeon)** | Noticing slips, hits and pushes (it disagrees with the wheels). Carrying velocity through a slip for a fraction of a second. Tilt | Position on its own beyond ~0.5 s. A replacement for the wheels | Position is acceleration integrated twice: a bias of 0.017 g (1° of tilt) is 34 cm after 2 s |
| **Tilt (from the Pigeon)** | A flag in the log to explain odd vision | A vision gate, for now | 2026 autos crossed the bump facing a tag and worked; precise work happens on flat ground |

## Lessons that apply across the code base

These came out of this work. They are true for any subsystem that uses the pose, not just odometry.

1. **Trust per sample is not trust per second.** WPILib/CTRE close a fixed share of the gap per vision sample
   (σodo/(σodo+σvision)). More cameras or higher frame rates mean more trust in vision, with no setting changed.
   Whenever the camera package or a frame rate changes, re-check the σ tables (research P6).
2. **Use magnitudes for speed-keyed tables.** `LerpTable` clamps below its first key, so a signed input silently
   reads as the first entry. That is how clockwise turns lost their down-weighting. Any table keyed on a speed or
   rate should be given `Math.abs(...)`.
3. **Log the raw inputs, then compute.** `OdometrySensors/*` (and `Odometry/Shadow/Vision`, `WheelTrack`,
   `ImuAccelField`) hold everything the analysis needs. New prediction ideas can then be tried offline in
   `core/odometry.py` on any old log, with no robot time. Keep that boundary for every new estimator or detector.
4. **Compare estimators with the same data, not in separate runs.** Shadow estimators see the identical vision,
   wheel and IMU stream, so the differences between them are the estimators and nothing else. Separate runs are
   still needed for closed-loop effects (the shootout), but the open-loop answer comes free with every run.
5. **"Truth" is good vision while the robot holds still.** With the robot stationary, the median of many raw
   camera estimates is the best position reference we have without a motion-capture system. The shootout's stop
   error and the interval test both build on this. Use it for other accuracy questions (shooting position,
   alignment).
6. **A pose that has lost its source must not steer the robot.** `drivePose()` falls back to the fused pose when
   a shadow's last vision is older than 0.5 s, and the shootout aborts if they disagree by 0.75 m. Anything new that
   drives on an alternative pose needs the same two guards.
7. **Velocity: wheels unless they're slipping.** For shooting on the move and the vision velocity filter, wheel
   velocity is the right source except during `Odometry/Slip/Recent`. There, the IMU-carried velocity
   (`HYBRID`) is the better guess. When shoot-on-the-move is built, read the slip flag.

## Reading a log

Record with `IMU_ODOMETRY_LOGGING` on. Then:

- **LogBench → Odometry player** (`?spec=odometry`): the field with the fused pose, wheels-only, and each shadow;
  the slip signals; each shadow's innovation; blackout drift.
- **LogBench → Compare:** `slip_time_pct`, `slip_events_per_min`, `odo_*_err_0_5s_cm` (interval test),
  `odo_wheels_helped_0_5s_pct`, `odo_wheels_wrong_dir_0_5s_pct`, `odo_drift_1s_*_cm`.
- **Script:** `python docs/experiments/drivetrain/odometry-shootout/analyze.py --log LOG.wpilog`.

### The interval test: "were the wheels right between two good readings?"

This is the dashboard question from the review. Take every pair of good vision readings (σ ≤ 0.15 m, about 2 m
from a tag or closer) 0.1, 0.25, 0.5 or 1 s apart. From the first reading, each motion source predicts the second:

- **hold:** do nothing.
- **wheels:** the wheel track.
- **imu_from_wheels:** IMU acceleration, starting from the wheel velocity.
- **imu_from_filter:** IMU acceleration, starting from the vision+IMU filter's velocity; no wheels at all.
- **constant_velocity:** the velocity from the readings before.

For each source and interval, the test reports:

- The median and p90 error, in cm.
- **helped**: the share of pairs where the source beat doing nothing.
- **hurt**: the share where it was more than 5 cm worse.
- **wrong direction**: the share of pairs (robot moved more than 10 cm) where the source pointed more than 45° away
  from where vision says the robot went.

The floor is vision's own noise: about 3 cm between two readings.

### Logged keys (OdometryMonitor)

| Key | Meaning |
|---|---|
| `OdometrySensors/*` | Raw inputs (Pigeon acceleration, gravity, yaw rate, tilt; wheel speeds, module positions and states). The replay boundary |
| `Odometry/ImuAccelX/Y`, `WheelAccelX/Y`, `AccelResidual` | Robot-frame acceleration from each source and the size of their difference (m/s²) |
| `Odometry/YawRateResidualDegPerSec` | Gyro turn rate minus the wheels' |
| `Odometry/ModuleResidualMps` | RMS of the four modules' velocities against the best rigid-body fit |
| `Odometry/Slip/Active`, `Recent`, `Reasons`, `Events` | SlipDetector. Reasons: 1 accel, 2 yaw, 4 modules |
| `Odometry/TiltDeg` | Pitch/roll magnitude |
| `Odometry/WheelOnlyPose`, `FusedMinusWheelOnly*` | Wheels + gyro alone since enable, and how far vision has pulled the pose from it |
| `Odometry/Shadow/<MODEL>/Pose` | Each shadow's pose (`WHEELS`, `VISION_HOLD`, `VISION_CV`, `VISION_IMU`, `HYBRID`) |
| `Odometry/Shadow/<MODEL>/Events`, `.../Gapped/<MODEL>/Events` | Per correction: [innovation m, gap since last correction s, vision σ m] |
| `Odometry/Shadow/Vision` | Every vision sample the shadows saw: [capture t, x, y, σ] |
| `Odometry/Shadow/WheelTrack`, `WheelVelField`, `ImuAccelField`, `VISION_IMU/Velocity`, `Heading`, `ImuStill`, `ImuBias`, `GappedVisionOpen` | Field-frame inputs for the offline interval test, and the shadows' internal state |
| `Odometry/DrivePoseSource`, `Shootout/*` | What the shootout drove on, its phase, corner, target, and abort |

## Adding to it

- **A new way to bridge frames:**
  1. Add a value to `ShadowEstimator.Model`.
  2. Add its `predict` case (and its gain in `correct`, if it isn't a fixed-gain or Kalman type).
  3. Add it to `MODELS`/`MODEL_LABELS`/`COLORS` in `core/odometry.py` and `specs/odometry.py`.

  It then gets a blackout copy, logging, a field trail, metrics and a place in the shootout analysis automatically.
  If it can be computed from the logged inputs, prototype it first as a source in `core/odometry.interval_test` and
  try it on existing logs.
- **A new slip sign:** add it to `SlipDetector.update` with its own reason bit; `slip_summary` counts reasons by bit.
- **A new experiment:** copy `docs/experiments/drivetrain/odometry-shootout/` and call `core.odometry.analyze` for
  the open-loop numbers.

## Known limitations

- The Pigeon's acceleration is published at 100 Hz but read once per 20 ms loop. Half the samples are skipped, and
  vibration can alias. If the IMU looks promising, read it with a timestamped queue (Phoenix's odometry thread) instead.
- `VISION_IMU` learns its bias, and resets its velocity, while the IMU looks still. A perfectly steady cruise could
  be mistaken for standing still. `Odometry/Shadow/ImuStill` shows when that happened.
- Shadows share one heading (gyro plus a slow vision offset). They compare position only.
- The wheels-only pose re-seeds from the CTRE pose at enable, which is not replayable. The shadows are fully
  replayable.
