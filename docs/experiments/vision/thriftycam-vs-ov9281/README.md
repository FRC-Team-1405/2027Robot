---
id: VIS-thriftycam-vs-ov9281
title: Does the ThriftyCam (USB3, 2 MP, maybe colour) give better AprilTag odometry than the Arducam OV9281 we run now?
area: vision
date: 2026-11-17
status: planned               # planned | running | analyzed | decided
decision: pending
robot_code: (fill in from RealMetadata/GitSHA before the first robot run)
logs: logs/<date>/ (gitignored); name each run's log in runs.toml
analysis: analyze.py → attempts/<date>/results.json   (stage 3 reuses ../pv-crossover-odometry/analyze.py)
raw_notes: notes/<date>/notes.md
---

# ThriftyCam vs the OV9281, for AprilTags and odometry

## In short

We run one Arducam OV9281 (mono, global shutter, USB2-class, 800x600 @100 fps) on each Orange Pi 5. We bought a
ThriftyCam: USB3, about 2 MP, and possibly colour. The hope is a sharper image at a high frame rate, so tags are seen
farther away and more precisely. The risk is that the Pi, not the camera, is the limit: the
[frame-cost bench](../pv-frame-cost/README.md) showed 1280x800 already falls from ~101 to ~63 results/s on the
OV9281 because each Pi handles one frame at a time, so a bigger image may not buy anything. Colour has no
AprilTag benefit by itself and costs decode time.

The plan is four stages, cheapest first, each one able to end the project early: **(0) bench**: what the camera really
offers and what the Pi can do with it, **(1) stationary**: range and accuracy against tape, **(2) auto**: the same
`CircleFacingTag_Tag10` maneuver with the ThriftyCam in one camera slot, **(3) replay**: what the fused robot pose
would have done. Not run yet.

## What we're testing

1. **What can it deliver?** Which modes (resolution, frame rate, MJPG or raw) does it offer on the Pi, and which
   does PhotonVision accept and sustain? *(Stage 0)*
2. **Can the Pi keep up?** Results/s and per-frame time at each mode, against the OV9281's 101/s at 800x600 and
   63/s at 1280x800. If the Pi is the limit the camera cannot help. *(Stage 0)*
3. **Does it see tags farther, and measure them better, standing still?** Detection rate and pose scatter at 2/4/6/8
   m. *(Stage 1)*
4. **Does it give a less noisy robot pose while moving?** Same maneuver, ThriftyCam against the OV9281 in the same
   slot, noise after one second of averaging, gaps, latency. *(Stage 2)*
5. **How much of any difference is the sensor and how much is the resolution?** An arm that runs the ThriftyCam
   at the OV9281's own 800x600 separates "better camera" from "more pixels". *(Stage 2)*
6. **Does the better camera change the fused pose the robot uses?** Replay the logs. *(Stage 3)*

The ThriftyCam **wins** if, at a setting the Pi sustains at its full frame rate, on the same camera slot in both
crossover directions: noise after 1 s of averaging is lower than the OV9281's by more than the A/A left-right gap,
the share of the run in gaps over 50 ms is not worse, and range at 90% detection is longer. Latency is reported, not
pass/fail. Write the numeric thresholds down **after the A/A runs and before looking at the ThriftyCam runs**
(same rule as the crossover experiment).

### Words used here

- **OV9281 / baseline:** the competition setup: 800x600 MJPG @100, decimate 2, threads 8, exposure 80, gain 25.
- **Slot:** a camera position on the robot (Left or Right), with its mount transform and Pi.
- **Arm:** one camera + setting being compared. `A` = OV9281 baseline. `T-match` = ThriftyCam at 800x600.
  `T-best` = ThriftyCam at the highest mode the Pi sustains.
- **Rolling vs global shutter:** a rolling shutter exposes the image line by line, so a moving robot skews the tag.
  The OV9281 is global. This may matter more for odometry than resolution; find out which the ThriftyCam is.
- **Noise per sqrt(s), jitter, results/s, A/A run:** as in [pv-crossover-odometry](../pv-crossover-odometry/README.md).

## The stages

### Stage 0: bench, no robot (about 1 hour, ThriftyCam on a Pi on the desk)

Plug it into a USB3 port on one Pi (blue port; confirm with `lsusb -t` that it enumerated at 5000M, not 480M).

