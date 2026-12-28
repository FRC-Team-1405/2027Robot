package frc.robot.constants;

import org.littletonrobotics.junction.networktables.LoggedNetworkBoolean;

/**
 * Switches that can be flipped <b>while the robot code is running</b>, so an experiment can turn a change on and
 * off without a redeploy: the experiment runner ({@code python -m exprunner}, tools/exprunner) sets them from the
 * laptop, reads them back, and records the state with each run.
 *
 * <p>These are for changes <i>under validation</i>. A settled behavior belongs in {@link FeatureSwitches} as a
 * compile-time constant (the compiler removes the dead branch). A switch lives here only until its effect has been
 * measured; then delete it (and keep or drop the code behind it), and drop it from TODO.md.
 *
 * <p>How it works: each switch is an AdvantageKit {@link LoggedNetworkBoolean} at
 * {@code /Tuning/ExperimentSwitches/<NAME>}. The value is a NetworkTables entry the runner can write; AdvantageKit
 * records it in the log every loop ({@code NetworkInputs/Tuning/ExperimentSwitches/<NAME>}), so a log always says
 * which way a switch was while it ran, and replay uses the logged value. The value resets to {@code defaultValue}
 * whenever the robot code starts; the runner puts back what it found when the session ends.
 *
 * <p>To add one: add a field here with its default (the value to compete with, usually {@code false}), read it with
 * {@code .get()} where the change takes effect (cheap, but not in a hot inner loop: read it once per loop), mark
 * it VALIDATE-THEN-REMOVE in its comment, and give it a runs.toml in docs/experiments/ that toggles it.
 */
public final class ExperimentSwitches {
    private ExperimentSwitches() {}

    /** One runtime-flippable boolean. */
    public static final class Switch {
        private final LoggedNetworkBoolean value;

        Switch(String name, boolean defaultValue) {
            this.value = new LoggedNetworkBoolean("/Tuning/ExperimentSwitches/" + name, defaultValue);
        }

        public boolean get() {
            return value.get();
        }
    }

    /** VALIDATE-THEN-REMOVE. Log which process and which of our own threads uses the roboRIO's CPU once a second
     *  (RIO/SelfCpuPct, RIO/TopProcesses, RIO/SelfTopThreads). Needs FeatureSwitches.RIO_SYSTEM_STATS_LOGGING.
     *  true  = logged. false = not logged.
     *  Default false until its own cost is measured (slow-loop share and RIO/CpuPct with it on vs off).
     *  Experiment: docs/experiments/roborio/loop-overruns/runs.toml. */
    public static final Switch RIO_PROCESS_CPU_LOGGING = new Switch("RIO_PROCESS_CPU_LOGGING", false);

    /** VALIDATE-THEN-REMOVE. Log every PhotonVision pipeline result in full (targets, corners, per-tag poses,
     *  multi-tag result: PhotonLib's own packet bytes) as a vision input, so pose solvers can be compared in
     *  replay on real data (PoseSolverComparison, run with AKIT_LOG_PATH=... simulateJava).
     *  true  = logged (Vision/<cam>/RawResultBytes, RawResultByteLengths). false = not logged.
     *  Default false until its cost is measured: loop time (Timing/Vision/<cam>/ReadInputs) and log size per
     *  minute, on vs off. Experiment: docs/experiments/vision/pose-solver-comparison/runs.toml. */
    public static final Switch VISION_RAW_RESULT_LOGGING = new Switch("VISION_RAW_RESULT_LOGGING", false);

    /** VALIDATE-THEN-REMOVE. Single-tag fallback when PhotonVision has no multi-tag result.
     *  true  = PNP_DISTANCE_TRIG_SOLVE: the tag's distance and angle plus the robot's gyro heading (no
     *          ambiguity flips). false = LOWEST_AMBIGUITY (2026 behavior).
     *  Default false: the 2026 baseline. Decide from the replay comparison first, then confirm on the robot.
     *  Experiment: docs/experiments/vision/pose-solver-comparison/runs.toml. */
    public static final Switch VISION_TRIG_SOLVE_FALLBACK = new Switch("VISION_TRIG_SOLVE_FALLBACK", false);

