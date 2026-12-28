# CAN bus debugger

LogBench's **CAN Bus** page shows which CAN devices on the live robot are answering, and where to look when one
isn't. Use it in the pits when something drops out, or to check the wiring before an event.

**Status:** tested against a pretend robot only. It has not run on the real one yet
([test plan](../experiments/roborio/can-health/README.md)).

## Using it

1. Deploy robot code that has `CanHealth.java`, and connect the laptop to the robot.
2. Start LogBench (VS Code task **Logbench**) and open the **CAN Bus** tab. It connects to team 1405 by itself.
3. Click **Start monitoring**. The robot can stay disabled.
4. To find a loose wire, wiggle one connector at a time and watch the graph. It shows how many devices answered over
   the last 30 seconds, and turns red wherever one dropped out, even for a moment. **Drops** says which ones.

The **?** button has the same steps on short cards. Click **Ignore** for a device that isn't on the robot right now. Monitoring turns off when you stop it or when the
robot code restarts.

## What the patterns mean

| What you see | Likely cause |
|---|---|
| Everything past one point is missing | The wire is open just before the first missing device |
| One device is missing, devices past it answer | That device's own CAN connection, power or CAN ID |
| Nothing answers | Robot power, the first stretch of wire, or CAN high and low touching or swapped |
| A device **rebooted** | It lost power, not just CAN |
| Receive or transmit errors at 96 or more | Electrical: a loose or shorted wire, or a missing terminator |
| Drops while bus use is above 80% | Too much traffic. Lower the status signal rates before you blame a wire |

These are likely causes, not proof. Opening the wire also cuts off the terminator at the far end, so devices before
the break can misbehave too.

## The wiring order

To say *where* the wire is open, the page needs the order the wire visits each device. Trace it on the robot and
write it in [`can_wiring.toml`](../../tools/logbench/server/can_wiring.toml). Connectors can go in the list too, so
the page can name the one to check. Until it's filled in, the page lists devices by CAN ID and doesn't guess.

## How it works

- **Robot:** `diagnostics/CanHealth.java` notes when each device's frames arrive, on its own thread, 50 times a second.
  It only listens: no extra CAN traffic, no changed frame rates, no cleared faults. A device counts as missing
  after 0.25 s without a frame. It logs `RealOutputs/CanHealth/<bus>/...` five times a second while
  `ExperimentSwitches.CAN_HEALTH_LOGGING` is on. Add new devices in `Robot.watchCanDevices()`.
- **Laptop:** `tools/logbench/server/can_bus.py` turns that into the verdict, and `web/src/can/` draws it.
- **Without a robot:** run `python tools/logbench/testkit/fake_can_robot.py break` and connect the page to
  `127.0.0.1`. The other scenarios are `ok`, `wiggle`, `blip`, `power` and `busy`.

Only CTRE devices are watched. The PDH isn't.

## Where it came from

An October 2026 logger, `CanDropoutDiagnostics`, in the `ImportSJC/RobotCanDebug` repo. It wrote a text file and had no live
view. In its logs the swerve encoders dropped 6 times in 18 s enabled with the bus about 95% busy, and not at all
in 14 s with extra power logging off and the bus about 54% busy while disabled. The error counters stayed at 0 both
times. That is why the page looks at bus use before blaming a wire. Each result is one short run.
