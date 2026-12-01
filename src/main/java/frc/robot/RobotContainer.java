// Copyright (c) FIRST and other WPILib contributors.
// Open Source Software; you can modify and/or share it under the terms of
// the WPILib BSD license file in the root directory of this project.

package frc.robot;

import java.util.Arrays;
import java.util.List;
import java.util.Set;
import java.util.function.Supplier;

import com.ctre.phoenix6.swerve.SwerveRequest;

import edu.wpi.first.math.VecBuilder;
import edu.wpi.first.math.geometry.Pose2d;
import edu.wpi.first.networktables.NetworkTableInstance;
import edu.wpi.first.networktables.StructPublisher;
import edu.wpi.first.wpilibj.RobotController;
import edu.wpi.first.wpilibj.smartdashboard.SmartDashboard;
import org.littletonrobotics.junction.Logger;
import edu.wpi.first.wpilibj2.command.Command;
import edu.wpi.first.wpilibj2.command.Commands;
import edu.wpi.first.wpilibj2.command.InstantCommand;
import edu.wpi.first.wpilibj2.command.SequentialCommandGroup;
import edu.wpi.first.wpilibj2.command.button.CommandXboxController;
import edu.wpi.first.wpilibj2.command.button.RobotModeTriggers;
import edu.wpi.first.wpilibj2.command.button.Trigger;
import frc.robot.Constants.HoodPreferences.HoodAngles;
import frc.robot.Constants.ShooterPreferences;
import frc.robot.commands.DriveToHubDistance;
import frc.robot.commands.RumbleJoystick;
import frc.robot.commands.SetHoodPosition;
import frc.robot.commands.Autos.AutoCommands;
import frc.robot.commands.Autos.CommandsForAutos;
import frc.robot.commands.Autos.Full_Autos;
import frc.robot.commands.Shooter.AutoFire;
import frc.robot.constants.ExperimentSwitches;
import frc.robot.constants.FeatureSwitches;
import frc.robot.constants.FieldConstants;
import frc.robot.generated.TunerConstants;
import frc.robot.lib.AprilTags;
import frc.robot.lib.CommandTracker;
import edu.wpi.first.wpilibj.RobotBase;
import frc.robot.subsystems.AdjustableHood;
import frc.robot.subsystems.CommandSwerveDrivetrain;
import frc.robot.subsystems.HoodIO;
import frc.robot.subsystems.HoodIOSim;
import frc.robot.subsystems.HoodIOServo;
import frc.robot.subsystems.HopperIO;
import frc.robot.subsystems.HopperIOSim;
import frc.robot.subsystems.HopperIOTalonFX;
import frc.robot.subsystems.Hopper;
import frc.robot.subsystems.IndexerIO;
import frc.robot.subsystems.IndexerIOSim;
import frc.robot.subsystems.IndexerIOTalonFX;
import frc.robot.subsystems.Indexer;
import frc.robot.subsystems.IntakeIO;
import frc.robot.subsystems.IntakeIOSim;
import frc.robot.subsystems.IntakeIOTalonFX;
import frc.robot.subsystems.Intake;
import frc.robot.subsystems.MoveMode;
import frc.robot.subsystems.PickupIO;
import frc.robot.subsystems.PickupIOSim;
import frc.robot.subsystems.PickupIOTalonFX;
import frc.robot.subsystems.Pickup;
import frc.robot.subsystems.ShooterIO;
import frc.robot.subsystems.ShooterIOSim;
import frc.robot.subsystems.ShooterIOTalonFX;
import frc.robot.subsystems.ShootMode;
import frc.robot.subsystems.ShootMode.Mode;
import frc.robot.subsystems.Shooter;
import frc.robot.subsystems.SwerveFeatures;
import frc.robot.subsystems.vision.Vision;
import frc.robot.subsystems.vision.Vision.VisionSample;
import frc.robot.subsystems.vision.VisionConstants;
import frc.robot.subsystems.vision.VisionIO;
import frc.robot.subsystems.vision.VisionIOPhotonVision;
import frc.robot.subsystems.vision.VisionIOSim;

public class RobotContainer {
        private final SwerveRequest.SwerveDriveBrake brake = new SwerveRequest.SwerveDriveBrake();
        private final SwerveRequest.PointWheelsAt point = new SwerveRequest.PointWheelsAt();

        private final Telemetry logger = new Telemetry(SwerveFeatures.MaxSpeed);

