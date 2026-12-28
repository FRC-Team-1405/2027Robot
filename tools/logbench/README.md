# Logbench
One stop shop for logging!

## Install

### Prereqs

Python 3.13
```powershell
winget install -e --id Python.Python.3.13
```

NPM (only needed to rebuild the web UI)
```powershell
winget install OpenJS.NodeJS.LTS
```

FFmpeg
```powershell
winget install Gyan.FFmpeg
ffmpeg -version
```
> **Restart VS Code** after installing prereqs!

### Install logbench

```powershell
# From the repo root
python -m pip install -r tools/logbench/requirements.txt
python logbench.py
```

The launcher creates `logs/` if needed. Use `--logs PATH` to serve a different directory.
From `tools/logbench`, the equivalent is `python server/main.py --logs ../../logs`.
The guided Experiment Runner starts LogBench when needed.

### Fix Script Execution Error

Example error:
```
npm : File C:\Program Files\nodejs\npm.ps1 cannot be loaded because running scripts is disabled on this system. For more information, see
about_Execution_Policies at https:/go.microsoft.com/fwlink/?LinkID=135170.
At line:1 char:1
+ npm install
+ ~~~
    + CategoryInfo          : SecurityError: (:) [], PSSecurityException
    + FullyQualifiedErrorId : UnauthorizedAccess
```

Fix:
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

## Running it

**Battery Insights** (`?view=battery`) analyzes match power: brownouts and dips below a
configurable warning level, what was drawing current in each dip, every current signal in
the log, physical motor/subsystem draw, and reported current limiting. It supports legacy
logs (including plain WPILib competition logs), recorded robot states and future
allocation telemetry, window comparisons, and small HTML (people) / JSON (LLMs) insight
exports. See [the operating and telemetry guide](../../docs/logging/battery-insights.md)
for interpretation, battery practices, and hardware commissioning checks.

Three ways, one codebase.

**Standalone file** — no server, no Node, no network. Hand it to a teammate on a USB stick.

```bash
python server/export.py path/to/log.wpilog
```

**Server app** — browse the logs on disk and pick one.

```bash
pip install -r requirements.txt
python server/main.py --logs ../../logs
```

`--logs` is only the starting folder. The pages that list logs (Vision Logs, Compare,
Battery Insights) have a **Change folder…** button that opens the OS folder picker and
re-lists the logs under whatever you choose. The dialog opens on the machine running the
server (needs tkinter). The new folder lasts until the server restarts.

### Connections

Open **Connections** to scan active local IPv4 networks without connecting to the roboRIO
or listing/downloading logs. Install the updated `requirements.txt` (adds `psutil` for
Windows/macOS/Linux adapter inventory). Click **Scan connections**, optionally entering a
Pi IPv4 address or subnet. Active private adapter networks of /22 or smaller and configured
scan targets are probed for SSH and PhotonVision. Larger networks, including link-local
169.254.0.0/16, require an explicit IP or smaller subnet. Scans are limited to 4096 targets.

Results show adapter IPs/link state, the local source address used to reach each device,
PhotonVision/SSH port reachability, SSH/SFTP login, and recordings-directory readability.
An SSH-only device is included even if PhotonVision is stopped. The device-tree model
confirms Orange Pi identity after login; an open port alone is only a candidate.
Checks use configured per-host credentials or `pi_discovery` defaults, falling back to
user `pi` and local SSH keys when no config exists. Credentials are never returned to the
browser. Checks only read the devices. Fetch Bundle keeps its automatic discovery and
links to this independent diagnostics view; a failed RIO connection cannot hide its results.

For direct Ethernet, check that the laptop and Pi have addresses in the same subnet.
A cable does not supply DHCP; a laptop with 169.254.x.x cannot automatically reach a Pi
with a static 10.14.5.x address. Set an unused laptop address in the Pi's subnet, then
check the Pi IP explicitly. Overlapping Wi-Fi/Ethernet subnets can select the wrong route;
the reported laptop source address helps identify this. Login rejection means to check
user/key/password; successful login with an unavailable folder means to check the path
and permissions. Cancel stops scheduling further checks; in-flight checks finish before
the job reports cancellation.

### Fetch Bundle diagnostics

