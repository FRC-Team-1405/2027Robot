package frc.robot.commands;

import java.util.function.Supplier;

import org.littletonrobotics.junction.Logger;

import com.ctre.phoenix6.swerve.SwerveRequest;
import com.ctre.phoenix6.swerve.SwerveRequest.ForwardPerspectiveValue;

import edu.wpi.first.math.geometry.Pose2d;
import edu.wpi.first.math.geometry.Rotation2d;
import edu.wpi.first.math.geometry.Translation2d;
import edu.wpi.first.wpilibj.Timer;
import edu.wpi.first.wpilibj2.command.Command;
import edu.wpi.first.wpilibj2.command.Commands;
import frc.robot.commands.PidToPose.PidToPoseCommand;
import frc.robot.lib.AprilTags;
import frc.robot.subsystems.CommandSwerveDrivetrain;

/**
 * Odometry test auto ("OdometryShootout"): drive a fixed pattern of stops in front of a tag on a chosen pose
 * estimate, and stop still at each corner so analysis can measure where the robot really ended up.
 *
 * <p>The pose it drives on comes from {@link #setPoseSource}: RobotContainer gives it OdometryMonitor.drivePose(),
 * which is the fused pose unless a DRIVE_ON_* experiment switch picks a shadow (vision only, vision + IMU, slip-aware
 * hybrid). Everything else on the robot keeps the fused pose. The same auto is run once per source; the runner
 * flips the switch between runs (docs/experiments/drivetrain/odometry-shootout/runs.toml).
 *
 * <p>Pattern, in the tag's frame (out = straight out from the tag, side = along its face), from a start 2.5 m out:
 * (0, 0) -> (0, +1.2) -> (+1.0, +1.2) -> (+1.0, -1.2) -> (0, -1.2) -> (0, 0), once at a gentle 1.5 m/s and 2 m/s^2,
 * then again at 3 m/s and 6 m/s^2 (hard starts and stops: slip). The robot faces the tag throughout so vision stays
 * available. At each corner it settles for {@link #SETTLE_S}, then holds still for {@link #HOLD_S}
 * ({@code Shootout/Phase} = "Hold"): analysis takes the robot's true position from the cameras while it is still and
 * compares it with the corner it was asked to stop at.
 *
 * <p>Safety: if the pose it drives on is more than {@link #ABORT_DISAGREE_M} from the fused pose, it stops and ends
 * ({@code Shootout/Aborted}).
 */
public class OdometryShootoutCommand extends Command {
    public static final int TAG_ID = 10;
    static final double START_OUT_M = 2.5;
    static final double[][] PATTERN = {{0, 0}, {0, 1.2}, {1.0, 1.2}, {1.0, -1.2}, {0, -1.2}, {0, 0}};
    static final double[][] LAPS = {{1.5, 2.0}, {3.0, 6.0}};   // {max speed m/s, max accel m/s^2}
    static final double KP = 3.0;                // (m/s) per m
    static final double ARRIVE_M = 0.03;
    static final double LEG_TIMEOUT_S = 5.0;
    static final double SETTLE_S = 0.6;
    static final double HOLD_S = 1.0;
    static final double ABORT_DISAGREE_M = 0.75;

    private static Supplier<Pose2d> poseSource = null;

    /** RobotContainer calls this once with OdometryMonitor's drivePose. */
    public static void setPoseSource(Supplier<Pose2d> source) {
        poseSource = source;
    }

    private enum Phase { DRIVE, SETTLE, HOLD }

    private final CommandSwerveDrivetrain drivetrain;
    private final SwerveRequest.FieldCentricFacingAngle request = new SwerveRequest.FieldCentricFacingAngle()
            .withForwardPerspective(ForwardPerspectiveValue.BlueAlliance)
            .withHeadingPID(10.0, 0.0, 0.2);

    private int lap, corner;
    private Phase phase;
    private double phaseStart;
    private double lastT;
    private Translation2d cmdVel = Translation2d.kZero;
    private boolean done, aborted;

    public OdometryShootoutCommand(CommandSwerveDrivetrain drivetrain) {
        this.drivetrain = drivetrain;
        addRequirements(drivetrain);
    }

    /** The corner pose for a pattern entry, from the tag pose. Package-private and pure for tests. */
    static Translation2d cornerFor(Pose2d tag, double out, double side) {
        Translation2d normal = new Translation2d(1.0, tag.getRotation());
        Translation2d along = new Translation2d(1.0, tag.getRotation().plus(Rotation2d.kCCW_90deg));
        return tag.getTranslation().plus(normal.times(START_OUT_M + out)).plus(along.times(side));
    }