        private final CommandXboxController driverJoystick = new CommandXboxController(0);
        private final CommandXboxController operatorJoystick = new CommandXboxController(1);
        private final CommandXboxController shooterJoystick = new CommandXboxController(2);

        public final CommandSwerveDrivetrain drivetrain = TunerConstants.createDrivetrain();

        // Vision publishers
        StructPublisher<Pose2d> cameraEstimatedPosePublisher1 = NetworkTableInstance.getDefault()
                        .getStructTopic("Camera1_EstimatedPose", Pose2d.struct).publish();
        StructPublisher<Pose2d> cameraEstimatedPosePublisher2 = NetworkTableInstance.getDefault()
                        .getStructTopic("Camera2_EstimatedPose", Pose2d.struct).publish();
        List<StructPublisher<Pose2d>> cameraEstimatedPosesPublisher = Arrays.asList(cameraEstimatedPosePublisher1,
                        cameraEstimatedPosePublisher2);

        public Indexer indexer = new Indexer(
                        RobotBase.isReal() ? new IndexerIOTalonFX() : new IndexerIOSim());
        public final AdjustableHood hood = new AdjustableHood(
                        RobotBase.isReal() ? new HoodIOServo() : new HoodIOSim());
        public final Hopper hopper = new Hopper(
                        RobotBase.isReal() ? new HopperIOTalonFX() : new HopperIOSim());
        public final Intake intake = new Intake(
                        RobotBase.isReal() ? new IntakeIOTalonFX() : new IntakeIOSim());
        public final Pickup pickup = new Pickup(
                        RobotBase.isReal() ? new PickupIOTalonFX() : new PickupIOSim());
        private final Vision vision = new Vision(buildVisionIOs());
        // Logging only (ExperimentSwitches.IMU_ODOMETRY_LOGGING): IMU beside the wheels. Real and sim both use the
        // CTRE devices (CTRE simulates the Pigeon).
        private final frc.robot.subsystems.odometry.OdometryMonitor odometryMonitor =
                        new frc.robot.subsystems.odometry.OdometryMonitor(
                                        new frc.robot.subsystems.odometry.OdometrySensorsIOCtre(drivetrain),
                                        drivetrain.getKinematics(), drivetrain.getModuleLocations(),
                                        () -> drivetrain.getState().Pose);
        private final SwerveFeatures swerveFeatures = new SwerveFeatures(drivetrain);
        MoveMode moveMode = new MoveMode();
        public Shooter shooter = new Shooter(
                        RobotBase.isReal() ? new ShooterIOTalonFX() : new ShooterIOSim(),
                        operatorJoystick, moveMode.setToStandardMode());
        ShootMode shootMode = new ShootMode(drivetrain, swerveFeatures, intake, indexer, shooter, driverJoystick);
        public final CommandsForAutos commandsForAutos = new CommandsForAutos(drivetrain,
                        intake,
                        pickup,
                        hopper,
                        indexer,
                        shooter,
                        hood);
        public final Full_Autos full_Autos = new Full_Autos(commandsForAutos);

        private static VisionIO[] buildVisionIOs() {
                if (RobotBase.isReal()) {
                        VisionIO[] ios = new VisionIO[VisionConstants.CONFIGS.length];
                        for (int i = 0; i < VisionConstants.CONFIGS.length; i++) {
                                ios[i] = new VisionIOPhotonVision(VisionConstants.CONFIGS[i]);
                        }
                        return ios;
                } else {
                        VisionIO[] ios = new VisionIO[VisionConstants.CONFIGS.length];
                        for (int i = 0; i < VisionConstants.CONFIGS.length; i++) {
                                ios[i] = new VisionIOSim(VisionConstants.CONFIGS[i].name());
                        }
                        return ios;
                }
        }

        public RobotContainer() {
                frc.robot.commands.OdometryShootoutCommand.setPoseSource(this::shootoutDrivePose);
                configureBindings();
                // configureBindings_CTReDefault();
                drivetrain.configureAutoBuilder();
                full_Autos.registerAutos(commandsForAutos);
                AutoCommands.setupAutoChooser(drivetrain, intake, hopper, indexer, shooter, hood,
                                swerveFeatures, commandsForAutos);
                AprilTags.publishTags(AprilTags.getAprilTagFieldLayout());
                drivetrain.initOverridePose();
        }

