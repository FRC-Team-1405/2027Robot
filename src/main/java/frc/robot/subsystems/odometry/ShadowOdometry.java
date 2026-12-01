package frc.robot.subsystems.odometry;

import java.util.ArrayList;
import java.util.List;

import frc.robot.subsystems.odometry.ShadowEstimator.Model;

/**
 * The bank of shadow estimators (see {@link ShadowEstimator}): one of each model fed every accepted vision sample
 * ("full"), and one of each fed vision only on a fixed on/off schedule ("gapped"). Pure math; OdometryMonitor feeds
 * it and logs what it produces.
 *
 * <p><b>Why gapped copies.</b> With cameras running, every shadow is pulled back to vision many times a second, so
 * they all look alike. The question that separates them is "how far off is it after the cameras have been blind for
 * a while?". The gapped copies withhold vision for {@link #GAP_PATTERN_S} seconds at a time (cycling 0.25, 0.5, 1,
 * 2 s, each after {@link #OPEN_S} s of vision to re-converge). The first good sample after a gap measures the drift
 * of each model over that gap. The real pose and the full shadows are never starved: this costs the robot nothing.
 *
 * <p><b>Heading.</b> All shadows share one heading: the gyro plus an offset that slowly follows close-range vision.
 * The real estimate's heading is already almost all gyro, and this keeps the shadows independent of the CTRE
 * estimator, so they replay exactly from logged inputs.
 *
 * <p><b>IMU between frames.</b> The Pigeon's acceleration (gravity removed by the Pigeon) has a bias. While the IMU
 * says the robot is still (acceleration steady, no turning, for {@link #STILL_S}), the bias is learned and VISION_IMU
 * gets a zero-velocity update. That is what keeps double integration from running away between vision samples.
 */
public final class ShadowOdometry {
    public static final double[] GAP_PATTERN_S = {0.25, 0.5, 1.0, 2.0};
    public static final double OPEN_S = 1.5;
    /** Drift is measured only against vision this good (stddev, m): ~2.5 m or closer to a tag. */
    public static final double GOOD_VISION_SD = 0.2;

    static final double STILL_S = 0.3;
    static final double STILL_ACCEL_SD = 0.1;       // m/s^2
    static final double STILL_YAW_DEG_PER_SEC = 1.0;
    static final double HEADING_ALPHA = 0.05;       // share of the vision-gyro heading gap taken per close sample
    static final double HEADING_SD_MAX = 0.15;      // only samples this good move the heading offset

    public static final Model[] MODELS = Model.values();

    private final ShadowEstimator[] full = new ShadowEstimator[MODELS.length];
    private final ShadowEstimator[] gapped = new ShadowEstimator[MODELS.length];
    private final List<List<double[]>> fullEvents = new ArrayList<>();
    private final List<List<double[]>> gappedEvents = new ArrayList<>();
    private final List<double[]> visionThisLoop = new ArrayList<>();

    private final ShadowEstimator.Step step = new ShadowEstimator.Step();
    private boolean headingKnown = false;
    private double headingOffset = 0.0;   // field heading = gyro + offset, rad
    private double heading = 0.0;
    private double gyroRad = 0.0;
    private double yawRateRad = 0.0;
    private double now = 0.0;

    // Stillness and bias (robot frame)
    private double meanAx = 0.0, meanAy = 0.0, varA = 1.0;
    private double stillSince = Double.NaN;
    private double biasX = 0.0, biasY = 0.0;
    private boolean still = false;

    // Dead-reckoning tracks (field frame), for offline interval analysis
    private double wheelTrackX = 0.0, wheelTrackY = 0.0;
    private double imuAxField = 0.0, imuAyField = 0.0;

    public ShadowOdometry() {
        for (int i = 0; i < MODELS.length; i++) {
            full[i] = new ShadowEstimator(MODELS[i], MODELS[i].name());
            gapped[i] = new ShadowEstimator(MODELS[i], MODELS[i].name());
            fullEvents.add(new ArrayList<>());
            gappedEvents.add(new ArrayList<>());
        }
    }