    /** VALIDATE-THEN-REMOVE. Log the Pigeon's acceleration, gravity vector, yaw rate and tilt beside the wheels, plus
     *  a wheels-and-gyro-only pose (OdometryMonitor: OdometrySensors/..., Odometry/...). Logging only.
     *  true  = logged, and the Pigeon's acceleration/gravity/angular-velocity/pitch/roll signals raised to 100 Hz
     *          (10 Hz by default on CAN 2.0). false = not logged, rates put back.
     *  Also runs SlipDetector and the shadow estimators (ShadowOdometry), still logging only.
     *  Default false until its cost is measured: Timing/OdometryMonitor, loop time, CAN bus use.
     *  Research: docs/odometry/imu-odometry-research.md. Experiment: docs/experiments/drivetrain/imu-vs-wheels/runs.toml. */
    public static final Switch IMU_ODOMETRY_LOGGING = new Switch("IMU_ODOMETRY_LOGGING", false);

    /** VALIDATE-THEN-REMOVE. Trust vision more while the wheels are slipping (OdometryMonitor's SlipDetector: the
     *  IMU and wheels disagree, or the four modules disagree with each other).
     *  true  = for SlipDetector.HOLD_S after a slip, each vision sample's XY stddev is multiplied by
     *          RobotContainer.SLIP_VISION_STDDEV_SCALE, so it pulls the pose further. Turns OdometryMonitor on.
     *  false = vision trust ignores slip (2026 behavior).
     *  Default false until a slip-heavy run shows it helps (the HYBRID shadow previews it without this switch).
     *  Experiment: docs/experiments/drivetrain/odometry-shootout/runs.toml. */
    public static final Switch SLIP_AWARE_VISION_TRUST = new Switch("SLIP_AWARE_VISION_TRUST", false);

    /** VALIDATE-THEN-REMOVE. The OdometryShootout auto drives on a shadow pose instead of the fused one: vision
     *  alone, no wheel odometry (ShadowEstimator VISION_HOLD). Only that auto reads it; set at most one DRIVE_ON_*.
     *  Falls back to the fused pose whenever the shadow has had no vision for OdometryMonitor.DRIVE_ON_MAX_VISION_AGE_S.
     *  Experiment: docs/experiments/drivetrain/odometry-shootout/runs.toml. */
    public static final Switch DRIVE_ON_VISION_ONLY_POSE = new Switch("DRIVE_ON_VISION_ONLY_POSE", false);

    /** VALIDATE-THEN-REMOVE. Like DRIVE_ON_VISION_ONLY_POSE, with the IMU carrying the pose between camera frames
     *  instead of the wheels (ShadowEstimator VISION_IMU). */
    public static final Switch DRIVE_ON_VISION_IMU_POSE = new Switch("DRIVE_ON_VISION_IMU_POSE", false);

    /** VALIDATE-THEN-REMOVE. Like DRIVE_ON_VISION_ONLY_POSE, on wheels with the IMU taking over during a slip
     *  (ShadowEstimator HYBRID). */
    public static final Switch DRIVE_ON_HYBRID_POSE = new Switch("DRIVE_ON_HYBRID_POSE", false);

    /** VALIDATE-THEN-REMOVE. Watch every CAN device's frames and log who is talking (CanHealth: RealOutputs/CanHealth/...),
     *  for LogBench's CAN Bus page, which can turn this on from the laptop.
     *  true  = sampled on its own thread at 50 Hz, logged 5 times a second. Adds no CAN traffic. false = nothing runs.
     *  Default false until its cost is measured: loop time (Timing/CanHealth) and RIO/CpuPct, on vs off.
     *  Experiment: docs/experiments/roborio/can-health/runs.toml. */
    public static final Switch CAN_HEALTH_LOGGING = new Switch("CAN_HEALTH_LOGGING", false);
}
