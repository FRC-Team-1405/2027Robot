package frc.robot.diagnostics;

import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.Test;

class CanDeviceTrackerTest {
    @Test
    void aDeviceThatNeverAnsweredIsMissingButHasNotDropped() {
        var t = new CanDeviceTracker();
        for (double now = 0; now < 5; now += 0.02) t.update(Double.NaN, now, false);
        assertFalse(t.everSeen());
        assertFalse(t.connected());
        assertEquals(0, t.dropouts());
        assertEquals(-1, t.ageSec(5));
    }

    @Test
    void countsEachDropoutOnceAndRecovers() {
        var t = new CanDeviceTracker();
        t.update(1.00, 1.00, false);
        assertTrue(t.connected());
        t.update(1.00, 1.20, false); // late, not gone
        assertTrue(t.connected());
        t.update(1.00, 1.30, false);
        t.update(1.00, 1.50, false);
        assertFalse(t.connected());
        assertEquals(1, t.dropouts());
        assertEquals(0.5, t.ageSec(1.5), 1e-9);
        t.update(1.60, 1.60, false);
        assertTrue(t.connected());
        assertEquals(1, t.dropouts());
        assertEquals(0.6, t.maxGapSec(), 1e-9);
    }

    @Test
    void ignoresTheStartupResetReportAndCountsLaterOnes() {
        var t = new CanDeviceTracker();
        t.update(1.00, 1.00, true);
        assertEquals(0, t.reboots());
        t.update(1.02, 1.02, false);
        t.update(1.50, 1.50, true);
        assertEquals(1, t.reboots());
    }
}
