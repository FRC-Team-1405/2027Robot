"""Metrics for the pose-solver comparison (see README.md next to this file).

Three steps, from the repo root, after the runs (python -m exprunner run runs.toml, from tools/exprunner):

    python docs/experiments/vision/pose-solver-comparison/analyze.py replay
        writes attempts/<date>/replay.ps1: one AdvantageKit replay (AKIT_LOG_PATH=<log>, gradlew simulateJava) per log
        that has raw-result logging on. Gradle only runs in a normal terminal, so run that script there:
            powershell -ExecutionPolicy Bypass -File docs/experiments/vision/pose-solver-comparison/attempts/<date>/replay.ps1
        Each replay writes <log>_sim.wpilog next to the log; PoseSolverComparison (replay-only) adds
        ReplayOutputs/PoseSolvers/<camera>/... to it.
    python docs/experiments/vision/pose-solver-comparison/analyze.py
        reads the logs and the _sim logs, writes data/<run>/ (a small extract) and results.json.
    python docs/experiments/vision/pose-solver-comparison/analyze.py --from-extract
        the same from the committed extract alone (no logs needed).
    python docs/experiments/vision/pose-solver-comparison/analyze.py selftest
        checks the metric functions on synthetic data with known answers.

What it computes, per run and camera (definitions in README.md, Background):
  a. Replay comparison (every run with VISION_RAW_RESULT_LOGGING on: L1*, C*), from the _sim log. Per strategy
     (MultiTag, LowestAmbiguity, TrigSolve, Constrained, and the combinations Robot2026 = MultiTag else
     LowestAmbiguity, MultiTagElseTrig, MultiTagElseConstrained): availability, jitter and noise after 1 s (the
     crossover experiment's own functions, imported), and the flip rate; split by 1 tag vs 2+ tags.
  b. Leave-one-out (Loo/* arrays): xy and heading error of each single-tag strategy against the same frame's multi-tag
     answer, by tag distance, and the share of gross errors (> 0.5 m; for LowestAmbiguity that is the ambiguity flip).
  c. Robot A/B (C0* vs C1*), from the robot's own log: the crossover metrics on each camera's raw estimates, jitter of
     the fused pose, accepted samples per second, and the share of the run with no accepted vision for > 100 ms.
  d. Logging cost (L0* vs L1*): Timing/Vision/<cam>/ReadInputsMs and ProcessInputsMs, Timing/VisionMs, AdvantageKit's
     loop times, slow cycles (FullCycleMS > 20 ms), and the log bytes per second of RawResultBytes (record sizes).

Every run's switch values are read from the LOG (NetworkInputs/Tuning/ExperimentSwitches/<NAME>) over its window and
checked against runs.toml; any mismatch stops the script (exit 2) before anything is written.

AdvantageKit writes a value only when it changes, so parallel arrays logged in the same loop are re-joined by taking
each key's latest value at or before the driving key's record ("hold last"), never by exact timestamp match.
"""
import argparse
import bisect
import gzip
import importlib.util
import json
import math
import statistics
import sys
import tomllib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
LOGS = REPO / "logs"
ATTEMPTS = sorted(p for p in (HERE / "attempts").glob("*") if p.is_dir())
ATT = ATTEMPTS[-1] if ATTEMPTS else HERE / "attempts" / "none"
DATA = ATT / "data"


def use_attempt(name):
    global ATT, DATA
    ATT = HERE / "attempts" / name
    DATA = ATT / "data"


