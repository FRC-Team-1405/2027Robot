---
id: RIO-can-health
title: CAN monitor, does it find a break and what does it cost?
area: roborio
date: 2026-12-28
status: planned
decision: pending
robot_code: not run yet
logs: not run yet
analysis: none yet; compare the runs in LogBench
raw_notes: none yet
---

# CAN monitor: does it find a break, and what does it cost?

## In short

LogBench's [CAN Bus page](../../../tools/can-bus-debugger.md) should say which CAN device dropped out and where the wire
is probably open. **Not run yet.** It has only been tested against a pretend robot. This checks it on the real one,
and measures what the monitor costs the robot loop.

## What we're testing

1. **Does it find a break we made on purpose?** *(B1–B6, by hand)*
2. **What does it cost?** The robot loop is already tight, so compare it off and on. *(OFF1–ON2, `runs.toml`)*

| Check | Pass if | Why |
|---|---|---|
| Healthy robot | Every device on the robot shows as answering, with no drops in 1 minute | A false alarm would make the page useless |
| Each break | The page names the right spot | That is the whole point |
| Slow loops | The on runs are within the spread of the two off runs | Slow loops already vary a lot between identical runs |

### Words used here

- **Slow loop**: a robot loop over 20 ms (`LoggedRobot/FullCycleMS`).
- **Open**: a wire that is disconnected somewhere.

## The runs

### Finding a break (robot disabled, on blocks)

First trace the wire and fill in `tools/logbench/server/can_wiring.toml`. **Turn the robot off before unplugging or
plugging anything in**, then power up, open the page and click Start monitoring.

| Run | What changes | What the page should say | Status |
|---|---|---|---|
| B1 | Nothing | All devices answering | to do |
| B2 | One CAN connector in the middle of the wire unplugged | The wire is open at that connector | to do |
| B3 | One encoder's power unplugged, CAN left connected | That device's own connection or power | to do |
| B4 | Robot on, gently wiggle each connector | No drops, or a drop at the loose one | to do |
| B5 | One CANcoder's magnet moved away, or the encoder held off its mount | A magnet problem on that encoder, and a red flicker | to do |
| B6 | Nothing. Read the lights on each device type, disabled then enabled | The guide's pattern matches the real light. Note any motor whose codes aren't arriving | to do |

### Cost

Run `runs.toml` with the experiment runner. Compare slow loops, `Timing/CanHealthMs` and `RIO/CpuPct`.

## Results

None yet.
