# To-do

## Uncategorized
TODO items that need to be categorized

## Experiments to run on the robot

In the order to run them. Each detail doc has the commands and what the result will mean. After every
robot experiment, run its `analyze.py` **before leaving the robot** and commit its attempt folder (`attempts/<date>/`: `manifest.json`,
`results.json` and `data/`, the small extract; the full logs stay out of git).

- **Left Pi Ethernet at 100 Mbit/s**: partly tested on 11-21 (cable swap, no change; both Pis then read 100). Needs a conclusion, see
  [attempt notes](docs/experiments/coprocessor/left-pi-link-speed/attempt1.md) and [detail](docs/experiments/coprocessor/left-pi-link-speed/README.md).
- **Range experiment** (2 / 4 / 6 / 8 m): whether a finer image sees tags farther. Matters before spending
   effort on faster pipelines. [detail](docs/experiments/vision/pv-range/README.md)
- **roboRIO loop overruns**: the four runs (switch off, on, off, on) were recorded on 11-21 but not analyzed. Find the logs (not in `logs/` on this
   machine), run `analyze.py --manifest`, write up the result. [detail](docs/experiments/roborio/loop-overruns/README.md)
- **ThriftyCam vs the OV9281**: stage 0 bench first (about 1 h, no robot: modes, shutter, does the Pi sustain it), which can end it; then
   range, `CircleFacingTag` with it in the Left slot, replay. Write `runs.toml` after stage 0.
   [detail](docs/experiments/vision/thriftycam-vs-ov9281/README.md)
- **Frame-cost follow-up (bench)**: 2 workers x 2 threads. **Blocked on the range experiment**: only worth doing if finer images help.
   [detail](docs/experiments/vision/pv-frame-cost/README.md)

Parked: re-checking the Right camera at both resolutions (noisy at 800x600 on 11-17; [detail](docs/experiments/vision/pv-crossover-odometry/README.md)) and the camera-mount centreline reference ([detail](docs/vision/camera-mount-calibration-notes.md)); mount constants stay as they are (they match tape). Also parked: the automatic camera calibration ("spin and drive"). It didn't agree with the tape because the vision
it relies on isn't accurate enough; revisit after the camera-mount reference work. [detail](docs/vision/camera-autocal-plan.md)

## Robot software, 2027 preparation

- **Regenerate `TunerConstants` for the 2027 robot** (swerve geometry, wheel radius, module offsets). Odometry
  currently reads about 10% long against the camera, which points here. [11-14 camera work]
- **Settle the camera setup and put it in the code**: [ADR 0002](docs/adr/0002-photonvision-throughput-limit.md) says 800x600 @100,
  decimate 2, Low Latency off, threads 8; make `VisionConstants` intrinsics match. Revisit after the range experiment.
- **Update the field and game-specific code** (tag rankings, field size, autonomous length) when the 2027
  game is published. The `TODO(2027)` list is in [CLAUDE.md](CLAUDE.md).
- **Remove feature switches once they're validated.** New robot-code changes go behind a switch in `ExperimentSwitches.java` until their
  cost is measured; the ones waiting are marked `VALIDATE-THEN-REMOVE` (search for it). Now: `RIO_PROCESS_CPU_LOGGING`.
- **Look for more speed in the vision pipeline** ([ADR 0002](docs/adr/0002-photonvision-throughput-limit.md), where a frame's time goes:
  [diagram](docs/vision/frame-time-breakdown.svg)): ways to get more out of PhotonVision, and well-worn libraries and methods used outside it.
  Known improvement, written down in the ADR: decode to grey instead of colour (saves 1.3-2.8 ms; needs a PhotonVision change, no setting exists); frames in flight is the big lever (~4x results/s, ~10 ms later each). Blocked on the range
  experiment for deciding whether we want finer images at all.
- **Rework the camera health score**: it began as a still-robot calibration indicator and is being stretched to more uses; not used right now
  ([ADR 0001](docs/adr/0001-camera-health-metric-gating-aggregation-and-range.md)).

## Robot maintenance and pit

- **Battery log sheet for the pit**, so each match log can be tied to a battery.
- **Driver Station on the radio's AUX 2 port** through a PoE splitter: confirm it's allowed.
- **Leftovers from the 11-07 and 11-10 sessions:** [notes/11-10/notes.md](notes/11-10/notes.md).

## Tools and infrastructure

- **Experiment runner**: used live on 11-14 and 11-21 (plus the new `exprunner link`); fix what the next session shows.
  [docs/tools/experiment-runner-plan.md](docs/tools/experiment-runner-plan.md), [tools/exprunner](tools/exprunner/README.md)
  - Menu: run `exprunner` with no arguments, pick the experiment, then the action (`doctor`, `run`, `analyze`, ...); add it to the VS Code tasks.
  - `analyze` as a runner action: runs the experiment's `analyze.py` if it has one.
  - Make a sound when it is ready for the next robot action, so you know it is waiting on you.
  - Check that the fetched log really contains the run; convert more experiments to robot plans; bench and robot sessions from one place.