# The crossover experiment's reading helpers and metrics, imported (not copied) so the numbers are comparable.
_spec = importlib.util.spec_from_file_location(
    "crossover_analyze", REPO / "docs" / "experiments" / "vision" / "pv-crossover-odometry" / "analyze.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)           # also puts tools/wpilog-utils on sys.path
from wpilog_utils.decode import handle_control, parse_wpilog  # noqa: E402
from wpilog_utils.records import iter_records, wpilog_header_end  # noqa: E402
from wpilog_utils.switches import switch_values  # noqa: E402

RAW_SWITCH = "VISION_RAW_RESULT_LOGGING"
TRIG_SWITCH = "VISION_TRIG_SOLVE_FALLBACK"
SOLVERS = ("MultiTag", "LowestAmbiguity", "TrigSolve", "Constrained")
COMBOS = {"Robot2026": ("MultiTag", "LowestAmbiguity"),
          "MultiTagElseTrig": ("MultiTag", "TrigSolve"),
          "MultiTagElseConstrained": ("MultiTag", "Constrained")}
STRATEGIES = SOLVERS + tuple(COMBOS)
LOO_STRATS = ("LowestAmbiguity", "TrigSolve", "Constrained")
LOO_KEYS = ("TagId", "TagDistanceMeters", "Ambiguity", "LowestAmbiguityErrXY", "LowestAmbiguityErrHeading",
            "TrigSolveErrXY", "TrigSolveErrHeading", "ConstrainedErrXY", "ConstrainedErrHeading")
DIST_BINS = {"0-2": (0, 2), "2-4": (2, 4), "4-6": (4, 6), "6+": (6, math.inf), "2-6": (2, 6), "all": (0, math.inf)}
TAG_CLASSES = ("all", "1", "2+")

FLIP_DT_S = 0.05        # two consecutive answers this close in time ...
FLIP_XY_M = 0.25        # ... that differ by more than this (CircleFacingTag on 11-17: p99 2.3 m/s, 0.12 m in 50 ms)
FLIP_DEG = 10.0         # ... or by more than this in heading (p99 90 deg/s, max 150: < 7.5 deg in 50 ms) are a flip
GROSS_XY_M = 0.5        # leave-one-out error above this is a gross error (an ambiguity flip, for LowestAmbiguity)
NO_VISION_GAP_S = 0.1   # a stretch longer than this with no accepted vision sample counts as "no vision"
SLOW_CYCLE_MS = 20.0    # LoggedRobot/FullCycleMS above this is a slow (overrun) loop, as in roborio/loop-overruns

# Decision thresholds (README.md, "What we're testing"), written before any data.
COST_MS_PER_CAM = 0.3   # extra ReadInputs + ProcessInputs per loop per camera with raw logging on
RAW_MB_PER_MIN = 6.0    # raw-result bytes, both cameras: about the whole enabled log's rate on 11-17 (6.0 MB/min)

TIMING_KEYS = ("LoggedRobot/FullCycleMS", "LoggedRobot/UserCodeMS", "LoggedRobot/LogPeriodicMS", "Timing/VisionMs")
CAM_TIMING = ("ReadInputsMs", "ProcessInputsMs")


# --------------------------------------------------------------------------- small helpers

def hold_last(series, times):
    """Value of a logged series at each time: its latest record at or before it (None before the first)."""
    if not series:
        return [None] * len(times)
    ts = [t for t, _ in series]
    out = []
    for t in times:
        i = bisect.bisect_right(ts, t) - 1
        out.append(series[i][1] if i >= 0 else None)
    return out


def inside(t, window):
    return window is None or window[0] <= t <= window[1]


def pct(a, q):
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    return float(np.percentile(a, q)) if len(a) else None


def wrap(a):
    return (np.asarray(a, float) + math.pi) % (2 * math.pi) - math.pi


def tag_class_mask(ntag, cls):
    ntag = np.asarray(ntag, float)
    if cls == "1":
        return ntag == 1
    if cls == "2+":
        return ntag >= 2
    return np.isfinite(ntag) | True


def find_any(sig, *keys):
    for k in keys:
        s = X.find(sig, k)
        if s:
            return s
    return None


# --------------------------------------------------------------------------- reading the robot's log

_PARSED, _RECORDS = {}, {}


def parsed(path):
    path = str(path)
    if path not in _PARSED:
        print(f"  reading {Path(path).name} ...", flush=True)
        _PARSED[path] = parse_wpilog(path)
    return _PARSED[path]


def record_sizes(path):
    """(times, sizes, kind) of every record in the log; kind = camera name for a RawResultBytes record, else ''.
    Record size includes the record header, so it is what the record costs on disk."""
    path = str(path)
    if path in _RECORDS:
        return _RECORDS[path]
    raw = Path(path).read_bytes()
    entries, ts, sizes, kinds = {}, [], [], []
    for eid, t, payload, start, end in iter_records(raw, wpilog_header_end(raw)):
        if eid == 0:
            handle_control(payload, entries)
            continue
        name = (entries.get(eid) or {}).get("name", "")
        ts.append(t)
        sizes.append(end - start)
        kinds.append(name.split("/")[-2] if name.endswith("/RawResultBytes") else "")
    _RECORDS[path] = (np.array(ts), np.array(sizes, float), np.array(kinds, object))
    return _RECORDS[path]


def raw_series(sig, cam, window):
    """One camera's raw (pre-filter) robot-pose estimates, as in the crossover experiment, but with the tag count and
    distance joined by hold-last (AdvantageKit skips unchanged values; an exact-timestamp join loses them)."""
    poses = X.find(sig, f"Vision/{cam}/RawEstimatedPoses") or []
    rec_t = [t for t, _ in poses if inside(t, window)]
    stamps = hold_last(X.find(sig, f"Vision/{cam}/RawTimestampsSec") or [], rec_t)
    counts = hold_last(X.find(sig, f"Vision/{cam}/RawTagCountsPerResult") or [], rec_t)
    dists = hold_last(X.find(sig, f"Vision/{cam}/RawAvgDistancesMeters") or [], rec_t)
    cols = {k: [] for k in ("t", "x", "y", "yaw", "ntag", "dist")}
    pose_at = dict(poses)
    for k, rt in enumerate(rec_t):
        ps, ts, cs, ds = pose_at[rt], stamps[k] or [], counts[k] or [], dists[k] or []
        if len(ts) != len(ps):
            continue
        for j, p in enumerate(ps):
            cols["t"].append(float(ts[j]))
            cols["x"].append(p["x"])
            cols["y"].append(p["y"])
            cols["yaw"].append(2.0 * math.atan2(p["qz"], p["qw"]))
            cols["ntag"].append(cs[j] if len(cs) == len(ps) else float("nan"))
            cols["dist"].append(ds[j] if len(ds) == len(ps) else float("nan"))
    return cols


def read_real(path, window, window_source, sides, switch_names, entry):
    sig = parsed(path)
    out = {"log": Path(path).name, "window": list(window), "window_source": window_source,
           "git_sha": X.last(sig, "RealMetadata/GitSHA"), "git_dirty": X.last(sig, "RealMetadata/GitDirty"),
           "feature_switches": X.last(sig, "RealMetadata/FeatureSwitches"),
           "switches_in_log": {n: sorted(switch_values(sig, n, tuple(window))) for n in switch_names},
           "cams": {}, "timing": {}}
    for k in TIMING_KEYS:
        out["timing"][k] = [[t, v] for t, v in (X.find(sig, k) or []) if inside(t, window)]
    ts, sizes, kinds = record_sizes(path)
    w = (ts >= window[0]) & (ts <= window[1])
    out["log_bytes"] = {"total": float(sizes[w].sum())}
    for side, (pi, cam) in sides.items():
        node = X.video_node(entry, sides, pi, cam)
        c = {"camera": cam, "log_settings": X.pv_settings(sig, pi, cam, window[0], node),
             "raw": raw_series(sig, cam, window),
             "accepted": [[t, len(v or [])] for t, v in (X.find(sig, f"Vision/{cam}/AcceptedPoses") or [])
                          if inside(t, window)],
             "raw_result_bytes": float(sizes[w & (kinds == cam)].sum()),
             "raw_result_records": int((w & (kinds == cam)).sum())}
        for k in CAM_TIMING:
            c[k] = [[t, v] for t, v in (X.find(sig, f"Timing/Vision/{cam}/{k}") or []) if inside(t, window)]
        out["cams"][side] = c
    pose = X.find(sig, "Drivetrain/Pose") or []
    out["pose"] = [[t, v[-1]["x"], v[-1]["y"], v[-1]["rot"]] for t, v in pose if v and inside(t, window)]
    return out


# --------------------------------------------------------------------------- reading the replay (_sim) log

def sim_path(real_log):
    p = Path(real_log)
    return p.with_name(p.stem + "_sim" + p.suffix)      # LogFileUtil.addPathSuffix(path, "_sim")


def solver_key(cam, k):
    # Logger.recordOutput in replay writes under ReplayOutputs/ (RealOutputs/ on the robot).
    return (f"ReplayOutputs/PoseSolvers/{cam}/{k}", f"RealOutputs/PoseSolvers/{cam}/{k}")


def read_sim(path, window, sides):
    sig = parsed(path)
    out = {"sim_log": Path(path).name, "replay_git_sha": X.last(sig, "ReplayMetadata/GitSHA"),
           "replay_git_dirty": X.last(sig, "ReplayMetadata/GitDirty"), "cams": {}}
    for side, (_pi, cam) in sides.items():
        drive = find_any(sig, *solver_key(cam, "TimestampsSec")) or []
        rec_t = [t for t, _ in drive if inside(t, window)]
        cols = ["TagCounts", "BestTagDistanceMeters"] + [f"{s}/{a}" for s in SOLVERS for a in ("X", "Y", "HeadingRad")]
        held = {k: hold_last(find_any(sig, *solver_key(cam, k)) or [], rec_t) for k in cols}
        loo = {k: hold_last(find_any(sig, *solver_key(cam, "Loo/" + k)) or [], rec_t) for k in LOO_KEYS}
        sol = {"t": [], "ntag": [], "dist": [], **{f"{s}/{a}": [] for s in SOLVERS for a in ("X", "Y", "HeadingRad")}}
        loo_cols = {k: [] for k in LOO_KEYS}
        ts_at, skipped = dict(drive), 0
        for i, rt in enumerate(rec_t):
            ts = ts_at[rt] or []
            if any(len(held[k][i] or []) != len(ts) for k in cols):
                skipped += 1
                continue
            sol["t"] += ts
            sol["ntag"] += held["TagCounts"][i]
            sol["dist"] += held["BestTagDistanceMeters"][i]
            for s in SOLVERS:
                for a in ("X", "Y", "HeadingRad"):
                    sol[f"{s}/{a}"] += held[f"{s}/{a}"][i]
            lens = {len(loo[k][i] or []) for k in LOO_KEYS}
            if len(lens) == 1:
                for k in LOO_KEYS:
                    loo_cols[k] += loo[k][i] or []
        out["cams"][side] = {"camera": cam, "solvers": sol, "loo": loo_cols, "skipped_loops": skipped}
    return out


# --------------------------------------------------------------------------- metrics

def strategies(sol):
    """name -> (x, y, heading) arrays (NaN where no answer), including the combinations."""
    out = {s: tuple(np.asarray(sol[f"{s}/{a}"], float) for a in ("X", "Y", "HeadingRad")) for s in SOLVERS}
    for name, (first, second) in COMBOS.items():
        a, b = out[first], out[second]
        use_a = np.isfinite(a[0]) & np.isfinite(a[1]) & np.isfinite(a[2])
        out[name] = tuple(np.where(use_a, a[k], b[k]) for k in range(3))
    return out


def jitter_by_class(t, x, y, yaw, ntag):
    """Crossover jitter (local_jitter residuals), split by tag count."""
    rx, ry, ryaw = X.local_jitter(t, x), X.local_jitter(t, y), X.local_jitter(t, yaw)
    out = {}
    for cls in TAG_CLASSES:
        m = np.isfinite(rx) & np.isfinite(ry) & tag_class_mask(ntag, cls)
        out[cls] = ({"jitter_xy_mm": float(np.sqrt(np.mean(rx[m] ** 2 + ry[m] ** 2)) * 1000),
                     "jitter_yaw_deg": float(np.degrees(np.sqrt(np.mean(ryaw[m] ** 2)))), "scored": int(m.sum())}
                    if m.sum() >= 10 else {"scored": int(m.sum())})
    return out


def flip_stats(t, x, y, h, ntag):
    """Consecutive answers <= FLIP_DT_S apart that jump > FLIP_XY_M or > FLIP_DEG, by the tag class of both."""
    t, x, y, h, ntag = (np.asarray(v, float) for v in (t, x, y, h, ntag))
    out = {}
    if len(t) < 2:
        return {cls: {"pairs": 0, "flips": 0, "rate_pct": None} for cls in TAG_CLASSES}
    dt = np.diff(t)
    close = (dt > 0) & (dt <= FLIP_DT_S)
    jump = (np.hypot(np.diff(x), np.diff(y)) > FLIP_XY_M) | (np.degrees(np.abs(wrap(np.diff(h)))) > FLIP_DEG)
    for cls in TAG_CLASSES:
        both = tag_class_mask(ntag[:-1], cls) & tag_class_mask(ntag[1:], cls)
        pairs, flips = int((close & both).sum()), int((close & both & jump).sum())
        out[cls] = {"pairs": pairs, "flips": flips, "rate_pct": flips / pairs * 100 if pairs else None}
    return out


def replay_metrics(sol, window):
    t = np.asarray(sol["t"], float)
    order = np.argsort(t, kind="stable")
    t = t[order]
    ntag = np.asarray(sol["ntag"], float)[order]
    dist = np.asarray(sol["dist"], float)[order]
    res = {"n_results": int(len(t)),
           "results_by_class": {cls: int(tag_class_mask(ntag, cls).sum()) for cls in TAG_CLASSES}, "strategies": {}}
    for name, (x, y, h) in strategies(sol).items():
        x, y, h = x[order], y[order], h[order]
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(h)
        r = {"availability_pct": {cls: (float(ok[tag_class_mask(ntag, cls)].mean() * 100)
                                        if tag_class_mask(ntag, cls).any() else None) for cls in TAG_CLASSES}}
        if ok.sum() >= 5:
            yaw = np.unwrap(h[ok])
            series = {"t": t[ok], "x": x[ok], "y": y[ok], "yaw": yaw, "ntag": ntag[ok], "dist": dist[ok], "latency_ms": []}
            cm = X.camera_metrics(series, window)
            r.update({k: cm.get(k) for k in ("results_per_s", "jitter_xy_mm", "jitter_yaw_deg", "noise_per_sqrt_s_mm")})
            r["jitter_by_tags"] = jitter_by_class(t[ok], x[ok], y[ok], yaw, ntag[ok])
            r["flips"] = flip_stats(t[ok], x[ok], y[ok], h[ok], ntag[ok])
        res["strategies"][name] = r
    return res


def loo_metrics(loo):
    d = np.asarray(loo["TagDistanceMeters"], float)
    out = {"n": int(len(d)), "strategies": {}}
    for s in LOO_STRATS:
        exy = np.asarray(loo[f"{s}ErrXY"], float)
        eh = np.degrees(np.asarray(loo[f"{s}ErrHeading"], float))
        bins = {}
        for b, (lo, hi) in DIST_BINS.items():
            m = (d >= lo) & (d < hi)
            ans = m & np.isfinite(exy)
            bins[b] = {"n": int(m.sum()), "answered_pct": float(ans.sum() / m.sum() * 100) if m.sum() else None,
                       "xy_median_m": pct(exy[ans], 50), "xy_p90_m": pct(exy[ans], 90),
                       "heading_median_deg": pct(eh[ans], 50), "heading_p90_deg": pct(eh[ans], 90),
                       "gross_pct": float((exy[ans] > GROSS_XY_M).mean() * 100) if ans.sum() else None}
        out["strategies"][s] = bins
    out["ambiguity_flip_pct"] = {b: v["gross_pct"] for b, v in out["strategies"]["LowestAmbiguity"].items()}
    return out


def no_vision(times, window):
    """Share of the window (and longest stretch) with no accepted sample for > NO_VISION_GAP_S."""
    pts = [window[0]] + sorted(t for t in times if inside(t, window)) + [window[1]]
    gaps = np.diff(pts)
    long = gaps[gaps > NO_VISION_GAP_S]
    return {"no_vision_pct": float(long.sum() / (window[1] - window[0]) * 100), "longest_s": float(gaps.max()),
            "stretches": int(len(long))}


def series_stats(pairs):
    v = np.array([p[1] for p in pairs], float)
    v = v[np.isfinite(v)]
    return {"mean": float(v.mean()), "p95": float(np.percentile(v, 95)), "n": int(len(v))} if len(v) else None


def robot_metrics(real):
    window = tuple(real["window"])
    dur = window[1] - window[0]
    out = {"cameras": {}}
    acc_any = []
    for side, c in real["cams"].items():
        s = {k: np.asarray(v, float) for k, v in c["raw"].items()}
        order = np.argsort(s["t"], kind="stable")
        s = {k: v[order] for k, v in s.items()}
        s["yaw"] = np.unwrap(s["yaw"]) if len(s["yaw"]) else s["yaw"]
        s["latency_ms"] = []
        m = {k: v for k, v in X.camera_metrics(s, window).items() if k not in ("latency_ms_mean",)}
        if len(s["t"]) >= 5:
            m["jitter_by_tags"] = jitter_by_class(s["t"], s["x"], s["y"], s["yaw"], s["ntag"])
        acc_t = [t for t, n in c["accepted"] if n > 0]
        acc_any += acc_t
        m["accepted_per_s"] = sum(n for _, n in c["accepted"]) / dur
        m.update(no_vision(acc_t, window))
        out["cameras"][side] = m
        c["_series"] = s
    out["accepted_per_s_total"] = sum(m["accepted_per_s"] for m in out["cameras"].values())
    out["no_vision_any_camera"] = no_vision(acc_any, window)
    if len(real["cams"]) == 2:
        out["left_minus_right"] = X.left_minus_right(real["cams"]["left"]["_series"], real["cams"]["right"]["_series"])
    p = np.asarray(real["pose"], float)
    if len(p) >= 20:
        pt, px, py, pr = p[:, 0], p[:, 1], p[:, 2], np.unwrap(p[:, 3])
        out["fused_pose"] = jitter_by_class(pt, px, py, pr, np.full(len(pt), np.nan))["all"]
    for c in real["cams"].values():
        c.pop("_series", None)
    return out


def cost_metrics(real):
    window = tuple(real["window"])
    dur = window[1] - window[0]
    out = {k: series_stats(v) for k, v in real["timing"].items()}
    full = [v for _, v in real["timing"].get("LoggedRobot/FullCycleMS", [])]
    out["slow_cycles_pct"] = sum(v > SLOW_CYCLE_MS for v in full) / len(full) * 100 if full else None
    out["log_MB_per_min"] = real["log_bytes"]["total"] / dur * 60 / 1e6
    out["cameras"] = {}
    for side, c in real["cams"].items():
        cm = {k: series_stats(c[k]) for k in CAM_TIMING}
        if cm["ReadInputsMs"] and cm["ProcessInputsMs"]:
            cm["read_plus_process_ms"] = cm["ReadInputsMs"]["mean"] + cm["ProcessInputsMs"]["mean"]
        cm["raw_result_kB_per_s"] = c["raw_result_bytes"] / dur / 1e3
        cm["raw_result_MB_per_min"] = c["raw_result_bytes"] / dur * 60 / 1e6
        cm["raw_result_records_per_s"] = c["raw_result_records"] / dur
        out["cameras"][side] = cm
    out["raw_result_MB_per_min_total"] = sum(c["raw_result_MB_per_min"] for c in out["cameras"].values())
    return out


# --------------------------------------------------------------------------- extract (data/<run>/)

def _round(o, nd=6):
    if isinstance(o, float):
        return round(o, nd) if math.isfinite(o) else o
    if isinstance(o, list):
        return [_round(v, nd) for v in o]
    if isinstance(o, dict):
        return {k: _round(v, nd) for k, v in o.items()}
    return o


def write_json_gz(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(_round(obj), f, separators=(",", ":"))


def read_json_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------- runs

def run_window(entry, sig_path):
    w = entry.get("enable_window") or {}
    if w.get("t_enable") and w.get("t_disable"):
        return (w["t_enable"], w["t_disable"]), "enable window from the runner"
    win = X.auto_window(parsed(sig_path))
    if win is None:
        raise ValueError("no enable window in the manifest and no autonomous span in the log")
    return win, "longest autonomous span in the log"


def usable(entry):
    return entry and entry.get("status") == "ok" and (entry.get("log") or {}).get("name")


def load_run(run, entry, sides, switch_names, from_extract):
    """(real, sim, notes): from the logs (writing the extract) or from data/<run>/."""
    d, notes = DATA / run["id"], []
    real = sim = None
    raw_on = run.get("switches", {}).get(RAW_SWITCH, False)
    if not from_extract:
        try:
            path = X.find_log(entry["log"]["name"])
            window, src = run_window(entry, path)
            real = read_real(path, window, src, sides, switch_names, entry)
            write_json_gz(d / "real.json.gz", real)
            if raw_on:
                sp = sim_path(path)
                if sp.exists():
                    if sp.stat().st_mtime < path.stat().st_mtime:
                        notes.append(f"{sp.name} is older than its log: replay again")
                    sim = read_sim(sp, window, sides)
                    write_json_gz(d / "sim.json.gz", sim)
                else:
                    notes.append(f"no replay yet ({sp.name} missing): run analyze.py replay, then the script it writes")
        except FileNotFoundError:
            notes.append("log not on this machine; using the committed extract")
    if real is None and (d / "real.json.gz").exists():
        real = read_json_gz(d / "real.json.gz")
    if raw_on and sim is None and (d / "sim.json.gz").exists():
        sim = read_json_gz(d / "sim.json.gz")
    return real, sim, notes


def check_run(run, entry, real, plan, sides):
    """(switch_problems, other_problems)."""
    sw, other = [], []
    for name, want in run.get("switches", {}).items():
        seen = real["switches_in_log"].get(name, [])
        if seen != [want]:
            sw.append(f"{run['id']}: {name} asked {want}, the log shows {seen or 'no record of it'} over the run")
    asked = entry.get("switches_asked")
    if asked is not None and asked != run.get("switches", {}):
        sw.append(f"{run['id']}: the manifest asked {asked}, runs.toml says {run.get('switches')}")
    raw_on = run.get("switches", {}).get(RAW_SWITCH)
    for side, c in real["cams"].items():
        if raw_on is True and c["raw_result_records"] == 0:
            sw.append(f"{run['id']} {side}: {RAW_SWITCH} on but no RawResultBytes records in the window")
        if raw_on is False and c["raw_result_records"] > 0:
            sw.append(f"{run['id']} {side}: {RAW_SWITCH} off but {c['raw_result_records']} RawResultBytes records")
        cam = c["camera"]
        use = run.get("use", {})
        name = (entry.get("use") or {}).get(cam) or use.get(cam) or use.get("all")
        if not name:
            continue
        want = {**plan.get("defaults", {}), **plan["settings"][name]}
        for k, v in want.items():
            if not X.matches(v, c["log_settings"].get(k)):
                other.append(f"{side} ({cam}) {k}: asked for {v}, the log says {c['log_settings'].get(k)}")
    if entry.get("drifted_between_runs"):
        other.append(f"settings changed between runs: {entry['drifted_between_runs']}")
    if entry.get("drifted_during_run"):
        other.append(f"settings changed during the run: {entry['drifted_during_run']}")
    return sw, other


# --------------------------------------------------------------------------- summaries and decision rules

def mean(vals):
    vals = [v for v in vals if v is not None]
    return statistics.mean(vals) if vals else None


def get(d, *path):
    for p in path:
        if d is None:
            return None
        d = d.get(p) if isinstance(d, dict) else None
    return d


def summarize(results, loo_pool):
    good = [r for r in results if not r["problems"]]
    out = {"loo_pooled": {side: loo_metrics(v) for side, v in loo_pool.items() if v["TagDistanceMeters"]}}

    # Replay: mean over runs of each strategy's numbers, per camera.
    rp = {}
    for side in ("left", "right"):
        rows = [r["replay"][side] for r in good if r.get("replay") and side in r["replay"]]
        if not rows:
            continue
        rp[side] = {}
        for s in STRATEGIES:
            st = [x["strategies"][s] for x in rows]
            flips1 = [get(x, "flips", "1") or {} for x in st]
            pairs, fl = sum(f.get("pairs", 0) for f in flips1), sum(f.get("flips", 0) for f in flips1)
            rp[side][s] = {"runs": len(st),
                           "availability_1tag_pct": mean([get(x, "availability_pct", "1") for x in st]),
                           "noise_per_sqrt_s_mm": mean([x.get("noise_per_sqrt_s_mm") for x in st]),
                           "jitter_xy_mm": mean([x.get("jitter_xy_mm") for x in st]),
                           "jitter_xy_1tag_mm": mean([get(x, "jitter_by_tags", "1", "jitter_xy_mm") for x in st]),
                           "flip_rate_1tag_pct": fl / pairs * 100 if pairs else None, "flip_pairs_1tag": pairs}
    out["replay_pooled"] = rp

    # Robot A/B: C0 vs C1 on the same camera, plus the C0a/C0b run-to-run gap.
    ab = {}
    c_runs = [r for r in good if r["id"].startswith("C") and r.get("robot")]
    keys = ("noise_per_sqrt_s_mm", "jitter_xy_mm", "jitter_yaw_deg", "results_per_s", "accepted_per_s", "no_vision_pct")
    for side in ("left", "right"):
        row = {}
        for k in keys:
            c0 = [get(r, "robot", "cameras", side, k) for r in c_runs if not r["switches"].get(TRIG_SWITCH)]
            c1 = [get(r, "robot", "cameras", side, k) for r in c_runs if r["switches"].get(TRIG_SWITCH)]
            c0, c1 = [v for v in c0 if v is not None], [v for v in c1 if v is not None]
            if c0 and c1:
                row[k] = {"C0": mean(c0), "C1": mean(c1), "C0_gap": max(c0) - min(c0) if len(c0) > 1 else None,
                          "n_C0": len(c0), "n_C1": len(c1)}
        ab[side] = row
    fused = {}
    for k in ("jitter_xy_mm", "jitter_yaw_deg"):
        c0 = [get(r, "robot", "fused_pose", k) for r in c_runs if not r["switches"].get(TRIG_SWITCH)]
        c1 = [get(r, "robot", "fused_pose", k) for r in c_runs if r["switches"].get(TRIG_SWITCH)]
        c0, c1 = [v for v in c0 if v is not None], [v for v in c1 if v is not None]
        if c0 and c1:
            fused[k] = {"C0": mean(c0), "C1": mean(c1), "C0_gap": max(c0) - min(c0) if len(c0) > 1 else None}
    ab["fused_pose"] = fused
    out["robot_ab"] = ab

    # Logging cost: L1 vs L0.
    l_runs = [r for r in good if r["id"].startswith("L") and r.get("cost")]
    on = [r for r in l_runs if r["switches"].get(RAW_SWITCH)]
    off = [r for r in l_runs if not r["switches"].get(RAW_SWITCH)]
    cost = {}
    if on and off:
        def cmp(f):
            a, b = [f(r) for r in off], [f(r) for r in on]
            a, b = [v for v in a if v is not None], [v for v in b if v is not None]
            if not a or not b:
                return None
            return {"L0": mean(a), "L1": mean(b), "delta": mean(b) - mean(a), "L0_gap": max(a) - min(a) if len(a) > 1 else None}
        for side in ("left", "right"):
            cost[side] = {"read_plus_process_ms": cmp(lambda r: get(r, "cost", "cameras", side, "read_plus_process_ms")),
                          "ReadInputsMs": cmp(lambda r: get(r, "cost", "cameras", side, "ReadInputsMs", "mean")),
                          "ProcessInputsMs": cmp(lambda r: get(r, "cost", "cameras", side, "ProcessInputsMs", "mean"))}
        for k in TIMING_KEYS:
            cost[k] = cmp(lambda r, k=k: get(r, "cost", k, "mean"))
        cost["slow_cycles_pct"] = cmp(lambda r: get(r, "cost", "slow_cycles_pct"))
        cost["log_MB_per_min"] = cmp(lambda r: get(r, "cost", "log_MB_per_min"))
        cost["raw_result_MB_per_min_total"] = mean([get(r, "cost", "raw_result_MB_per_min_total") for r in on])
    out["logging_cost"] = cost
    out["decisions"] = decide(out)
    return out


def decide(s):
    """The README's decision rules, applied. None = not enough data yet."""
    d = {}
    both = get(s, "loo_pooled", "both", "strategies")
    la, tr = get(both, "LowestAmbiguity", "2-6"), get(both, "TrigSolve", "2-6")
    rule = {}
    if la and tr and la["xy_median_m"] is not None and tr["xy_median_m"] is not None:
        rule["loo_median_xy_2_6m_lower"] = tr["xy_median_m"] < la["xy_median_m"]
        rule["loo_gross_share_2_6m_lower"] = (tr["gross_pct"] or 0) < (la["gross_pct"] or 0)
    for side in ("left", "right"):
        a, b = get(s, "replay_pooled", side, "Robot2026"), get(s, "replay_pooled", side, "MultiTagElseTrig")
        if a and b and a["flip_rate_1tag_pct"] is not None and b["flip_rate_1tag_pct"] is not None:
            rule[f"replay_flip_rate_1tag_not_higher_{side}"] = b["flip_rate_1tag_pct"] <= a["flip_rate_1tag_pct"]
        n = get(s, "robot_ab", side, "noise_per_sqrt_s_mm")
        if n and n["C0_gap"] is not None:
            rule[f"robot_noise_after_1s_not_worse_{side}"] = n["C1"] - n["C0"] <= n["C0_gap"]
    complete = len(rule) == 6
    d[TRIG_SWITCH] = {"checks": rule, "verdict": (None if not complete else
                                                    "adopt (keep on, then make it the default)" if all(rule.values())
                                                    else "keep LOWEST_AMBIGUITY")}
    c, rule = s.get("logging_cost") or {}, {}
    for side in ("left", "right"):
        rp = get(c, side, "read_plus_process_ms")
        if rp:
            rule[f"read_plus_process_extra_below_{COST_MS_PER_CAM}ms_{side}"] = rp["delta"] < COST_MS_PER_CAM
    if c.get("raw_result_MB_per_min_total") is not None:
        rule[f"raw_bytes_below_{RAW_MB_PER_MIN}MB_per_min"] = c["raw_result_MB_per_min_total"] < RAW_MB_PER_MIN
    sl = c.get("slow_cycles_pct")
    if sl and sl["L0_gap"] is not None:
        rule["slow_cycles_not_up_beyond_L0_gap"] = sl["delta"] <= sl["L0_gap"]
    complete = len(rule) == 4
    d[RAW_SWITCH] = {"checks": rule, "verdict": (None if not complete else
                                                   "leave on (make it a FeatureSwitches default)" if all(rule.values())
                                                   else "off by default; switch on only for experiments")}
    return d


# --------------------------------------------------------------------------- replay script

def write_replay_script(plan, runs):
    logs = []
    for r in plan["runs"]:
        entry = (runs.get(r["id"]) or {}).get("robot")
        if not r.get("switches", {}).get(RAW_SWITCH) or not usable(entry):
            continue
        try:
            p = X.find_log(entry["log"]["name"])
        except FileNotFoundError:
            print(f"{r['id']}: {entry['log']['name']} not under logs/; skipped")
            continue
        if p not in logs:
            logs.append(p)
    if not logs:
        sys.exit("no run with raw-result logging has a log under logs/ yet")
    ATT.mkdir(parents=True, exist_ok=True)
    script = ATT / "replay.ps1"
    lines = ["# Written by analyze.py replay. Gradle does not run from Claude's shell: run this in a normal terminal:",
             f"#   powershell -ExecutionPolicy Bypass -File \"{script}\"",
             "# Each replay writes <log>_sim.wpilog next to its log (with ReplayOutputs/PoseSolvers/...). Then run analyze.py.",
             "$ErrorActionPreference = 'Stop'",
             f"Push-Location '{REPO}'",
             "try {",
             "    foreach ($log in @(" + ", ".join(f"'{p}'" for p in logs) + ")) {",
             "        $sim = $log -replace '\\.wpilog$', '_sim.wpilog'",
             "        if (Test-Path $sim) { Remove-Item $sim }",
             "        Write-Host \"replaying $log\"",
             "        $env:AKIT_LOG_PATH = $log",
             "        & .\\gradlew.bat simulateJava",
             "        if ($LASTEXITCODE -ne 0) { throw \"replay failed for $log\" }",
             "        if (-not (Test-Path $sim)) { throw \"no $sim written\" }",
             "    }",
             "} finally {",
             "    Remove-Item Env:AKIT_LOG_PATH -ErrorAction SilentlyContinue",
             "    Pop-Location",
             "}", ""]
    script.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"wrote {script}\nRun it in a normal terminal (not from Claude), then: python {Path(__file__).relative_to(REPO)}")


# --------------------------------------------------------------------------- printing

def fmt(v, f=".1f"):
    return "-" if v is None else format(v, f)


def print_run(r):
    print(f"\n{r['id']}  {r['what']}  ({r['log']}, {fmt(r['window_s'])} s)")
    for p in r["problems"] + r["notes"]:
        print(f"  !! {p}")
    if r.get("robot"):
        for side, m in r["robot"]["cameras"].items():
            print(f"  robot {side:<6} res/s {fmt(m.get('results_per_s'))}  jitter {fmt(m.get('jitter_xy_mm'))} mm"
                  f"  noise@1s {fmt(m.get('noise_per_sqrt_s_mm'), '.2f')} mm  accepted/s {fmt(m['accepted_per_s'])}"
                  f"  no vision {fmt(m['no_vision_pct'])}%")
        fp = r["robot"].get("fused_pose") or {}
        print(f"  fused pose jitter {fmt(fp.get('jitter_xy_mm'), '.2f')} mm / {fmt(fp.get('jitter_yaw_deg'), '.3f')} deg;"
              f" no vision on either camera {fmt(r['robot']['no_vision_any_camera']['no_vision_pct'])}%")
    if r.get("cost"):
        c = r["cost"]
        cams = "  ".join(f"{s} read+process {fmt(m.get('read_plus_process_ms'), '.3f')} ms, raw {fmt(m['raw_result_MB_per_min'], '.2f')} MB/min"
                         for s, m in c["cameras"].items())
        print(f"  cost  {cams}  vision {fmt(get(c, 'Timing/VisionMs', 'mean'), '.2f')} ms  slow loops {fmt(c['slow_cycles_pct'])}%"
              f"  log {fmt(c['log_MB_per_min'], '.2f')} MB/min")
    for side, rp in (r.get("replay") or {}).items():
        print(f"  replay {side}: {rp['n_results']} results ({rp['results_by_class']['1']} single-tag)")
        print(f"    {'strategy':<24}{'avail 1tag%':>12}{'jit mm':>8}{'jit 1tag':>9}{'noise@1s':>9}{'flips 1tag%':>12}")
        for s, m in rp["strategies"].items():
            print(f"    {s:<24}{fmt(get(m, 'availability_pct', '1')):>12}{fmt(m.get('jitter_xy_mm')):>8}"
                  f"{fmt(get(m, 'jitter_by_tags', '1', 'jitter_xy_mm')):>9}{fmt(m.get('noise_per_sqrt_s_mm'), '.2f'):>9}"
                  f"{fmt(get(m, 'flips', '1', 'rate_pct'), '.2f'):>12}")


def print_summary(s):
    for side, lm in s["loo_pooled"].items():
        print(f"\nLeave-one-out, {side} ({lm['n']} single tags): median / p90 xy error (m), gross > {GROSS_XY_M} m")
        for st, bins in lm["strategies"].items():
            print(f"  {st:<16}" + "  ".join(f"{b} {fmt(v['xy_median_m'], '.3f')}/{fmt(v['xy_p90_m'], '.3f')} "
                                             f"g{fmt(v['gross_pct'], '.0f')}% (n={v['n']})"
                                             for b, v in bins.items() if b in ("0-2", "2-4", "4-6", "6+")))
    for name, d in s["decisions"].items():
        print(f"\n{name}: {d['verdict'] or 'not enough data yet'}")
        for k, v in d["checks"].items():
            print(f"  {'pass' if v else 'FAIL'}  {k}")


# --------------------------------------------------------------------------- main

def analyze(args):
    plan = tomllib.loads(Path(args.plan).read_text(encoding="utf-8"))
    manifest = Path(args.manifest) if args.manifest else ATT / "manifest.json"
    if not manifest.exists():
        sys.exit(f"{manifest} not found: run the experiment first (python -m exprunner run runs.toml, from tools/exprunner)")
    runs = json.loads(manifest.read_text(encoding="utf-8"))["runs"]
    if args.cmd == "replay":
        return write_replay_script(plan, runs)
    sides = X.sides_of(plan)
    switch_names = sorted({n for r in plan["runs"] for n in r.get("switches", {})})
    results, switch_problems = [], []
    loo_pool = {k: {c: [] for c in LOO_KEYS} for k in ("left", "right", "both")}
    for run in plan["runs"]:
        entry = (runs.get(run["id"]) or {}).get("robot")
        have_extract = (DATA / run["id"] / "real.json.gz").exists()
        if not (usable(entry) or (entry and have_extract)):
            print(f"{run['id']}: " + ("not run yet" if not entry else f"{entry.get('status')}, no usable log; skipped"))
            continue
        real, sim, notes = load_run(run, entry, sides, switch_names, args.from_extract)
        if real is None:
            print(f"{run['id']}: log not found and no extract in data/{run['id']}; skipped")
            continue
        sw, other = check_run(run, entry, real, plan, sides)
        switch_problems += sw
        window = tuple(real["window"])
        r = {"id": run["id"], "what": run.get("what"), "switches": run.get("switches", {}),
             "switches_in_log": real["switches_in_log"], "log": real["log"], "window": list(window),
             "window_s": window[1] - window[0], "window_source": real["window_source"], "git_sha": real["git_sha"],
             "git_dirty": real["git_dirty"], "problems": sw + other, "notes": notes,
             "robot": robot_metrics(real), "cost": cost_metrics(real)}
        if sim:
            r["sim_log"], r["replay_git_sha"] = sim["sim_log"], sim["replay_git_sha"]
            r["replay"], r["loo"] = {}, {}
            for side, c in sim["cams"].items():
                r["replay"][side] = replay_metrics(c["solvers"], window)
                r["replay"][side]["skipped_loops"] = c["skipped_loops"]
                r["loo"][side] = loo_metrics(c["loo"])
                if not (sw or other):
                    for k in LOO_KEYS:
                        loo_pool[side][k] += c["loo"][k]
                        loo_pool["both"][k] += c["loo"][k]
        results.append(r)
        print_run(r)
    if switch_problems:
        print("\n!! The log disagrees with runs.toml about the experiment switches. Nothing written:")
        for p in switch_problems:
            print(f"   {p}")
        sys.exit(2)
    summary = summarize(results, loo_pool)
    print_summary(summary)
    out = {"plan": str(Path(args.plan)), "manifest": str(manifest),
           "thresholds": {"flip_dt_s": FLIP_DT_S, "flip_xy_m": FLIP_XY_M, "flip_deg": FLIP_DEG, "gross_xy_m": GROSS_XY_M,
                          "no_vision_gap_s": NO_VISION_GAP_S, "slow_cycle_ms": SLOW_CYCLE_MS,
                          "cost_ms_per_cam": COST_MS_PER_CAM, "raw_mb_per_min": RAW_MB_PER_MIN},
           "runs": results, "summary": summary}
    (ATT / "results.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    print(f"\nwrote {ATT / 'results.json'}")


# --------------------------------------------------------------------------- self-test (synthetic data)

def selftest():
    rng = np.random.default_rng(1)

    # hold_last re-joins AdvantageKit's change-only records.
    assert hold_last([(1.0, [1]), (3.0, [2])], [0.5, 1.0, 2.0, 3.5]) == [None, [1], [1], [2]]

    # A robot circling at 1 m/s, 100 results/s, 5 mm noise per axis: jitter ~ sqrt(2) * 5 = 7.1 mm.
    n, sigma = 2000, 0.005
    t = np.arange(n) * 0.01
    x = 3 + np.cos(t / 2) * 2 + rng.normal(0, sigma, n)
    y = 4 + np.sin(t / 2) * 2 + rng.normal(0, sigma, n)
    h = wrap(t / 2 + math.pi / 2 + rng.normal(0, 0.002, n))
    ntag = np.where((t % 4) < 1, 1, 2)                  # a quarter of the results are single-tag
    window = (0.0, float(t[-1]))
    j = jitter_by_class(t, x, y, np.unwrap(h), ntag)
    assert abs(j["all"]["jitter_xy_mm"] - 7.07) < 0.7, j["all"]
    assert abs(j["1"]["jitter_xy_mm"] - 7.07) < 1.2, j["1"]

    # No flips in clean data; isolated 1 m jumps on single-tag results each make two flips (in and back out).
    assert flip_stats(t, x, y, h, ntag)["1"]["flips"] == 0
    bad = np.array([i for i in np.flatnonzero(ntag == 1)[::40]
                    if 0 < i < n - 1 and ntag[i - 1] == 1 and ntag[i + 1] == 1])   # isolated single-tag outliers
    xf = x.copy()
    xf[bad] += 1.0
    f = flip_stats(t, xf, y, h, ntag)
    assert f["1"]["flips"] == 2 * len(bad), (f, len(bad))
    assert f["2+"]["flips"] == 0
    hf = h.copy()
    hf[bad] = wrap(hf[bad] + math.radians(30))            # heading-only flips count too
    assert flip_stats(t, x, y, hf, ntag)["1"]["flips"] == 2 * len(bad)
    assert flip_stats(t[::6], x[::6], y[::6], h[::6], ntag[::6])["all"]["pairs"] == 0   # 60 ms apart: never paired

    # Strategies, combinations and availability: MultiTag only on 2+ tags, LowestAmbiguity everywhere.
    nan = np.full(n, np.nan)
    multi = ntag >= 2
    sol = {"t": list(t), "ntag": list(ntag), "dist": list(np.full(n, 3.0))}
    for s, ok, dx in (("MultiTag", multi, 0.0), ("LowestAmbiguity", np.ones(n, bool), 0.0),
                      ("TrigSolve", np.ones(n, bool), 0.0), ("Constrained", np.zeros(n, bool), 0.0)):
        sol[f"{s}/X"] = list(np.where(ok, xf if s == "LowestAmbiguity" else x, nan) + dx)
        sol[f"{s}/Y"] = list(np.where(ok, y, nan))
        sol[f"{s}/HeadingRad"] = list(np.where(ok, h, nan))
    rm = replay_metrics(sol, window)["strategies"]
    assert rm["MultiTag"]["availability_pct"]["1"] == 0 and rm["MultiTag"]["availability_pct"]["2+"] == 100
    assert rm["Robot2026"]["availability_pct"]["all"] == 100
    assert rm["Robot2026"]["flips"]["1"]["flips"] == 2 * len(bad)      # its single-tag answers are LowestAmbiguity's
    assert rm["MultiTagElseTrig"]["flips"]["1"]["flips"] == 0
    assert rm["Constrained"]["availability_pct"]["all"] == 0 and "jitter_xy_mm" not in rm["Constrained"]
    mx = strategies(sol)["MultiTagElseConstrained"][0]
    assert np.all(np.isfinite(mx[multi])) and not np.any(np.isfinite(mx[~multi]))
    assert abs(rm["MultiTagElseTrig"]["noise_per_sqrt_s_mm"] - rm["MultiTagElseTrig"]["jitter_xy_mm"] / 10) < 0.05

    # Leave-one-out: known errors per distance bin.
    d = np.array([1.0] * 100 + [3.0] * 100 + [5.0] * 100 + [7.0] * 100)
    err_la = np.concatenate([np.full(100, 0.02), np.r_[np.full(90, 0.05), np.full(10, 1.5)],
                             np.full(100, 0.10), np.full(100, 0.30)])
    loo = {"TagId": [1.0] * 400, "TagDistanceMeters": list(d), "Ambiguity": [0.1] * 400,
           "LowestAmbiguityErrXY": list(err_la), "LowestAmbiguityErrHeading": list(np.full(400, math.radians(2))),
           "TrigSolveErrXY": list(np.where(d < 6, 0.04, np.nan)), "TrigSolveErrHeading": list(np.zeros(400)),
           "ConstrainedErrXY": list(np.full(400, np.nan)), "ConstrainedErrHeading": list(np.full(400, np.nan))}
    lm = loo_metrics(loo)
    la = lm["strategies"]["LowestAmbiguity"]
    assert la["0-2"]["xy_median_m"] == 0.02 and la["2-4"]["xy_median_m"] == 0.05
    assert abs(la["2-4"]["xy_p90_m"] - np.percentile(err_la[100:200], 90)) < 1e-12
    assert la["2-4"]["gross_pct"] == 10 and lm["ambiguity_flip_pct"]["2-6"] == 5
    assert abs(la["all"]["heading_median_deg"] - 2) < 1e-9
    tr = lm["strategies"]["TrigSolve"]
    assert tr["6+"]["answered_pct"] == 0 and tr["6+"]["xy_median_m"] is None and tr["2-6"]["n"] == 200
    assert lm["strategies"]["Constrained"]["all"]["answered_pct"] == 0

    # No-vision share: accepted every 20 ms over 10 s except one 0.5 s hole (and nothing in the last 0.3 s).
    acc = [k * 0.02 for k in range(500) if not (4.0 < k * 0.02 < 4.5) and k * 0.02 <= 9.7]
    nv = no_vision(acc, (0.0, 10.0))
    assert abs(nv["no_vision_pct"] - (0.52 + 0.3) / 10 * 100) < 0.5 and nv["stretches"] == 2, nv

    # Switch check: the log disagrees -> a switch problem.
    real = {"switches_in_log": {RAW_SWITCH: [True], TRIG_SWITCH: [False, True]},
            "cams": {"left": {"raw_result_records": 10, "camera": "LeftCam", "log_settings": {}}}}
    run = {"id": "C1a", "use": {"all": "A"}, "switches": {RAW_SWITCH: True, TRIG_SWITCH: True}}
    sw, _ = check_run(run, {}, real, {"settings": {"A": {}}, "defaults": {}}, None)
    assert len(sw) == 1 and TRIG_SWITCH in sw[0], sw
    real["switches_in_log"][TRIG_SWITCH] = [True]
    assert check_run(run, {}, real, {"settings": {"A": {}}, "defaults": {}}, None)[0] == []
    real["cams"]["left"]["raw_result_records"] = 0
    assert len(check_run(run, {}, real, {"settings": {"A": {}}, "defaults": {}}, None)[0]) == 1

    # Decision rules on a made-up summary.
    s = {"loo_pooled": {"both": {"strategies": {"LowestAmbiguity": {"2-6": {"xy_median_m": 0.08, "gross_pct": 6}},
                                                "TrigSolve": {"2-6": {"xy_median_m": 0.05, "gross_pct": 0}}}}},
         "replay_pooled": {sd: {"Robot2026": {"flip_rate_1tag_pct": 3.0}, "MultiTagElseTrig": {"flip_rate_1tag_pct": 0.0}}
                           for sd in ("left", "right")},
         "robot_ab": {sd: {"noise_per_sqrt_s_mm": {"C0": 1.0, "C1": 1.05, "C0_gap": 0.1}} for sd in ("left", "right")},
         "logging_cost": {sd: {"read_plus_process_ms": {"delta": 0.1}} for sd in ("left", "right")}}
    s["logging_cost"].update(raw_result_MB_per_min_total=4.0, slow_cycles_pct={"delta": 0.5, "L0_gap": 1.0})
    dd = decide(s)
    assert dd[TRIG_SWITCH]["verdict"].startswith("adopt") and dd[RAW_SWITCH]["verdict"].startswith("leave on"), dd
    s["robot_ab"]["left"]["noise_per_sqrt_s_mm"]["C1"] = 1.3
    assert decide(s)[TRIG_SWITCH]["verdict"] == "keep LOWEST_AMBIGUITY"
    # Settings-free mixed-camera runs must use the device recorded for each camera.
    sides = {"left": ("RightPi", "LeftCam"), "right": ("RightPi", "RightCam")}
    entry = {"read_back": {"LeftCam": {"video_node": "video2"}, "RightCam": {"video_node": "video0"}}}
    sig = {"OrangePi/RightPi/Video/video2/Mode": [(1, "1600x1304 MJPG @30")],
           "OrangePi/RightPi/Video/video0/Mode": [(1, "1280x800 MJPG @100")]}
    for cam, size in [("LeftCam", "1600x1304"), ("RightCam", "1280x800")]:
        node = X.video_node(entry, sides, "RightPi", cam)
        assert X.pv_settings(sig, "RightPi", cam, 1, node)["camera_mode"].startswith(size)
        assert X.video_node({}, sides, "RightPi", cam) is None
    run.pop("use")
    assert not check_run(run, entry, real, {}, sides)[1]
    print("selftest: all checks passed")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", nargs="?", default="analyze", choices=("analyze", "replay", "selftest"))
    ap.add_argument("--plan", default=str(HERE / "runs.toml"))
    ap.add_argument("--attempt", default=None, help="attempts/<NAME> (default: the latest)")
    ap.add_argument("--manifest", default=None, help="default: the attempt's manifest.json")
    ap.add_argument("--from-extract", action="store_true", help="use data/<run>/ only; read no log")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return selftest()
    if args.attempt:
        use_attempt(args.attempt)
    analyze(args)


if __name__ == "__main__":
    main()
