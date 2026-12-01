package frc.robot.subsystems.odometry;

import com.ctre.phoenix6.BaseStatusSignal;
import com.ctre.phoenix6.StatusSignal;
import com.ctre.phoenix6.hardware.Pigeon2;

import frc.robot.subsystems.CommandSwerveDrivetrain;

/**
 * Reads the drivetrain's Pigeon 2 and the CTRE odometry state. Used on the real robot and in simulation (CTRE
 * simulates the Pigeon's yaw; acceleration reads 0 in sim).
 *
 * <p>On the roboRIO's CAN 2.0 bus the Pigeon sends acceleration, gravity vector and angular velocity at only
 * 10 Hz by default (100 Hz on CAN FD), too slow to see a collision. {@link #setHighRate} raises them to 100 Hz:
 * about 4 extra frames per 10 ms, roughly 5% of a 1 Mbit/s CAN 2.0 bus, so it sits behind the experiment switch.
 */
public class OdometrySensorsIOCtre implements OdometrySensorsIO {
    private static final double HIGH_RATE_HZ = 100.0;

    private final CommandSwerveDrivetrain drivetrain;
    private final Pigeon2 pigeon;

    private final StatusSignal<?> accelX, accelY, accelZ, gravX, gravY, gravZ, yawRate, yaw, pitch, roll;
    private final BaseStatusSignal[] all;
    private final BaseStatusSignal[] rateRaised;
    private double[] previousRates = null;

    public OdometrySensorsIOCtre(CommandSwerveDrivetrain drivetrain) {
        this.drivetrain = drivetrain;
        this.pigeon = drivetrain.getPigeon2();
        accelX = pigeon.getAccelerationX(false);
        accelY = pigeon.getAccelerationY(false);
        accelZ = pigeon.getAccelerationZ(false);
        gravX = pigeon.getGravityVectorX(false);
        gravY = pigeon.getGravityVectorY(false);
        gravZ = pigeon.getGravityVectorZ(false);
        yawRate = pigeon.getAngularVelocityZWorld(false);
        yaw = pigeon.getYaw(false);
        pitch = pigeon.getPitch(false);
        roll = pigeon.getRoll(false);
        all = new BaseStatusSignal[] {accelX, accelY, accelZ, gravX, gravY, gravZ, yawRate, yaw, pitch, roll};
        rateRaised = new BaseStatusSignal[] {accelX, accelY, accelZ, gravX, gravY, gravZ, yawRate, pitch, roll};
    }

    @Override
    public void updateInputs(OdometrySensorsIOInputs inputs) {
        // Non-blocking: take the latest values the CAN thread already has.
        inputs.imuConnected = BaseStatusSignal.refreshAll(all).isOK();
        inputs.accelXG = accelX.getValueAsDouble();
        inputs.accelYG = accelY.getValueAsDouble();
        inputs.accelZG = accelZ.getValueAsDouble();
        inputs.gravityXG = gravX.getValueAsDouble();
        inputs.gravityYG = gravY.getValueAsDouble();
        inputs.gravityZG = gravZ.getValueAsDouble();
        inputs.yawRateDegPerSec = yawRate.getValueAsDouble();
        inputs.yawDeg = yaw.getValueAsDouble();
        inputs.pitchDeg = pitch.getValueAsDouble();
        inputs.rollDeg = roll.getValueAsDouble();

        var state = drivetrain.getState();
        inputs.wheelSpeeds = state.Speeds;
        inputs.modulePositions = state.ModulePositions != null ? state.ModulePositions : inputs.modulePositions;
        inputs.moduleStates = state.ModuleStates != null ? state.ModuleStates : inputs.moduleStates;
        inputs.rawHeading = state.RawHeading;
        inputs.wheelTimestampSec = state.Timestamp;
    }

    @Override
    public void setHighRate(boolean on) {
        if (on && previousRates == null) {
            previousRates = new double[rateRaised.length];
            for (int i = 0; i < rateRaised.length; i++) {
                previousRates[i] = rateRaised[i].getAppliedUpdateFrequency();
            }
            BaseStatusSignal.setUpdateFrequencyForAll(HIGH_RATE_HZ, rateRaised);
        } else if (!on && previousRates != null) {
            for (int i = 0; i < rateRaised.length; i++) {
                rateRaised[i].setUpdateFrequency(previousRates[i]);
            }
            previousRates = null;
        }
    }
}
