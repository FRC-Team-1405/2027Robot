"""Odometry shootout: which pose estimate drives the robot to the right spot, and which bridges camera gaps best
(README.md next to this file; runs.toml is the plan).

From the repo root:

    python docs/experiments/drivetrain/odometry-shootout/analyze.py --attempt YYYY-MM-DD
        Reads attempts/<date>/manifest.json (the experiment runner's record: each run's log, enable window and
        switches), checks each log really ran with the switches asked, and writes attempts/<date>/results.json.

    python docs/experiments/drivetrain/odometry-shootout/analyze.py --log LOG.wpilog [LOG2 ...]
        The same per-log numbers for logs given by hand (any log recorded with IMU_ODOMETRY_LOGGING on).

    python docs/experiments/drivetrain/odometry-shootout/analyze.py selftest

Per run:
  stop_error   Closed loop: at each corner's Hold (robot still, Shootout/Phase = "Hold"), where the cameras say the
               robot really is (median of every raw camera estimate in the hold) against the corner it was sent to.
               Split by lap (gentle / hard). This is the number that says which pose to drive on.
  odometry     Open loop, from core/odometry.py (LogBench uses the same code): the interval test (between two good
               vision readings, how wrong was each motion source), blackout drift of every shadow, slip summary.
"""
import json
import math
import sys
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
LOGS = REPO / "logs"
sys.path.insert(0, str(REPO / "tools" / "logbench" / "server"))
sys.path.insert(0, str(REPO / "tools" / "wpilog-utils"))

import paths  # noqa: E402,F401  (puts vision_analyzer on sys.path)
from core import odometry as odo  # noqa: E402
from core.signals import find_signal  # noqa: E402

LAP_NAMES = {0: "gentle (1.5 m/s, 2 m/s^2)", 1: "hard (3 m/s, 6 m/s^2)"}
SOURCE_BY_SWITCH = [("DRIVE_ON_VISION_ONLY_POSE", "vision only"), ("DRIVE_ON_VISION_IMU_POSE", "vision + IMU"),
                    ("DRIVE_ON_HYBRID_POSE", "hybrid (IMU during slip)")]


def _hold_at(series, t):
    """Value of a step signal at t (last record at or before t)."""
    best = None
    for ts, v in series or []:
        if ts > t:
            break
        best = v
    return best


def raw_camera_points(signals, window=None):
    """(capture t, x, y) of every raw camera estimate, all cameras."""
    out = []
    for key in signals:
        if not key.endswith("/RawEstimatedPoses") or "RealOutputs" in key:
            continue
        ts_key = key.replace("RawEstimatedPoses", "RawTimestampsSec")
        for (_, poses), (_, stamps) in zip(signals.get(key, []), signals.get(ts_key, [])):
            for p, s in zip(poses or [], stamps or []):
                if window is None or window[0] <= s <= window[1]:
                    out.append((s, p["x"], p["y"]))
    out.sort()
    return out


def stop_error(signals, window=None):
    """Per Hold: the corner asked for and where the cameras put the robot. Summary per lap."""
    phase = find_signal(signals, "Shootout/Phase") or []
    target = find_signal(signals, "Shootout/Target") or []
    lap = find_signal(signals, "Shootout/Lap") or []
    corner = find_signal(signals, "Shootout/Corner") or []
    if not phase or not target:
        return None
    holds = []
    for i, (t, v) in enumerate(phase):
        if v != "Hold" or (window and not window[0] <= t <= window[1]):
            continue
        end = phase[i + 1][0] if i + 1 < len(phase) else t + 1.0
        holds.append((t, end))
    cams = raw_camera_points(signals, window)
    rows = []
    for a, b in holds:
        pts = [(x, y) for s, x, y in cams if a + 0.1 <= s <= b]
        tg = _hold_at(target, b - 0.01)
        if len(pts) < 5 or not tg:
            continue
        mx, my = median(p[0] for p in pts), median(p[1] for p in pts)
        pts = [p for p in pts if math.hypot(p[0] - mx, p[1] - my) < 0.5] or pts   # drop gross outliers
        mx, my = median(p[0] for p in pts), median(p[1] for p in pts)
        tp = tg[0]
        rows.append({"t": round(a, 2), "lap": _hold_at(lap, a), "corner": _hold_at(corner, a),
                     "error_cm": round(100 * math.hypot(mx - tp["x"], my - tp["y"]), 1), "camera_points": len(pts)})
    by_lap = {}
    for lp in sorted({r["lap"] for r in rows if r["lap"] is not None}):
        e = [r["error_cm"] for r in rows if r["lap"] == lp]
        by_lap[LAP_NAMES.get(lp, str(lp))] = {"n": len(e), "median_cm": round(median(e), 1), "max_cm": max(e)}
    aborted = find_signal(signals, "Shootout/Aborted")
    return {"holds": rows, "by_lap": by_lap, "aborted": bool(aborted and any(v for _, v in aborted))}


def analyze_signals(signals, window=None):
    return {"stop_error": stop_error(signals, window), "odometry": odo.analyze(signals, window)}


def load(path):
    from core.log import Log
    return Log.load(path).signals


def source_of(switches):
    for sw, name in SOURCE_BY_SWITCH:
        if switches.get(sw):
            return name
    return "fused (today)" + (", slip-aware" if switches.get("SLIP_AWARE_VISION_TRUST") else "")


