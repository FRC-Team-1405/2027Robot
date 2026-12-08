package frc.robot.sim.motor;

import static org.junit.jupiter.api.Assertions.*;

import edu.wpi.first.hal.HAL;
import edu.wpi.first.networktables.NetworkTableInstance;
import edu.wpi.first.wpilibj.smartdashboard.SmartDashboard;
import org.junit.jupiter.api.*;

class MotorSimulationDisplayTest {
    @BeforeAll static void initializeHal() { assertTrue(HAL.initialize(500, 0)); }
    @Test void validatesInputsAndClosesIdempotently() {
        assertThrows(NullPointerException.class, () -> new MotorSimulationDisplay(null));
        assertThrows(IllegalArgumentException.class, () -> new MotorSimulationDisplay("  "));
        var display = new MotorSimulationDisplay("Lifecycle display");
        for (double value : new double[] {Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY}) {
            assertThrows(IllegalArgumentException.class, () -> display.update(value, 0));
            assertThrows(IllegalArgumentException.class, () -> display.update(0, value));
        }
        display.close();
        assertDoesNotThrow(display::close);
        assertThrows(IllegalStateException.class, () -> display.update(0, 0));
    }
    @Test void publishesMechanismShaftPositionAndSignedVelocityUnderDistinctNames() {
        try (var first = new MotorSimulationDisplay("Motor display A");
             var second = new MotorSimulationDisplay("Motor display B")) {
            first.update(0.25, -30);
            second.update(0.5, 60);
            SmartDashboard.updateValues();
            var a = NetworkTableInstance.getDefault().getTable("SmartDashboard/Motor display A");
            var b = NetworkTableInstance.getDefault().getTable("SmartDashboard/Motor display B");
            assertEquals("Mechanism2d", a.getEntry(".type").getString(""));
            assertEquals(90, a.getSubTable("position/arm").getEntry("angle").getDouble(Double.NaN), 1e-9);
            assertEquals(180, b.getSubTable("position/arm").getEntry("angle").getDouble(Double.NaN), 1e-9);
            assertEquals(0.25, a.getSubTable("velocity/bar").getEntry("length").getDouble(Double.NaN), 1e-9);
            assertEquals(-90, a.getSubTable("velocity/bar").getEntry("angle").getDouble(Double.NaN), 1e-9);
            assertEquals(90, b.getSubTable("velocity/bar").getEntry("angle").getDouble(Double.NaN), 1e-9);
            assertEquals(0.25, a.getEntry("PositionRotations").getDouble(Double.NaN), 1e-9);
            assertEquals(-30, a.getEntry("VelocityRps").getDouble(Double.NaN), 1e-9);
            for (int i = 1; i <= 8; i++) {
                String path = "position/arm";
                for (int j = 1; j <= i; j++) path += "/side" + j;
                assertEquals(0.15307, a.getSubTable(path).getEntry("length").getDouble(Double.NaN), 1e-9);
            }
            System.out.println("NT Mechanism2d: output angle=90 degrees, signed velocity=-30 rps");
        }
    }
}
