package frc.robot.subsystems.vision;

import static org.junit.jupiter.api.Assertions.*;
import edu.wpi.first.math.geometry.*;
import org.junit.jupiter.api.Test;

class PoseFilterWindowTest {
    @Test
    void includesInterveningLoopsAndExpiresStalePoses() {
        var window = new PoseFilterWindow();
        var flipped = new Pose3d(0, 0, 1.49, new Rotation3d(Math.PI, 0, 0));
        window.observe(0, flipped, .03, 1);
        window.finish(0, 1, 0, 0, 0, 1, 0);
        window.observe(.05, flipped, -1, 2);
        assertNull(window.finish(.05, 1, 0, 0, 0, 1, 0));
        assertArrayEquals(new double[]{.25, 2, 0, 0, 0, 2, 0, 1.49, 180, .03},
                window.finish(.25, 0, 0, 0, 0, 0, 0), 1e-8);
        double[] empty = window.finish(1.25, 0, 0, 0, 0, 0, 0);
        assertEquals(0, empty[1]);
        assertTrue(Double.isNaN(empty[7]));
    }

    @Test
    void invertedSolutionBecomesLevelWithCorrectedRoll() {
        var mount = VisionConstants.CONFIGS[1].transform();
        var oldMount = new Transform3d(mount.getTranslation(), new Rotation3d(Math.PI / 2, 0, 0));
        var oldRobot = new Pose3d(0, 0, 2 * mount.getZ(), new Rotation3d(Math.PI, 0, 0));
        var corrected = oldRobot.transformBy(oldMount).transformBy(mount.inverse());
        assertEquals(0, corrected.getZ(), 1e-8);
        assertEquals(0, corrected.getRotation().getX(), 1e-8);
    }
}
