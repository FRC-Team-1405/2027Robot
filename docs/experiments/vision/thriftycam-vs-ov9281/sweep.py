#!/usr/bin/env python3
"""Live PhotonVision sweep for one camera: change camera and pipeline settings over PhotonVision's web socket,
measure what PhotonVision reports for each, and write one record per condition.

No robot needed. The Pi needs power and the laptop needs a network path to it; close every PhotonVision dashboard
tab first (a browser stream costs the Pi CPU and would be in every number).

    python sweep.py --mode "1280x720 MJPG @60"                 # one calibrated mode, every condition in sweep.toml
    python sweep.py --mode "1280x720 MJPG @60" --dry-run       # list the conditions only
    python sweep.py --mode "1600x1304 MJPG @60" --host 192.168.137.173 --measure 5   # quick smoke test

Needs `pip install -r tools/exprunner/requirements.txt` (websockets, msgpack). Writes
attempts/<date>/<mode>/sweep.jsonl (+ meta.json); `analyze.py` turns that into results.json and tables.

What is measured per condition, all from PhotonVision's own `updatePipelineResult` and `metrics` messages:
processed frames per second (from PhotonVision's frame sequence number against the laptop clock), the fps and latency
PhotonVision reports, the share of samples with a tag, per-tag statistics of every number PhotonVision sends for a
target (so 2D jitter before calibration and 3D pose scatter after it), CPU load, CPU temperature, throttling.
Each condition's settings are read back from a fresh PhotonVision connection, so a setting that did not stick is
recorded as unverified instead of silently measured as something else.
"""
from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import random
import re
import statistics
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "tools" / "exprunner"))
from exprunner import settings as S                       # noqa: E402
from exprunner.pv import PvClient, PvError, find_modes    # noqa: E402

# Settings PhotonVision has but the runner's table does not: friendly name -> (PhotonVision field, type).
EXTRA = {"solvepnp": ("solvePNPEnabled", bool)}
ALL_KEYS = tuple(S.FIELDS) + (S.MODE_KEY,) + tuple(EXTRA)
RESULT_HZ_NOTE = "PhotonVision sends about 10 result messages a second"


# ----------------------------------------------------------------------------- the plan

def pv_field(key: str) -> tuple[str, type]:
    if key in EXTRA:
        return EXTRA[key]
    f = S.FIELDS[key]
    return f.pv, f.kind


def check_settings(d: dict[str, Any], where: str) -> dict[str, Any]:
    plain = {k: v for k, v in d.items() if k not in EXTRA}
    out = S.validate(plain, where)
    for k in d:
        if k in EXTRA:
            if not isinstance(d[k], bool):
                raise SystemExit(f"{where}: {k} must be true or false")
            out[k] = d[k]
        elif k not in out:
            raise SystemExit(f"{where}: unknown setting {k!r} (known: {', '.join(ALL_KEYS)})")
    return out


def cond_id(changes: dict[str, Any]) -> str:
    return "-".join(f"{k}{str(v).lower().replace(' ', '')}" for k, v in changes.items()) or "baseline"


def expand(plan: dict, with_modes: bool) -> tuple[dict, list[dict]]:
    """-> (baseline settings, conditions). A condition: id, group, changes (only what differs from the baseline)."""
    baseline = check_settings({k: v for k, v in plan["baseline"].items() if k != "baseline_repeats"}, "[baseline]")
    conds: list[dict] = []
    for g in plan.get("groups", []):
        if g.get("only_with_modes") and not with_modes:
            continue
        items: list[tuple[str, dict]] = []
        if "grid" in g:
            keys = list(g["grid"])
            for combo in itertools.product(*(g["grid"][k] for k in keys)):
                ch = dict(zip(keys, combo))
                items.append((cond_id(ch), ch))
        for c in g.get("conditions", []):
            ch = {k: v for k, v in c.items() if k != "id"}
            items.append((c.get("id") or cond_id(ch), ch))
        for cid, ch in items:
            ch = check_settings(ch, f"group {g['name']!r} condition {cid}")
            ch = {k: v for k, v in ch.items() if baseline.get(k) != v or k == S.MODE_KEY}
            if not ch:
                continue          # this combination is the baseline itself; the baseline repeats already cover it
            conds.append({"id": cid, "group": g["name"], "changes": ch,
                          "needs_calibration": bool(g.get("needs_calibration")), "what": g.get("what", "")})
    return baseline, conds