| Step | What | Output |
|---|---|---|
| 0b-c | Steps 0b and the delivered-fps part of 0c are automated: copy `coprocessor/bench` to the Pi (`python -m exprunner sync <plan>`, or `scp -r`), then `bash ~/bench/code/camera-survey.sh --device /dev/videoN` (find N with `v4l2-ctl --list-devices`). | `survey-*/` |
| 0a | Datasheet / vendor page: sensor, **shutter type**, **colour or mono**, FOV and lens, exposure range, native modes. Write it in the table below before anything else. | spec table |
| 0b | `v4l2-ctl --list-formats-ext` and `--all`: every mode, MJPG vs YUYV, real fps (the 11-03 lesson: the advertised fps is not always the delivered one). | `v4l2-*.txt` |
| 0c | Does PhotonVision list it, and let you set exposure/gain manually? Is exposure short enough for a moving robot (OV9281 runs 80)? | notes |
| 0d | Run the **frame-cost bench** (`coprocessor/bench/`, the `pv-frame-cost` steps) on it: results/s and ms per frame for each candidate mode, decimate 1/2/3, with 1 and 4 frames in flight. | bench `result.json` |
| 0e | Compare with the OV9281 numbers already in `pv-frame-cost`. **Stop here if** no ThriftyCam mode beats 800x600 @100 on results/s *or* offers more pixels on tag at an equal rate. | decision |

Colour: if it sends colour MJPG, note the decode cost. Stock PhotonVision decodes everything to colour then grey, for the mono OV9281 too, so the two cameras pay the same today; decoding straight to grey would save about 1.3-2.8 ms on either ([ADR 0002](../../../adr/0002-photonvision-throughput-limit.md), "Known improvement"). Compare them on the same decode path.
A colour camera cannot use that shortcut, so expect a per-frame penalty and measure it in 0d.

ThriftyCam facts to fill in (do not trust memory; take from the vendor):

| Item | Value |
|---|---|
| Sensor | not yet looked up (USB ID 05c8:0a00, reports as "SPCA2630 PC Camera") |
| Shutter | not yet looked up |
| Colour / mono | **open**: has saturation / white-balance controls, but PhotonVision's raw stream looked greyscale on 11-29 |
| Max mode, fps, over USB3 / USB2 | enumerates at 5000M (USB3). MJPG 1600x1304, 1280x720, 640x480, all advertised 60 fps. Delivered by raw v4l2 (11-29): 54.4 / 57.6 / 57.8 fps. YUYV is poor: 1600x1304 fails, 1280x720 12 fps, 640x480 31 fps. **No 800x600 mode.** |
| FOV, lens | not yet looked up |
| Min exposure | `exposure_time_absolute` 3 to 8192 (units of 100 us, so 0.3 to 819 ms), manual mode is `auto_exposure=1`; gain only 0 to 4 |

### Stage 1: stationary range and accuracy (about 1 hour; skip if 0 says stop)

This is the [range experiment](../pv-range/README.md) with the camera as the variable, so run them as one session:
robot stationary facing a tag at 2 / 4 / 6 / 8 m (tape the distances, same tag, same lighting), one slot, arms `A`,
`T-match`, `T-best`, 30 s each. Same exposure rule: pick the exposure that gives the best detection for each camera
(a short sweep first), then fix it. Tape distance is real ground truth here: report **detection rate, pose error
against tape, and scatter** per distance. Also one run in the dimmest and the brightest light the shop gives, since a
colour sensor often differs most there.

### Stage 2: autonomous, `CircleFacingTag_Tag10` (about 1.5 hours)

The same orbit as every other vision experiment (fixed start, 17.6 s, ramps to 1 m/s), so the results compare with
`pv-crossover-odometry`. Existing machinery does the work: `tools/exprunner` sets PhotonVision, confirms the mode
from the Pi publisher, notices enable/disable, fetches the log. `analyze.py` from the crossover experiment scores it.