        public Command getAutonomousCommand() {
                return AutoCommands.getAutonomousCommand();
        }

        /** XY stddev multiplier for vision while a wheel slip is recent (SLIP_AWARE_VISION_TRUST). 0.33 makes a
         *  sample at 2 m (0.15 m) close about 67% of the gap instead of 40%. TODO(2027): set from the shootout. */
        static final double SLIP_VISION_STDDEV_SCALE = 0.33;

        /** The pose the odometry-shootout auto drives on (fused unless a DRIVE_ON_* switch picks a shadow). */
        public Pose2d shootoutDrivePose() {
                return odometryMonitor.drivePose();
        }

        public void correctOdometry() {
                // if (SIMULATE_VISION_FAILURES){
                // int percentageFramesToDrop = 80;
                // Random rnd = new Random();

                // if(rnd.nextInt(100) < percentageFramesToDrop){
                // return;
                // }
                // }

                List<VisionSample> visionSamples = vision.flushSamples();
                vision.updateSpeeds(drivetrain.getState().Speeds);
                // Heading for the heading-based pose solvers (VISION_TRIG_SOLVE_FALLBACK, PoseSolverComparison).
                vision.setHeading(edu.wpi.first.wpilibj.Timer.getFPGATimestamp(),
                                drivetrain.getState().Pose.getRotation());
                // System.out.println("vision sample count: " + visionSamples.size());
                boolean slipAware = ExperimentSwitches.SLIP_AWARE_VISION_TRUST.get();
                for (var sample : visionSamples) {

                        // P1: Smooth theta stddev - use a LerpTable curve instead of binary threshold.
                        // OFF (2026 behavior): weight > 0.9 -> 10.0 rad, else 99999.0 (binary jump).
                        // ON: smooth monotonically decreasing curve from 99999 -> 5 as weight -> 1.
                        double thetaStddev;
                        if (FeatureSwitches.VISION_SMOOTH_THETA_STDDEV) {
                                thetaStddev = VisionConstants.Filtering.THETA_STDDEV_WEIGHT_COEFFICIENT.lerp(sample.weight());
                        } else {
                                // 2026 baseline: binary threshold
                                thetaStddev = sample.weight() > 0.9 ? 10.0 : 99999.0;
                        }

                        // P2: Distance-based XY stddev - more principled than 0.1/weight area-proxy.
                        // OFF (2026 behavior): 0.1 / sample.weight()
                        // ON: LerpTable keyed on actual camera-to-tag distance (meters)
                        double xyStddev;
                        if (FeatureSwitches.VISION_DISTANCE_BASED_STDDEV) {
                                xyStddev = VisionConstants.Filtering.DISTANCE_XY_STDDEV.lerp(sample.avgDistanceMeters());
                        } else {
                                xyStddev = 0.1 / sample.weight();
                        }

                        // Slip-aware vision trust: while the wheels are slipping (or just were), the odometry is
                        // the thing that's wrong, so let vision pull harder. ExperimentSwitches.SLIP_AWARE_VISION_TRUST.
                        if (slipAware && odometryMonitor.slipRecently()) {
                                xyStddev *= SLIP_VISION_STDDEV_SCALE;
                        }

                        drivetrain.addVisionMeasurement(
                                        sample.pose(),
                                        sample.timestamp(),
                                        VecBuilder.fill(xyStddev, xyStddev, thetaStddev));
                        odometryMonitor.addVisionSample(sample.pose(), sample.timestamp(), xyStddev);

                        // P2: Log correction magnitude (distance between vision estimate and
                        // current odometry pose) for AdvantageScope tuning.
                        if (FeatureSwitches.VISION_EXTENDED_NT_LOGGING) {
                                Pose2d odomNow = drivetrain.getState().Pose;
                                double correctionMag = sample.pose().getTranslation()
                                                .getDistance(odomNow.getTranslation());
                                // Logger.recordOutput writes into the AKit WPILog so replay
                                // diffs for SMOOTH_THETA_STDDEV and DISTANCE_BASED_STDDEV
                                // are captured.  SmartDashboard.putNumber() only goes to NT
                                // and is invisible in replay logs.
                                Logger.recordOutput("Vision/CorrectionMagnitude", correctionMag); // TODO determine if this also logs to NT and if it doesn't we need a generic solution to this problem
                                Logger.recordOutput("Vision/XYStddev", xyStddev);
                                Logger.recordOutput("Vision/ThetaStddev", thetaStddev);
                        }
                }

                Pose2d visionPose = null;
                Pose2d odomPose = drivetrain.getState().Pose;
                for (int i = 0; i < 2; i++) {
                        if (i + 1 <= visionSamples.size()) {
                                cameraEstimatedPosesPublisher.get(i).set(visionSamples.get(i).pose());
                                visionPose = visionSamples.get(i).pose();
                        }
                }

                // if (visionPose != null) {
                // double yawError = yawDiffDegrees(visionPose, odomPose);
                // yawErrorPub.set(yawError);
                // }
        }

