package frc.robot.subsystems.odometry;

import org.littletonrobotics.junction.AutoLog;

import edu.wpi.first.math.geometry.Rotation2d;
import edu.wpi.first.math.kinematics.ChassisSpeeds;
import edu.wpi.first.math.kinematics.SwerveModulePosition;
import edu.wpi.first.math.kinematics.SwerveModuleState;

/**
 * Raw inputs for comparing the IMU (Pigeon 2) with the wheels: what each sensor says the robot is doing, logged
 * before any processing so slip/collision/tilt detection can be tuned in replay against real logs.
 *
 * <p>Research and plan: docs/odometry/imu-odometry-research.md. Experiment:
 * docs/experiments/drivetrain/imu-vs-wheels/runs.toml.
 */
public interface OdometrySensorsIO {
    @AutoLog
    class OdometrySensorsIOInputs {
        public boolean imuConnected = false;

        /** Pigeon accelerometer, sensor frame, in g. Includes gravity (1 g on the up axis when level). */
        public double accelXG = 0.0;
        public double accelYG = 0.0;
        public double accelZG = 0.0;

        /** Pigeon's own estimate of gravity in the sensor frame (unit vector, g). accel minus this = motion. */
        public double gravityXG = 0.0;
        public double gravityYG = 0.0;
        public double gravityZG = 0.0;

        /** Yaw rate about the world vertical axis, deg/s (counter-clockwise positive). */
        public double yawRateDegPerSec = 0.0;
        public double yawDeg = 0.0;
        public double pitchDeg = 0.0;
        public double rollDeg = 0.0;

        /** Wheel side, from the CTRE odometry thread's latest state (robot-relative speeds from the modules). */
        public ChassisSpeeds wheelSpeeds = new ChassisSpeeds();
        public SwerveModulePosition[] modulePositions = new SwerveModulePosition[0];
        /** Each module's measured speed and angle: how far the four wheels disagree with one rigid-body motion
         *  is a slip signal that needs no IMU. */
        public SwerveModuleState[] moduleStates = new SwerveModuleState[0];
        public Rotation2d rawHeading = new Rotation2d();
        /** Timestamp of that state, seconds (CTRE current-time base). */
        public double wheelTimestampSec = 0.0;
    }

    default void updateInputs(OdometrySensorsIOInputs inputs) {}

    /** Raise the IMU signals to the rate this experiment needs (on), or put back what was there (off). */
    default void setHighRate(boolean on) {}
}
