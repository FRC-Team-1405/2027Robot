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

## Finding high traffic

With monitoring on, expand **Captured traffic** under **roboRIO bus**. Wait for a full second of data.
The first row is the address accounting for the most estimated wire time. Expand it to see each
arbitration ID, decimal API number and frames per second. Keep watching if the ranking changes.
The hardware **Bus use** reading above the list is the measurement to use for total load.

1. Close Phoenix Tuner plots. After startup settles, record the leading addresses, frame IDs, rates,
   bus use and error counters while disabled. Check whether TX full or bus-off counts are increasing.
2. Repeat under the same safe enabled routine that reproduces the problem. Look for a frame whose
   rate rises and for groups of similar devices whose combined baseline is high. Compare all four
   corners before singling out one drive motor. Check wiring and termination if errors rise.
3. Change one setting at a time and repeat both measurements. Check the deployed FeatureSwitches
   metadata and applied rates. Signals can share a frame. See the [bench procedure](../performance/can-bus-load-ab-test.md)
   before changing feedback or control rates. Stop monitoring after the test.

The roboRIO HAL receive stream runs only during monitoring. It cannot see a separate CANivore.
A device address can appear on commands and replies. It does not prove which node transmitted a
frame or which Java call caused it. LogBench matches Phoenix 6 manufacturer, model and device number
against the robot roster. Unrecognized addresses stay visible. Ignoring a dropout keeps that traffic
in the ranking.

The estimates count 67 bits per extended frame or 47 per standard frame including intermission,
plus 8 per data byte at 1 Mbit/s. They omit stuffing, errors and anything outside the receive stream,
including any local transmissions it cannot see. A large gap from hardware utilization warrants an
independent bus trace. An incomplete window means the stream overflowed or exceeded 512 unique IDs.
Do not draw conclusions from that ranking.

The raw AdvantageKit field `RealOutputs/CanHealth/rio/Traffic` contains window microseconds,
an incomplete flag and repeated triples of raw HAL ID, frame count and payload byte count.
Zero duration means starting up and negative means unavailable. Older logs without this field cannot
recover per-frame rates. To try synthetic rankings locally use the `busy` scenario below.

### Verification on main dec5cab with this change

- Compiled CAN diagnostics against the pinned libraries with ECJ targeting Java 17. Five CAN JUnit
  tests passed. Three existing device resource warnings remain in CanHealth. The full Gradle test
  task could not resolve GradleRIO 2026.2.1 in the cloud environment.
- All 40 CAN server tests and 98 web tests passed. The single-file web build succeeded.
- The fake busy robot over local NT4 produced 15 addresses. Synthetic FL drive led at 700 frames/s
  and 9.17% estimated bus time across two frame IDs. No real robot was connected. Verify the model
  labels, stream coverage and monitoring CPU cost on the bench.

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

## Fault codes and lights

CTRE devices report fault codes over CAN, separate from whether they answer at all. The page reads the ones that help
and explains each in words: power loss, low voltage, hardware failure, overheating, a missing magnet, a sensor the motor
can't hear, gyro startup failures, licensing and limits. The list is in
[`can_codes.py`](../../tools/logbench/server/can_codes.py). It leaves out codes that are part of normal running, such as current limiting.

- **Now** codes change the verdict. **Earlier** codes don't: the device remembers them until someone clears them, so
  they can be days old.
- The PDH's codes come from what AdvantageKit already logs.
- `ZERO_UNUSED_MECHANISM_STATUS_SIGNALS` may stop some mechanism motors sending their codes. The page names any motor
  whose codes aren't arriving. Not checked on the robot yet.

**What does this light mean?** opens a guide to every light pattern on the Talon FX, CANcoder, Pigeon 2 and PDH, with
links to the makers' own tables. When a device has a fault, its row also says what its light should be doing.

A device that has gone silent is the one case where someone has to look at the light, because the page can't tell these apart:
**off** means no power, and **blinking red** means power but no CAN.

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
  `127.0.0.1`. The other scenarios are `ok`, `wiggle`, `blip`, `power`, `busy` and `faults`.

Dropouts are only watched on CTRE devices. The PDH shows its fault codes, but not whether it dropped out.

## Where it came from

An October 2026 logger, `CanDropoutDiagnostics`, in the `ImportSJC/RobotCanDebug` repo. It wrote a text file and had no live
view. In its logs the swerve encoders dropped 6 times in 18 s enabled with the bus about 95% busy, and not at all
in 14 s with extra power logging off and the bus about 54% busy while disabled. The error counters stayed at 0 both
times. That is why the page looks at bus use before blaming a wire. Each result is one short run.