**Physical setup.** Put the ThriftyCam on the **Left slot** (replace the OV9281 on the same bracket, and re-measure
the mount: it is a different body, so mount transform and **intrinsics must be recalibrated** at each resolution used;
until then `VisionConstants` holds the OV9281's). The **Right OV9281 stays on `A` in every run**: it is the control, so
a run where Right moves says the battery, the floor or the driver moved, not the camera. Name the new camera in
PhotonVision so it keeps `LeftCam`'s NT name, or add a `ThriftyCam` config (`VisionConstants.CONFIGS`) with its own
transform and intrinsics and update `cameras = [...]` in the plan.

| Run | Left slot | Right slot | Purpose |
|---|---|---|---|
| AA1, AA2 | OV9281 `A` | OV9281 `A` | How different are two identical cameras? (noise floor) |
| TM1-TM3 | ThriftyCam `T-match` (800x600) | `A` | Sensor and optics only, pixels held equal |
| TB1-TB3 | ThriftyCam `T-best` | `A` | The best the Pi can do with it |
| TH1-TH3 (optional) | ThriftyCam `T-best`, higher fps/lower decimate if the bench found one that holds rate | `A` | Only if stage 0 found a second sustainable mode |

Order: a fixed shuffle (write the seed in `runs.toml`), so drift hits all arms. Three repeats each because the
effect may be as small as the left-right gap. Exposure/gain per arm come from the stage 1 sweep, not copied from the OV9281.

**Mirror swap (optional, +45 min).** If Left-vs-Right camera differences (mount, angle, Pi) look as large as the
effect, mount the ThriftyCam on the Right and repeat TM and TB. This is the same crossover logic as the existing
experiment; the existing `analyze.py` already reports Left-minus-Right bias.

**Speed block (optional).** The same runs at a faster orbit (`MAX_TANGENTIAL_SPEED_MPS` is a constant in
`CircleFacingTagCommand`; make it an `ExperimentSwitches` switch rather than editing it). Rolling shutter, motion blur
and latency matter more at speed; a camera that ties at 1 m/s may lose or win at 2.

**Direct odometry ground truth (optional but valuable).** The orbit returns to a fixed taped start. Put a mark where
it should end and measure the distance from the robot's final real position to the mark with tape, per run, with
vision corrections from only one camera (needs a switch that ignores one camera in `Vision`; behind
`ExperimentSwitches`, `VALIDATE-THEN-REMOVE`, listed in TODO.md). That is the only metric here that is real accuracy
rather than scatter.

What the existing metrics do **not** cover (carry the caveats from the crossover README): jitter is not accuracy,
and noise-per-sqrt(s) assumes independent noise.

### Stage 3: replay (no robot)

`simulateJava` against each stage-2 log with the Left raw samples from each arm: does the fused pose differ, and by
how much, at the trust settings we use? This is where "better raw estimates" either turns into better odometry or
does not. Needs the stage 2 logs to hold raw inputs (they do; the replay boundary is in `Vision.periodic()`).

## Decision table

| Stage result | Means |
|---|---|
| 0e stop: Pi limits it, nothing beats 800x600 @100 | Keep the OV9281. Colour/driver-camera use is a separate question. |
| Better range only (stage 1), no auto gain | Useful for long shots; may not be worth a slot. |
| Lower noise at `T-match` | The sensor/optics are better. Resolution is a bonus. |
| Lower noise only at `T-best`, at a worse rate | Resolution helps only if frames in flight (ADR 0002) is built. |
| Lower noise but later latency, no fused-pose change (stage 3) | Not worth it for odometry. |
| Wins on all three at a sustained full rate | Buy more, regenerate intrinsics, move to `VisionConstants`. |

## Before the session

- [ ] Stage 0 spec table filled in; USB3 port confirmed (5000M).
- [ ] ThriftyCam calibrated in PhotonVision at each resolution to be used; mount measured (tape, per
      [camera-mount-calibration-notes](../../../vision/camera-mount-calibration-notes.md)).
- [ ] `runs.toml` written **after stage 0**, using the real mode names the Pi reports (the runner's `check` needs them).
- [ ] Robot code deployed; `doctor` says all good; fixed start spot taped.
- [ ] Both Pis on the same Ethernet link speed (see [left-pi-link-speed](../../coprocessor/left-pi-link-speed/README.md)),
      or the comparison is confounded. Bandwidth: a USB3 camera at high rate sends much more over the Pi's network link
      if PhotonVision streams it; keep browser streams closed.

## Results

### 11-29: set up on a bench Pi (no robot)

Bench Pi 5 Pro on the laptop's USB-Ethernet link (ICS), set up as `LeftPi` / `LeftCam`: PhotonVision v2026.3.4, camera activated and
named `LeftCam`, team number 1405, hostname `LeftPi`. Raw survey: `~/bench/results/survey-thriftycam` on the Pi.
PhotonVision working mode set to 1280x720 MJPEG; it processed about 27 FPS with untuned default pipeline settings and a dashboard
stream open (not a bench result: run `pv-frame-cost` for that). **Not calibrated** (no ChArUco board available); see TODO.
Tag detection not tested (no tag in view). Camera image is 90 degrees rotated in the lab mount; set Orientation when mounting.

### Verdicts

| Arm | Compared with | Verdict (gain / loss / same) | Why (numbers) |
|---|---|---|---|

## Next experiment

- If it wins: a second ThriftyCam on the other slot, then a `T-best` vs `A` on a real full autonomous.
- Colour: a separate experiment (game-piece detection, tag-colour robustness), out of scope here.

---

## Background

<details>
<summary>Why these confounds matter</summary>

- **The Pi is a shared bottleneck.** Each camera on a Pi runs one frame at a time through PhotonVision's pipeline
  (ADR 0002). A faster camera on the same Pi gets the same pipeline. Bench first, always.
- **Intrinsics and mount are per-camera.** The vision estimates are only as good as the calibration; a worse
  calibration on the ThriftyCam looks like a worse camera. Keep its reprojection error next to the results.
- **Exposure is not comparable between sensors** (units and sensitivity differ), so tune each camera to its own best
  rather than copying 80/25.
- **One slot, one control.** Using the Right OV9281 as an every-run control is cheaper than the full crossover and is
  enough unless Left/Right differences are large.
</details>
