# ADR 0003: Where vision effort goes for 2027, and what we automate

- **Status:** Accepted (2026-11-29). The experiments it calls for are built but not run yet.
- **Date:** 2026-11-29
- **Scope:** the AprilTag vision pipeline (PhotonVision on Orange Pi 5 / 5 Pro), robot-side pose solving and
  fusion (`Camera.java`, `Vision.java`, `RobotContainer.correctOdometry`), and the experiments that decide them.
- **Builds on:** [ADR 0002](0002-photonvision-throughput-limit.md) (why PhotonVision handles one frame per camera
  at a time) and the [crossover experiment](../experiments/vision/pv-crossover-odometry/README.md) (11-17).

## Summary

| Question | Decision |
|---|---|
| Replace PhotonVision for 2027? | **No.** Stay on stock PhotonVision; re-check its 2027 release at kickoff. |
| Make removing the throughput limit the top priority? | **No, not by itself.** At one camera per Pi, more results/s barely moves pose accuracy (below). It comes back when a Pi carries 2–3 cameras; measure that first. |
| Systematic error (camera offset, wheel radius, Right camera) | Live with a small known offset and cover it with the measurement standard deviations. Replace the Right camera and regenerate `TunerConstants` on the 2027 robot (on the team's list already). |
| Pose solving | **Test now.** Compare PhotonLib's single-tag solvers on real data in replay; built: [pose-solver-comparison](../experiments/vision/pose-solver-comparison/README.md). |
| Range of finer images | **Run it, automated:** [pv-range](../experiments/vision/pv-range/README.md) now has a runner plan. |
| The NPU | Worth a bench test for AprilTags (ML region finding) once 2+ cameras per Pi make CPU per frame matter. Not built yet. |

## Context: what our data says limits accuracy

From the 11-17 crossover runs (`CircleFacingTag`, ~1.7 m orbit, 800x600 decimate 2, 101 results/s):

| Error source | Size |
|---|---|
| Noise left after 1 s of averaging, Left camera | 0.68 mm |
| Same, if frames in flight raised the rate to ~160/s (noise falls with √rate) | ~0.54 mm |
| Left-minus-Right camera bias, every run | 13–21 mm |
| Camera auto-calibration vs tape | several cm |
| Drivetrain odometry vs camera | reads ~10% long |

More results average away **noise**, not **bias**, and our bias is 20–30 times our noise. So at one camera per Pi
and short range, a faster pipeline buys almost nothing. Two things this does **not** show, and which keep the
throughput question open:

- **Range.** A finer image may see far tags that 800x600 decimate 2 misses. The range experiment answers this.
- **Several cameras per Pi.** The team plans cameras facing all four directions, 2 per Pi and maybe 3 on one.
  A camera at 800x600 decimate 2 uses about 1.35 of the 4 fast cores (main thread ~0.65 + detector workers ~0.7,
  from the ADR 0002 table). Two cameras then use ~2.7 cores and three use ~4: the Pi runs out of cores. That's when
  per-frame savings (grey decode, a cheaper detector, hardware JPEG decode) turn into results/s again. This is an
  estimate from one-camera numbers; it hasn't been measured with two cameras running together.

## Decisions

### D1. Stay on stock PhotonVision for 2027

What we know about PhotonVision 2027 (checked 2026-11-29):

- The only 2027 release is `v2027.0.0-alpha-2` (May 2026). Nothing in its notes covers AprilTag throughput,
  threading, grey decode, or hardware decode.
- A Vulkan (GPU) AprilTag backend was proposed ([PR #2597](https://github.com/PhotonVision/photonvision/pull/2597))
  and **closed unmerged on 2026-11-02**. The maintainers said it fits better in a fork for now. Numbers reported in
  the thread had the Orange Pi's Mali GPU slower than the CPU. We read these from a summary, not checked first hand.
- The ML-assisted AprilTag detector ([community fork](https://github.com/DoctorFogarty/photonvision/tree/apriltag-ml-experimental))
  was said in August 2026, on Chief Delphi, to be expected for 2027. No release or numbers yet.

So **plan as if PhotonVision 2027 performs like 2026**, and treat the ML detector as a possible bonus. Replacing
PhotonVision (a Northstar-style pipeline of our own) costs weeks and loses calibration UI, PhotonLib, simulation and
support from other teams. It's not worth it while the data above says accuracy isn't rate-limited.

If we change PhotonVision at all, the order is: grey decode (a small, upstreamable patch; 1.3–2.8 ms per frame),
then several frames in flight (a large change, kept in our own fork). Both wait for a measured need.

### D2. Systematic error: accept a small offset, cover it with standard deviations

The team has estimated the camera offsets as well as it can. A full measurement of the bias (fixed poses against
tape, or the untested auto-calibration) costs more than it's worth this season. The 13–21 mm offset is small
compared with the game's likely tolerances, and the vision standard deviations can absorb it. The Right camera
gets replaced and `TunerConstants` regenerated on the 2027 robot; both are on `TODO.md`.

### D3. Test heading-based pose solvers: done in replay, no extra robot time per solver

With one tag in view, the robot falls back to `LOWEST_AMBIGUITY` (`Camera.java`). That can pick the wrong one of
the two mirror-image solutions ("ambiguity flips"), and it gets worse at range. PhotonLib also offers:

- `PNP_DISTANCE_TRIG_SOLVE`: the tag's distance and angle plus the gyro heading. No flips.
- `CONSTRAINED_SOLVEPNP`: refits the tag corners with the robot held flat on the floor and the heading fixed to
  the gyro. Works for one tag or many.

What we built:

- **Full-result logging** behind the experiment switch `VISION_RAW_RESULT_LOGGING`. Every PhotonVision result is
  logged as PhotonLib's own packet bytes, together with the robot's heading (`Vision/Heading`), so replay can
  rebuild exactly what the robot received.
- **`PoseSolverComparison`**, which runs only in replay. It solves every logged result with all four strategies and
  logs them side by side. It also does a **leave-one-out** check: in each frame with 2+ tags, it solves each tag
  alone and compares the answer with the all-tags answer from the same frame. That gives an accuracy measure
  without ground truth. It runs only in replay, so it costs the roboRIO nothing. A unit test checks it end to end
  with PhotonLib's camera simulator.
- **The robot's own fallback** behind the switch `VISION_TRIG_SOLVE_FALLBACK`, so whatever the replay picks can be
  confirmed on the fused pose.
- **A runner plan** that flips both switches in one session (off/on pairs for logging cost, off/on pairs for the
  fallback), plus an `analyze.py`.

Since the team expects several tags in view most of the time, the multi-tag answer usually decides. The fallback
matters for single-tag moments, which become more common with cameras facing every direction.

### D4. Range: automated

The range experiment now has a runner plan. The runner sets each camera's mode and decimate itself, prompts for
each floor position, and records the run; `analyze.py` reports detection rate, distance error and noise per
setting. Its runs also turn on full-result logging, so the tape-measured positions double as **ground truth** for
the pose-solver comparison.

### D5. The NPU

Uses that bear on AprilTags or localization:

1. **ML region finding** (the fork above). A small model on the NPU finds likely tags, and the normal detector runs
   only on those patches, at decimate 1. The frame gets cheaper but is still one frame at a time, and the full-frame
   decode stays. Risks: a model can miss far tags, and it needs checking each game year. With 2–3 cameras per Pi,
   a cheaper frame is exactly what's needed, so this is worth a bench test.
2. **Predicted regions, no ML.** We already know where every tag is on the field and roughly where the robot is.
   Projecting the tags into each camera's image gives the regions to search, with a full-frame search every few
   frames as a safety net. Nobody in FRC seems to ship this, and it needs a PhotonVision change (the robot's pose
   sent to the Pi), so it's an idea, not a plan.
3. **Object detection for game pieces, or for robots** (avoidance, defense). Stock PhotonVision supports it on the
   RK3588. Its value depends on the 2027 game.

Before any of these: measure whether two cameras on one Pi actually run short of CPU (the estimate in Context).

## Automation built with this ADR

| What | Where | Who runs it |
|---|---|---|
| Range experiment plan + analysis | `docs/experiments/vision/pv-range/` | runner prompts for each floor position; the person moves the robot and enables |
| Pose-solver comparison: switches, logging, replay solver, plan, analysis | `ExperimentSwitches.java`, `PoseSolverComparison.java`, `docs/experiments/vision/pose-solver-comparison/` | runner (8 runs of `CircleFacingTag`), then `analyze.py` writes and runs the replay |

## Not yet built (candidates)

- **Two- and three-camera CPU budget** on one Pi: PhotonVision with 2 cameras at the competition setting
  (results/s, per-thread CPU), as a runner plan. Gates the throughput work and the NPU work.
- **ML-assisted detector bench**: the fork on a spare Pi against recorded frames (time per frame, tags missed
  against the normal detector).
- **Exposure and gain sweep** on the robot, reusing the crossover analysis (the current values were picked by eye).

## What would change these decisions

- The range experiment shows finer images see meaningfully farther → the throughput work (grey decode, frames in
  flight) comes back.
- Two cameras on one Pi fall short of 100 results/s each → grey decode and the NPU detector move up.
- PhotonVision 2027 ships a faster AprilTag path → re-run the frame-cost bench against it before building anything.
- The 2027 game needs sub-centimetre placement → the camera-offset measurement (D2) comes back.
