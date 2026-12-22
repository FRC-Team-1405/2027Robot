"""Metrics for the PhotonVision range experiment (see README.md).

Run from the repo root, after the runs (python -m exprunner run runs.toml, from tools/exprunner):
    python docs/experiments/vision/pv-range/analyze.py                 # the latest attempt
    python docs/experiments/vision/pv-range/analyze.py --attempt 2026-12-01
    python docs/experiments/vision/pv-range/analyze.py --from-extract  # no logs needed: data/<run>/

It reads the experiment runner's manifest.json (which log holds each run, the robot-time window the robot was
enabled, which setting the cameras were on, and the tape distances typed in at the first run of each position)
and runs.toml (what each setting means). A run id is <position>-<setting>, e.g. D4-S1.

For every run and camera, from the log itself (never from notes):
  * the camera's PhotonVision settings as the Pi publisher logged them, checked against the plan;
  * the experiment switches (VISION_RAW_RESULT_LOGGING, VISION_TRIG_SOLVE_FALLBACK), checked against the plan;
  * detection rate: results with a pose / frames PhotonVision processed (from the result sequence ids);
  * results/s and frames/s as a share of the camera's fps (the frame-pacing "keeps up" check);
  * median camera-to-tag distance (Vision/<cam>/RawAvgDistancesMeters, single-tag results) and its error vs tape;
  * pose noise: standard deviation of the raw x, y and heading estimates while the robot stands still;
  * ambiguity (single-tag results; multi-tag results log -1) and PhotonVision's pipeline latency;
  * how far the odometry moved in the window (it should not: the robot stands still).
Then, per position and camera, each setting vs S0 with the README's "worth its CPU" checks.

Tape distances: manifest.json, run "<pos>-..."."robot"."recorded" = {left_tape_m, right_tape_m}. To correct a typo,
put a tape.toml in the attempt folder (it wins over the manifest):
    [D4]
    left_tape_m = 4.03
    right_tape_m = 4.05

Logs are big and not committed. While it reads a log, this writes a small extract to data/<run>/ (each camera's raw
estimates in the window, the sequence ids, latencies, settings, switches) so it reruns without the logs.
"""
import argparse
import gzip
import importlib.util
import json
import math
import sys
import tomllib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]

