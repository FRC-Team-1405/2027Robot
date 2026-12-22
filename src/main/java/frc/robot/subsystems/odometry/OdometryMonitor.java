package frc.robot.subsystems.odometry;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Supplier;

import org.littletonrobotics.junction.Logger;

import edu.wpi.first.math.geometry.Pose2d;
import edu.wpi.first.math.geometry.Rotation2d;
import edu.wpi.first.math.geometry.Translation2d;
import edu.wpi.first.math.geometry.Twist2d;
import edu.wpi.first.math.kinematics.ChassisSpeeds;
import edu.wpi.first.math.kinematics.SwerveDriveKinematics;
import edu.wpi.first.math.kinematics.SwerveDriveOdometry;
import edu.wpi.first.math.kinematics.SwerveModulePosition;
import edu.wpi.first.wpilibj.DriverStation;
import edu.wpi.first.wpilibj2.command.SubsystemBase;
import frc.robot.constants.ExperimentSwitches;
import frc.robot.subsystems.odometry.ShadowEstimator.Model;
import frc.robot.util.LoopTimings;

/**
 * Puts the IMU and the wheels side by side, detects wheel slip, and runs the shadow estimators. Research:
 * docs/odometry/imu-odometry-research.md; how to read what it logs: docs/odometry/README.md.
 *
 * <p>Runs while {@link ExperimentSwitches#IMU_ODOMETRY_LOGGING} is on, or any switch that needs it
 * (SLIP_AWARE_VISION_TRUST, DRIVE_ON_*). With only the logging switch on it changes nothing the robot does.
 *
 * <p>Each loop it logs the raw inputs ({@code OdometrySensors/...}, the replay boundary) and:
 * <ul>
 *   <li>{@code Odometry/ImuAccelX/Y}, {@code WheelAccelX/Y}, {@code AccelResidual}: acceleration in the robot frame
 *       from the Pigeon and from the wheels, and the size of their difference.</li>
 *   <li>{@code Odometry/YawRateResidualDegPerSec}, {@code Odometry/ModuleResidualMps}, {@code Odometry/TiltDeg}.</li>
 *   <li>{@code Odometry/Slip/Active}, {@code Recent}, {@code Reasons} (1 accel, 2 yaw, 4 modules), {@code Events}:
 *       {@link SlipDetector}.</li>
 *   <li>{@code Odometry/WheelOnlyPose} and {@code FusedMinusWheelOnly*}: wheels + gyro alone since the last enable.</li>
 *   <li>{@code Odometry/Shadow/<MODEL>/Pose}, {@code .../Events} and {@code Odometry/Shadow/Gapped/<MODEL>/Events}:
 *       {@link ShadowOdometry}. Events are flattened [innovation m, gap s, vision sd m] per correction.</li>
 *   <li>{@code Odometry/Shadow/Vision} [t, x, y, sd]..., {@code WheelTrack}, {@code ImuAccelField},
 *       {@code WheelVelField}, {@code Heading}: everything the offline interval analysis needs.</li>
 * </ul>
 */
public class OdometryMonitor extends SubsystemBase {
    private static final double G = 9.80665;

    /**
     * Rotation from the Pigeon's X/Y axes to the robot's (degrees, counter-clockwise). The Pigeon has no mount
     * pose configured (TunerConstants pigeonConfigs = null), so its X/Y need not match the robot's.
     * analyze.py fits this from a log (fit_mount_yaw); put the fitted value here.
     * TODO(2027): set from the first imu-vs-wheels analysis on the 2027 robot.
     */
    static final double IMU_MOUNT_YAW_DEG = 0.0;

    /** A DRIVE_ON_* shadow pose is used only while its last vision correction is this recent; otherwise the
     *  fused pose is (a shadow that has lost vision must not steer the robot). */
    public static final double DRIVE_ON_MAX_VISION_AGE_S = 0.5;

    private final OdometrySensorsIO io;
    private final OdometrySensorsIOInputsAutoLogged inputs = new OdometrySensorsIOInputsAutoLogged();
    private final SwerveDriveKinematics kinematics;
    private final Supplier<Pose2d> fusedPose;
    private final double[] modX, modY;

