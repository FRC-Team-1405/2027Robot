package frc.robot.diagnostics;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

import edu.wpi.first.hal.can.CANJNI;

class CanTrafficTest {
    @Test
    void aggregatesPayloadAndStartsFreshEachWindow() {
        try (var traffic = new CanTraffic()) {
            int id = 0x02040001;
            traffic.add(id, 8);
            traffic.add(id, 3);
            assertArrayEquals(new int[] {1250000, 0, id, 2, 11}, traffic.finish(1.25));
            int remote = id | CANJNI.CAN_IS_FRAME_REMOTE;
            traffic.add(remote, 8);
            assertArrayEquals(new int[] {1000000, 0, remote, 1, 0}, traffic.finish(1));
        }
    }

    @Test
    void flagsTruncationOnlyForTheAffectedWindow() {
        try (var traffic = new CanTraffic()) {
            for (int i = 0; i < 513; i++) traffic.add(i, 8);
            int[] data = traffic.finish(1);
            assertEquals(1, data[1]);
            assertEquals(2 + 512 * 3, data.length);
            assertArrayEquals(new int[] {1000000, 0}, traffic.finish(1));
        }
    }
}