        public static final double JOYSTICK_DEADBAND = 0.10;

        private void configureBindings() {
                // configure operator controls
                Command cmd;

                //
                // Operator Controls
                //
                RumbleJoystick.setPeriodChangeWarningOccasion(operatorJoystick);

                cmd = intake.runIntakeOut();
                // SmartDashboard.putData("Commands/RunIntakeOut", cmd);
                operatorJoystick.povUp().onTrue(cmd);
                cmd = intake.runIntakeIn();
                // SmartDashboard.putData("Commands/RunIntakeIn", cmd);
                operatorJoystick.povDown().onTrue(cmd);

                cmd = intake.runIntakeCenter();
                operatorJoystick.povLeft().onTrue(cmd);

                cmd = new InstantCommand(() -> intake.toggleIntakeMovementDisabledFlag(operatorJoystick));
                operatorJoystick.povRight().onTrue(cmd);

                operatorJoystick.y().onTrue(new SetHoodPosition(hood, HoodAngles.SHORT));
                operatorJoystick.b().onTrue(new SetHoodPosition(hood, HoodAngles.MEDIUM));
                operatorJoystick.a().onTrue(new SetHoodPosition(hood, HoodAngles.LONG));

                // Set Shooter Speeds

                // SHORT
                operatorJoystick.y().onTrue(new SequentialCommandGroup(new InstantCommand(
                                () -> SmartDashboard.putString("Shooter/AutoFireMode",
                                                "Short")),
                                shootMode.setMode(Mode.SHORT)));

                // MEDIUM
                operatorJoystick.b().onTrue(new SequentialCommandGroup(new InstantCommand(
                                () -> SmartDashboard.putString("Shooter/AutoFireMode",
                                                "Medium")),
                                shootMode.setMode(Mode.MEDIUM)));

                // LONG
                operatorJoystick.a().and(operatorJoystick.back()
                                .negate()).onTrue(new SequentialCommandGroup(
                                                new InstantCommand(
                                                                () -> SmartDashboard.putString("Shooter/AutoFireMode",
                                                                                "Long")),
                                                shootMode.setMode(Mode.LONG)));

                // LUDICROUS
                operatorJoystick.a().and(operatorJoystick.back()).onTrue(new SequentialCommandGroup(
                                new InstantCommand(
                                                () -> SmartDashboard.putString("Shooter/AutoFireMode",
                                                                "LUDICROUS")),
                                shootMode.setMode(Mode.LUDICROUS)));

                // DYNAMIC
                operatorJoystick.x().onTrue(new SequentialCommandGroup(new InstantCommand(
                                () -> SmartDashboard.putString("Shooter/AutoFireMode",
                                                "Dynamic")),
                                shootMode.setMode(Mode.DYNAMIC)));

                // Stop Shooter
                Command stopShooterAndDeployIntake = Commands.sequence(shooter.stopShooter(), indexer.runStopIndexer(),
                                intake.runIntakeOut());
                Command stopShooter = Commands.sequence(shooter.stopShooter(), indexer.runStopIndexer());

                if (FeatureSwitches.DEPLOY_INTAKE_WHEN_STOPPING_SHOOTER) {
                        operatorJoystick.rightBumper().onTrue(stopShooterAndDeployIntake);
                } else {
                        operatorJoystick.rightBumper().onTrue(stopShooter);
                }

                operatorJoystick.leftBumper().toggleOnTrue(intake.runIntakeCenter());

                // Bump mode (for crossing the bump)
                operatorJoystick.rightTrigger().onTrue(moveMode.setToBumpMode(drivetrain));

                // Exit Bump Mode
                operatorJoystick.leftTrigger().onTrue(moveMode.setToNormalMode());

                //
                // Driver Controls
                //
                RumbleJoystick.setPeriodChangeOccasion(driverJoystick);
                drivetrain.registerTelemetry(logger::telemeterize);

                // cmd = SwerveFeatures.teleopDriveCommand(drivetrain, moveMode,
                // driverJoystick).withName("Teleop Drive");
                // SmartDashboard.putData("Commands/TeleopDrive", cmd);
                // drivetrain.setDefaultCommand(
                // // Drivetrain will execute this command periodically
                // cmd);

                drivetrain.setDefaultCommand(
                                // Drivetrain will execute this command periodically
                                drivetrain.applyRequest(() -> SwerveFeatures.drive
                                                .withVelocityX(SwerveFeatures.MaxSpeed
                                                                * moveMode.selectSpeedMode(driverJoystick::getLeftY,
                                                                                true)
                                                                                .getAsDouble())
                                                .withVelocityY(SwerveFeatures.MaxSpeed
                                                                * moveMode.selectSpeedMode(
                                                                                driverJoystick::getLeftX, false)
                                                                                .getAsDouble())
                                                .withRotationalRate(
                                                                moveMode.selectRotationMode(driverJoystick, drivetrain,
                                                                                SwerveFeatures.MaxAngularRate)
                                                                                .getAsDouble())));

                // Zeroize/reset the field-centric heading on start and back press.
                driverJoystick.start().and(driverJoystick.back()).onTrue(
                                drivetrain.runOnce(drivetrain::seedFieldCentric));

                // Select speed mode
                driverJoystick.leftTrigger().onTrue(moveMode.setToSlowMode());
                driverJoystick.rightTrigger().onTrue(moveMode.setToFastMode());

                // for the 2 lines below, ex. Left trigger is held, and right trigger is tapped
                // quickly such that left trigger is still being held after right trigger is
                // tapped. MoveMode.currentSpeedMode would be SLOW, then FAST, *then SLOW
                // again*.
                driverJoystick.leftTrigger().and(
                                driverJoystick.rightTrigger().negate()).onTrue(moveMode.setToSlowMode());
                driverJoystick.rightTrigger().and(
                                driverJoystick.leftTrigger().negate()).onTrue(moveMode.setToFastMode());

                driverJoystick.leftTrigger().or(driverJoystick.rightTrigger()).onFalse(moveMode.setToNormalMode());

                // Select rotation mode
                // driverJoystick.y().onTrue(moveMode.setToStandardMode());
                // joystick.x().onTrue(moveMode.setToSnakeMode());
                // joystick.b().onTrue(moveMode.setToCompassMode());

                // Brake mode
                // cmd = drivetrain.applyRequest(() -> brake).withName("Brake Mode");
                // SmartDashboard.putData("Commands/BrakeMode", cmd);
                driverJoystick.b().whileTrue(drivetrain.applyRequest(() -> brake));

                // Auto Align
                // driverJoystick.x()
                // .whileTrue(
                // Commands.either(Commands.defer(() -> drivetrain.driveToPose(
                // () -> Optional.of(
                // FieldConstants.BLUE_HUB_SHOOT_CLOSE),
                // true), Set.of(drivetrain)),
                // Commands.none(),
                // MoveMode.inAllianceZone(drivetrain)));

                // Command driveToHubCommand = new DriveToHubDistance(drivetrain,
                // FieldConstants.ALLIANCE_HUB_POSITION,
                // ShooterPreferences.MEDIUM_DISTANCE);
                Supplier<Command> driveToDistanceCommand = () -> new DriveToHubDistance(drivetrain,
                                FieldConstants.ALLIANCE_HUB_POSITION,
                                shooter.getDistanceFromSpeed());

                driverJoystick.x()
                                .whileTrue(
                                                Commands.either(Commands.defer(driveToDistanceCommand,
                                                                Set.of(drivetrain)),
                                                                Commands.none(),
                                                                MoveMode.inAllianceZone(drivetrain)));

                // Point at hub toggle (STANDARD <-> POINT or POINT_VELOCITY_COMPENSATED).
                // Which point mode is active is controlled by the
                // "MoveMode/Use Velocity Compensated Point" NT toggle in Elastic Dashboard.
                driverJoystick.y().onTrue(moveMode.togglePointMode());

                Trigger hopperTrigger = new Trigger(() -> {
                        return indexer.isIndexerRunning();
                });
                hopperTrigger.onTrue(hopper.runForwardHopper());
                hopperTrigger.onFalse(hopper.runStopHopper());

                // Idle while the robot is disabled. This ensures the configured
                // neutral mode is applied to the drive motors while disabled.
                final var idle = new SwerveRequest.Idle();
                RobotModeTriggers.disabled().whileTrue(
                                drivetrain.applyRequest(() -> idle).ignoringDisable(true));

                // Run Intake (Pickup)
                // driverJoystick.leftBumper().onFalse(intake.runPickupStop());
                driverJoystick.leftBumper()
                                .whileTrue(new SequentialCommandGroup(new InstantCommand(
                                                () -> SmartDashboard.putBoolean("Pickup/PickupButtonPressed", true)),
                                                pickup.runPickupIn()))
                                .onFalse(new InstantCommand(
                                                () -> SmartDashboard.putBoolean("Pickup/PickupButtonPressed", false)));

                // Shoot - continuous auto-fire while held, with drivetrain brake.
                // Hopper is driven by hopperTrigger (follows indexer state).

                final Command shootCommand = AutoFire.teleop(shooter, indexer,
                                () -> ShooterPreferences.INDEXER_VELOCITY, intake);

                // when you fix the brake mode not allowing driver to manually adjust while
                // shooting bug,
                // uncomment this and add brakeCommand back to the commands.parrallel
                // final Command brakeCommand = drivetrain.applyRequest(() -> brake);

                // TODO allow driver to override brake mode while shooting so they can manually
                // adjust
                driverJoystick.rightBumper().and(
                                shootMode.isNonDynamicShootMode())
                                .whileTrue(shootCommand);

                //
                // Shooter Joystick (DEBUG) Controls
                //
                // A: spin up to whatever value is set in the Shooter/TestTargetRPS dashboard
                // slider
                if (FeatureSwitches.ENABLE_SHOOTER_TEST_CONTROLLER) {
                    shooterJoystick.a().onTrue(shooter.runShooterAtTestRPS());
                    // // B: stop shooter
                    shooterJoystick.b().onTrue(shooter.stopShooter());
                    // // Preset speeds
                    shooterJoystick.y().onTrue(shooter.runSetRequestedSpeed(() ->
                    ShooterPreferences.SHORT));
                    shooterJoystick.x().onTrue(shooter.runSetRequestedSpeed(() ->
                    ShooterPreferences.MEDIUM));
                }
                // // shooterJoystick.a().onTrue(shooter.runSetRequestedSpeed(() ->
                // // ShooterPreferences.LONG));
                // // Fire + stop
                // shooterJoystick.rightBumper().onTrue(
                // AutoFire.teleop(shooter, indexer, hopper,
                // () -> ShooterPreferences.INDEXER_VELOCITY));
                // shooterJoystick.rightBumper().onFalse(indexer.runStopIndexer());
        }