    private final SlipDetector slip = new SlipDetector();
    private final ShadowOdometry shadows = new ShadowOdometry();
    private final List<double[]> pendingVision = new ArrayList<>();

    private SwerveDriveOdometry wheelOnly = null;
    private SwerveModulePosition[] lastPositions = null;
    private boolean wasEnabled = false;
    private boolean wasOn = false;
    private ChassisSpeeds lastSpeeds = null;
    private double lastWheelTs = 0.0;
    private boolean running = false;
    private double nowSec = 0.0;

    public OdometryMonitor(OdometrySensorsIO io, SwerveDriveKinematics kinematics, Translation2d[] moduleLocations,
            Supplier<Pose2d> fusedPose) {
        this.io = io;
        this.kinematics = kinematics;
        this.fusedPose = fusedPose;
        modX = new double[moduleLocations.length];
        modY = new double[moduleLocations.length];
        for (int i = 0; i < moduleLocations.length; i++) {
            modX[i] = moduleLocations[i].getX();
            modY[i] = moduleLocations[i].getY();
        }
    }

    /** True if any switch needs this running. Read once per loop. */
    private static boolean wanted() {
        return ExperimentSwitches.IMU_ODOMETRY_LOGGING.get()
                || ExperimentSwitches.SLIP_AWARE_VISION_TRUST.get()
                || ExperimentSwitches.DRIVE_ON_VISION_ONLY_POSE.get()
                || ExperimentSwitches.DRIVE_ON_VISION_IMU_POSE.get()
                || ExperimentSwitches.DRIVE_ON_HYBRID_POSE.get();
    }

    /**
     * One accepted vision sample, as given to the real estimator (call from correctOdometry, before the scheduler
     * runs this subsystem). Cheap; ignored while the monitor is off.
     *
     * @param timestampSec capture time, FPGA seconds
     * @param xyStddev     the XY stddev the real estimator was given
     */
    public void addVisionSample(Pose2d pose, double timestampSec, double xyStddev) {
        if (!running) return;
        pendingVision.add(new double[] {timestampSec, pose.getX(), pose.getY(), pose.getRotation().getRadians(),
                xyStddev});
    }

    /** A slip is going on or ended in the last {@link SlipDetector#HOLD_S} (false while the monitor is off). */
    public boolean slipRecently() {
        return running && slip.recent();
    }

    /**
     * The pose to drive on: a shadow's when a DRIVE_ON_* switch picks one and it has fresh vision, else the fused
     * pose. Only the odometry-shootout auto reads this; everything else keeps the fused pose.
     */
    public Pose2d drivePose() {
        Model m = ExperimentSwitches.DRIVE_ON_VISION_ONLY_POSE.get() ? Model.VISION_HOLD
                : ExperimentSwitches.DRIVE_ON_VISION_IMU_POSE.get() ? Model.VISION_IMU
                : ExperimentSwitches.DRIVE_ON_HYBRID_POSE.get() ? Model.HYBRID
                : null;
        Pose2d fused = fusedPose.get();
        if (m == null) {
            Logger.recordOutput("Odometry/DrivePoseSource", "FUSED");
            return fused;
        }
        ShadowEstimator e = shadows.full(m);
        boolean fresh = running && e.initialized() && shadows.headingKnown()
                && nowSec - e.lastCorrectionT() <= DRIVE_ON_MAX_VISION_AGE_S;
        Logger.recordOutput("Odometry/DrivePoseSource", fresh ? m.name() : "FUSED (" + m.name() + " stale)");
        if (!fresh) return fused;
        return new Pose2d(e.x(), e.y(), Rotation2d.fromRadians(shadows.heading()));
    }