def schedule(baseline_repeats: int, conds: list[dict], seed: int) -> list[dict]:
    """Baseline first, between equal chunks of the shuffled conditions, and last (the seed is written to meta.json)."""
    rest = list(conds)
    random.Random(seed).shuffle(rest)
    n = max(baseline_repeats, 1)

    def base(i: int) -> dict:
        return {"id": f"baseline{i}", "group": "baseline", "changes": {}, "needs_calibration": False,
                "what": "the baseline (noise floor and drift)"}

    chunks = max(n - 1, 1)
    size = -(-len(rest) // chunks) if rest else 0
    order: list[dict] = []
    for i in range(n):
        order.append(base(i + 1))
        if i < chunks:
            order.extend(rest[i * size:(i + 1) * size])
    return order


# ----------------------------------------------------------------------------- PhotonVision

def camera_state(messages: list[Any], nickname: str) -> dict | None:
    """The newest cameraSettings entry for the camera called nickname."""
    found = None
    for m in messages:
        if isinstance(m, dict) and isinstance(m.get("cameraSettings"), list):
            for cs in m["cameraSettings"]:
                if cs.get("nickname") == nickname:
                    found = cs
    return found


def snapshot(host: str, nickname: str, seconds: float = 1.5) -> dict:
    with PvClient(host) as c:
        msgs = c.drain(seconds)
    cs = camera_state(msgs, nickname)
    if cs is None:
        raise SystemExit(f"PhotonVision at {host} has no active camera called {nickname!r}.")
    return cs


def current_values(cs: dict) -> dict[str, Any]:
    p = cs.get("currentPipelineSettings") or {}
    out: dict[str, Any] = {}
    for key in tuple(S.FIELDS) + tuple(EXTRA):
        name, _ = pv_field(key)
        if name in p:
            out[key] = p[name]
    out["_mode_index"] = p.get("cameraVideoModeIndex")
    return out


def calibrated_at(cs: dict, width: int, height: int) -> bool:
    for cal in cs.get("calibrations") or []:
        text = json.dumps(cal, default=str)
        if re.search(rf'"width":\s*{width}\b', text) and re.search(rf'"height":\s*{height}\b', text):
            return True
    return False


def calibration_summary(cs: dict) -> list[str]:
    out = []
    for cal in cs.get("calibrations") or []:
        text = json.dumps(cal, default=str)
        w = re.search(r'"width":\s*(\d+)', text)
        h = re.search(r'"height":\s*(\d+)', text)
        out.append(f"{w.group(1)}x{h.group(1)}" if w and h else "?")
    return out


def numbers(prefix: str, value: Any, out: dict[str, float]) -> None:
    """Every scalar number inside a PhotonVision target message, by dotted name (corner lists are skipped)."""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        out[prefix] = float(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            numbers(f"{prefix}.{k}" if prefix else str(k), v, out)


def stats(xs: list[float]) -> dict[str, float | int]:
    if not xs:
        return {"n": 0}
    xs = sorted(xs)
    p95 = xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]
    return {"n": len(xs), "mean": statistics.fmean(xs), "std": statistics.pstdev(xs) if len(xs) > 1 else 0.0,
            "median": statistics.median(xs), "p95": p95, "min": xs[0], "max": xs[-1]}


def receive(client: PvClient, seconds: float) -> list[tuple[float, Any]]:
    """Messages for `seconds`, each stamped with when it arrived (PvClient.drain would stamp a batch alike)."""
    end = time.monotonic() + seconds
    got: list[tuple[float, Any]] = []
    while (left := end - time.monotonic()) > 0:
        try:
            raw = client.ws.recv(timeout=left)
        except TimeoutError:
            break
        now = time.monotonic()
        if isinstance(raw, bytes):
            try:
                got.append((now, client._msgpack.unpackb(raw, raw=False, strict_map_key=False)))
            except Exception:  # noqa: BLE001 - not msgpack; not needed here
                pass
    return got


def flush(client: PvClient) -> None:
    """Throw away what queued up while we weren't reading (it would arrive in one burst and fake a frame rate)."""
    while True:
        try:
            client.ws.recv(timeout=0)
        except TimeoutError:
            return


def measure(client: PvClient, uid: str, seconds: float) -> dict[str, Any]:
    flush(client)
    t0 = time.monotonic()
    msgs = receive(client, seconds)
    seq: list[tuple[float, int]] = []
    fps: list[float] = []
    lat: list[float] = []
    with_tag = 0
    results = 0
    per_tag: dict[str, dict[str, list[float]]] = {}
    temps: list[float] = []
    util: list[float] = []
    uptimes: list[float] = []
    thr: set[str] = set()
    for t, m in msgs:
        if not isinstance(m, dict):
            continue
        r = (m.get("updatePipelineResult") or {}).get(uid)
        if r:
            results += 1
            seq.append((t, int(r.get("sequenceID", 0))))
            fps.append(float(r.get("fps", 0)))
            lat.append(float(r.get("latency", 0)))
            targets = r.get("targets") or []
            if targets:
                with_tag += 1
            for tg in targets:
                flat: dict[str, float] = {}
                numbers("", tg, flat)
                tid = str(int(flat.get("fiducialId", -1)))
                bucket = per_tag.setdefault(tid, {})
                for k, v in flat.items():
                    bucket.setdefault(k, []).append(v)
        met = m.get("metrics")
        if isinstance(met, dict):
            if "cpuTemp" in met:
                temps.append(float(met["cpuTemp"]))
            if "cpuUtil" in met:
                util.append(float(met["cpuUtil"]))
            if "uptime" in met:
                uptimes.append(float(met["uptime"]))
            if met.get("cpuThr"):
                thr.add(str(met["cpuThr"]))
    fps_proc = None
    if len(seq) >= 5 and seq[-1][0] - seq[0][0] > 1.0:
        # slope of PhotonVision's frame sequence number against arrival time: robust to one late or early message
        fps_proc = statistics.linear_regression([t for t, _ in seq], [float(q) for _, q in seq]).slope
    tags = {tid: {"samples": len(v.get("fiducialId", [])),
                  "fields": {k: stats(xs) for k, xs in v.items() if k != "fiducialId"}}
            for tid, v in per_tag.items()}
    return {
        "results": results, "fps_processed": fps_proc, "pv_fps": stats(fps), "latency_ms": stats(lat),
        "detect_rate": (with_tag / results) if results else None, "tags": tags,
        "cpu": {"temp_max_c": max(temps) if temps else None, "temp_last_c": temps[-1] if temps else None,
                "util_mean_pct": statistics.fmean(util) if util else None, "throttled": sorted(thr),
                "uptime_start_s": uptimes[0] if uptimes else None, "uptime_end_s": uptimes[-1] if uptimes else None},
        "series": {"t": [round(t - t0, 3) for t, _ in seq], "seq": [s for _, s in seq],
                   "latency_ms": lat, "pv_fps": fps},
    }


def bad_text(rec: dict) -> str:
    return ", ".join(f"{k} wanted {w} got {g}" for k, w, g in rec["mismatches"])


def last_temp(client: PvClient) -> float | None:
    temp = None
    for m in client.drain(1.2):
        met = m.get("metrics") if isinstance(m, dict) else None
        if isinstance(met, dict) and "cpuTemp" in met:
            temp = float(met["cpuTemp"])
    client.messages.clear()
    return temp


# ----------------------------------------------------------------------------- the run

def git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True,
                              timeout=10).stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mode", required=True, help='camera mode to sweep, e.g. "1280x720 MJPG @60"')
    ap.add_argument("--host", default="LeftPi.local", help="the Pi (address or name; host:port works too)")
    ap.add_argument("--camera", default="LeftCam", help="PhotonVision camera name")
    ap.add_argument("--plan", type=Path, default=HERE / "sweep.toml")
    ap.add_argument("--out", type=Path, help="output folder (default attempts/<date>/<mode>)")
    ap.add_argument("--seed", type=int, default=1405, help="shuffle seed")
    ap.add_argument("--measure", type=float, help="seconds per condition (default from the plan; use 5 for a smoke test)")
    ap.add_argument("--with-modes", action="store_true", help="also run the camera-modes group (once, not per mode)")
    ap.add_argument("--only", help="run only conditions whose group name contains this text (the baselines still run)")
    ap.add_argument("--dry-run", action="store_true", help="print the conditions and exit")
    args = ap.parse_args()

    plan = tomllib.loads(args.plan.read_text(encoding="utf-8"))
    timing = plan.get("timing", {})
    measure_s = args.measure or float(timing.get("measure_s", 20))
    settle_s, mode_settle_s = float(timing.get("settle_s", 3)), float(timing.get("mode_settle_s", 8))
    cool_to, cool_timeout = float(timing.get("cool_to_c", 0)), float(timing.get("cool_timeout_s", 120))
    mode_w, mode_h, _, _ = S.parse_mode(args.mode)
    baseline, conds = expand(plan, args.with_modes)
    if args.only:
        conds = [c for c in conds if args.only.lower() in c["group"].lower()]
    order = schedule(int(plan["baseline"].get("baseline_repeats", 3)), conds, args.seed)

    print(f"{len(order)} conditions x ({measure_s:g} s + settling), about "
          f"{len(order) * (measure_s + settle_s + 3) / 60:.0f} minutes. Mode {args.mode}. Baseline: {baseline}")
    if args.dry_run:
        for i, c in enumerate(order, 1):
            print(f"  {i:2d}. {c['id']:<28} [{c['group']}] {c['changes'] or ''}")
        return 0

    try:
        cs = snapshot(args.host, args.camera)
    except (PvError, OSError) as e:
        print(f"can't reach PhotonVision at {args.host}: {e}", file=sys.stderr)
        return 2
    uid = cs["uniqueName"]
    original = current_values(cs)
    calibrated = calibrated_at(cs, mode_w, mode_h)
    print(f"camera {args.camera} ({uid}); calibrated at {mode_w}x{mode_h}: {calibrated} (calibrations: {calibration_summary(cs) or 'none'})")

    with PvClient(args.host) as probe:
        probe.drain(2.0)
        modes = find_modes(probe.messages, uid)
        index_of = {}
        def idx(mode: str) -> int:
            if mode not in index_of:
                index_of[mode] = probe.mode_index(uid, mode)
            return index_of[mode]
        idx(args.mode)
        for c in order:
            if S.MODE_KEY in c["changes"]:
                idx(c["changes"][S.MODE_KEY])
        probe.messages.clear()

        day = dt.date.today().isoformat()
        slug = re.sub(r"[^A-Za-z0-9]+", "_", args.mode).strip("_")
        out = args.out or (HERE / "attempts" / day / slug)
        out.mkdir(parents=True, exist_ok=True)
        records_path = out / "sweep.jsonl"
        if records_path.exists():
            records_path.rename(out / f"sweep.{dt.datetime.now():%H%M%S}.jsonl.old")
        meta = {"experiment": "VIS-thriftycam-vs-ov9281", "step": "sweep", "date": day, "host": args.host,
                "camera": args.camera, "camera_unique_name": uid, "mode": args.mode, "calibrated": calibrated,
                "calibrations": calibration_summary(cs), "baseline": baseline, "measure_s": measure_s,
                "settle_s": settle_s, "seed": args.seed, "git_sha": git_sha(), "plan": str(args.plan.name),
                "original_settings": {k: v for k, v in original.items()}, "order": [c["id"] for c in order],
                "note": RESULT_HZ_NOTE}
        (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        def apply(settings: dict[str, Any]) -> None:
            for key, value in settings.items():
                if key == S.MODE_KEY:
                    probe.change(uid, cameraVideoModeIndex=idx(value))
                else:
                    name, kind = pv_field(key)
                    probe.change(uid, **{name: kind(value)})

        current_mode = None

        def run_condition(n: int, c: dict) -> dict:
            nonlocal current_mode
            wanted = {**baseline, S.MODE_KEY: args.mode, **c["changes"]}
            waited = 0.0
            if cool_to > 0:
                t_start = time.monotonic()
                while (temp := last_temp(probe)) is not None and temp > cool_to \
                        and time.monotonic() - t_start < cool_timeout:
                    pass
                waited = time.monotonic() - t_start
            mode_changed = wanted[S.MODE_KEY] != current_mode
            apply(wanted)
            current_mode = wanted[S.MODE_KEY]
            probe.drain(mode_settle_s if mode_changed else settle_s)
            probe.messages.clear()
            back = current_values(snapshot(args.host, args.camera))
            bad = []
            for k, v in wanted.items():
                if k == S.MODE_KEY or back.get(k) is None:
                    continue
                same = (bool(back[k]) == bool(v)) if k in EXTRA else S.equal(k, v, back[k])
                if not same:
                    bad.append((k, v, back[k]))
            if back.get("_mode_index") != idx(wanted[S.MODE_KEY]):
                bad.append((S.MODE_KEY, wanted[S.MODE_KEY], f"index {back.get('_mode_index')}"))
            m = measure(probe, uid, measure_s)
            return {"order": n, "id": c["id"], "group": c["group"], "what": c["what"], "mode": wanted[S.MODE_KEY],
                    "calibrated": calibrated, "changes": c["changes"], "settings": wanted,
                    "verified": not bad, "mismatches": [list(b) for b in bad], "cool_wait_s": round(waited, 1),
                    "time": dt.datetime.now().isoformat(timespec="seconds"), **m}

        def reconnect(wait_s: float = 300.0) -> bool:
            """The Pi dropped off (reset, PhotonVision restart): wait for PhotonVision, then reconnect."""
            nonlocal probe, current_mode
            try:
                probe.close()
            except Exception:  # noqa: BLE001
                pass
            end = time.monotonic() + wait_s
            while time.monotonic() < end:
                time.sleep(5)
                try:
                    snapshot(args.host, args.camera)
                    probe = PvClient(args.host).__enter__()
                    probe.drain(2.0)
                    probe.messages.clear()
                    current_mode = None          # PhotonVision may have come back in any mode
                    return True
                except Exception:  # noqa: BLE001
                    continue
            return False

        try:
            with records_path.open("a", encoding="utf-8") as fh:
                for n, c in enumerate(order, 1):
                    if c["needs_calibration"] and not calibrated:
                        print(f"[{n}/{len(order)}] {c['id']}: skipped (needs {args.mode} calibrated in PhotonVision)")
                        continue
                    rec = None
                    for attempt in (1, 2):
                        try:
                            rec = run_condition(n, c)
                            if attempt == 2:
                                rec["retried_after_connection_loss"] = True
                            break
                        except Exception as e:  # noqa: BLE001 - the Pi can reset mid-run; keep going and say so
                            print(f"[{n}/{len(order)}] {c['id']}: lost PhotonVision ({type(e).__name__}: {e}); waiting for it")
                            if not reconnect():
                                rec = None
                                break
                    if rec is None:
                        fh.write(json.dumps({"order": n, "id": c["id"], "group": c["group"], "changes": c["changes"],
                                             "failed": "connection lost twice or PhotonVision did not return"}) + "\n")
                        fh.flush()
                        print(f"[{n}/{len(order)}] {c['id']}: FAILED; stopping the sweep")
                        break
                    fh.write(json.dumps(rec) + "\n")
                    fh.flush()
                    lat = rec["latency_ms"].get("mean")
                    print(f"[{n}/{len(order)}] {c['id']:<26} fps {rec['fps_processed'] or 0:6.1f}  "
                          f"latency {lat if lat is None else round(lat, 1)} ms  "
                          f"tag {None if rec['detect_rate'] is None else round(rec['detect_rate'] * 100)}%  "
                          f"cpu {rec['cpu']['temp_max_c']}C {rec['cpu']['util_mean_pct'] and round(rec['cpu']['util_mean_pct'])}%"
                          f"{'' if rec['verified'] else '  UNVERIFIED ' + str(bad_text(rec))}", flush=True)
        finally:
            restore = {k: v for k, v in original.items() if not k.startswith("_")}
            for key, value in restore.items():
                try:
                    name, kind = pv_field(key)
                    probe.change(uid, **{name: kind(value)})
                except Exception:  # noqa: BLE001
                    pass
            try:
                if original.get("_mode_index") is not None:
                    probe.change(uid, cameraVideoModeIndex=int(original["_mode_index"]))
                probe.drain(1.0)
                print("restored the camera's settings to what they were before the sweep")
            except Exception as e:  # noqa: BLE001
                print(f"could not restore the camera's settings ({e}); check PhotonVision before using the camera")
    print(f"wrote {records_path}\nnext: python analyze.py {out.parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
