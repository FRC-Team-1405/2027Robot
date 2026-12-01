package frc.robot.subsystems.odometry;

/**
 * One alternative pose estimate ("shadow"), run beside the real one from the same inputs. Shadows never drive the
 * robot unless a DRIVE_ON_* experiment switch picks one; they exist so one run compares every way of bridging the
 * time between camera frames: wheels, nothing, a constant-velocity guess, the IMU, or wheels with the IMU taking
 * over during a slip.
 *
 * <p>Translation only. Every shadow uses the same heading (gyro plus a vision-derived offset, see
 * {@link ShadowOdometry}), because heading is already gyro-dominated in the real estimate and the question here is
 * position. Pure math: no hardware, no logging, so it runs the same on the robot, in replay and in unit tests.
 *
 * <p>Vision arrives late (it was captured tens of milliseconds before the loop that receives it). Like WPILib's
 * estimator, a correction is computed against where this shadow thought the robot was <i>at the capture time</i>
 * (from a short history), and the resulting shift is applied to the present.
 */
public final class ShadowEstimator {
    /** How the shadow moves between camera frames. */
    public enum Model {
        /** Wheels (module position deltas, gyro heading), WPILib-style fixed-gain vision correction. Should track the
         *  real fused pose closely: the check that the shadows are built right. */
        WHEELS,
        /** No motion model at all: the pose only moves when vision says so. "Turn wheel odometry off." */
        VISION_HOLD,
        /** Vision only, Kalman filter with a constant-velocity model: velocity inferred from successive frames. */
        VISION_CV,
        /** Vision corrects, the IMU's acceleration carries position and velocity between frames (Kalman filter). */
        VISION_IMU,
        /** Wheels normally; while a slip is detected the IMU carries velocity instead, and vision is trusted more. */
        HYBRID
    }

    /** One loop's motion inputs, field frame. */
    public static final class Step {
        public double t;
        /** Wheel displacement this loop, m. */
        public double wheelDx, wheelDy;
        /** Wheel velocity now, m/s. */
        public double wheelVx, wheelVy;
        /** IMU acceleration now (gravity and bias removed), m/s^2; valid only if {@link #imuValid}. */
        public double imuAx, imuAy;
        public boolean imuValid;
        /** The IMU says the robot is standing still (zero-velocity update). */
        public boolean imuStill;
        /** {@link SlipDetector#recent()}. */
        public boolean slip;
    }

    // WPILib/CTRE odometry stddev (we pass none, so CTRE's default 0.1 m applies): the fixed-gain shadows use it so
    // WHEELS reproduces the real estimate. HYBRID loosens it while a slip is recent.
    static final double ODOM_SD = 0.1;
    static final double HYBRID_SLIP_ODOM_SD = 0.3;
    // Kalman process noise: unknown acceleration (CV: the robot's own, up to ~4-5 m/s^2) and IMU acceleration error
    // (vibration, residual bias and tilt leaking gravity: a few tenths of a m/s^2).
    static final double CV_ACCEL_SD = 3.0;
    static final double IMU_ACCEL_SD = 0.7;

    private static final int HISTORY = 128;   // loops (2.5 s at 50 Hz); older vision is ignored

    public final Model model;
    public final String name;

    private boolean initialized = false;
    private double x, y, vx, vy;
    // Kalman covariance per axis (same for both: isotropic measurements): position, cross, velocity.
    private double pPP, pPV, pVV;
    private double lastT = Double.NaN;
    private double lastCorrectionT = Double.NaN;

    private final double[] hT = new double[HISTORY], hX = new double[HISTORY], hY = new double[HISTORY];
    private int hHead = 0, hCount = 0;

    public ShadowEstimator(Model model, String name) {
        this.model = model;
        this.name = name;
    }

    public boolean initialized() { return initialized; }
    public double x() { return x; }
    public double y() { return y; }
    public double vx() { return vx; }
    public double vy() { return vy; }
    /** Time of the last vision correction (capture time), NaN if none. */
    public double lastCorrectionT() { return lastCorrectionT; }

    /** Advance one loop. Call before {@link #correct} for that loop's vision. */
    public void predict(Step s) {
        if (!initialized) {
            lastT = s.t;
            return;
        }
        double dt = Double.isNaN(lastT) ? 0.0 : Math.max(0.0, Math.min(0.1, s.t - lastT));
        lastT = s.t;
        switch (model) {
            case WHEELS:
                x += s.wheelDx;
                y += s.wheelDy;
                vx = s.wheelVx;
                vy = s.wheelVy;
                break;
            case VISION_HOLD:
                break;
            case VISION_CV:
                x += vx * dt;
                y += vy * dt;
                propagate(dt, CV_ACCEL_SD);
                break;
            case VISION_IMU:
                double ax = s.imuValid ? s.imuAx : 0.0, ay = s.imuValid ? s.imuAy : 0.0;
                x += vx * dt + 0.5 * ax * dt * dt;
                y += vy * dt + 0.5 * ay * dt * dt;
                vx += ax * dt;
                vy += ay * dt;
                propagate(dt, s.imuValid ? IMU_ACCEL_SD : CV_ACCEL_SD);
                if (s.imuStill) {        // zero-velocity update: standing still is a velocity measurement
                    vx = 0.0;
                    vy = 0.0;
                    pPV = 0.0;
                    pVV = Math.min(pVV, 1e-4);
                }
                break;
            case HYBRID:
                if (s.slip && s.imuValid) {
                    vx += s.imuAx * dt;     // the wheels are lying: carry the last good velocity with the IMU
                    vy += s.imuAy * dt;
                    x += vx * dt;
                    y += vy * dt;
                } else {
                    x += s.wheelDx;
                    y += s.wheelDy;
                    vx = s.wheelVx;
                    vy = s.wheelVy;
                }
                break;
        }
        remember(s.t);
    }