    @Override
    public void periodic() {
        boolean on = wanted();
        if (on != wasOn) {
            io.setHighRate(on);
            wasOn = on;
            wheelOnly = null;
            lastSpeeds = null;
            lastPositions = null;
            shadows.reset();
        }
        running = on;
        if (!on) {
            pendingVision.clear();
            return;
        }
        long t0 = LoopTimings.begin();
        nowSec = Logger.getTimestamp() / 1e6;

        io.updateInputs(inputs);
        Logger.processInputs("OdometrySensors", inputs); // replay boundary: everything below is recomputable

        // --- IMU acceleration in the robot frame, gravity removed ---
        double imuAx = Double.NaN, imuAy = Double.NaN;
        if (inputs.imuConnected) {
            double mx = (inputs.accelXG - inputs.gravityXG) * G;
            double my = (inputs.accelYG - inputs.gravityYG) * G;
            double c = Math.cos(Math.toRadians(IMU_MOUNT_YAW_DEG));
            double s = Math.sin(Math.toRadians(IMU_MOUNT_YAW_DEG));
            imuAx = c * mx - s * my;
            imuAy = s * mx + c * my;
            Logger.recordOutput("Odometry/ImuAccelX", imuAx);
            Logger.recordOutput("Odometry/ImuAccelY", imuAy);
        }

        // --- Wheel acceleration in the robot frame: d(v_body)/dt + omega x v_body ---
        ChassisSpeeds v = inputs.wheelSpeeds;
        double accelResidual = Double.NaN;
        double dt = inputs.wheelTimestampSec - lastWheelTs;
        if (lastSpeeds != null && dt > 1e-4 && dt < 0.1) {
            double w = Math.toRadians(inputs.yawRateDegPerSec);
            double wheelAx = (v.vxMetersPerSecond - lastSpeeds.vxMetersPerSecond) / dt - w * v.vyMetersPerSecond;
            double wheelAy = (v.vyMetersPerSecond - lastSpeeds.vyMetersPerSecond) / dt + w * v.vxMetersPerSecond;
            Logger.recordOutput("Odometry/WheelAccelX", wheelAx);
            Logger.recordOutput("Odometry/WheelAccelY", wheelAy);
            if (!Double.isNaN(imuAx)) {
                accelResidual = Math.hypot(imuAx - wheelAx, imuAy - wheelAy);
                Logger.recordOutput("Odometry/AccelResidual", accelResidual);
            }
        }
        if (dt > 1e-4 || lastSpeeds == null) {
            lastSpeeds = v;
            lastWheelTs = inputs.wheelTimestampSec;
        }
        double yawResidual = inputs.imuConnected
                ? inputs.yawRateDegPerSec - Math.toDegrees(v.omegaRadiansPerSecond) : Double.NaN;
        Logger.recordOutput("Odometry/YawRateResidualDegPerSec", yawResidual);
        Logger.recordOutput("Odometry/TiltDeg", Math.hypot(inputs.pitchDeg, inputs.rollDeg));

        // --- The four modules against one rigid-body motion ---
        double moduleResidual = Double.NaN;
        int n = inputs.moduleStates.length;
        if (n == modX.length && n > 0) {
            double[] sp = new double[n], an = new double[n];
            boolean ok = true;
            for (int i = 0; i < n; i++) {
                if (inputs.moduleStates[i] == null || inputs.moduleStates[i].angle == null) { ok = false; break; }
                sp[i] = inputs.moduleStates[i].speedMetersPerSecond;
                an[i] = inputs.moduleStates[i].angle.getRadians();
            }
            if (ok) {
            double[] fit = SlipDetector.rigidFit(modX, modY, sp, an);
            moduleResidual = SlipDetector.moduleResidual(modX, modY, sp, an, fit[0], fit[1], fit[2]);
            Logger.recordOutput("Odometry/ModuleResidualMps", moduleResidual);
            }
        }

        // --- Slip ---
        slip.update(nowSec, accelResidual, yawResidual, moduleResidual);
        Logger.recordOutput("Odometry/Slip/Active", slip.active());
        Logger.recordOutput("Odometry/Slip/Recent", slip.recent());
        Logger.recordOutput("Odometry/Slip/Reasons", slip.reasons());
        Logger.recordOutput("Odometry/Slip/Events", slip.events());

        // --- Wheel displacement this loop (robot frame), from module position deltas ---
        double wdx = 0.0, wdy = 0.0;
        SwerveModulePosition[] pos = copy(inputs.modulePositions);
        if (lastPositions != null && pos.length == lastPositions.length && pos.length > 0) {
            Twist2d tw = kinematics.toTwist2d(lastPositions, pos);
            wdx = tw.dx;
            wdy = tw.dy;
        }
        if (pos.length > 0) lastPositions = pos;

        // --- Shadows ---
        shadows.step(nowSec, inputs.rawHeading.getRadians(), Math.toRadians(inputs.yawRateDegPerSec), wdx, wdy,
                v.vxMetersPerSecond, v.vyMetersPerSecond, imuAx, imuAy, slip.recent());
        for (double[] s : pendingVision) {
            shadows.addVision(s[0], s[1], s[2], s[3], s[4], slip.recent());
        }
        pendingVision.clear();
        logShadows();

        // --- Wheels + gyro alone, re-seeded from the fused pose at each enable ---
        boolean enabled = DriverStation.isEnabled();
        if (pos.length > 0) {
            if (wheelOnly == null || (enabled && !wasEnabled)) {
                wheelOnly = new SwerveDriveOdometry(kinematics, inputs.rawHeading, pos, fusedPose.get());
            } else {
                wheelOnly.update(inputs.rawHeading, pos);
            }
            Pose2d wheel = wheelOnly.getPoseMeters();
            Pose2d fused = fusedPose.get();
            Logger.recordOutput("Odometry/WheelOnlyPose", wheel);
            Logger.recordOutput("Odometry/FusedMinusWheelOnlyMeters",
                    fused.getTranslation().getDistance(wheel.getTranslation()));
            Logger.recordOutput("Odometry/FusedMinusWheelOnlyDeg",
                    fused.getRotation().minus(wheel.getRotation()).getDegrees());
        }
        wasEnabled = enabled;

        LoopTimings.end("Timing/OdometryMonitor", t0);
    }

