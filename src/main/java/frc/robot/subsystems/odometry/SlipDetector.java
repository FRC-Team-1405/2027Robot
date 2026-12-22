package frc.robot.subsystems.odometry;

/**
 * Decides, each loop, whether the wheels are telling the truth. Pure math (no hardware, no logging) so it can be
 * unit-tested and re-run in replay.
 *
 * <p>Three independent signs that the wheels are wrong:
 * <ul>
 *   <li><b>Acceleration</b>: the IMU's acceleration and the wheels' disagree (a wheel spinning on a hard start, the
 *       robot stopped by a wall while the wheels keep turning, the robot shoved while the wheels hold still).</li>
 *   <li><b>Turn rate</b>: the gyro and the wheels disagree on how fast the robot turns (rotational scrub/slip).</li>
 *   <li><b>Module disagreement</b>: the four modules' measured velocities don't fit one rigid-body motion. One
 *       slipping wheel shows up here with no IMU at all.</li>
 * </ul>
 * A sign counts once it has lasted {@link #MIN_DURATION_S}; the slip then stays "recent" for {@link #HOLD_S} after
 * the last loop it was seen, because the pose error the slip caused lasts until vision corrects it.
 *
 * <p>The thresholds are first guesses. TODO(2027): set them from the imu-vs-wheels S1/S3 runs (analyze.py prints
 * the clean-driving percentiles and the push/hit peaks), docs/experiments/drivetrain/imu-vs-wheels/.
 */
public final class SlipDetector {
    /** Bits of {@link #reasons()}. */
    public static final int ACCEL = 1, YAW = 2, MODULES = 4;

    public static final double ACCEL_RESIDUAL_MPS2 = 4.0;
    public static final double YAW_RESIDUAL_DEG_PER_SEC = 30.0;
    public static final double MODULE_RESIDUAL_MPS = 0.5;
    public static final double MIN_DURATION_S = 0.04;
    public static final double HOLD_S = 0.5;

    private final double[] overSince = {Double.NaN, Double.NaN, Double.NaN};
    private int reasons = 0;
    private boolean active = false;
    private double lastActiveT = Double.NEGATIVE_INFINITY;
    private double now = 0.0;
    private int events = 0;

    /**
     * @param t                  seconds
     * @param accelResidualMps2  |IMU acceleration - wheel acceleration|, robot frame; NaN if unknown
     * @param yawResidualDegPs   gyro yaw rate - wheel yaw rate; NaN if unknown
     * @param moduleResidualMps  RMS of each module's velocity minus the rigid-body fit; NaN if unknown
     */
    public void update(double t, double accelResidualMps2, double yawResidualDegPs, double moduleResidualMps) {
        now = t;
        double[] value = {accelResidualMps2, Math.abs(yawResidualDegPs), moduleResidualMps};
        double[] limit = {ACCEL_RESIDUAL_MPS2, YAW_RESIDUAL_DEG_PER_SEC, MODULE_RESIDUAL_MPS};
        int bits = 0;
        for (int i = 0; i < 3; i++) {
            if (value[i] > limit[i]) {          // NaN compares false: an unknown signal never fires
                if (Double.isNaN(overSince[i])) overSince[i] = t;
                if (t - overSince[i] >= MIN_DURATION_S - 1e-9) bits |= 1 << i;
            } else {
                overSince[i] = Double.NaN;
            }
        }
        boolean was = active;
        reasons = bits;
        active = bits != 0;
        if (active) {
            lastActiveT = t;
            if (!was) events++;
        }
    }

    /** A slip is going on now. */
    public boolean active() {
        return active;
    }

    /** A slip is going on now or ended less than {@link #HOLD_S} ago. */
    public boolean recent() {
        return now - lastActiveT <= HOLD_S;
    }

    /** Which signs are firing now: OR of {@link #ACCEL}, {@link #YAW}, {@link #MODULES}. */
    public int reasons() {
        return reasons;
    }

    /** Slip events since construction (rising edges of {@link #active()}). */
    public int events() {
        return events;
    }

    /**
     * RMS difference (m/s) between each module's measured velocity vector and the velocity that module would have if
     * the robot moved as one rigid body at {@code (vx, vy, omega)} (robot frame).
     *
     * @param modX, modY   module positions from the robot center, m
     * @param speeds       module speeds, m/s
     * @param anglesRad    module angles, rad
     */
    public static double moduleResidual(double[] modX, double[] modY, double[] speeds, double[] anglesRad,
            double vx, double vy, double omega) {
        int n = modX.length;
        if (n == 0) return Double.NaN;
        double sum = 0.0;
        for (int i = 0; i < n; i++) {
            double ex = vx - omega * modY[i];
            double ey = vy + omega * modX[i];
            double mx = speeds[i] * Math.cos(anglesRad[i]);
            double my = speeds[i] * Math.sin(anglesRad[i]);
            sum += (mx - ex) * (mx - ex) + (my - ey) * (my - ey);
        }
        return Math.sqrt(sum / n);
    }

    /**
     * Least-squares rigid-body fit (vx, vy, omega) of module velocity vectors, robot frame. Same answer as WPILib's
     * {@code SwerveDriveKinematics.toChassisSpeeds} for modules placed symmetrically about the center.
     */
    public static double[] rigidFit(double[] modX, double[] modY, double[] speeds, double[] anglesRad) {
        int n = modX.length;
        double cx = 0, cy = 0;
        for (int i = 0; i < n; i++) { cx += modX[i]; cy += modY[i]; }
        cx /= n; cy /= n;
        double sx = 0, sy = 0, num = 0, den = 0;
        double[] mx = new double[n], my = new double[n];
        for (int i = 0; i < n; i++) {
            mx[i] = speeds[i] * Math.cos(anglesRad[i]);
            my[i] = speeds[i] * Math.sin(anglesRad[i]);
            sx += mx[i]; sy += my[i];
        }
        for (int i = 0; i < n; i++) {
            double rx = modX[i] - cx, ry = modY[i] - cy;
            num += rx * my[i] - ry * mx[i];
            den += rx * rx + ry * ry;
        }
        double omega = den > 0 ? num / den : 0.0;
        // velocity of the center: mean module velocity, moved from the centroid to the origin
        double vx = sx / n + omega * cy;
        double vy = sy / n - omega * cx;
        return new double[] {vx, vy, omega};
    }
}