After a match, click **Fetch, trim & download** on its RIO log row. This fetches
the original `.wpilog` and selected Pi sessions, creates a verified trimmed copy,
and starts a ZIP download without leaving the page. The original stays unchanged.
Automatic pairing includes separate auto/teleop sessions for each camera; expand
the row to inspect or override the selection, especially when timestamps are uncertain.

**How a Pi frame is tied to a log.** Log timestamps and the Pi's `t_sec` are the same axis (seconds
since the roboRIO booted), so the only question is *which boot*. A boot is identified by its
**epoch**, the wall clock at log t=0 (`wall clock - time since boot`), which is constant for the
boot and minutes apart between boots (`server/pairing.py`, `server/log_clock.py`):

1. **Exact, once the log is downloaded.** Robot code records the epoch into the AdvantageKit log
   (`RealOutputs/RobotTime/EpochMs`, plus a per-run `BootId`; `WallClockEpoch.java`, written on change
   only). The plain WPILib log has `NT:/RobotTime/WallClockMs` (and the same two entries mirrored from
   NetworkTables), from which the epoch is the value minus the sample's log time. A Pi session's epoch is
   its first manifest row's `timestamp_utc` minus `t_sec` (or, for older recordings, the session folder's
   name time minus the first `t_sec`). The bundle job reads the log's epoch and true duration after the
   download and takes **every session of that boot whose frames overlap the log's time range**, however many
   pieces the recorder cut the match into. The note ("picked N session(s) by boot clock: ...") is on the
   job result as `pairing_note`. A hand-picked selection (`manual`) is never changed; if the log has no
   epoch (an AdvantageKit log from before `WallClockEpoch`) or no session shares it, the file-name
   suggestion is kept and the note says why.
2. **Suggested in the list, from file names.** Before anything is downloaded only the file name is
   known, and its time is when the Driver Station first synced the roboRIO clock (20 s to 412 s
   after boot at Ruckus), not boot. The listing reads each session's epoch from its manifest (the
   first and last 16 KB, over SFTP) and gives each boot to the first log named within 20 minutes
   after it, so a match that starts an hour after the sync still pairs. Epoch-less sessions fall back to the old window
   (the file time plus an assumed 30 minutes, cut off at the next log).
3. **Twin logs share.** Every boot writes an `akit_*` and an `FRC_*` log a few seconds apart with the
   same FMS event/match suffix; they are treated as one boot and get the same sessions (previously the
   `akit_*` log claimed them all and the `FRC_*` twin got none).

The Health Check page adds a **Vision recording** section for a log opened with its `.vision` folder:
per camera, the share of the enabled (auto + teleop) time within 0.5 s of a frame, and the longest
stretch with none, with the largest gaps (seconds into the log) in the row's detail
(`server/vision_coverage.py`). A bundle can hold every frame that exists and still be sparse, because
the recorder never captured what fell between sessions; this makes that visible instead of silent. Warn below
90 %, fail below 50 %; longest gap warns above 10 s, fails above 60 s. A camera the robot logged but
that has no recording folder is a failure.

The ZIP contains the original, `<name>.trimmed.wpilog`, `<name>.trim.json`, and
`<name>.vision/<camera>/boot.../` with all selected recording files, including
`recorder.log` and its rotated backup when the updated recorder is installed
(see the recorder session diagnostics change). Trimming uses the shared WPILog Janitor
engine: all enabled periods with two seconds before/after, original timestamps,
and full-log battery/DS/match context. Out-of-order logs are sorted only in a working
copy and verified before trimming. Vision timestamps stay aligned. If no enabled
periods can be identified, the derived copy keeps the entire original and the page
and report explain why. If timestamp parsing, ordering, or trim verification fails,
the download still contains the exact original log, selected recordings, and a
`<name>.trim.json` report explaining the failure. The page shows the same warning;
no unverified `.trimmed.wpilog` is included. This covers the oversized timestamp
error in `logs/logbench-20261020-191034-010167.log` (a 259,823,168-byte RIO log had
already finished downloading before trim indexing failed). Transfer failures,
cancellation, and filesystem/ZIP write errors still stop the job.

