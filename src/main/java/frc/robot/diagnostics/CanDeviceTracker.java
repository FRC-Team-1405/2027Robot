package frc.robot.diagnostics;

/**
 * Tracks whether one CAN device is still talking, from the arrival times of its status frames.
 *
 * <p>Pure time-based logic (the caller passes the clock) so it can be tested without hardware. Used by
 * {@link CanHealth}, which calls {@link #update} from its sampling thread.
 */
final class CanDeviceTracker {
    /** No frame for this long means the device has dropped off. The slowest frame CanHealth watches is
     *  20 Hz (FeatureSwitches.MECHANISM_STATUS_SIGNAL_HZ), so this is five missed frames. */
    static final double STALE_SEC = 0.25;

    private double lastFrameSec = Double.NaN;
    private boolean connected;
    private int dropouts;
    private int reboots;
    private double maxGapSec;

    /**
     * @param frameSec  when the newest frame arrived, or NaN if none has
     * @param nowSec    the current time, on the same clock
     * @param rebooted  the device reported a reset since the previous call
     */
    void update(double frameSec, double nowSec, boolean rebooted) {
        boolean seenBefore = everSeen();
        if (!Double.isNaN(frameSec) && (!seenBefore || frameSec > lastFrameSec)) {
            if (seenBefore) maxGapSec = Math.max(maxGapSec, frameSec - lastFrameSec);
            lastFrameSec = frameSec;
        }
        boolean nowConnected = everSeen() && nowSec - lastFrameSec <= STALE_SEC;
        if (connected && !nowConnected) dropouts++;
        connected = nowConnected;
        // The first report only says the device booted at some point before we started watching.
        if (rebooted && seenBefore) reboots++;
    }

    boolean everSeen() {
        return !Double.isNaN(lastFrameSec);
    }

    boolean connected() {
        return connected;
    }

    int dropouts() {
        return dropouts;
    }

    int reboots() {
        return reboots;
    }

    /** Longest time between two frames so far, including the gaps that counted as dropouts. */
    double maxGapSec() {
        return maxGapSec;
    }

    /** Seconds since the last frame, or -1 if the device has never answered. */
    double ageSec(double nowSec) {
        return everSeen() ? Math.max(0, nowSec - lastFrameSec) : -1;
    }
}