    /**
     * Advance every shadow one loop. Robot-frame inputs; this rotates them into the field.
     *
     * @param t                seconds
     * @param gyroRad          raw gyro heading (unwrapped or not), rad
     * @param yawRateRadPs     gyro yaw rate, rad/s
     * @param wheelDxRobot,wheelDyRobot   wheel displacement this loop, robot frame (forward kinematics of module
     *                         position deltas), m
     * @param wheelVxRobot,wheelVyRobot   wheel velocity, robot frame, m/s
     * @param imuAxRobot,imuAyRobot       IMU acceleration with gravity removed, robot frame, m/s^2 (NaN if none)
     * @param slipRecent       {@link SlipDetector#recent()}
     */
    public void step(double t, double gyroRad, double yawRateRadPs, double wheelDxRobot, double wheelDyRobot,
            double wheelVxRobot, double wheelVyRobot, double imuAxRobot, double imuAyRobot, boolean slipRecent) {
        for (List<double[]> l : fullEvents) l.clear();
        for (List<double[]> l : gappedEvents) l.clear();
        visionThisLoop.clear();

        double dt = Math.max(0.0, Math.min(0.1, t - now));
        now = t;
        double prevHeading = heading;
        this.gyroRad = gyroRadUnwrapped(gyroRad);
        yawRateRad = yawRateRadPs;
        heading = this.gyroRad + headingOffset;
        double mid = headingKnown ? 0.5 * (prevHeading + heading) : heading;

        boolean imuValid = !Double.isNaN(imuAxRobot) && !Double.isNaN(imuAyRobot);
        if (imuValid) updateStillness(t, dt, imuAxRobot, imuAyRobot);
        double ax = imuValid ? imuAxRobot - biasX : 0.0, ay = imuValid ? imuAyRobot - biasY : 0.0;

        double c = Math.cos(mid), s = Math.sin(mid);
        double ch = Math.cos(heading), sh = Math.sin(heading);
        step.t = t;
        step.wheelDx = c * wheelDxRobot - s * wheelDyRobot;
        step.wheelDy = s * wheelDxRobot + c * wheelDyRobot;
        step.wheelVx = ch * wheelVxRobot - sh * wheelVyRobot;
        step.wheelVy = sh * wheelVxRobot + ch * wheelVyRobot;
        step.imuAx = ch * ax - sh * ay;
        step.imuAy = sh * ax + ch * ay;
        step.imuValid = imuValid;
        step.imuStill = imuValid && still;
        step.slip = slipRecent;

        wheelTrackX += step.wheelDx;
        wheelTrackY += step.wheelDy;
        imuAxField = step.imuAx;
        imuAyField = step.imuAy;

        for (int i = 0; i < MODELS.length; i++) {
            full[i].predict(step);
            gapped[i].predict(step);
        }
    }

    /**
     * One accepted vision sample (call after {@link #step} for the loop that received it).
     *
     * @param captureT  when the frame was captured, s (same clock as step's t)
     * @param thetaRad  vision heading
     * @param sd        the XY stddev the real estimator was given for this sample, m
     */
    public void addVision(double captureT, double zx, double zy, double thetaRad, double sd, boolean slipRecent) {
        visionThisLoop.add(new double[] {captureT, zx, zy, sd});
        updateHeadingOffset(captureT, thetaRad, sd);
        boolean open = visionOpenAt(captureT);
        for (int i = 0; i < MODELS.length; i++) {
            record(full[i], fullEvents.get(i), captureT, zx, zy, sd, slipRecent);
            if (open) record(gapped[i], gappedEvents.get(i), captureT, zx, zy, sd, slipRecent);
        }
    }

    private static void record(ShadowEstimator e, List<double[]> events, double captureT, double zx, double zy,
            double sd, boolean slipRecent) {
        double gap = Double.isNaN(e.lastCorrectionT()) ? Double.NaN : captureT - e.lastCorrectionT();
        double innov = e.correct(captureT, zx, zy, sd, slipRecent);
        if (!Double.isNaN(innov) && !Double.isNaN(gap)) events.add(new double[] {innov, gap, sd});
    }

