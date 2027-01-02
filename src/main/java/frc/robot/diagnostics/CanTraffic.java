package frc.robot.diagnostics;

import java.util.HashMap;
import java.util.Map;

import edu.wpi.first.hal.CANStreamMessage;
import edu.wpi.first.hal.can.CANJNI;
import edu.wpi.first.hal.can.CANStreamOverflowException;

/** Passive roboRIO CAN receive stream. Owned by the CanHealth sampler until the Notifier stops. */
final class CanTraffic implements AutoCloseable {
    private final CANStreamMessage[] buffer = new CANStreamMessage[1024];
    private final Map<Integer, int[]> counts = new HashMap<>();
    private int handle;
    private boolean open;
    private boolean failed;
    private boolean incomplete;
    private double start;

    // One atomic NT value: elapsed microseconds, incomplete flag, then (raw ID, frames, payload bytes).
    // Zero duration means warming up, negative means the HAL stream failed.
    volatile int[] latest = {0, 0};

    void sample(double now) {
        if (failed) return;
        try {
            if (!open) {
                handle = CANJNI.openCANStreamSession(0, 0, buffer.length);
                open = true;
                start = now;
                return;
            }
            int n;
            try {
                n = CANJNI.readCANStreamSession(handle, buffer, buffer.length);
            } catch (CANStreamOverflowException e) {
                incomplete = true;
                n = e.getMessagesRead();
            }
            for (int i = 0; i < n; i++) add(buffer[i].messageID, buffer[i].length);
            if (now - start >= 1.0) {
                latest = finish(now - start);
                start = now;
            }
        } catch (RuntimeException e) {
            // A missing HAL stream must not take down dropout monitoring or retry at 50 Hz.
            failed = true;
            latest = new int[] {-1, 0};
            close();
        }
    }

    void add(int id, int length) {
        int[] totals = counts.get(id);
        if (totals == null) {
            if (counts.size() >= 512) {
                incomplete = true;
                return;
            }
            totals = new int[2];
            counts.put(id, totals);
        }
        totals[0]++;
        if ((id & CANJNI.CAN_IS_FRAME_REMOTE) == 0) totals[1] += length;
    }

    int[] finish(double seconds) {
        int[] data = new int[2 + 3 * counts.size()];
        data[0] = (int) Math.round(seconds * 1e6);
        data[1] = incomplete ? 1 : 0;
        int index = 2;
        for (var entry : counts.entrySet()) {
            data[index++] = entry.getKey();
            data[index++] = entry.getValue()[0];
            data[index++] = entry.getValue()[1];
        }
        counts.clear();
        incomplete = false;
        return data;
    }

    @Override
    public void close() {
        if (open) {
            open = false;
            CANJNI.closeCANStreamSession(handle);
        }
    }
}
