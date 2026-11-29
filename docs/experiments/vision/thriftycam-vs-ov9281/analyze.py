#!/usr/bin/env python3
"""Turn sweep.py's records into results.json and tables. Every number comes from the sweep.jsonl files.

    python analyze.py                       # the newest attempts/<date>/
    python analyze.py attempts/2026-11-29   # one attempt (every mode folder inside it)

Per camera mode it prints: the baseline repeats (the noise floor and drift), then every condition against the
baseline mean, with a mark when the difference is bigger than the noise. "Bigger than the noise" means more than
2x the baseline repeats' spread (max - min) and more than 3% of the baseline. Three baselines are a rough floor,
not a statistical test: treat a mark as "probably real" and an unmarked difference as "can't tell".

Writes attempts/<date>/results.json. Stationary-tag statistics (detect rate, jitter of the numbers PhotonVision
reports for each tag) are only meaningful when a tag was in view and nothing moved; the table shows them only then.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOISE_FACTOR, NOISE_FLOOR_FRAC = 2.0, 0.03
HOT_C = 85.0
JITTER_FIELDS = ("yaw", "pitch", "skew", "area")


def load(mode_dir: Path) -> tuple[dict, list[dict]]:
    meta = json.loads((mode_dir / "meta.json").read_text(encoding="utf-8"))
    recs = [json.loads(line) for line in (mode_dir / "sweep.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return meta, recs


def g(d: dict | None, *keys):
    for k in keys:
        if d is None:
            return None
        d = d.get(k)
    return d


def summarize(rec: dict) -> dict:
    lat = rec.get("latency_ms") or {}
    flags = []
    if not rec.get("verified", True):
        flags.append("unverified settings")
    if g(rec, "cpu", "throttled"):
        flags.append("throttled")
    if (g(rec, "cpu", "temp_max_c") or 0) >= HOT_C:
        flags.append(f"CPU >= {HOT_C:g}C")
    if lat.get("median") and lat.get("max", 0) > 3 * lat["median"]:
        flags.append("latency spike")
    if (rec.get("results") or 0) < 20:
        flags.append("few samples")
    jitter = {}
    for tid, t in (rec.get("tags") or {}).items():
        fields = t.get("fields", {})
        j = {f: g(fields, f, "std") for f in JITTER_FIELDS if f in fields}
        pose = {k: v["std"] for k, v in fields.items() if "translation" in k and k.endswith((".x", ".y", ".z"))}
        jitter[tid] = {"samples": t.get("samples"), **j, **({"pose_std": pose} if pose else {})}
    return {
        "id": rec["id"], "group": rec["group"], "changes": rec["changes"], "order": rec["order"],
        "fps": rec.get("fps_processed"), "pv_fps": g(rec, "pv_fps", "mean"),
        "latency_mean_ms": lat.get("mean"), "latency_p95_ms": lat.get("p95"), "latency_max_ms": lat.get("max"),
        "detect_rate": rec.get("detect_rate"), "tag_jitter": jitter,
        "cpu_util_pct": g(rec, "cpu", "util_mean_pct"), "cpu_temp_max_c": g(rec, "cpu", "temp_max_c"),
        "results": rec.get("results"), "flags": flags,
        "uptime_start_s": g(rec, "cpu", "uptime_start_s"), "uptime_end_s": g(rec, "cpu", "uptime_end_s"),
        "retried": bool(rec.get("retried_after_connection_loss")),
    }


def analyze_mode(mode_dir: Path) -> dict:
    meta, recs = load(mode_dir)
    rows = [summarize(r) for r in recs]
    rows.sort(key=lambda r: r["order"])
    prev_end = None
    for r in rows:      # a Pi that restarted shows as uptime going backwards, inside a run or since the last one
        u0, u1 = r["uptime_start_s"], r["uptime_end_s"]
        if (u0 is not None and u1 is not None and u1 < u0 - 1) or (prev_end is not None and u0 is not None and u0 < prev_end - 1):
            r["flags"].append("Pi restarted before/during this run")
        if r["retried"]:
            r["flags"].append("retried after connection loss")
        if u1 is not None:
            prev_end = u1
    base = [r for r in rows if r["group"] == "baseline"]
    out: dict = {"restarts": sum("Pi restarted before/during this run" in r["flags"] for r in rows),
                 "mode": meta["mode"], "calibrated": meta.get("calibrated"), "calibrations": meta.get("calibrations"),
                 "git_sha": meta.get("git_sha"), "baseline_settings": meta.get("baseline"), "conditions": rows}
    if base:
        for key in ("fps", "latency_mean_ms"):
            xs = [r[key] for r in base if r[key] is not None]
            if xs:
                out.setdefault("baseline", {})[key] = {"mean": statistics.fmean(xs), "spread": max(xs) - min(xs), "n": len(xs),
                                                       "values": xs}
        b = out.get("baseline", {})
        for r in rows:
            for key in ("fps", "latency_mean_ms"):
                if r["group"] == "baseline" or r[key] is None or key not in b:
                    continue
                delta = r[key] - b[key]["mean"]
                noise = max(NOISE_FACTOR * b[key]["spread"], NOISE_FLOOR_FRAC * abs(b[key]["mean"]))
                r[f"{key}_delta"] = delta
                r[f"{key}_delta_pct"] = 100 * delta / b[key]["mean"] if b[key]["mean"] else None
                r[f"{key}_beyond_noise"] = abs(delta) > noise
    return out


def fmt(x, n=1, suffix=""):
    return "-" if x is None else f"{x:.{n}f}{suffix}"


def mark(r, key):
    d = r.get(f"{key}_delta_pct")
    if d is None:
        return "-"
    return f"{d:+.0f}%{'*' if r.get(key + '_beyond_noise') else ''}"


def print_mode(res: dict) -> None:
    cal = "calibrated" if res["calibrated"] else "NOT calibrated"
    print(f"\n## {res['mode']}  ({cal}; PhotonVision calibrations: {', '.join(res['calibrations'] or []) or 'none'})\n")
    b = res.get("baseline", {})
    if res.get("restarts"):
        print(f"WARNING: the Pi restarted {res['restarts']} time(s) during this sweep; see the flags. "
              f"Conditions after a restart ran on a freshly booted, cooler Pi.\n")
    if b:
        f, l = b.get("fps", {}), b.get("latency_mean_ms", {})
        print(f"Baseline {res['baseline_settings']}\n"
              f"  fps {fmt(f.get('mean'))} (repeats {', '.join(fmt(v) for v in f.get('values', []))}; spread {fmt(f.get('spread'))}), "
              f"latency {fmt(l.get('mean'))} ms (spread {fmt(l.get('spread'))})\n")
    print("| Group | Condition | fps | vs base | latency ms | p95 | vs base | tag % | CPU % | max C | flags |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in sorted(res["conditions"], key=lambda r: (r["group"] != "baseline", r["group"], r["id"])):
        det = "-" if r["detect_rate"] is None else f"{100 * r['detect_rate']:.0f}"
        print(f"| {r['group']} | {r['id']} | {fmt(r['fps'])} | {mark(r, 'fps')} | {fmt(r['latency_mean_ms'])} | "
              f"{fmt(r['latency_p95_ms'])} | {mark(r, 'latency_mean_ms')} | {det} | {fmt(r['cpu_util_pct'], 0)} | "
              f"{fmt(r['cpu_temp_max_c'], 0)} | {', '.join(r['flags'])} |")
    seen = [r for r in res["conditions"] if r["tag_jitter"]]
    if seen:
        print("\nTag jitter (standard deviation of what PhotonVision reported for a stationary tag; lower is steadier):")
        for r in seen:
            for tid, j in r["tag_jitter"].items():
                extra = {k: round(v, 4) for k, v in j.items() if k not in ("samples", "pose_std") and v is not None}
                print(f"  {r['id']}: tag {tid}, {j['samples']} samples, {extra}"
                      f"{', pose std ' + str({k: round(v, 4) for k, v in j['pose_std'].items()}) if j.get('pose_std') else ''}")
    print("\n* = bigger than the baseline repeats' noise (see the top of analyze.py). Detections only count if a tag was in view.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("attempt", nargs="?", type=Path, help="attempts/<date> folder (default: the newest)")
    args = ap.parse_args()
    root = HERE / "attempts"
    attempt = args.attempt or (sorted(p for p in root.glob("*") if p.is_dir())[-1] if root.exists() else None)
    if attempt is None or not attempt.exists():
        print("no attempts/ folder yet: run sweep.py first", file=sys.stderr)
        return 2
    modes = sorted(p.parent for p in attempt.glob("*/sweep.jsonl"))
    if not modes:
        print(f"no */sweep.jsonl under {attempt}", file=sys.stderr)
        return 2
    results = {"experiment": "VIS-thriftycam-vs-ov9281", "attempt": attempt.name,
               "modes": {d.name: analyze_mode(d) for d in modes}}
    for res in results["modes"].values():
        print_mode(res)
    if len(results["modes"]) > 1:
        print("\n## Modes side by side (baseline pipeline)\n\n| Mode | Calibrated | fps | latency ms |\n|---|---|---|---|")
        for res in results["modes"].values():
            b = res.get("baseline", {})
            print(f"| {res['mode']} | {res['calibrated']} | {fmt(g(b, 'fps', 'mean'))} | {fmt(g(b, 'latency_mean_ms', 'mean'))} |")
    for res in results["modes"].values():
        for r in res["conditions"]:
            r.pop("order", None)
    (attempt / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nwrote {attempt / 'results.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