    /**
     * Apply one vision sample. Returns the innovation (distance from where this shadow thought the robot was at the
     * capture time to where vision put it), m, or NaN if the sample was too old to place.
     *
     * @param slipRecent only used by HYBRID
     */
    public double correct(double captureT, double zx, double zy, double visionSd, boolean slipRecent) {
        if (!initialized) {
            x = zx;
            y = zy;
            vx = vy = 0.0;
            pPP = visionSd * visionSd;
            pPV = 0.0;
            pVV = 1.0;
            initialized = true;
            hCount = 0;
            remember(Double.isNaN(lastT) ? captureT : lastT);
            lastCorrectionT = captureT;
            return 0.0;
        }
        double[] at = poseAt(captureT);
        if (at == null) return Double.NaN;
        double ex = zx - at[0], ey = zy - at[1];
        double kp, kv;
        switch (model) {
            case VISION_CV:
            case VISION_IMU:
                double r = visionSd * visionSd;
                double sInn = pPP + r;
                kp = pPP / sInn;
                kv = pPV / sInn;
                double newPP = (1 - kp) * pPP;
                double newPV = (1 - kp) * pPV;
                double newVV = pVV - kv * pPV;
                pPP = newPP;
                pPV = newPV;
                pVV = Math.max(newVV, 1e-6);
                break;
            default:
                double od = (model == Model.HYBRID && slipRecent) ? HYBRID_SLIP_ODOM_SD : ODOM_SD;
                kp = od / (od + visionSd);
                kv = 0.0;
        }
        shift(captureT, kp * ex, kp * ey);
        vx += kv * ex;
        vy += kv * ey;
        lastCorrectionT = captureT;
        return Math.hypot(ex, ey);
    }

    /** Forget everything (next vision sample re-seeds). */
    public void reset() {
        initialized = false;
        hCount = 0;
        lastCorrectionT = Double.NaN;
    }

    // ------------------------------------------------------------------------------------------------ internals

    private void propagate(double dt, double accelSd) {
        double q = accelSd * accelSd;
        double dt2 = dt * dt;
        // P = F P F' + Q, F = [[1, dt], [0, 1]], Q from white acceleration noise
        double pp = pPP + 2 * dt * pPV + dt2 * pVV + q * dt2 * dt2 / 4;
        double pv = pPV + dt * pVV + q * dt2 * dt / 2;
        double vv = pVV + q * dt2;
        pPP = pp;
        pPV = pv;
        pVV = vv;
    }

    private void remember(double t) {
        if (hCount > 0 && t <= hT[(hHead - 1 + HISTORY) % HISTORY]) {
            int last = (hHead - 1 + HISTORY) % HISTORY;   // same timestamp: overwrite
            hX[last] = x;
            hY[last] = y;
            return;
        }
        hT[hHead] = t;
        hX[hHead] = x;
        hY[hHead] = y;
        hHead = (hHead + 1) % HISTORY;
        hCount = Math.min(hCount + 1, HISTORY);
    }

    /** Position at time t from history (linear interpolation; the newest value if t is newer). Null if too old. */
    double[] poseAt(double t) {
        if (hCount == 0) return new double[] {x, y};
        int newest = (hHead - 1 + HISTORY) % HISTORY;
        if (t >= hT[newest]) return new double[] {x, y};
        int oldest = (hHead - hCount + HISTORY) % HISTORY;
        if (t < hT[oldest]) return null;
        for (int k = 1; k < hCount; k++) {
            int i = (hHead - 1 - k + HISTORY) % HISTORY;
            int j = (i + 1) % HISTORY;
            if (hT[i] <= t) {
                double f = (t - hT[i]) / Math.max(1e-9, hT[j] - hT[i]);
                return new double[] {hX[i] + f * (hX[j] - hX[i]), hY[i] + f * (hY[j] - hY[i])};
            }
        }
        return new double[] {hX[oldest], hY[oldest]};
    }

    /** Move the present and every remembered position after t by (dx, dy), as re-running odometry would. */
    private void shift(double t, double dx, double dy) {
        x += dx;
        y += dy;
        for (int k = 0; k < hCount; k++) {
            int i = (hHead - 1 - k + HISTORY) % HISTORY;
            if (hT[i] < t) break;
            hX[i] += dx;
            hY[i] += dy;
        }
    }
}
