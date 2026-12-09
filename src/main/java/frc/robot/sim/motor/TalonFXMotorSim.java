package frc.robot.sim.motor;

import com.ctre.phoenix6.hardware.TalonFX;
import com.ctre.phoenix6.sim.TalonFXSimState;
import edu.wpi.first.math.system.plant.DCMotor;
import edu.wpi.first.math.system.plant.LinearSystemId;
import edu.wpi.first.wpilibj.RobotBase;
import edu.wpi.first.wpilibj.simulation.DCMotorSim;
import java.util.Objects;

/**
 * Simulation-only Kraken X60 FOC flywheel/gearbox model connected to a caller-owned TalonFX.
 *
 * <p>Uses WPILib's DC motor plant (including back-EMF damping), not a gravity/friction
 * voltage approximation. Supply voltage follows RobotController's simulated battery.
 * Does not configure, enable, command,
 * or close the device. One simulation owner must update each motor, on a single thread.
 * This is optional infrastructure; existing subsystem IO simulations do not use it.
 */
public final class TalonFXMotorSim {
    private final TalonFXSimState motor;
    private final DCMotorSim physics;
    private final double gearRatio;
    private double voltageScale = 1;
    private int loadTicks;

    private TalonFXMotorSim(Builder builder) {
        requireSimulation(); // Must precede getSimState(), even for a previously created builder.
        motor = builder.motor.getSimState();
        gearRatio = builder.gearRatio;
        var gearbox = DCMotor.getKrakenX60Foc(builder.motorCount);
        physics = new DCMotorSim(
            LinearSystemId.createDCMotorSystem(gearbox, builder.inertia, gearRatio), gearbox);
    }

    /** Starts a builder without changing the caller-owned motor. Simulation runtime only. */
    public static Builder builder(TalonFX motor) {
        requireSimulation();
        return new Builder(Objects.requireNonNull(motor, "motor"));
    }

    private static void requireSimulation() {
        if (!RobotBase.isSimulation()) {
            throw new IllegalStateException("TalonFXMotorSim is simulation only");
        }
    }

    private static void positive(double value, String name) {
        if (!Double.isFinite(value) || value <= 0) {
            throw new IllegalArgumentException(name + " must be finite and positive");
        }
    }

    /** Builds independent plant snapshots. All numeric configuration is validated by build(). */
    public static final class Builder {
        private final TalonFX motor;
        private double inertia = 0.001;
        private double gearRatio = 1;
        private int motorCount = 1;

        private Builder(TalonFX motor) {
            this.motor = motor;
        }

        /** Moment of inertia at the MECHANISM shaft, in kg m². Default: 0.001. */
        public Builder withMomentOfInertia(double kgMetersSquared) {
            inertia = kgMetersSquared;
            return this;
        }

        /** Motor rotations per mechanism rotation; a reduction is greater than one. Default: 1. */
        public Builder withGearRatio(double motorRotationsPerMechanismRotation) {
            gearRatio = motorRotationsPerMechanismRotation;
            return this;
        }

        /** Identical co-driven Kraken motors represented by the plant. Default: 1. */
        public Builder withMotorCount(int count) {
            motorCount = count;
            return this;
        }

        /** Creates the model. Requires finite positive inertia/gearing and positive motor count. */
        public TalonFXMotorSim build() {
            positive(inertia, "moment of inertia");
            positive(gearRatio, "gear ratio");
            if (motorCount <= 0) throw new IllegalArgumentException("motor count must be positive");
            return new TalonFXMotorSim(this);
        }
    }

    /**
     * Replaces any previous temporary load with voltage attenuation for the next {@code ticks}
     * successful updates. Scale must be finite in [0, 1]; ticks must be nonnegative.
     * Zero ticks cancels the load. This is a transient disturbance, not physical load torque;
     * zero scale removes drive voltage but does not instantly stop the mechanism.
     */
    public void temporaryLoad(double voltageScale, int ticks) {
        if (!Double.isFinite(voltageScale) || voltageScale < 0 || voltageScale > 1 || ticks < 0) {
            throw new IllegalArgumentException("voltage scale must be finite in [0, 1] and ticks nonnegative");
        }
        this.voltageScale = voltageScale;
        loadTicks = ticks;
    }

    /** Advances by finite positive seconds, writing mechanism state times gearing to rotor sensors. */
    public void update(double seconds) {
        positive(seconds, "time step");
        motor.setSupplyVoltage(edu.wpi.first.wpilibj.RobotController.getBatteryVoltage());
        physics.setInputVoltage(motor.getMotorVoltage() * (loadTicks > 0 ? voltageScale : 1));
        physics.update(seconds);
        if (loadTicks > 0) loadTicks--;
        motor.setRawRotorPosition(getMechanismPositionRotations() * gearRatio);
        motor.setRotorVelocity(getMechanismVelocityRps() * gearRatio);
    }

    /** Unwrapped mechanism/output shaft position, in rotations (not rotor rotations). */
    public double getMechanismPositionRotations() {
        return physics.getAngularPositionRotations();
    }

    /** Signed mechanism/output shaft velocity, in rotations per second. */
    public double getMechanismVelocityRps() {
        return physics.getAngularVelocityRPM() / 60;
    }
}
