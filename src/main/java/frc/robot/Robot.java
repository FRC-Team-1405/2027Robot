// Copyright (c) FIRST and other WPILib contributors.
// Open Source Software; you can modify and/or share it under the terms of
// the WPILib BSD license file in the root directory of this project.

package frc.robot;

import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;

import com.ctre.phoenix6.HootAutoReplay;

import edu.wpi.first.wpilibj.DataLogManager;
import edu.wpi.first.wpilibj.DriverStation;
import edu.wpi.first.wpilibj.RobotBase;
import edu.wpi.first.wpilibj.Timer;
import edu.wpi.first.wpilibj2.command.Command;
import edu.wpi.first.wpilibj2.command.CommandScheduler;
import frc.robot.util.LoopTimings;
import frc.robot.constants.FeatureSwitches;
import frc.robot.util.PerformanceProfile;
import frc.robot.util.PeriodicGate;
import frc.robot.util.GamePeriod;

import org.littletonrobotics.junction.LogFileUtil;
import org.littletonrobotics.junction.LoggedRobot;
import org.littletonrobotics.junction.Logger;
import org.littletonrobotics.junction.networktables.NT4Publisher;
import org.littletonrobotics.junction.wpilog.WPILOGReader;
import org.littletonrobotics.junction.wpilog.WPILOGWriter;

public class Robot extends LoggedRobot {
    private Command m_autonomousCommand;

    private final RobotContainer m_robotContainer;

    private final PeriodicGate dashboardGate = new PeriodicGate();

    private final frc.robot.util.RuntimeDiagnostics diagnostics = new frc.robot.util.RuntimeDiagnostics();
    private HootAutoReplay m_timeAndJoystickReplay;
    private final frc.robot.diagnostics.CanHealth canHealth = new frc.robot.diagnostics.CanHealth();

    // TODO(2027): Verify autonomous duration for 2027 game rules (was 20.0s in 2026).
    private static final double AUTO_DURATION = 20.0;
    private static Timer autoTimer = new Timer();

