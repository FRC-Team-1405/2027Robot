# 2027 Robot — FRC Team 1405

[2027Robot Github](https://github.com/FRC-Team-1405/2027Robot)

FRC robot code for the 2027 season. Built on WPILib 2026.2.1 with CTRE Phoenix6, PathPlanner, and PhotonVision.

## Robot testing baseline

Use `main` for the paired cameras on RightPi. Start with the
[stationary tag 10 check](docs/experiments/vision/quick-paired-camera-checks.md#stationary-tag-10-check)
before driving. See [branch status](docs/testing-baseline.md) for integrated and shelved work.

## Run an experiment

In VS Code, choose **Terminal → Run Task → Experiment Runner**. From the repo root,
`python experiment.py` opens the same picker. Select a plan to run it or analyze a
saved attempt. [Setup and recovery](tools/exprunner/README.md) cover both options.

Run `python logbench.py` to open a standalone LogBench server on the repo’s `logs/` folder.

## Repository layout

```
src/                  Robot code (WPILib layout) and the PathPlanner/Choreo files it deploys
docs/                 All documentation: guides, logging, vision, coprocessor, tools, experiments, ADRs (see docs/README.md)
notes/<MM-DD>/        Lab notebook, one folder per day (rough notes, screenshots; the cleaned-up record is in docs/experiments)
logs/<MM-DD>/         Robot logs, one folder per day. LOCAL ONLY: git-ignored, never committed (they are gigabytes)
tools/                Laptop tools: logbench, exprunner, camera-calibration, wpilog-utils, wpilog-janitor, vision-analyzer
coprocessor/          Orange Pi scripts, bootstrap and setup
resources/            Reference assets: AprilTag layouts, motor configs, dashboard layouts, camera calibration exports, Choreo files
TODO.md               The high-level to-do list, experiments to run first
```

`python tools/organize_logs.py` files new logs (from LogBench or a download) into `logs/<MM-DD>/`.

## Project Structure

```
src/main/java/frc/robot/
├── Robot.java               # Main robot class (extends LoggedRobot)
├── RobotContainer.java      # Subsystem instantiation and button bindings
├── Constants.java           # Tuning constants (PID gains, CAN IDs, etc.)
├── Telemetry.java           # Swerve drivetrain telemetry
├── commands/                # WPILib commands
├── subsystems/              # Robot subsystems (Shooter, Intake, Indexer, …)
│   └── vision/              # PhotonVision integration
├── constants/               # Feature switches, field layout, robot constants
├── generated/               # CTRE Tuner X generated swerve constants
├── lib/                     # Shared utilities (logging, simulation helpers, …)
└── sim/                     # Physics simulation profiles
```

## Building & Deploying

```bash
# Build
./gradlew build

# Deploy to roboRIO
./gradlew deploy

# Simulate (desktop)
./gradlew simulateJava
```

## Pushing to the repo

#### 1. Configure the Repository Remote
Open your terminal or Git Bash inside your local project folder and update the remote URL to use the team's secure SSH connection string:

```bash
git remote set-url origin git@github.com:FRC-Team-1405/2027Robot.git
```

**Answer 'yes' to the following prompt**
> Are you sure you want to continue connecting (yes/no/[fingerprint])?

#### 2. Install the Access Keys
To authenticate with the repository, you will need the correct access keys set up on your machine. 
* **Get** the keys directly from your software mentor. 
* Do **not** sign in with your personal GitHub account on the shared laptop.



## Feature Switches

`constants/FeatureSwitches.java` contains boolean flags to enable or disable
features at compile time (e.g. vision filters, debug logging, mechanical
protections). All flags default to the safe/2026-baseline state.

---

## AdvantageKit

[AdvantageKit](https://docs.advantagekit.org) (v26.0.2) is integrated for
structured telemetry logging and deterministic log replay.

### What it does

- **Logs all `@AutoLogOutput` fields** from every subsystem automatically each
  robot cycle, publishing them to NetworkTables and writing them to a `.wpilog`
  file on the roboRIO.
- **Enables log replay** — you can re-run robot code in simulation against a
  real match log, deterministically reproducing every sensor input and state
  change.

### Viewing logs

Open the `.wpilog` file created in `/home/lvuser/logs/` on the roboRIO with
[AdvantageScope](https://github.com/Mechanical-Advantage/AdvantageScope).
During a match or simulation you can also connect AdvantageScope to the robot's
live NetworkTables stream.

### Logging a new field

Add `@AutoLogOutput` to any `public` or package-private **instance field** in a
`SubsystemBase` subclass. Supported types include `boolean`, `int`, `double`,
`String`, `double[]`, `Pose2d`, `SwerveModuleState[]`, and other WPILib structs.

```java
import org.littletonrobotics.junction.AutoLogOutput;

public class MySubsystem extends SubsystemBase {

    @AutoLogOutput(key = "MySubsystem/IsActive")
    private boolean isActive = false;

    @AutoLogOutput(key = "MySubsystem/TargetRPS")
    private double targetRPS = 0.0;
}
```

The `key` is the path shown in AdvantageScope/NetworkTables under the
`AdvantageKit` root table.

You can also log one-off values anywhere in code with:

```java
Logger.recordOutput("MySubsystem/SomeValue", myValue);
```

### Current annotated fields

| Class      | Key                    | Type    |
|------------|------------------------|---------|
| `Shooter`  | `Shooter/TargetRPS`    | double  |
| `Shooter`  | `Shooter/Locked`       | boolean |
| `Shooter`  | `Shooter/WasLocked`    | boolean |
| `Shooter`  | `Shooter/ShotCount`    | int     |
| `Indexer`  | `Indexer/Active`       | boolean |

### Replaying a log (advanced)

> **Note:** Log replay is not wired up by default — simulation currently runs
> the physics sim with live NT telemetry only. To enable replay:

1. Transfer a `.wpilog` file from the roboRIO to your PC.
2. Open the log in AdvantageScope and use **File → Export replay log** to set it
   as the replay source, or edit `Robot.java`'s simulation block:

```java
} else {
    setUseTiming(false); // run as fast as possible during replay
    String logPath = LogFileUtil.findReplayLog();
    Logger.setReplaySource(new WPILOGReader(logPath));
    Logger.addDataReceiver(
        new WPILOGWriter(LogFileUtil.addPathSuffix(logPath, "_sim")));
}
```

3. Run `./gradlew simulateJava` — the robot code will re-execute against the
   recorded inputs and write a new `_sim` log with all outputs.

You can also watch for log file changes with the Gradle task:

```bash
./gradlew replayWatch
```

### Notes on logging configuration

On the real robot, AdvantageKit writes to `/home/lvuser/logs/` (same directory
as WPILib's `DataLogManager`). Both systems run in parallel — AKit writes its
own `.wpilog` file while DataLogManager writes a separate one for CTRE Hoot
compatibility. This is intentional; you can remove the `DataLogManager` calls
in `Robot.java` once you no longer need CTRE Hoot replay.

---

## Vision

The robot uses PhotonVision cameras for AprilTag-based pose estimation.
Vision filtering parameters (boundary rejection, stddev tuning, tag rankings)
are controlled via feature switches in `FeatureSwitches.java`. See
`docs/vision/vision-testing-protocol.md` for the A/B testing methodology.

Coprocessor (Orange Pi) scripts — metrics publishing and raw-frame vision recording — live
in `coprocessor/`; see `coprocessor/README.md`.
