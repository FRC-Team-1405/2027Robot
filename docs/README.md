# Docs

| Folder | What's in it |
|---|---|
| [guides/](guides) | How-tos: competition checklist, tuning, calibration, logs and replay, SSH, GitHub setup, controller layouts, driver info |
| [logging/](logging) | AdvantageKit logging and replay, the Health Check, battery analysis |
| [vision/](vision) | Vision design, testing protocols and analysis, PhotonVision and camera calibration, camera mount work |
| [odometry/](odometry) | Where the robot thinks it is: wheels, gyro/IMU, vision, slip detection, shadow estimators ([start here](odometry/README.md), [IMU research](odometry/imu-odometry-research.md)) |
| [coprocessor/](coprocessor) | The Orange Pis: research, internet access, publisher and recorder setup |
| [experiments/](experiments/README.md) | One folder per robot experiment: plan, runs, results. What to run next is the top of [TODO.md](../TODO.md) |
| [tools/](tools) | Design and test plans for the tools in `tools/` (experiment runner, WPILog Janitor, LogBench), and the [CAN bus debugger](tools/can-bus-debugger.md) |
| [performance/](performance) | A/B tests of loop time and bus load |
| [adr/](adr) | Architecture decision records |
| [inventory/](inventory), [robot_details/](robot_details) | Parts and specs |

[repo-organization-plan.md](repo-organization-plan.md) says how the repo is laid out and where things moved to.