Use **Open log** to review the fetched original or **Download ZIP again** to repeat
the prepared download. ZIP import accepts both original-only legacy bundles and
these original-plus-trimmed bundles. Prepared ZIPs and derived copies are stored
under the local log root's `.bundles/<job-id>/`; the original remains at the log root.
Those prepared files can be removed when no longer needed. One action covers the
selected RIO log and camera sessions; it does not export unrelated matches or the
Pi's entire systemd journal.

The adjacent **Fetch + battery analysis** button runs that same complete workflow
and adds `<name>.battery.html` (self-contained Battery Insights report) and
`<name>.battery.json` to the ZIP. Analysis always uses the full original log, with
the whole-log window and default 8 V low-voltage warning, so disabled recovery and
current telemetry are available. The trimmed copy preserves full-log voltage and
brownout signals but trims most current/motor signals; it is not used for this
analysis. Both report files are also retained when the ZIP is imported. After
completion, **Open Battery Insights** opens the original full log for interactive
review. The normal button skips battery analysis. Missing telemetry is explained
in the report; analysis errors stop the job visibly without altering the original.
If trimming cannot safely process the log, battery analysis is skipped with a warning
and the original-plus-recordings ZIP is still available for diagnosis.

The Fetch Bundle page runs remote directory discovery and downloads as tracked jobs. It
shows the current remote phase, elapsed time, bytes/files transferred, rolling throughput,
and ETA when a byte total is known. A transfer that receives no data for 60 seconds fails
instead of appearing stalled; set the optional top-level
`"transfer_idle_timeout_seconds"` value in the ignored
`server/remote_config.json` to adjust that per network. A roboRIO log the robot is still
writing (the newest one, while robot code runs) is copied as it is at the moment of the
download, plus one catch-up pass, and the result says how much was left on the robot; fetch
it again after the robot code restarts for the rest. Before this, the download followed the end
of the growing file, and over a slow link it never finished (11-03). Each server run writes a detailed
diagnostic log under `tools/logbench/logs/`; the newest ten runs are retained locally and
the folder is ignored by Git.

#### Orange Pis are discovered, not listed

Each Orange Pi's metrics publisher (`coprocessor/orangepi-nt-publisher.py`) publishes its
name and address under `/OrangePi/<board-name>/` (`IP` and `Host`, next to the CPU/RAM
metrics). When the Fetch Bundle page loads it asks the roboRIO's NetworkTables server for
that table, so **`remote_config.json` needs only the `rio` entry** — no per-Pi list, and no
assumption about how many boards there are or what they are called. The page shows what it
found (`Found on NetworkTables: LeftPi (10.14.5.21), …`) above the session list. The laptop
must be on the robot network when the page loads.

Two things NetworkTables cannot say come from the optional `pi_discovery` block: the SSH
`user` (default `pi`) and `recordings_path` (default `/home/pi/vision-recordings`).

NetworkTables is backed up by a **network scan**, run in parallel: every address on the
robot subnet `10.TE.AM.0/24` (team number read from the `rio` host) is probed for
PhotonVision's web UI on port 5800. Each board that answers is named by its own
`/etc/hostname`, read over SSH. That finds a board whose publisher is stopped, old, or
can't reach NT. The scan runs only when the laptop has an address on that subnet, and it
gives up when the NT timeout does, so it never makes the page slower. A board found both
ways is listed once, under its NT name. `"scan": false` turns the scan off.
`"scan_subnets": ["192.168.1.0/24"]` and `"scan_hosts": ["LeftPi.local"]` add bench networks
or names to probe, and `"team"` overrides the team number.

To pin a Pi by hand — a bench board with a fixed address, or a non-default recordings
folder — list it under `"pis"`. A listed entry wins over a discovered Pi with the same name
(ignoring case) or the same address, and the two are never duplicated:

```json
"pis": [{"name": "LeftPi", "host": "10.14.5.21", "user": "pi", "recordings_path": "/mnt/usb/rec"}]
```

The original single `"pi": {…}` entry still works. Set `"pi_discovery": {"enabled": false}`
to use only the listed Pis (then at least one is required).

