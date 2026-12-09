package frc.robot.sim.motor;

import static org.junit.jupiter.api.Assertions.*;

import com.ctre.phoenix6.hardware.TalonFX;
import com.ctre.phoenix6.unmanaged.Unmanaged;
import edu.wpi.first.hal.HAL;
import edu.wpi.first.wpilibj.DriverStation;
import edu.wpi.first.wpilibj.Timer;
import edu.wpi.first.wpilibj.simulation.DriverStationSim;
import org.junit.jupiter.api.*;

class TalonFXMotorSimTest {
    private TalonFX motor;
    @BeforeAll static void initializeHal() { assertTrue(HAL.initialize(500, 0)); }
    @BeforeEach void enable() {
        motor = new TalonFX(41);
        var config = new com.ctre.phoenix6.configs.TalonFXConfiguration();
        config.CurrentLimits.SupplyCurrentLimitEnable = false;
        config.CurrentLimits.StatorCurrentLimitEnable = false;
        assertTrue(motor.getConfigurator().apply(config).isOK());
        motor.getSimState().setSupplyVoltage(12);
        DriverStationSim.setDsAttached(true);
        DriverStationSim.setEnabled(true);
        DriverStationSim.notifyNewData();
        DriverStation.refreshData();
        Unmanaged.feedEnable(1000);
        Timer.delay(0.1);
    }
    @AfterEach void close() { motor.close(); }
    private void step(TalonFXMotorSim sim, int ticks) {
        for (int i = 0; i < ticks; i++) {
            Unmanaged.feedEnable(1000);
            sim.update(0.02);
            Timer.delay(0.02);
        }
    }
    @Test void supplyTracksSimulatedRobotBatteryWithoutChangingIt() {
        var sim = TalonFXMotorSim.builder(motor).build();
        var rio = edu.wpi.first.wpilibj.simulation.RoboRioSim.getVInVoltage();
        try {
            edu.wpi.first.wpilibj.simulation.RoboRioSim.setVInVoltage(7.5);
            step(sim, 10);
            motor.getSupplyVoltage().waitForUpdate(0.2);
            assertEquals(7.5, motor.getSupplyVoltage().getValueAsDouble(), 0.05);
            assertEquals(7.5, edu.wpi.first.wpilibj.RobotController.getBatteryVoltage(), 1e-9);
        } finally {
            edu.wpi.first.wpilibj.simulation.RoboRioSim.setVInVoltage(rio);
        }
    }
    // Characterizations of the already-green WPILib plant and builder semantics.
    @Test void zeroDriveDissipatesEnergyInBothDirections() {
        for (double voltage : new double[] {6, -6}) {
            var sim = TalonFXMotorSim.builder(motor).build();
            motor.setVoltage(voltage);
            step(sim, 40);
            assertTrue(sim.getMechanismVelocityRps() * voltage > 0);
            sim.temporaryLoad(0, 60);
            double previous = Math.abs(sim.getMechanismVelocityRps());
            for (int i = 0; i < 60; i++) {
                step(sim, 1);
                double speed = Math.abs(sim.getMechanismVelocityRps());
                assertTrue(speed <= previous + 1e-12, "zero-input damping must not add energy");
                previous = speed;
            }
            assertEquals(0, previous, 0.001);
            System.out.println("passive damping sign=" + Math.signum(voltage) + " final rps=" + previous);
        }
    }
    @Test void newLoadReplacesPreviousAndZeroTicksCancels() {
        var sim = TalonFXMotorSim.builder(motor).build();
        motor.setVoltage(-6);
        step(sim, 40);
        sim.temporaryLoad(1, 100);
        sim.temporaryLoad(0, 100);
        step(sim, 30);
        assertEquals(0, sim.getMechanismVelocityRps(), 0.02);
        assertThrows(IllegalArgumentException.class, () -> sim.update(0));
        sim.temporaryLoad(0, 0);
        step(sim, 30);
        assertTrue(sim.getMechanismVelocityRps() < -1);
    }
    @Test void defaultConfigurationMatchesExplicitDefaultsAndBuiltSnapshotIsIndependent() {
        var builder = TalonFXMotorSim.builder(motor);
        var defaults = builder.build();
        var explicit = TalonFXMotorSim.builder(motor).withMomentOfInertia(0.001)
            .withMotorCount(1).withGearRatio(1).build();
        builder.withMomentOfInertia(0.5).withMotorCount(2).withGearRatio(10);
        motor.setVoltage(3);
        for (int i = 0; i < 30; i++) {
            Unmanaged.feedEnable(1000);
            defaults.update(0.02);
            explicit.update(0.02);
            Timer.delay(0.02);
        }
        assertTrue(defaults.getMechanismVelocityRps() > 1);
        assertEquals(defaults.getMechanismPositionRotations(), explicit.getMechanismPositionRotations(), 0.02);
        assertEquals(defaults.getMechanismVelocityRps(), explicit.getMechanismVelocityRps(), 0.1);
    }
    @Test void invalidLoadIsRejectedWithoutReplacingTheActiveLoad() {
        var sim = TalonFXMotorSim.builder(motor).build();
        sim.temporaryLoad(0, 2);
        for (double value : new double[] {-0.1, 1.1, Double.NaN, Double.POSITIVE_INFINITY}) {
            assertThrows(IllegalArgumentException.class, () -> sim.temporaryLoad(value, 2));
        }
        assertThrows(IllegalArgumentException.class, () -> sim.temporaryLoad(0.5, -1));
        motor.setVoltage(6);
        step(sim, 2);
        assertEquals(0, sim.getMechanismVelocityRps(), 1e-12);
        step(sim, 5);
        assertTrue(sim.getMechanismVelocityRps() > 1);
    }
    @Test void temporaryLoadScalesExactlyTheRequestedUpdatesThenExpires() {
        var sim = TalonFXMotorSim.builder(motor).build();
        var gearbox = edu.wpi.first.math.system.plant.DCMotor.getKrakenX60Foc(1);
        var expected = new edu.wpi.first.wpilibj.simulation.DCMotorSim(
            edu.wpi.first.math.system.plant.LinearSystemId.createDCMotorSystem(gearbox, 0.001, 1), gearbox);
        motor.setVoltage(6);
        for (int i = 0; i < 30; i++) {
            motor.getSimState().setSupplyVoltage(12);
            Unmanaged.feedEnable(1000);
            Timer.delay(0.02);
        }
        assertTrue(motor.getSimState().getMotorVoltage() > 0.5,
            "native motor voltage=" + motor.getSimState().getMotorVoltage());
        sim.temporaryLoad(0.25, 3);
        for (int i = 0; i < 5; i++) {
            expected.setInputVoltage(motor.getSimState().getMotorVoltage() * (i < 3 ? 0.25 : 1));
            expected.update(0.02);
            sim.update(0.02);
            // Phoenix firmware updates voltage asynchronously between the two reads.
            assertEquals(expected.getAngularVelocityRPM() / 60, sim.getMechanismVelocityRps(), 0.5,
                "temporary load tick " + i);
        }
        System.out.println("temporary load expired: rps=" + sim.getMechanismVelocityRps());
    }
    @Test void refusesHardwareRuntimeBeforeAccessingMotorSimState() {
        var builder = TalonFXMotorSim.builder(motor);
        edu.wpi.first.wpilibj.simulation.SimHooks.setHALRuntimeType(0);
        try {
            assertFalse(edu.wpi.first.wpilibj.RobotBase.isSimulation());
            assertThrows(IllegalStateException.class, builder::build);
            assertThrows(IllegalStateException.class, () -> TalonFXMotorSim.builder(motor).build());
            assertThrows(IllegalStateException.class, () -> TalonFXMotorSim.builder(null));
        } finally {
            edu.wpi.first.wpilibj.simulation.SimHooks.setHALRuntimeType(2);
        }
    }
    @Test void rejectsInvalidConfigurationAndTimeWithoutChangingState() {
        for (double value : new double[] {0, -1, Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY}) {
            assertThrows(IllegalArgumentException.class,
                () -> TalonFXMotorSim.builder(motor).withMomentOfInertia(value).build(), "inertia=" + value);
            assertThrows(IllegalArgumentException.class,
                () -> TalonFXMotorSim.builder(motor).withGearRatio(value).build(), "gear=" + value);
        }
        for (int count : new int[] {0, -1}) {
            assertThrows(IllegalArgumentException.class,
                () -> TalonFXMotorSim.builder(motor).withMotorCount(count).build());
        }
        assertThrows(NullPointerException.class, () -> TalonFXMotorSim.builder(null));
        var sim = TalonFXMotorSim.builder(motor).build();
        for (double value : new double[] {0, -1, Double.NaN, Double.POSITIVE_INFINITY}) {
            assertThrows(IllegalArgumentException.class, () -> sim.update(value));
            assertEquals(0, sim.getMechanismPositionRotations());
        }
    }
    @Test void configuredPlantUsesMechanismInertiaMotorCountAndRotorGearing() {
        var sim = TalonFXMotorSim.builder(motor).withMomentOfInertia(0.04)
            .withGearRatio(5).withMotorCount(2).build();
        var gearbox = edu.wpi.first.math.system.plant.DCMotor.getKrakenX60Foc(2);
        var expected = new edu.wpi.first.wpilibj.simulation.DCMotorSim(
            edu.wpi.first.math.system.plant.LinearSystemId.createDCMotorSystem(gearbox, 0.04, 5), gearbox);
        motor.setVoltage(4);
        Timer.delay(0.1);
        for (int i = 0; i < 30; i++) {
            Unmanaged.feedEnable(1000);
            expected.setInputVoltage(motor.getSimState().getMotorVoltage());
            expected.update(0.02);
            sim.update(0.02);
            Timer.delay(0.02);
        }
        assertEquals(expected.getAngularPositionRotations(), sim.getMechanismPositionRotations(), 1e-9);
        assertEquals(expected.getAngularVelocityRPM() / 60, sim.getMechanismVelocityRps(), 1e-9);
        motor.getRotorPosition().waitForUpdate(0.2);
        motor.getRotorVelocity().waitForUpdate(0.2);
        System.out.println("gear=5 output=" + sim.getMechanismPositionRotations()
            + " rotor=" + motor.getRotorPosition().getValueAsDouble());
        assertEquals(sim.getMechanismPositionRotations() * 5, motor.getRotorPosition().getValueAsDouble(), 0.02);
        assertEquals(sim.getMechanismVelocityRps() * 5, motor.getRotorVelocity().getValueAsDouble(), 0.02);
    }
    @Test void defaultModelRespondsToForwardReverseAndStop() {
        var sim = TalonFXMotorSim.builder(motor).build();
        motor.setVoltage(6);
        step(sim, 50);
        System.out.println("forward rotations=" + sim.getMechanismPositionRotations()
            + " rps=" + sim.getMechanismVelocityRps());
        assertTrue(sim.getMechanismPositionRotations() > 0.2);
        assertTrue(sim.getMechanismVelocityRps() > 1);
        motor.setVoltage(-6);
        step(sim, 75);
        System.out.println("reverse rps=" + sim.getMechanismVelocityRps());
        assertTrue(sim.getMechanismVelocityRps() < -1);
        motor.stopMotor();
        step(sim, 150);
        System.out.println("stop rps=" + sim.getMechanismVelocityRps());
        assertEquals(0, sim.getMechanismVelocityRps(), 0.1);
    }
}
