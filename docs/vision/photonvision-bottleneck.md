# The PhotonVision bottleneck

**One line:** each camera's PhotonVision pipeline handles one frame at a time, so vision results per second = 1 / time per frame,
and the Orange Pi's other cores sit mostly idle. At 800x600 decimate 2 we reach the camera's 100/s; at finer settings we fall well
short. This is the team's highest-priority vision item (see [TODO.md](../../TODO.md)). Search for "PhotonVision bottleneck" to land here.

## Where to read

| What | Where |
|---|---|
| Where this sits among the 2027 vision priorities (read first) | [ADR 0003](../adr/0003-vision-priorities-2027.md) |
| The analysis, options and decision | [ADR 0002](../adr/0002-photonvision-throughput-limit.md) |
| Where a frame's milliseconds go (picture) | [frame-time-breakdown.svg](frame-time-breakdown.svg) |
| Bench measurements (decode, detector, pose, frames in flight) | [pv-frame-cost](../experiments/vision/pv-frame-cost/README.md) |
| Threads, drawing, frame pacing, low latency | [pv-frame-budget](../experiments/vision/pv-frame-budget/README.md), [pv-frame-pacing](../experiments/vision/pv-frame-pacing/README.md), [pv-throughput](../experiments/vision/pv-throughput/README.md) |
| Does a finer image help at all (not run yet) | [pv-range](../experiments/vision/pv-range/README.md) |

## What we know (all measured, see the links)

- Results/s: 800x600 @100 decimate 2 = 101; 800x600 decimate 1 = 68; 1280x800 decimate 2 = 63. 800x600 @120 decimate 2 = 112, with doubled gaps and ~4 ms older results.
- At 800x600 decimate 2 a frame is ~7 ms on the bench: JPEG decode to colour 2.4, colour to grey 0.2, detector 3.7, pose 1.1.
- Eight detector threads are never better than four. Output drawing and the dashboard streams run on their own thread and don't matter.
- Nothing outside PhotonVision limits us: no thermal throttling, radio under 1 Mbit/s.

## Known improvements (not done yet)

1. **Several frames in flight**: 4 workers gave ~4x results/s on the bench (up to 159/s at 800x600 decimate 1), each result ~10 ms later. Needs a change
   (not in stock PhotonVision). Robot side: out-of-order results would be rejected by the velocity filter in `Vision.java`; that needs a fix too.
2. **Decode to grey** instead of colour then grey: saves 1.3 ms (800x600) to 2.8 ms (1280x800). No PhotonVision setting exists; needs a change in
   `USBFrameProvider`. Applies to mono and colour cameras alike.
3. **Pipelining** capture and detection on separate threads (what 6328's Northstar does), a second camera per Pi, and other options in ADR 0002.

## Status and open questions

- Not started: any change to PhotonVision or a replacement pipeline. Little time before the 2027 season to test one.
- Open: do finer images see farther or more accurately (range experiment)? Is 800x600 @120 better than @100 for odometry?
- Open: what do well-worn libraries and methods outside PhotonVision give us? (listed in ADR 0002, "What other systems do")