        public static double applyDeadband(double value) {
                return (Math.abs(value) < JOYSTICK_DEADBAND) ? 0.0 : value;
        }

        /** Update NetworkTables with active commands from CommandTracker */
        public static void updateNT() {
                var inst = NetworkTableInstance.getDefault();
                var table = inst.getTable("CommandTracker");

                // Write active commands
                int i = 0;
                for (Command cmd : CommandTracker.getRunning()) {
                        table.getEntry("cmd_" + i).setString(cmd.getName());
                        i++;
                }

                // Clear leftover slots
                for (int j = i; j < 2; j++) {
                        table.getEntry("cmd_" + j).setString("");
                }

                table.getEntry("count").setNumber(CommandTracker.getRunning().size());
        }

        public static void publishRobotData() {
                SmartDashboard.putNumber("Battery/BatteryVoltage", RobotController.getBatteryVoltage());
                SmartDashboard.putNumber("Battery/BrownoutVoltage", RobotController.getBrownoutVoltage());

                // The roboRIO's system clock is set from the Driver Station laptop on every
                // connect, so unlike the Orange Pi's batteryless RTC it stays accurate. Publish
                // it (UTC epoch ms) so coprocessors with no reliable clock of their own — see
                // coprocessor/orangepi-vision-recorder.py — can sync to it over NT instead of
                // needing internet access for NTP.
                NetworkTableInstance.getDefault().getTable("RobotTime").getEntry("WallClockMs")
                                .setInteger(System.currentTimeMillis());
        }
}