    public Robot() {
        // ── AdvantageKit setup — must run before any other initialization ──────
        Logger.recordMetadata("ProjectName", "2027Robot");
        Logger.recordMetadata("FeatureSwitches", PerformanceProfile.describe());
        // Which code this log came from: check out GitSHA to replay a match with the code that ran in it.
        Logger.recordMetadata("GitSHA", BuildConstants.GIT_SHA);
        Logger.recordMetadata("GitBranch", BuildConstants.GIT_BRANCH);
        Logger.recordMetadata("GitDate", BuildConstants.GIT_DATE);
        Logger.recordMetadata("BuildDate", BuildConstants.BUILD_DATE);
        Logger.recordMetadata("GitDirty", switch (BuildConstants.DIRTY) {
            case 0 -> "All changes committed";
            case 1 -> "Uncommitted changes";
            default -> "Unknown";
        });
        if (!FeatureSwitches.PHOENIX_SIGNAL_LOGGING) {
            com.ctre.phoenix6.SignalLogger.enableAutoLogging(false);
            com.ctre.phoenix6.SignalLogger.stop();
        }
        Logger.recordMetadata("RuntimeType", getRuntimeType().toString());

        if (isReal()) {
            Logger.addDataReceiver(new WPILOGWriter("/home/lvuser/logs"));
            Logger.addDataReceiver(new NT4Publisher());
        } else {
            // Check only the explicit AKIT_LOG_PATH env var — NOT the AdvantageScope temp file.
            // findReplayLog() checks both, which caused any open AS log to silently hijack
            // simulateJava into replay mode (no NT4Publisher → no NT entries). Now:
            //   • simulateJava with no env var  → live sim + NT (normal dev workflow)
            //   • ./gradlew replayWatch         → sets AKIT_LOG_PATH before calling simulateJava
            //   • AKIT_LOG_PATH=path simulateJava → explicit one-shot replay
            String logPath = System.getenv("AKIT_LOG_PATH");
            if (logPath != null) {
                setUseTiming(false);
                Logger.setReplaySource(new WPILOGReader(logPath));
                Logger.addDataReceiver(new WPILOGWriter(LogFileUtil.addPathSuffix(logPath, "_sim")));
            } else {
                Logger.addDataReceiver(new NT4Publisher());
                // Opt-in .wpilog from a laptop simulation (see frc.robot.sim.ScriptedMatch and
                // coprocessor/sim/README.md). Named in UTC like a roboRIO log, because LogBench
                // pairs a log with Pi recordings by the wall-clock time in its name.
                String simLogDir = System.getenv("SIM_LOG_DIR");
                if (simLogDir != null && !simLogDir.isBlank()) {
                    String stamp = DateTimeFormatter.ofPattern("yy-MM-dd_HH-mm-ss").withZone(ZoneOffset.UTC)
                            .format(Instant.now());
                    Logger.addDataReceiver(new WPILOGWriter(simLogDir + "/akit_" + stamp + "_simmatch.wpilog"));
                }
            }
        }

        Logger.start();

        // CTRE Hoot replay — initialized after Logger.start() per AKit guidance
        if (!isReal() || FeatureSwitches.PHOENIX_SIGNAL_LOGGING) {
            m_timeAndJoystickReplay = new HootAutoReplay()
                    .withTimestampReplay()
                    .withJoystickReplay();
        }

        if (RobotBase.isReal()) {
            // logNetworkTables() implicitly starts the logger when absent, so establish
            // the explicit directory first (otherwise WPILib may choose a USB/default path).
            DataLogManager.start("/home/lvuser/logs");
            DataLogManager.logNetworkTables(FeatureSwitches.LOG_NETWORKTABLES_TO_WPILOG);
            DriverStation.startDataLog(DataLogManager.getLog());
        }

        DriverStation.silenceJoystickConnectionWarning(FeatureSwitches.QUIET_JOYSTICK_WARNINGS);
        CommandScheduler.getInstance().setPeriod(
                FeatureSwitches.QUIET_SCHEDULER_OVERRUN_WARNINGS ? 1.0 : getPeriod());
        m_robotContainer = new RobotContainer();

        var modules = m_robotContainer.drivetrain.getModules();
        for (int i = 0; i < modules.length; i++) {
            frc.robot.power.PowerTelemetry.register(modules[i].getDriveMotor(), "Drive " + i, "Drivetrain");
            frc.robot.power.PowerTelemetry.register(modules[i].getSteerMotor(), "Steer " + i, "Drivetrain");
        }
        // Declarations let replay consume new power inputs without creating mechanism hardware.
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.INTAKE_MOTOR, "Intake Deploy", "Intake");
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.PICKUP_MOTOR, "Pickup", "Pickup");
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.HOPPER_MOTOR, "Hopper", "Hopper");
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.INDEXER_MOTOR, "Indexer", "Indexer");
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.SHOOTER_MOTOR_1, "Shooter Motor1", "Shooter");
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.SHOOTER_MOTOR_2, "Shooter Motor2", "Shooter");
        frc.robot.power.PowerTelemetry.declare("rio", Constants.CANBus.SHOOTER_MOTOR_3, "Shooter Motor3", "Shooter");
        frc.robot.power.PowerTelemetry.initialize();

        if (RobotBase.isReal()) watchCanDevices();

        GamePeriod.elasticInit();
    }

    /** Every device on the CAN bus, for LogBench's CAN Bus page. Add new devices here. */
    private void watchCanDevices() {
        var drive = frc.robot.generated.TunerConstants.kCANBus;
        String[] corners = {"FL", "FR", "BL", "BR"}; // same order as TunerConstants.createDrivetrain
        var modules = m_robotContainer.drivetrain.getModules();
        for (int i = 0; i < modules.length; i++) {
            canHealth.talon(drive, modules[i].getDriveMotor().getDeviceID(), corners[i] + " drive")
                    .talon(drive, modules[i].getSteerMotor().getDeviceID(), corners[i] + " steer")
                    .cancoder(drive, modules[i].getEncoder().getDeviceID(), corners[i] + " encoder");
        }
        canHealth.pigeon(drive, frc.robot.generated.TunerConstants.DrivetrainConstants.Pigeon2Id, "Gyro");

        var rio = new com.ctre.phoenix6.CANBus("rio");
        canHealth.talon(rio, Constants.CANBus.INTAKE_MOTOR, "Intake deploy")
                .talon(rio, Constants.CANBus.PICKUP_MOTOR, "Pickup")
                .talon(rio, Constants.CANBus.HOPPER_MOTOR, "Hopper")
                .talon(rio, Constants.CANBus.INDEXER_MOTOR, "Indexer")
                .talon(rio, Constants.CANBus.SHOOTER_MOTOR_1, "Shooter 1")
                .talon(rio, Constants.CANBus.SHOOTER_MOTOR_2, "Shooter 2")
                .talon(rio, Constants.CANBus.SHOOTER_MOTOR_3, "Shooter 3");
    }

    @Override
    protected void loopFunc() {
        long start = System.nanoTime();
        try {
            super.loopFunc();
        } finally {
            // Includes WPILib dashboard updates and epoch printing outside robotPeriodic.
            diagnostics.recordLoop((System.nanoTime() - start) / 1e6, getPeriod() * 1000);
        }
    }

    private void resetSubsystems_init() {
        CommandScheduler.getInstance().schedule(m_robotContainer.indexer.runStopIndexer());
        CommandScheduler.getInstance().schedule(m_robotContainer.hopper.runStopHopper());
    }

    private void resetSubsystems_disable() {
        CommandScheduler.getInstance().schedule(m_robotContainer.shooter.stopShooter());
        CommandScheduler.getInstance().schedule(m_robotContainer.indexer.runStopIndexer());
        CommandScheduler.getInstance().schedule(m_robotContainer.hopper.runStopHopper());
    }

    private static void startAutoTimer() {
        autoTimer.reset();
        autoTimer.start();
    }

    @Override
    public void robotPeriodic() {
        long loopStart = LoopTimings.begin();
        long t = LoopTimings.begin();
        if (m_timeAndJoystickReplay != null) m_timeAndJoystickReplay.update();
        LoopTimings.end("Timing/PhoenixReplay", t);
        t = LoopTimings.begin();
        m_robotContainer.correctOdometry();
        LoopTimings.end("Timing/CorrectOdometry", t);
        t = LoopTimings.begin();
        long schedulerStart = System.nanoTime();
        CommandScheduler.getInstance().run();
        diagnostics.recordScheduler((System.nanoTime() - schedulerStart) / 1e6, getPeriod() * 1000);
        LoopTimings.end("Timing/CommandScheduler", t);
        t = LoopTimings.begin();
        frc.robot.power.PowerTelemetry.periodic();
        LoopTimings.end("Timing/PowerTelemetry", t);
        t = LoopTimings.begin();
        frc.robot.util.CoprocessorHealthLogger.periodic(); // Orange Pi + recorder health into the log
        LoopTimings.end("Timing/CoprocessorHealthLogger", t);
        frc.robot.util.RioSystemStats.periodic(); // roboRIO CPU/memory/ethernet into the log
        t = LoopTimings.begin();
        canHealth.periodic(); // which CAN devices are talking, for LogBench's CAN Bus page
        LoopTimings.end("Timing/CanHealth", t);
        diagnostics.updateControllers();
        frc.robot.util.WallClockEpoch.periodic(); // which roboRIO boot this log is (LogBench ties Pi frames to it)
        t = LoopTimings.begin();
        // Keep the coprocessor clock reference at its original cadence.
        RobotContainer.publishRobotData();
        if (!RobotBase.isReal() || !FeatureSwitches.ROBOT_DASHBOARD_10_HZ || dashboardGate.ready(Timer.getFPGATimestamp(), 0.1)) {
            RobotContainer.updateNT();
            m_robotContainer.drivetrain.publishDriveOutputVoltage();
            m_robotContainer.drivetrain.publishMotorCurrent();
            m_robotContainer.drivetrain.publishDrivePidErrors();
            m_robotContainer.drivetrain.publishDistanceToHub();
            m_robotContainer.intake.publishMotorCurrents();
        }
        LoopTimings.end("Timing/Publishing", t);
        t = LoopTimings.begin();
        LoopTimings.mirrorTracer();
        LoopTimings.end("Timing/TracerMirror", t);
        LoopTimings.end("Timing/RobotPeriodic", loopStart);
    }

    @Override
    public void disabledInit() {
        if (RobotBase.isReal()) {
            DataLogManager.getLog().flush();
        }
        resetSubsystems_disable();
    }

    @Override
    public void disabledPeriodic() {}

    @Override
    public void disabledExit() {}

    @Override
    public void autonomousInit() {
        resetSubsystems_init();
        startAutoTimer();

        m_autonomousCommand = m_robotContainer.getAutonomousCommand();
        if (m_autonomousCommand != null) {
            CommandScheduler.getInstance().schedule(m_autonomousCommand);
        }
    }

    @Override
    public void autonomousPeriodic() {
    }

    @Override
    public void autonomousExit() {}

    @Override
    public void teleopInit() {
        if (m_autonomousCommand != null) {
            CommandScheduler.getInstance().cancel(m_autonomousCommand);
        }
        GamePeriod.elasticTeleopInit();
        resetSubsystems_init();
    }

    @Override
    public void teleopPeriodic() {
        GamePeriod.elasticPeriodic();
    }

    @Override
    public void teleopExit() {}

    @Override
    public void testInit() {
        CommandScheduler.getInstance().cancelAll();
    }

    @Override
    public void testPeriodic() {}

    @Override
    public void testExit() {}

    @Override
    public void simulationPeriodic() {
        // IO sim classes manage their own physics — no global sim runner needed.
        frc.robot.sim.ScriptedMatch.update(); // no-op unless SIM_MATCH_SCRIPT is set
    }

    public static double getAutonomousTimeLeft() {
        double fmsTime = Timer.getMatchTime();
        if (fmsTime >= 0) return fmsTime;
        return Math.max(AUTO_DURATION - autoTimer.get(), 0);
    }
}
