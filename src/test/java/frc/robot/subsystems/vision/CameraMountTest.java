package frc.robot.subsystems.vision;

import static org.junit.jupiter.api.Assertions.assertEquals;

import edu.wpi.first.math.geometry.Translation3d;
import org.junit.jupiter.api.Test;

class CameraMountTest {
    @Test
    void pairedCameraAxesInRobotCoordinates() {
        // Check physical axes independently of the transforms used by the camera simulator.
        var inner = VisionConstants.CONFIGS[0];
        var outer = VisionConstants.CONFIGS[1];
        assertEquals("LeftCam", inner.name());
        assertEquals("RightCam", outer.name());
        var forward = new Translation3d(1, 0, 0);
        var left = new Translation3d(0, 1, 0);
        for (var camera : VisionConstants.CONFIGS) {
            assertEquals(0, forward.rotateBy(camera.transform().getRotation()).getDistance(forward), 1e-9);
        }
        assertEquals(-1, left.rotateBy(inner.transform().getRotation()).getY(), 1e-9);
        assertEquals(-1, left.rotateBy(outer.transform().getRotation()).getZ(), 1e-9);
    }
}