Sessions from every Pi are listed together and paired with a log by time. If a Pi that was
found or listed cannot be reached, the other Pis and the RIO logs still list, and a note
above the sessions names the missing board, its host and the SSH error, so a missing camera
never passes for one that didn't record. Entries in `remote_config.json` that LogBench
doesn't recognise are reported the same way instead of being silently ignored. If discovery itself fails (laptop not on the robot network,
`pyntcore` missing) the page says so and falls back to any hand-listed Pis; with none listed,
the logs still appear but there are no vision recordings to fetch.

A board that shows up on NetworkTables with no address was not re-synced with the current
publisher: re-run `coprocessor\Bootstrap-OrangePi.ps1` for that board (it copies the current
publisher and restarts it).

#### How cameras are named

LogBench never assumes camera names. The cameras for a log are whatever appears under
`Vision/<name>/…` in that log. A recording folder on a Pi is named by whoever set up the
recorder (`CAMERA_NAME`, the systemd instance such as `left`), so each folder is matched to a
logged camera **ignoring case** (`left` ↔ `Left`). A recording folder that matches no logged
camera is not shown, and the log's warnings list both names so the mismatch can be fixed on
the Pi or in robot code.

#### Requirement: ffmpeg

Turning a camera's saved frames into the scrubbable video needs the `ffmpeg` command on the
PATH of the machine running `server/main.py` (the laptop — not the roboRIO or the Pi). Without
it the log still opens, but with a "Vision preview … could not be built: ffmpeg is not on
PATH" warning and no camera video.

```bash
winget install Gyan.FFmpeg      # Windows; then open a new terminal
ffmpeg -version                 # confirm it is found
```

**Inside the calibration app** — Tab 6 of `tools/camera-calibration/calibrate.py` embeds
the player and offers the standalone file as a download. Needs no npm: the built bundle is
committed at `server/assets/player.singlefile.html`.

**Developing the front end:**

```bash
cd web && npm run dev          # http://localhost:5173, proxies /api to port 8765
```

Add `?debug=1` to any of them for an fps counter and a `window.__player` handle.

Keyboard: `space` play/pause · `←`/`→` 1s · `shift+←`/`→` 10s · `,`/`.` one frame · `0`
restart.

**Exporting a comparison** — after running one on the Compare tab, *HTML (for people)* and
*JSON (for LLMs)* download the exact result on screen (`GET /api/compare/export?format=html|json`,
same parameters as `/api/compare`). The HTML mirrors the page's category layout; the JSON
(`logbench.compare/v2`, built in `server/compare_export.py`) adds both log file names (names
only, no paths), each window and DS-mode spans, the category definitions, metric definitions,
per-camera a/b/delta/% change/verdict, tallies (overall, by camera, by category), and a "how to
read" guide. Adding a metric? Add its one-line entry to `DESCRIPTIONS` in `compare_export.py` —
a test fails if you forget.

**Metric categories** (`server/core/categories.py`, rationale in
`docs/adr/0001-camera-health-metric-gating-aggregation-and-range.md`) — every metric declares
one of three kinds of question, decided by *whether a low reading tells you what to fix*:

| Category | Answers | Low means look at | Scored? |
|---|---|---|---|
| **availability** | Does usable data arrive when it should? | connection, mount / FOV, exposure, USB | yes |
| **quality** | When a tag is seen, how good is the solution? | calibration, focus, threshold, decimate | yes |
| **context** | What conditions was this measured under? (speed, range) | nothing — it explains the other two | **never** |

The compare page shows availability and quality as separate score cards and context beside them,
unscored (its rows get verdict `context`, not improved/regressed). `availability_score` and
`quality_score` are separate products; `health_score` is their optional product and, like both,
cannot depend on a context metric (`tests/test_categories.py` enforces that structurally).
`still_score` / `motion_score` mix categories, so they are filed as `legacy` and kept only so
existing scripts keep working. Two rules apply to every health-factor average: it is
**time-weighted** (AdvantageKit only logs a value when it changes, so averaging records weights
by how often a value changed, not how long it lasted) and it covers **only the times a tag was in
view** (the robot zeroes every factor on a loop with no tag; that dropout is reported once, as
`tag_in_view_pct`, not counted inside each factor). A metric that describes the whole run rather
than one camera (`speed_mean_mps`) is declared `per_camera=False` and appears once, as camera
`All`. Not yet done (see the ADR): range-normalised tag area, block/bootstrap verdicts, and the
robot-side `TagInViewFraction` log.

