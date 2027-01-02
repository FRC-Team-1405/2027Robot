"""Observe-only paired range report; reuse pv-range extraction, not its S0 comparison.

python docs/experiments/vision/paired-range/analyze.py [--attempt NAME] [--from-extract]
No hardware is contacted. Every planned run/camera remains in the report, including missing data.
"""
import argparse
import importlib.util
import json
import math
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("pv_range", HERE.parent / "pv-range/analyze.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)


METRICS = ("detection_pct", "results_per_s", "frames_per_s", "latency_ms_median",
           "distance_m_median", "distance_error_m", "noise_xy_mm", "noise_heading_deg")


def camera_report(c, window, tape):
    """Detection is pose yield, not a claim about target detection without a solved pose."""
    # Count fresh poses, not held-last values; consecutive duplicate sequence IDs aren't frames.
    c = dict(c)
    seen = set()
    rows = []
    for row in c["rows"]:
        if math.isfinite(row[0]):
            if row[0] in seen:
                continue
            seen.add(row[0])
        rows.append(row)
    c["rows"] = rows
    c["seq"] = [s for i, s in enumerate(c["seq"]) if i == 0 or s != c["seq"][i - 1]]
    tape = tape if isinstance(tape, (float, int)) and math.isfinite(tape) and tape > 0 else None
    out = {k: None for k in METRICS}
    out.update(P.camera_metrics(c, window, tape))
    dur = window[1] - window[0]
    out["frames_per_s"] = out["frames_processed"] / dur if c["seq"] and dur > 0 else None
    out["received_results_per_s"] = len(c["seq"]) / dur if c["seq"] and dur > 0 else None
    out["status"] = "ok" if rows else "no_raw_pose"
    out["detection_definition"] = "raw pose estimates / sequence-inferred processed frames; not target-detection recall"
    out["problems"] = []
    if not rows:
        out["problems"].append("no raw pose: no detection/solve OR missing pose telemetry; not proof of no visible tag")
    if not c["seq"]:
        out["problems"].append("no sequence telemetry: detection yield and frame throughput unknown")
        out["frames_processed"] = None
    if tape is None:
        out["problems"].append("missing/invalid lens-to-tag tape distance")
    # RawAvgDistancesMeters is only a valid lens-to-one-tag comparison for single-tag data.
    tags = {int(r[8]) for r in rows if math.isfinite(r[8])}
    if rows and (any(r[7] != 1 for r in rows) or len(tags) != 1):
        out["distance_error_m"] = None
        out["distance_error_pct"] = None
        out["problems"].append("not exclusively one identifiable single tag; tape error withheld")
    if len(rows) < 5:
        out["problems"].append("fewer than 5 fresh poses: scatter unavailable")
    if out.get("detection_pct") is not None and out["detection_pct"] > 100:
        out["detection_pct"] = None
        out["problems"].append("pose/sequence counts inconsistent; detection yield withheld")
    return out


def analyze_manifest(plan, manifest, att_dir, use_extract=False):
    tapes = P.tapes(manifest.get("runs", {}), att_dir)
    results = []
    for planned in plan["runs"]:
        rid = planned["id"]
        position = rid.split("-")[0]
        entry = (manifest.get("runs", {}).get(rid) or {}).get("robot") or {}
        res = {"id": rid, "position": position, "status": entry.get("status", "not_run"),
               "cameras": {}, "problems": []}
        results.append(res)
        for full in plan["cameras"]:
            cam = full.split("/")[1]
            side = "left" if "left" in cam.lower() else "right"
            res["cameras"][cam] = {**dict.fromkeys(METRICS), "status": "unavailable",
                                   "tape_m": tapes.get(position, {}).get(f"{side}_tape_m")}
        if not entry:
            continue
        res["read_back"] = entry.get("read_back", {})
        res["read_back_after"] = entry.get("read_back_after", {})
        for key in ("error", "drifted_between_runs", "drifted_during_run", "fetch_error"):
            if entry.get(key):
                res["problems"].append(f"{key}: {entry[key]}")
        d = att_dir / "data" / rid
        try:
            if use_extract:
                data = P.read_extract(d)
                source = "extract"
            else:
                try:
                    data = P.read_log(entry, plan)
                    P.write_extract(d, data)
                    source = "log"
                except (FileNotFoundError, KeyError):
                    if not (d / "meta.json").exists():
                        raise
                    data = P.read_extract(d)
                    source = "extract (log unavailable)"
            window = data["window"]
            if not all(isinstance(t, (int, float)) and math.isfinite(t) for t in window) or window[1] <= window[0]:
                raise ValueError("invalid enable window")
        except (OSError, KeyError, TypeError, ValueError) as e:
            res["problems"].append(f"no usable log/extract: {e}")
            continue
        res.update(source=source, log=data["log"], window=list(window),
                   git_sha=data.get("git_sha"), git_dirty=data.get("git_dirty"))
        if not data["pose"]:
            res["problems"].append("no odometry: stationary condition not independently checked")
        else:
            xs, ys = [p[1] for p in data["pose"]], [p[2] for p in data["pose"]]
            moved = math.hypot(max(xs) - min(xs), max(ys) - min(ys)) * 1000
            res["odometry_moved_mm"] = moved
            if moved > P.STILL_MM:
                res["problems"].append(f"odometry moved {moved:.0f} mm; not a stationary sample")
        for full in plan["cameras"]:
            cam = full.split("/")[1]
            if cam not in data["cams"]:
                res["problems"].append(f"{cam}: absent camera extract")
                continue
            tape = res["cameras"][cam]["tape_m"]
            metrics = camera_report(data["cams"][cam], window, tape)
            metrics["log_settings"] = data["cams"][cam]["log_settings"]
            metrics["video_node"] = entry.get("read_back", {}).get(cam, {}).get("video_node")
            res["cameras"][cam] = metrics
    return {"experiment": plan["experiment"], "tape": tapes, "runs": results,
            "interpretation": "Paired deployed-system observations, no S0/settings sweep or hardware-only winner. "
                              "Detection is raw-pose yield, pipeline latency excludes NT/robot wait. "
                              "Missing telemetry is not a measured zero. Both cameras must remain active."}


def clean_json(value):
    """Strict JSON: a missing/non-finite measurement is null, never NaN."""
    if isinstance(value, dict):
        return {k: clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(v) for v in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value


def render(report):
    lines = ["# Paired range report", "", report["interpretation"], "",
             "| Run | Camera | Run/camera status | Pose yield % | Pose/s | Frames/s* | Pipeline ms | Tape m | Error m | XY scatter mm | Heading scatter deg |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    keys = ("detection_pct", "results_per_s", "frames_per_s", "latency_ms_median", "tape_m",
            "distance_error_m", "noise_xy_mm", "noise_heading_deg")
    for run in report["runs"]:
        for cam, c in run["cameras"].items():
            vals = [f"{c[k]:.3f}" if isinstance(c.get(k), (float, int)) and math.isfinite(c[k]) else "—" for k in keys]
            lines.append(f"| {run['id']} | {cam} | {run['status']}/{c['status']} | " + " | ".join(vals) + " |")
        for issue in run["problems"]:
            lines.append(f"\n- {run['id']}: {issue}")
        for cam, c in run["cameras"].items():
            for issue in c.get("problems", []):
                lines.append(f"\n- {run['id']} {cam}: {issue}")
    lines += ["", "*Frames/s is sequence-inferred processed frames, not measured USB capture FPS. "
              "Pose yield cannot separate target absence from pose-solve failure. "
              "Scatter is population standard deviation (XY combined), not absolute accuracy. "
              "Settings and device mappings are preserved in results.json and extracts.", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", type=Path, default=HERE / "runs.toml")
    ap.add_argument("--manifest", type=Path)
    ap.add_argument("--attempt")
    ap.add_argument("--from-extract", action="store_true")
    args = ap.parse_args()
    plan = tomllib.loads(args.plan.read_text(encoding="utf-8"))
    manifest = args.manifest
    if manifest is None:
        attempts = sorted(p for p in (args.plan.parent / "attempts").glob("*") if p.is_dir())
        att = args.plan.parent / "attempts" / args.attempt if args.attempt else (attempts[-1] if attempts else None)
        if att is None:
            sys.exit("no attempts yet: no hardware results; run the experiment first")
        manifest = att / "manifest.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except OSError as e:
        sys.exit(str(e))
    report = clean_json(analyze_manifest(plan, data, manifest.parent, args.from_extract))
    report["manifest"] = str(manifest)
    report["plan"] = str(args.plan)
    (manifest.parent / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    text = render(report)
    (manifest.parent / "report.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {manifest.parent / 'results.json'} and report.md")


if __name__ == "__main__":
    main()