- **Experiments: say what is done and what is next.** A finished section and an unfinished one must be labelled very clearly at the top of the
  experiment, with the exact command (and an `exprunner` command, when there is one) to start the next part.
- **LogBench: adopt a standard charting library** instead of hand-built charts (panning, zoom and the rest come with it). Pick one, move the
  charts over. Click-and-drag panning on the Vision Log and Battery Insights charts is part of this.
- **LogBench: connect to team 1405 by default** in the live Health Check; no typing the team number and clicking Connect.
- **LogBench usability**: battery insights progress indicator, fetch-and-trim in one step.
- **Make every time on a downloaded log agree** (UTC vs local across file names, metadata, LogBench, recordings).
- **Log more**: NetworkTables clients, and a vision-gap row in the Health Check.
- **Turn experiment `analyze.py` scripts into LogBench comparisons** where practical.

## Docs and housekeeping


## Done

<details>
<summary>Done (newest first)</summary>

- Bootstrap continues with a warning when the camera isn't activated in PhotonVision
- Repo reorganized (root trimmed, `docs/` grouped, zero-padded note and log folders)
- Experiment runner for robot runs
- Frame-cost bench on the Pi
- Camera mounts checked against tape
- LogBench fetch resumes growing logs
- Frame-budget experiment (keep threads 8)
- 11-07 robot session: re-bootstrap, frame pacing, loop overruns
- Laptop-side start-up wizard and per-robot config for Pi bootstrap
- Logging: PhotonVision settings, roboRIO CPU/memory/network, Pi bandwidth, camera mode fps
- `.wpilog` parser handles `string[]` entries
- Vision recorder manifest with per-frame timestamps

Older finished items are in `notes/09-22/todos.md`.

</details>

<details>
<summary><b>Detailed items</b> (carried from older notes; specific, unverified, check before trusting)</summary>

### Next time on the robot (old list)

- [ ] **11-10 (Tue): work through [notes/11-10/notes.md](notes/11-10/notes.md)** (re-bootstrap, leftover
      11-07 checks, frame-budget runs).
- [ ] **Set both cameras back to 800x600 @100** unless @120 was on purpose. They were @120 from
      19:03 on 11-07; the notes don't mention the change. [11-07, frame-pacing R12]
- [ ] **Re-bootstrap both Pis with `.\Bootstrap-OrangePi.ps1 -All`** (no typing now; boards and
      cameras come from `coprocessor/robots.json`). This also moves RightPi's recorder from
      `http://rightpi.local:1181` to `localhost:1181`, which the 11-07 bootstrap silently kept.
      First run on a laptop other than the one that made the key confirms the shared key works. [11-07]
- [ ] **Re-check "PhotonVision still saves" with `sudo journalctl -u photonvision …`.** As user
      `pi` the journal is hidden, so the 11-07 check printed nothing either way. [11-07 check 2b]
- [ ] **Open the Health Check on an 11-07 log** (from `18-22-17` on) and see whether the roboRIO
      CPU / memory, radio and Pi network rows have values. [11-07 check 2e, not done]
- [ ] **Confirm the LogBench live fix.** With robot code already running, connect LogBench live,
      leave the Health Check open, and check that no camera has a gap between results over 80 ms.
      This is the case that stalled vision on 10-27 (T1, T2). [10-27 write-up, learning 8]
- [ ] **Tune the new Health Check thresholds** (Pi network, roboRIO CPU and memory, radio
      bandwidth) once there's a real log with them. They're educated guesses for now.
      [`tools/logbench/server/health_checks.toml`]

### Vision (old list)

- [ ] **Frame-budget B6: 800x600 @120, decimate 2, threads 8** (~5 min, one `CircleFacingTag`
      run). Passes at ≥ 108 results/s. It missed by ~0.6 ms per frame on 11-07; threads didn't
      shorten the frame on 11-10, so expect it to still miss. B1–B5 done 11-10.
      [`docs/experiments/vision/pv-frame-budget/`, 11-10]
- [ ] **Try 2 workers x 2 threads (and 3 x 1) on the frame-cost bench**: might keep most of the
      frames-in-flight throughput with less added delay per frame. Only worth it if the range
      experiment says a finer image helps. [frame-cost bench, 11-14]
- [ ] **Propose grey decode (ADR 0002 O2) upstream**: saves 1.3-2.8 ms per frame; safe whatever
      the range result. [frame-cost bench, 11-14]
- [ ] **Confirm R3 was Low Latency off** in the PhotonVision UI; the notes don't say, the data
      do. [11-03]
- [ ] **Run the range experiment** after the frame-pacing runs above (R6 and R13 done 11-07): stationary at 2 / 4 / 6 / 8 m,
      one pipeline per setting. Dec 1 and 1280x800 each cost a third of the results, so they need a
      clear range gain. [`docs/experiments/vision/pv-range/`, 10-27 open question 2]