## Health Check

**Match log → Pose filters** compares cameras over the whole log, including disabled time.
Choose **Select interval** to use Vision Insights for a shorter window or an A/B comparison.
Each camera shows its accepted share in green and rejected share in red. Gray means
the rate is unavailable. Rejections appear largest first. Expand **Filter breakdown and
limits** for all counts in pipeline order, including zeroes. Rejections follow robot filter
order. The first failing filter gets the count. Accepted means the pose passed vision filtering.
It does not measure the drivetrain correction.

Robot Z and absolute roll are medians of the raw robot estimates, including rejected ones.
On a level floor, expect both near zero. The display calls roll up to 10° near level and
165° or more upside down. These labels are diagnostic hints only. The reference limits
come from the current robot code (|Z| ≤ 0.75 m and single-tag ambiguity < 0.20).
Low ambiguity cannot validate the mounting transform. Boundary combines field limits and height. A high boundary count with unusual Z or roll is a
reason to check mounting. The single-tag median excludes the multi-tag sentinel. A dash means
unavailable, and unattributed poses have no recorded outcome in the available counts.

**Live robot** attempts team 1405 on entry. Disconnect to change the team or address.
Deploy the matching robot build for live pose filters. Each camera publishes one rolling
second of actual decisions and raw medians about five times per second under
`/AdvantageKit/RealOutputs/Vision/<camera>/Health/PoseFilters1s`. LogBench replaces the
previous snapshot on each poll. Reset clears latched checks independently of this window.
The tag list is the latest reading. A missing or stale packet shows a waiting message.

The double array contains FPGA time, raw, accepted, timestamp rejects, ambiguity rejects,
boundary rejects, velocity rejects, median Z (m), median absolute roll (degrees) and median
single-tag ambiguity. Empty medians use NaN on NT and null in JSON. Recorded logs continue
to use per-loop channels. Startup loops without raw poses can precede the first filter
counter. A missing counter during a raw observation still leaves attribution unknown.

The **Health Check** tab (it replaced Pit Check) runs one configurable list of checks over either the live
robot in the pits (NetworkTables) or a finished match log: vision, the Orange Pis and their recorders, the
roboRIO (CAN, battery, loop time, alerts) and every motor, each with a green/amber/red icon, the value, and
the rule in words. The checks live in `server/health_checks.toml`; adding a metric is a few lines of TOML and
no code. See `docs/logging/health-check.md`.

## CAN Bus

Live only: which CAN devices are answering, and where the wire is probably open. The verdict logic is
`server/can_bus.py`, the wiring order is `server/can_wiring.toml`, and `testkit/fake_can_robot.py` stands in for a robot.
How to use it: [docs/tools/can-bus-debugger.md](../../docs/tools/can-bus-debugger.md).

## Layout

```
server/
  model.py            PlayerSpec / Track / Panel / Group  -- generic, no domain concepts
  encode.py           columnar + delta + RLE wire format
  export.py           inline a spec into the single-file bundle
  main.py             FastAPI: log listing, spec endpoint, static hosting
  dump_spec.py        CLI: wpilog -> spec JSON (+ --stats). Headless, no browser needed.
  specs/
    camera_health.py  THE vision-aware module. Log keys, health factors, field geometry.
  assets/
    player.singlefile.html   committed build output (see "Committed build" below)
web/src/
  player/   clock.ts (rAF, plain class), cursor.ts (monotonic lookup), decode.ts, types.ts
  panels/   FieldPanel, TimeSeriesPanel, ReadoutPanel, PanelHost
  controls/ TransportBar
  loader/   useSpec (inlined vs fetched vs picker), LogPicker
```

## Adding a new kind of playback

Write one module in `server/specs/` exposing `NAME`, `LABEL`, and
`build(signals, title=...) -> (PlayerSpec, data)`, then register it in
`server/specs/__init__.py`. Declare your groups (the entities), tracks (the metrics),
panels, and a layout. Nothing in `web/` changes.