# Shared log helpers from the crossover experiment (log lookup by AdvantageKit name, Pi-publisher settings at a time).
_spec = importlib.util.spec_from_file_location("crossover", HERE.parent / "pv-crossover-odometry" / "analyze.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)
sys.path.insert(0, str(REPO / "tools" / "wpilog-utils"))
from wpilog_utils.decode import parse_wpilog  # noqa: E402
from wpilog_utils.switches import switch_values  # noqa: E402

STILL_MM = 20.0           # odometry moving more than this in a window means the robot wasn't still
SERIES_COLS = ("t", "x", "y", "z", "yaw", "dist", "amb", "ntag", "tag")


# --------------------------------------------------------------------------- reading a log

def step_lookup(series):
    """AdvantageKit logs an input only when it changes, so a parallel array can be missing at a record time where
    the pose array has one. Return f(t) = the value in force at t."""
    ts = np.array([t for t, _v in series], float) if series else np.array([])
    vals = [v for _t, v in series] if series else []

    def at(t):
        i = int(np.searchsorted(ts, t, side="right")) - 1
        return vals[i] if i >= 0 else None
    return at


def in_window(series, window):
    return [(t, v) for t, v in (series or []) if window[0] <= t <= window[1]]


def camera_extract(sig, pi, cam, window, node="video0"):
    """One camera's raw per-result estimates (and what goes with them) inside the window."""
    poses = in_window(X.find(sig, f"Vision/{cam}/RawEstimatedPoses"), window)
    par = {k: step_lookup(X.find(sig, f"Vision/{cam}/{k}")) for k in
           ("RawTimestampsSec", "RawAvgDistancesMeters", "RawAmbiguities", "RawTagCountsPerResult", "RawTagIdsFlat")}
    rows = []
    for rec_t, ps in poses:
        n = len(ps)
        vals = {k: f(rec_t) or [] for k, f in par.items()}
        ok = {k: len(v) == n for k, v in vals.items() if k != "RawTagIdsFlat"}
        counts = vals["RawTagCountsPerResult"] if ok["RawTagCountsPerResult"] else [math.nan] * n
        ids, k0 = list(vals["RawTagIdsFlat"]), 0
        for j, p in enumerate(ps):
            c = counts[j]
            first_tag = ids[k0] if (isinstance(c, int) and k0 < len(ids)) else math.nan
            k0 += c if isinstance(c, int) else 0
            g = lambda k: float(vals[k][j]) if ok[k] else math.nan  # noqa: E731
            rows.append((g("RawTimestampsSec"), p["x"], p["y"], p["z"], 2.0 * math.atan2(p["qz"], p["qw"]),
                         g("RawAvgDistancesMeters"), g("RawAmbiguities"), float(c), float(first_tag)))
    rows.sort(key=lambda r: r[0])
    seq = [int(s) for _t, vs in in_window(X.find(sig, f"Vision/{cam}/SequenceIds"), window) for s in vs]
    lat = [float(v) for _t, vs in in_window(X.find(sig, f"Vision/{cam}/PipelineLatenciesMs"), window) for v in vs]
    raw_packets = sum(len(vs) for _t, vs in in_window(X.find(sig, f"Vision/{cam}/RawResultByteLengths"), window))
    settings = X.pv_settings(sig, pi, cam, window[0], node)
    settings["fps"] = X.last_at(sig, f"OrangePi/{pi}/Video/{node}/Fps", window[0]) if node else None
    return {"camera": cam, "rows": rows, "seq": seq, "latency_ms": lat, "raw_result_packets": raw_packets,
            "log_settings": settings}


_PARSED = {}


def parsed(log_name):
    path = X.find_log(log_name)
    if path not in _PARSED:
        print(f"reading {path.name} ...")
        _PARSED.clear()                     # one log at a time: a session log can be large
        _PARSED[path] = parse_wpilog(str(path))
    return path, _PARSED[path]


def read_log(entry, plan):
    path, sig = parsed(entry["log"]["name"])
    w = entry.get("enable_window") or {}
    if not (w.get("t_enable") and w.get("t_disable")):
        raise KeyError("no enable window in the manifest")
    window = (w["t_enable"], w["t_disable"])
    pose = [(t, v[-1]["x"], v[-1]["y"], v[-1]["rot"]) for t, v in in_window(X.find(sig, "Drivetrain/Pose"), window) if v]
    switches = {n: sorted(switch_values(sig, n, window)) for n in (entry.get("switches_asked") or {})}
    data = {"log": path.name, "window": window, "git_sha": X.last(sig, "RealMetadata/GitSHA"),
            "git_dirty": X.last(sig, "RealMetadata/GitDirty"), "feature_switches": X.last(sig, "RealMetadata/FeatureSwitches"),
            "switches_in_log": switches, "pose": pose, "cams": {}}
    for c in plan["cameras"]:
        pi, cam = c.split("/")
        node = X.video_node(entry, X.sides_of(plan), pi, cam)
        data["cams"][cam] = camera_extract(sig, pi, cam, window, node)
    return data


def write_extract(d, data):
    d.mkdir(parents=True, exist_ok=True)
    meta = {k: v for k, v in data.items() if k not in ("cams", "pose")}
    meta["cams"] = {}
    for cam, c in data["cams"].items():
        with gzip.open(d / f"{cam}.csv.gz", "wt", encoding="utf-8", newline="\n") as f:
            f.write(",".join(SERIES_COLS) + "\n")
            for row in c["rows"]:
                f.write(",".join("" if not math.isfinite(v) else f"{v:.6f}" for v in row) + "\n")
        meta["cams"][cam] = {k: v for k, v in c.items() if k != "rows"}
    meta["pose"] = [[round(v, 5) for v in p] for p in data["pose"]]
    (d / "meta.json").write_text(json.dumps(meta, indent=1, default=float), encoding="utf-8")


def read_extract(d):
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    meta["window"] = tuple(meta["window"])
    meta["pose"] = [tuple(p) for p in meta["pose"]]
    for cam, c in meta["cams"].items():
        rows = []
        with gzip.open(d / f"{cam}.csv.gz", "rt", encoding="utf-8") as f:
            next(f)
            for line in f:
                rows.append(tuple(float(v) if v else math.nan for v in line.rstrip("\n").split(",")))
        c["rows"] = rows
    return meta


# --------------------------------------------------------------------------- metrics

def frames_processed(seq):
    """How many frames PhotonVision processed, from the result sequence ids (robust to a reset mid-window)."""
    if not seq:
        return 0
    n = 1
    for a, b in zip(seq, seq[1:]):
        d = b - a
        n += d if 0 < d < 10_000 else 1           # a reset (PhotonVision restarted) starts counting again
    return n


def camera_metrics(c, window, tape_m):
    dur = window[1] - window[0]
    rows = np.array(c["rows"], float).reshape(-1, len(SERIES_COLS))
    col = {k: rows[:, i] for i, k in enumerate(SERIES_COLS)}
    n = len(rows)
    frames = frames_processed(c["seq"])
    fps = c["log_settings"].get("fps")
    mode = c["log_settings"].get("camera_mode") or ""
    if "@" in str(mode):
        try:
            fps = float(str(mode).split("@")[-1])
        except ValueError:
            pass
    out = {"results": n, "frames_processed": frames, "window_s": dur, "camera_fps": fps,
           "results_per_s": n / dur if dur > 0 else None,
           "detection_pct": 100.0 * n / frames if frames else None,
           "frames_pct_of_camera_fps": 100.0 * frames / dur / fps if (fps and dur > 0) else None,
           "results_pct_of_camera_fps": 100.0 * n / dur / fps if (fps and dur > 0) else None,
           "raw_result_packets": c.get("raw_result_packets"),
           "latency_ms_median": float(np.median(c["latency_ms"])) if c["latency_ms"] else None,
           "tape_m": tape_m}
    if n == 0:
        return out
    single = col["ntag"] == 1
    out["single_tag_share_pct"] = float(100.0 * single.mean())
    seen = col["tag"][np.isfinite(col["tag"])]
    if len(seen):
        ids, counts = np.unique(seen.astype(int), return_counts=True)
        out["tags_seen"] = {int(i): int(k) for i, k in zip(ids, counts)}
    dist = col["dist"][single] if single.any() else col["dist"]
    dist = dist[np.isfinite(dist)]
    if len(dist):
        out["distance_m_median"] = float(np.median(dist))
        out["distance_from"] = "single-tag results" if single.any() else "all results (no single-tag ones)"
        if tape_m:
            out["distance_error_m"] = out["distance_m_median"] - tape_m
            out["distance_error_pct"] = 100.0 * out["distance_error_m"] / tape_m
    amb = col["amb"][np.isfinite(col["amb"]) & (col["amb"] >= 0)]
    if len(amb):
        out["ambiguity_median"] = float(np.median(amb))
        out["ambiguity_p90"] = float(np.percentile(amb, 90))
    if n >= 5:
        yaw = np.unwrap(col["yaw"])
        out["noise_x_mm"] = float(np.std(col["x"]) * 1000)
        out["noise_y_mm"] = float(np.std(col["y"]) * 1000)
        out["noise_xy_mm"] = float(math.hypot(out["noise_x_mm"], out["noise_y_mm"]))
        out["noise_heading_deg"] = float(np.degrees(np.std(yaw)))
    return out


# --------------------------------------------------------------------------- the "worth its CPU" checks (README)

def checks_vs_baseline(c, b):
    """Each check against the S0 result at the same position and camera. None = can't tell (a value is missing)."""
    out = {}
    d, d0 = c.get("detection_pct"), b.get("detection_pct")
    out["detection"] = None if d is None or d0 is None else (d - d0 >= 10.0 or (d0 < 80.0 <= d))
    e, e0, tape = c.get("distance_error_m"), b.get("distance_error_m"), c.get("tape_m")
    out["distance_error"] = None if e is None or e0 is None else (abs(e0) - abs(e) >= max(0.02, 0.01 * tape))
    n, n0 = c.get("noise_xy_mm"), b.get("noise_xy_mm")
    out["pose_noise"] = None if n is None or n0 is None or n0 == 0 else (n <= 0.75 * n0)
    k = c.get("frames_pct_of_camera_fps")
    out["keeps_up"] = None if k is None else k >= 90.0
    out["worth_its_cpu"] = any(out[x] for x in ("detection", "distance_error", "pose_noise"))
    return out


# --------------------------------------------------------------------------- a run

def tapes(manifest_runs, att_dir):
    """{position: {camera: tape metres}} from the runner's `ask` answers, then tape.toml on top."""
    out = {}
    for rid, boards in manifest_runs.items():
        rec = ((boards or {}).get("robot") or {}).get("recorded") or {}
        if rec:
            out.setdefault(rid.split("-")[0], {}).update({k: v for k, v in rec.items() if v is not None})
    f = att_dir / "tape.toml"
    if f.exists():
        for pos, vals in tomllib.loads(f.read_text(encoding="utf-8")).items():
            out.setdefault(pos, {}).update(vals)
    return out


def analyze_run(rid, entry, plan, tape, data_dir, use_extract=False):
    d = data_dir / rid
    from_extract = use_extract
    if not use_extract:
        try:
            data = read_log(entry, plan)
            write_extract(d, data)
        except (FileNotFoundError, KeyError, TypeError) as e:
            if not (d / "meta.json").exists():
                raise FileNotFoundError(str(e)) from None
            from_extract = True
    if from_extract:
        data = read_extract(d)
    window = data["window"]
    res = {"id": rid, "position": rid.split("-")[0], "log": data["log"], "window": list(window),
           "source": "extract in data/" if from_extract else "log", "git_sha": data["git_sha"],
           "git_dirty": data["git_dirty"], "switches_in_log": data["switches_in_log"], "cameras": {}, "problems": []}
    for name, want in (entry.get("switches_asked") or {}).items():
        seen = data["switches_in_log"].get(name, [])
        if seen != [want]:
            res["problems"].append(f"switch {name}: asked {want}, the log shows {seen or 'nothing recorded'}")
    if data["pose"]:
        xs = np.array([p[1] for p in data["pose"]])
        ys = np.array([p[2] for p in data["pose"]])
        moved = float(math.hypot(xs.max() - xs.min(), ys.max() - ys.min()) * 1000)
        res["odometry_moved_mm"] = moved
        if moved > STILL_MM:
            res["problems"].append(f"the robot moved {moved:.0f} mm during the run (odometry); it should stand still")
    for c in plan["cameras"]:
        cam = c.split("/")[1]
        setting = entry["use"][cam]
        want = {**plan.get("defaults", {}), **plan["settings"][setting]}
        got = data["cams"][cam]["log_settings"]
        for k, v in want.items():
            if k in got and not X.matches(v, got.get(k)):
                res["problems"].append(f"{cam} {k}: asked for {v}, the log says {got.get(k)}")
        side = "left" if "left" in cam.lower() else "right"
        m = camera_metrics(data["cams"][cam], window, tape.get(f"{side}_tape_m"))
        res["cameras"][cam] = {"setting": setting, "log_settings": got, **m}
        if m["results"] == 0:
            res["problems"].append(f"{cam}: no raw estimates in the window")
        if entry.get("switches_asked", {}).get("VISION_RAW_RESULT_LOGGING") and m["results"] and not m["raw_result_packets"]:
            res["problems"].append(f"{cam}: VISION_RAW_RESULT_LOGGING was on but no RawResultByteLengths in the window")
    if entry.get("drifted_during_run"):
        res["problems"].append(f"settings changed during the run: {entry['drifted_during_run']}")
    return res


def compare(results):
    """Per position and camera, every setting vs S0 there."""
    out = {}
    by = {}
    for r in results:
        for cam, c in r["cameras"].items():
            by.setdefault((r["position"], cam), {})[c["setting"]] = (c, bool(r["problems"]))
    for (pos, cam), sets in sorted(by.items()):
        if "S0" not in sets:
            continue
        b, b_bad = sets["S0"]
        for name, (c, bad) in sorted(sets.items()):
            if name == "S0":
                continue
            row = checks_vs_baseline(c, b)
            if bad or b_bad:
                row["note"] = "a run here has problems (see runs); treat with care"
            out.setdefault(pos, {}).setdefault(cam, {})[name] = row
    return out


# --------------------------------------------------------------------------- main

def fmt(v, f):
    """format(v, f), or a right-aligned '-' of the same width when there is no value."""
    if isinstance(v, (int, float)) and math.isfinite(v):
        return format(v, f)
    return "-".rjust(int(f.split(".")[0] or 0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=str(HERE / "runs.toml"))
    ap.add_argument("--attempt", help="attempts/<NAME> (default: the latest)")
    ap.add_argument("--manifest", help="a manifest.json elsewhere; data/ and results.json go next to it")
    ap.add_argument("--from-extract", action="store_true", help="read data/<run>/ only, no logs")
    args = ap.parse_args()
    plan = tomllib.loads(Path(args.plan).read_text(encoding="utf-8"))
    if args.manifest:
        manifest = Path(args.manifest)
    else:
        atts = sorted(p for p in (HERE / "attempts").glob("*") if p.is_dir())
        att = HERE / "attempts" / args.attempt if args.attempt else (atts[-1] if atts else None)
        if att is None:
            sys.exit("no attempts yet: run the experiment first (python -m exprunner run runs.toml, from tools/exprunner)")
        manifest = att / "manifest.json"
    if not manifest.exists():
        sys.exit(f"{manifest} not found")
    att_dir = manifest.parent
    runs = json.loads(manifest.read_text(encoding="utf-8"))["runs"]
    tape = tapes(runs, att_dir)
    results = []
    for r in plan["runs"]:
        rid = r["id"]
        entry = (runs.get(rid) or {}).get("robot")
        if not entry or entry.get("status") != "ok":
            print(f"{rid}: " + ("not run yet" if not entry else f"{entry['status']}; skipped"))
            continue
        if not (entry.get("log") or {}).get("name") and not (att_dir / "data" / rid / "meta.json").exists():
            print(f"{rid}: no log yet (python -m exprunner fetch PLAN)")
            continue
        pos = rid.split("-")[0]
        try:
            results.append(analyze_run(rid, entry, plan, tape.get(pos, {}), att_dir / "data", args.from_extract))
        except FileNotFoundError as e:
            print(f"{rid}: log not found ({e}) and no extract in data/{rid}; skipped")

    print("\nPer run and camera (noise = std of the raw estimates while still; dist err = median - tape)")
    print(f"{'run':<7}{'cam':<9}{'det %':>6}{'res/s':>7}{'frm %fps':>9}{'dist m':>8}{'tape m':>7}{'err cm':>7}"
          f"{'noise xy mm':>12}{'hdg deg':>8}{'amb':>6}{'lat ms':>7}")
    for r in results:
        for cam, c in r["cameras"].items():
            err = c.get("distance_error_m")
            print(f"{r['id']:<7}{cam:<9}{fmt(c.get('detection_pct'), '6.1f')}{fmt(c.get('results_per_s'), '7.1f')}"
                  f"{fmt(c.get('frames_pct_of_camera_fps'), '9.0f')}{fmt(c.get('distance_m_median'), '8.3f')}"
                  f"{fmt(c.get('tape_m'), '7.2f')}{fmt(err * 100 if err is not None else None, '7.1f')}"
                  f"{fmt(c.get('noise_xy_mm'), '12.1f')}{fmt(c.get('noise_heading_deg'), '8.2f')}"
                  f"{fmt(c.get('ambiguity_median'), '6.2f')}{fmt(c.get('latency_ms_median'), '7.1f')}")
        for p in r["problems"]:
            print(f"{'':<7}!! {p}")
    missing_tape = sorted({r["position"] for r in results} - set(tape))
    if missing_tape:
        print(f"\nno tape distance for {', '.join(missing_tape)}: add it to {att_dir / 'tape.toml'} (see the docstring)")
    cmp_ = compare(results)
    print("\nEach setting vs S0 at the same position and camera (README checks; ? = can't tell)")
    yn = lambda v: "?" if v is None else ("yes" if v else "no")  # noqa: E731
    for pos, cams in cmp_.items():
        for cam, sets in cams.items():
            for name, row in sets.items():
                print(f"  {pos:<4}{cam:<9}{name:<4} detection {yn(row['detection']):<4}distance {yn(row['distance_error']):<4}"
                      f"noise {yn(row['pose_noise']):<4}keeps up {yn(row['keeps_up']):<4}-> worth its CPU: "
                      f"{yn(row['worth_its_cpu'])}" + (f"   ({row['note']})" if row.get("note") else ""))
    out = {"plan": str(Path(args.plan)), "manifest": str(manifest), "tape": tape, "runs": results, "vs_S0": cmp_}
    (att_dir / "results.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    print(f"\nwrote {att_dir / 'results.json'}")


if __name__ == "__main__":
    main()