    /** Drive to the start corner on the fused pose, then run the pattern. */
    public static Command create(CommandSwerveDrivetrain drivetrain) {
        Supplier<Pose2d> start = () -> {
            Pose2d tag = AprilTags.getAprilTagPose(TAG_ID);
            return new Pose2d(cornerFor(tag, 0, 0), tag.getRotation().plus(Rotation2d.k180deg));
        };
        return Commands.sequence(
                Commands.runOnce(() -> Logger.recordOutput("Shootout/Phase", "Positioning")),
                new PidToPoseCommand.Builder(start, drivetrain, "Shootout_Start").withTolerance(2.0).build()
                        .withTimeout(4.0),
                new OdometryShootoutCommand(drivetrain))
                .finallyDo(() -> Logger.recordOutput("Shootout/Phase", "Done"));
    }

    private Pose2d pose() {
        return poseSource != null ? poseSource.get() : drivetrain.getState().Pose;
    }

    @Override
    public void initialize() {
        lap = 0;
        corner = 1;
        done = false;
        aborted = false;
        cmdVel = Translation2d.kZero;
        lastT = Timer.getFPGATimestamp();
        enter(Phase.DRIVE);
    }

    private void enter(Phase p) {
        phase = p;
        phaseStart = Timer.getFPGATimestamp();
        Logger.recordOutput("Shootout/Phase", p == Phase.HOLD ? "Hold" : p == Phase.SETTLE ? "Settle" : "Drive");
        Logger.recordOutput("Shootout/Lap", lap);
        Logger.recordOutput("Shootout/Corner", corner);
    }

    @Override
    public void execute() {
        double now = Timer.getFPGATimestamp();
        double dt = Math.max(1e-3, Math.min(0.1, now - lastT));
        lastT = now;

        Pose2d tag = AprilTags.getAprilTagPose(TAG_ID);
        Translation2d target = cornerFor(tag, PATTERN[corner][0], PATTERN[corner][1]);
        Pose2d est = pose();
        Pose2d fused = drivetrain.getState().Pose;
        Logger.recordOutput("Shootout/Target", new Pose2d(target, tag.getRotation().plus(Rotation2d.k180deg)));
        Logger.recordOutput("Shootout/DrivePose", est);
        Logger.recordOutput("Shootout/DrivePoseMinusFusedMeters", est.getTranslation().getDistance(fused.getTranslation()));

        if (est.getTranslation().getDistance(fused.getTranslation()) > ABORT_DISAGREE_M) {
            aborted = true;
            Logger.recordOutput("Shootout/Aborted", true);
            return;
        }

        Translation2d error = target.minus(est.getTranslation());
        Translation2d want;
        double maxSpeed = LAPS[lap][0], maxAccel = LAPS[lap][1];
        switch (phase) {
            case HOLD:
                want = Translation2d.kZero;
                break;
            case SETTLE:
                want = clampNorm(error.times(KP), 0.5);
                break;
            default:
                want = clampNorm(error.times(KP), maxSpeed);
        }
        // acceleration limit on the commanded velocity (the fast lap's limit is high on purpose: slip)
        Translation2d dv = want.minus(cmdVel);
        cmdVel = cmdVel.plus(clampNorm(dv, maxAccel * dt));

        Rotation2d facing = tag.getTranslation().minus(fused.getTranslation()).getAngle();
        drivetrain.setControl(request.withVelocityX(cmdVel.getX()).withVelocityY(cmdVel.getY())
                .withTargetDirection(facing));

        double inPhase = now - phaseStart;
        switch (phase) {
            case DRIVE:
                if (error.getNorm() < ARRIVE_M || inPhase > LEG_TIMEOUT_S) {
                    Logger.recordOutput("Shootout/LegTimedOut", inPhase > LEG_TIMEOUT_S);
                    enter(Phase.SETTLE);
                }
                break;
            case SETTLE:
                if (inPhase > SETTLE_S) {
                    cmdVel = Translation2d.kZero;
                    enter(Phase.HOLD);
                }
                break;
            case HOLD:
                if (inPhase > HOLD_S) {
                    corner++;
                    if (corner >= PATTERN.length) {
                        corner = 1;
                        lap++;
                        if (lap >= LAPS.length) {
                            done = true;
                            return;
                        }
                    }
                    enter(Phase.DRIVE);
                }
                break;
        }
    }

    private static Translation2d clampNorm(Translation2d v, double max) {
        double n = v.getNorm();
        return n > max && n > 1e-9 ? v.times(max / n) : v;
    }

    @Override
    public void end(boolean interrupted) {
        drivetrain.setControl(new SwerveRequest.SwerveDriveBrake());
    }

    @Override
    public boolean isFinished() {
        return done || aborted;
    }
}