    private void logShadows() {
        Rotation2d h = Rotation2d.fromRadians(shadows.heading());
        for (Model m : ShadowOdometry.MODELS) {
            ShadowEstimator e = shadows.full(m);
            if (e.initialized()) Logger.recordOutput("Odometry/Shadow/" + m.name() + "/Pose", new Pose2d(e.x(), e.y(), h));
            Logger.recordOutput("Odometry/Shadow/" + m.name() + "/Events", shadows.fullEvents(m));
            Logger.recordOutput("Odometry/Shadow/Gapped/" + m.name() + "/Events", shadows.gappedEvents(m));
        }
        ShadowEstimator imu = shadows.full(Model.VISION_IMU);
        Logger.recordOutput("Odometry/Shadow/VISION_IMU/Velocity", new double[] {imu.vx(), imu.vy()});
        Logger.recordOutput("Odometry/Shadow/Vision", shadows.visionThisLoop());
        Logger.recordOutput("Odometry/Shadow/WheelTrack", shadows.wheelTrack());
        Logger.recordOutput("Odometry/Shadow/ImuAccelField", shadows.imuAccelField());
        ShadowEstimator w = shadows.full(Model.WHEELS);
        Logger.recordOutput("Odometry/Shadow/WheelVelField", new double[] {w.vx(), w.vy()});
        Logger.recordOutput("Odometry/Shadow/Heading", shadows.heading());
        Logger.recordOutput("Odometry/Shadow/ImuStill", shadows.imuStill());
        Logger.recordOutput("Odometry/Shadow/ImuBias", new double[] {shadows.biasX(), shadows.biasY()});
        Logger.recordOutput("Odometry/Shadow/GappedVisionOpen", ShadowOdometry.visionOpenAt(nowSec));
    }

    private static SwerveModulePosition[] copy(SwerveModulePosition[] in) {
        SwerveModulePosition[] out = new SwerveModulePosition[in.length];
        for (int i = 0; i < in.length; i++) {
            if (in[i] == null || in[i].angle == null) return new SwerveModulePosition[0];   // state not filled yet
            out[i] = new SwerveModulePosition(in[i].distanceMeters, in[i].angle);
        }
        return out;
    }
}