    /** True while the gapped shadows are allowed to see vision captured at t. */
    public static boolean visionOpenAt(double t) {
        double cycle = 0.0;
        for (double g : GAP_PATTERN_S) cycle += OPEN_S + g;
        double p = ((t % cycle) + cycle) % cycle;
        for (double g : GAP_PATTERN_S) {
            if (p < OPEN_S) return true;
            p -= OPEN_S;
            if (p < g) return false;
            p -= g;
        }
        return true;
    }

    /** Forget all state (e.g. after a pose reset). */
    public void reset() {
        for (int i = 0; i < MODELS.length; i++) {
            full[i].reset();
            gapped[i].reset();
        }
    }

    // ------------------------------------------------------------------------------------------------ outputs

    public ShadowEstimator full(Model m) { return full[m.ordinal()]; }
    public ShadowEstimator gapped(Model m) { return gapped[m.ordinal()]; }
    public double heading() { return heading; }
    public boolean headingKnown() { return headingKnown; }
    public boolean imuStill() { return still; }
    public double biasX() { return biasX; }
    public double biasY() { return biasY; }
    public double[] wheelTrack() { return new double[] {wheelTrackX, wheelTrackY}; }
    public double[] imuAccelField() { return new double[] {imuAxField, imuAyField}; }

    /** This loop's corrections of one shadow, flattened [innovation m, gap since previous correction s, vision sd m]... */
    public double[] fullEvents(Model m) { return flatten(fullEvents.get(m.ordinal())); }
    public double[] gappedEvents(Model m) { return flatten(gappedEvents.get(m.ordinal())); }
    /** This loop's vision samples, flattened [capture t, x, y, sd]... */
    public double[] visionThisLoop() { return flatten(visionThisLoop); }

    private static double[] flatten(List<double[]> rows) {
        int n = 0;
        for (double[] r : rows) n += r.length;
        double[] out = new double[n];
        int k = 0;
        for (double[] r : rows) for (double v : r) out[k++] = v;
        return out;
    }

    // ------------------------------------------------------------------------------------------------ internals

    private double lastGyroRaw = Double.NaN, gyroUnwrapped = 0.0;

    private double gyroRadUnwrapped(double raw) {
        if (Double.isNaN(lastGyroRaw)) {
            gyroUnwrapped = raw;
        } else {
            gyroUnwrapped += Math.IEEEremainder(raw - lastGyroRaw, 2 * Math.PI);
        }
        lastGyroRaw = raw;
        return gyroUnwrapped;
    }

    private void updateHeadingOffset(double captureT, double thetaRad, double sd) {
        // gyro heading at capture time, from the current gyro and yaw rate (captures are < 0.1 s old)
        double gyroAtCapture = gyroRad - yawRateRad * Math.max(0.0, Math.min(0.1, now - captureT));
        double measured = thetaRad - gyroAtCapture;
        if (!headingKnown) {
            headingOffset = measured;
            headingKnown = true;
        } else if (sd <= HEADING_SD_MAX) {
            headingOffset += HEADING_ALPHA * Math.IEEEremainder(measured - headingOffset, 2 * Math.PI);
        }
        heading = gyroRad + headingOffset;
    }

    private void updateStillness(double t, double dt, double ax, double ay) {
        double a = Math.min(1.0, dt / STILL_S);   // exponential window of about STILL_S
        double dx = ax - meanAx, dy = ay - meanAy;
        meanAx += a * dx;
        meanAy += a * dy;
        varA = (1 - a) * (varA + a * (dx * dx + dy * dy));
        boolean quiet = Math.sqrt(varA) < STILL_ACCEL_SD && Math.abs(Math.toDegrees(yawRateRad)) < STILL_YAW_DEG_PER_SEC;
        if (quiet) {
            if (Double.isNaN(stillSince)) stillSince = t;
        } else {
            stillSince = Double.NaN;
        }
        still = quiet && t - stillSince >= STILL_S;
        if (still) {
            biasX += 0.05 * (ax - biasX);
            biasY += 0.05 * (ay - biasY);
        }
    }
}