def from_manifest(attempt):
    import tomllib
    from wpilog_utils.switches import switch_values
    att = HERE / "attempts" / attempt
    plan = tomllib.loads((HERE / "runs.toml").read_text(encoding="utf-8"))
    manifest = json.loads((att / "manifest.json").read_text(encoding="utf-8"))["runs"]
    rows = []
    for run in plan["runs"]:
        entry = (manifest.get(run["id"]) or {}).get("robot")
        if not entry or entry.get("status") != "ok" or not (entry.get("log") or {}).get("name"):
            print(f"{run['id']}: not run yet, or no log")
            continue
        name = Path(entry["log"]["name"]).stem
        hits = sorted(LOGS.glob(f"**/{name}.wpilog"))
        if not hits:
            print(f"{run['id']}: log {name} not found under logs/")
            continue
        w = entry.get("enable_window") or {}
        window = (w["t_enable"], w["t_disable"]) if w.get("t_enable") else None
        signals = load(hits[0])
        asked = entry.get("switches_asked", {})
        problems = []
        for sw, want in asked.items():
            seen = switch_values(signals, sw, window)
            if seen != {want}:
                problems.append(f"switch {sw}: asked {want}, the log shows {sorted(seen) or 'nothing recorded'}")
        r = analyze_signals(signals, window)
        r.update(id=run["id"], log=name, source=source_of(asked), switches_asked=asked, problems=problems)
        rows.append(r)
        print_run(r)
    out = {"runs": rows, "by_source": by_source(rows)}
    (att / "results.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {att / 'results.json'}")
    print(json.dumps(out["by_source"], indent=1))


def by_source(rows):
    """Stop error pooled per pose source and lap, over runs without problems."""
    out = {}
    for r in rows:
        if r.get("problems") or not r["stop_error"]:
            continue
        for lap, s in r["stop_error"]["by_lap"].items():
            out.setdefault(r["source"], {}).setdefault(lap, []).extend(
                h["error_cm"] for h in r["stop_error"]["holds"] if LAP_NAMES.get(h["lap"]) == lap)
    return {src: {lap: {"n": len(e), "median_cm": round(median(e), 1), "max_cm": max(e)} for lap, e in laps.items()}
            for src, laps in out.items()}


def print_run(r):
    se = r["stop_error"] or {}
    flag = "  !! " + "; ".join(r.get("problems") or []) if r.get("problems") else ""
    print(f"{r.get('id', r.get('log'))}: {r.get('source', '')}  stop error {se.get('by_lap')}"
          f"{'  ABORTED' if se.get('aborted') else ''}{flag}")
    it = (r["odometry"] or {}).get("interval_test")
    if it:
        for row in it["intervals"]:
            s = row["sources"]
            print(f"   {row['interval_s']:>4} s pairs ({row['pairs']}): " + ", ".join(
                f"{k} {v['median_cm']} cm" for k, v in s.items()))


def selftest():
    # Two holds: the cameras put the robot 3 cm and 10 cm from the corners asked for.
    sig = {"RealOutputs/Shootout/Phase": [(1.0, "Drive"), (2.0, "Hold"), (3.0, "Drive"), (4.0, "Hold"), (5.0, "Done")],
           "RealOutputs/Shootout/Lap": [(1.0, 0), (3.5, 1)],
           "RealOutputs/Shootout/Corner": [(1.0, 1), (3.5, 2)],
           "RealOutputs/Shootout/Target": [(1.0, [{"x": 1.0, "y": 1.0, "rot": 0}]), (3.0, [{"x": 2.0, "y": 1.0, "rot": 0}])],
           "Vision/LeftCam/RawEstimatedPoses": [], "Vision/LeftCam/RawTimestampsSec": []}
    for k in range(40):
        t = 2.15 + k * 0.02
        sig["Vision/LeftCam/RawEstimatedPoses"].append((t, [{"x": 1.03, "y": 1.0}]))
        sig["Vision/LeftCam/RawTimestampsSec"].append((t, [t]))
        t2 = 4.15 + k * 0.02
        sig["Vision/LeftCam/RawEstimatedPoses"].append((t2, [{"x": 2.0, "y": 1.10}]))
        sig["Vision/LeftCam/RawTimestampsSec"].append((t2, [t2]))
    sig["Vision/LeftCam/RawEstimatedPoses"].sort(key=lambda r: r[0])
    sig["Vision/LeftCam/RawTimestampsSec"].sort(key=lambda r: r[0])
    se = stop_error(sig)
    errs = [h["error_cm"] for h in se["holds"]]
    assert errs == [3.0, 10.0], errs
    assert se["by_lap"][LAP_NAMES[0]]["median_cm"] == 3.0
    assert source_of({"DRIVE_ON_VISION_IMU_POSE": True}) == "vision + IMU"
    print("selftest ok")


def main():
    a = sys.argv[1:]
    if a[:1] == ["selftest"]:
        selftest()
    elif "--attempt" in a:
        from_manifest(a[a.index("--attempt") + 1])
    elif "--log" in a:
        for p in a[a.index("--log") + 1:]:
            r = analyze_signals(load(p))
            r["log"] = p
            print_run(r)
            print(json.dumps(r, indent=1))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