- [ ] **Log the robot program's own CPU next to `RIO/CpuPct`** (`/proc/self/stat`, plus the busiest
      other process). The roboRIO is 72–84% busy; this says whether that's us. Then two 2-minute
      runs of one setup to measure the run-to-run noise (4–20% slow loops on 11-07).
      [`docs/experiments/roborio/loop-overruns/`, 11-07]
- [ ] **Repeat the recorder on/off comparison interleaved** with no browser streams over the radio,
      and see whether the recorder can read a lower-rate stream. [10-27 open questions 3–4]
- [ ] **Make the intrinsics in `VisionConstants` match whichever resolution we settle on.** The
      1280x800 calibrations were added 10-27; the recommendation is currently 800x600.
- [ ] **Decide whether camera score dropping to 0 while moving is intended** (ADR 0001), and write
      it down. [9-5] *(carried)*
- [ ] **Try a lower fixed exposure than 86.** Auto exposure off improved quality but cost about
      15% FPS. [9-5] *(carried)*

### Logging and diagnostics

- [ ] **Log the robot's NetworkTables clients.** Record `NetworkTableInstance.getConnections()`
      (client name, IP, connect time) once a second. On 10-27 we had to work out from timing gaps
      that LogBench was reconnecting; this would have shown it directly.
- [ ] **Add a vision gap row to the Health Check**: the longest time between results per camera,
      warning over 80 ms. That would have flagged the 10-27 stalls without reading the charts.
- [ ] **Make every time on a downloaded log agree.** This covers the file name, the `.wpilog` start
      metadata, LogBench's display, the bundle and trim names, and the vision-recorder folders.
      The 10-27 logs (run about 6–8 pm EDT) are named `akit_26-10-27_22-13-27` to `23-42-41`. That is
      UTC: AdvantageKit names logs in UTC once the DS has synced the clock, and it showed up as
      "11 pm" in LogBench. The Pi has no clock battery, so its recorder times have their own
      offset. Pick one rule: store UTC and show local time with the zone. Then apply it when
      fetching from the robot (rename or add a manifest field) and wherever LogBench shows a
      time. [user, 10-28]
- [ ] **Log LogBench's own live connects and disconnects, with the reason**, in its run log. Why it
      reconnected every 2.4 s on 10-27 is still unconfirmed. [10-27 write-up, learning 8]

### LogBench

- [ ] **Experiment runner, robot runs** (bench runs built in `tools/exprunner`;
      [plan](docs/tools/experiment-runner-plan.md), steps 1–2 first): after each run,
      fetch the newest bundle through LogBench's API and record it in a manifest; before each run,
      check `/OrangePi/*` settings against the run plan. Then steps 3–6 (apply settings over
      PhotonVision's websocket, auto-detect enable/disable, `analyze.py` reads the manifest,
      copy-only Pi sync for bench scripts). [11-11]
- [ ] **Turn experiment `analyze.py` scripts into LogBench comparisons** where it's practical, so
      the next write-up doesn't need a one-off script. [`docs/experiments/README.md`]
- [ ] **Fetch a full log and trim it in one step** (with the WPILog Janitor), and a **zip-and-download
      button** on Fetch Bundle, so a match can be pulled right after it's played. [10-17] *(carried)*
- [ ] **Click-and-drag panning on the Vision Log and Battery Insights charts.** Hard to zoom and move
      around on a laptop. [10-17] *(carried)*
- [ ] **Battery Insights: show the game mode on every chart, and a progress indicator** while a
      match is analyzed (it takes minutes). [10-17] *(carried)*
- [ ] **Live Pit Check crash, `Cannot read properties of null (reading 'toFixed')`.** Reproduce or
      close. [9-12] *(carried)*

### Coprocessor and hardware

- [ ] **Vision-recorder frame names don't sort in Windows Explorer**: `frame_{t_sec:.6f}.jpg` has
      no padding (`coprocessor/orangepi-vision-recorder.py:954`). [9-15] (still open on 10-28)
- [ ] **No teleop or auto folders in the vision recorder output** on the Pi. [10-17] *(carried)*
- [ ] **Orange Pi cooling.** Idles at 73–77 °C; throttling starts at 85 °C. [7-14] *(carried)*
- [ ] **Temperature mismatch**: the publisher read 73 °C while PhotonVision showed 77 °C. Find which
      thermal zone each reads. [7-14] *(carried)*
- [ ] **Driver Station on radio port AUX 2** through a PoE splitter with the power lead cut: check
      the VH-109 docs or ask a CSA. [9-5] *(carried)*

### Pit and process

- [ ] **Battery log sheet for the pit**: a printable table of match #, time, bumper color, battery
      and notes, so each match log can be tied to a battery. [10-17] *(carried)*

### Docs

- [ ] **Tick off step 1b of `docs/coprocessor/orangepi-vision-recorder-setup.md`** (`/FMSInfo` enabled bit):
      confirm no session starts while disabled. [9-5] *(carried)*

</details>