`camera_health.py` is the worked example: it maps `Vision/*/Health/*` log keys onto
generic scalar/string/pose2d/intset tracks and lays them out as a field panel, a readout,
and one trend chart per camera.

To add a new *kind of panel* instead: write the component and add one line to
`web/src/panels/PanelHost.tsx`.

## Design notes

**React never re-renders during playback.** The clock is a plain class holding a mutable
`time`; panels subscribe with `useFrame` and draw straight to canvas. React renders only
for things a human did — play/pause, speed, a legend toggle. The one DOM panel (the health
readout) is throttled to 10Hz, because text changing 60 times a second is unreadable
anyway. Measured: 6 DOM mutations across 120 frames.

**Static content is rasterized once.** A trend chart's traces are identical on every frame;
only the playhead moves. They are drawn into an offscreen canvas and blitted, so a frame
costs one `drawImage` plus a line and a few dots. Redrawing the polylines per frame is
exactly what made the old version unusable. The buffer is invalidated only by a resize or
a legend toggle.

**Lookups remember where they were.** Time almost always advances by one frame, so
`Cursor` walks forward a sample or two and only binary-searches on a discontinuity
(a scrub). Trails use two cursors for the window bounds and draw straight out of the typed
arrays — no per-frame allocation.

**Time comes from the wall clock.** `t += realElapsed * speed`, not a fixed step per frame,
so a slow frame costs smoothness rather than sync. Frame deltas are clamped so returning to
a backgrounded tab doesn't teleport the playhead.

**NaN means "could not measure", not zero.** The robot publishes NaN when a health factor
is unmeasurable. It survives encoding as JSON `null`, decodes back to NaN, and every
consumer renders it as a gap or `n/a` — never as a value, and never as a stale previous
reading. Samples further from the playhead than `staleness_sec` are treated as absent too,
matching `vision_analyzer.metrics.nearest_value`.

## Committed build

After pulling changes, restart LogBench and refresh the browser. The server uses the checked-in
single-file app when `web/dist/index.html` is missing or older. A newer local `npm run build`
takes precedence.

`server/assets/player.singlefile.html` is a build artifact and is checked in on purpose:
the Streamlit calibration app and the standalone export both need it, and teammates running
the calibration tool should not need Node installed. **Rebuild and commit it whenever
`web/src` changes:**

```bash
cd web && npm run build:single
```

## Tests

```bash
python -m pytest tests -q
cd web && npm test
```

The Python and TypeScript suites pin the two halves of the same wire format; if
`server/encode.py` changes shape, `web/src/player/decode.ts` changes with it.

### Pose filter verification

With `notes/09-22/akit_26-09-23_00-15-02_baseline.wpilog`, the browser showed
852 of 855 LeftCam poses accepted, with three velocity rejections. RightCam passed
all 832. Timestamp counts were unavailable and displayed as dashes. A synthetic
boundary case showed 1,260 of 1,300 rejected (96.9%). The checked-in UI passed
the browser check. The test suites passed 85 web and 583 Python tests, with one
Python test skipped because its Q24 log was unavailable.

After the camera summary redesign, all 88 web tests and both builds passed.
Chromium verified the historical log on desktop and mobile and the expanded breakdown
with simulated RightCam data (0 of 1,300 accepted, Z 1.49 m, roll 179.5°).
The summary flagged the height and inversion while preserving the recorded split
of 1,290 boundary and 10 ambiguity rejections.

### Live verification

The offline robot build passed, including the rolling window and synthetic inverted-mount
tests. LogBench passed 88 web and 585 Python tests (Q24 log unavailable, one skip).
Chromium against a local NT4 server verified a single automatic 1405 request redirected
to loopback, both cameras seeing tag 10, 30 of 30 accepted on LeftCam, 24 boundary
rejections on RightCam, expiry after publishing stopped, and manual disconnect.
The physical mount still needs verification after deployment.

## Known limits

- Field geometry and AprilTag positions come from `vision_analyzer.constants`, which is
  still 2026 Reefscape. Update there for 2027.
- No live NetworkTables mode yet. `PlayerProvider` is structured to take a live source, and
  a FastAPI websocket is the natural next step — at which point the calibration app's
  separate Live Health tab could fold into this.
