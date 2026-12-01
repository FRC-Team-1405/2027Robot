"""IMU vs wheels: what the Pigeon adds to odometry (README.md next to this file; research in
docs/odometry/imu-odometry-research.md).

From the repo root:

    python docs/experiments/drivetrain/imu-vs-wheels/analyze.py theory
        Regenerates every computed number in the research doc (accelerometer drift, how much one vision
        sample moves the pose with our stddevs, how fast vision overrides the gyro heading). Writes theory.json.

    python docs/experiments/drivetrain/imu-vs-wheels/analyze.py log LOG.wpilog [LOG2 ...] [--attempt YYYY-MM-DD]
        Per log, enabled time only:
          A. Vision scatter vs motion (works on any log since 11-03): each camera's raw estimates
             (Vision/<cam>/RawEstimatedPoses at their capture time RawTimestampsSec) against the fused pose
             (RealOutputs/Drivetrain/Pose), after shifting by the lag that best lines them up, binned by
             robot speed and turn rate. Tells us whether "trust vision less when moving fast" is worth doing.
          B. With IMU_ODOMETRY_LOGGING on (OdometrySensors/*, Odometry/*):
             - the Pigeon's mount yaw (rotation that best maps its X/Y acceleration onto the wheels')
             - acceleration residual (IMU vs wheels): slip/collision events, their count and length
             - yaw-rate residual (gyro vs wheels): rotational slip
             - tilt above the resting value
             - Fused minus wheels-only pose: how far vision moves the pose from the wheels, per metre driven
          C. Cost of the logging: Timing/OdometryMonitorMs and the loop time (FullCycleMS), on vs off spans.
        With --attempt, writes attempts/<date>/results.json; otherwise prints it.

    python docs/experiments/drivetrain/imu-vs-wheels/analyze.py selftest
        Checks the metric functions on synthetic data with known answers.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "tools" / "wpilog-utils"))

G = 9.80665

# Values copied from the robot code; theory() reads them so the doc's tables follow the code.
ODOM_STDDEV = 0.1                     # CTRE SwerveDrivetrain default [0.1 m, 0.1 m, 0.1 rad] (we pass none)
DISTANCE_XY_STDDEV = [(0.5, 0.05), (2.0, 0.15), (4.0, 0.45), (6.0, 1.50), (7.5, 9999.0)]   # VisionConstants
THETA_STDDEV_BY_WEIGHT = [(0.0, 99999.0), (0.5, 200.0), (0.75, 20.0), (0.9, 10.0), (1.0, 5.0)]


# ---------------------------------------------------------------------------------------------- theory

def wpilib_gain(odom_sd, vision_sd):
    """Share of the gap to a vision sample that one addVisionMeasurement closes.

    WPILib's PoseEstimator (and CTRE's port of it) uses k = q / (q + sqrt(q*r)) per axis, with q, r the
    variances, which is sd_o / (sd_o + sd_v). It does not depend on how often samples arrive."""
    return odom_sd / (odom_sd + vision_sd)


def samples_to_close(gain, share=0.9):
    """Samples needed to close `share` of a fixed gap when each closes `gain` of what's left."""
    if gain <= 0:
        return math.inf
    if gain >= 1:
        return 1
    return math.log(1 - share) / math.log(1 - gain)


def accel_drift_m(bias_mps2, t):
    """Position error from a constant acceleration error after double integration: b t^2 / 2."""
    return 0.5 * bias_mps2 * t * t


def theory():
    out = {}
    # 1. Double-integrated accelerometer error. Sources of a constant acceleration error, in g:
    sources = {
        "tilt_1deg": math.sin(math.radians(1.0)),          # gravity leaking into X/Y from 1 deg of unmodelled tilt
        "tilt_0.1deg": math.sin(math.radians(0.1)),
        "consumer_mems_bias_10mg": 0.010,                  # typical residual bias, phone/hobby-grade parts
        "good_frc_imu_1mg": 0.001,                         # optimistic for a Pigeon/navX after calibration
        "industrial_adis16470_13ug": 13e-6,                # ADIS16470 in-run bias stability (best case, no tilt)
    }
    times = [0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 15.0, 150.0]
    out["accel_drift_m"] = {
        name: {f"{t}s": round(accel_drift_m(g * G, t), 4) for t in times} for name, g in sources.items()
    }
    # Lever arm: an IMU r metres from the turning centre sees omega^2 r of centripetal acceleration.
    out["centripetal_mps2_at_r_0.15m"] = {f"{w}rad/s": round(w * w * 0.15, 2) for w in (2, 5, 10)}

    # 2. One vision sample's pull on the pose, with our stddevs.
    out["xy_gain_per_sample_by_tag_distance"] = {
        f"{d}m": {"vision_sd_m": sd, "gain": round(wpilib_gain(ODOM_STDDEV, sd), 3),
                  "samples_to_close_90pct": round(samples_to_close(wpilib_gain(ODOM_STDDEV, sd)), 1)}
        for d, sd in DISTANCE_XY_STDDEV
    }
    out["theta_gain_per_sample_by_weight"] = {
        f"w{w}": {"vision_sd_rad": sd, "gain": wpilib_gain(ODOM_STDDEV, sd),
                  "samples_to_close_90pct": round(samples_to_close(wpilib_gain(ODOM_STDDEV, sd)), 0)}
        for w, sd in THETA_STDDEV_BY_WEIGHT
    }
    # Seconds for vision to remove 90% of a heading error at a given accepted-sample rate.
    rates = {"2026_two_cams_~60/s": 60, "2027_four_cams_~200/s": 200, "2027_four_cams_~400/s": 400}
    out["theta_seconds_to_close_90pct"] = {
        f"w{w}": {name: round(samples_to_close(wpilib_gain(ODOM_STDDEV, sd)) / r, 2) for name, r in rates.items()}
        for w, sd in THETA_STDDEV_BY_WEIGHT if sd < 1000
    }
    # 3. Gyro heading drift (vendor numbers, in motion) over a match, and the aiming error it causes.
    out["gyro_drift_over_150s_deg"] = {
        "pigeon2_after_4s_still_0.4deg_per_min": round(0.4 * 2.5, 2),
        "pigeon2_right_after_boot_1.0deg_per_min": round(1.0 * 2.5, 2),
        "canandgyro_0.11_to_0.40deg_per_min": [round(0.11 * 2.5, 2), round(0.40 * 2.5, 2)],
    }
    out["lateral_miss_m_per_deg_heading_at"] = {f"{d}m": round(d * math.tan(math.radians(1)), 3) for d in (2, 4, 6)}
    # 4. Latency compensation: without a motion model between samples, the pose lags by v * latency.
    out["pose_lag_m_without_odometry"] = {f"{v}m/s_{l}ms": round(v * l / 1000, 3)
                                          for v in (2, 4) for l in (30, 60)}
    return out


# ---------------------------------------------------------------------------------------------- log helpers

def series(sig, name):
    """(t, v) arrays for a numeric signal, or None."""
    rows = sig.get(name)
    if not rows:
        return None
    t = np.array([r[0] for r in rows], dtype=float)
    v = np.array([r[1] for r in rows], dtype=float)
    return t, v


def hold_last(t_src, v_src, t_query):
    """Value of a step signal (AdvantageKit writes on change) at each query time."""
    i = np.searchsorted(t_src, t_query, side="right") - 1
    i = np.clip(i, 0, len(t_src) - 1)
    out = v_src[i].astype(float)
    out[t_query < t_src[0]] = np.nan
    return out


def enabled_mask(sig, t):
    rows = sig.get("/DriverStation/Enabled") or sig.get("DriverStation/Enabled")
    if not rows:
        return np.ones_like(t, dtype=bool)
    ts = np.array([r[0] for r in rows]); vs = np.array([1.0 if r[1] else 0.0 for r in rows])
    return hold_last(ts, vs, t) > 0.5


def pose_series(sig, name):
    rows = sig.get(name)
    if not rows:
        return None
    t, x, y, r = [], [], [], []
    for ts, val in rows:
        if val:
            p = val[0]
            t.append(ts); x.append(p["x"]); y.append(p["y"]); r.append(p["rot"])
    return np.array(t), np.array(x), np.array(y), np.unwrap(np.array(r))


def find(sig, suffix):
    for k in sig:
        if k.endswith(suffix):
            return k
    return None


# ---------------------------------------------------------------------------------------------- metrics

def fit_mount_yaw(imu_x, imu_y, wheel_x, wheel_y):
    """Rotation (deg) that best maps IMU (x,y) onto wheel (x,y) in least squares (2-D Procrustes)."""
    ok = np.isfinite(imu_x) & np.isfinite(imu_y) & np.isfinite(wheel_x) & np.isfinite(wheel_y)
    a, b, c, d = imu_x[ok], imu_y[ok], wheel_x[ok], wheel_y[ok]
    s = np.sum(a * d - b * c)
    cc = np.sum(a * c + b * d)
    return math.degrees(math.atan2(s, cc))


def events(t, v, threshold, min_len_s):
    """Spans where v > threshold for at least min_len_s: list of (start, length, peak)."""
    above = v > threshold
    out, i, n = [], 0, len(v)
    while i < n:
        if above[i]:
            j = i
            while j + 1 < n and above[j + 1]:
                j += 1
            if t[j] - t[i] >= min_len_s:
                out.append((float(t[i]), float(t[j] - t[i]), float(np.max(v[i:j + 1]))))
            i = j + 1
        else:
            i += 1
    return out


def pct(v, q):
    v = v[np.isfinite(v)]
    return float(np.percentile(v, q)) if len(v) else None


def vision_scatter_vs_motion(sig):
    """Part A: raw camera estimates against the fused pose, binned by speed and turn rate."""
    fused = pose_series(sig, "/RealOutputs/Drivetrain/Pose")
    if fused is None:
        return {"skipped": "no Drivetrain/Pose"}
    ft, fx, fy, fr = fused
    # Speed and turn rate from the fused pose (smoothed over ~0.1 s).
    dt = np.gradient(ft)
    dt[dt <= 0] = np.nan
    k = np.ones(5) / 5
    speed = np.convolve(np.hypot(np.gradient(fx) / dt, np.gradient(fy) / dt), k, mode="same")
    omega = np.convolve(np.abs(np.gradient(fr) / dt), k, mode="same")
    out = {}
    for cam_key in sorted(k2 for k2 in sig if k2.endswith("/RawEstimatedPoses") and "RealOutputs" not in k2):
        cam = cam_key.split("/")[-2]
        ts_key = cam_key.replace("RawEstimatedPoses", "RawTimestampsSec")
        if ts_key not in sig:
            continue
        caps, xs, ys = [], [], []
        for (_, poses), (_, stamps) in zip(sig[cam_key], sig[ts_key]):
            for p, s in zip(poses or [], stamps or []):
                caps.append(s); xs.append(p["x"]); ys.append(p["y"])
        if len(caps) < 50:
            continue
        caps, xs, ys = np.array(caps), np.array(xs), np.array(ys)
        en = enabled_mask(sig, caps)
        caps, xs, ys = caps[en], xs[en], ys[en]
        if len(caps) < 50:
            continue

        def resid(lag):
            q = caps + lag
            return np.hypot(xs - np.interp(q, ft, fx), ys - np.interp(q, ft, fy))

        lags = np.arange(-0.05, 0.201, 0.005)
        med = [np.nanmedian(resid(l)) for l in lags]
        best = float(lags[int(np.nanargmin(med))])
        r = resid(best)
        sp = np.interp(caps + best, ft, speed)
        om = np.interp(caps + best, ft, omega)
        gross = r > 1.0   # outliers the filters should have caught; keep them out of the scatter bins
        bins = {}
        for name, v, edges in (("speed_mps", sp, [0, 0.25, 1.0, 2.0, 3.0, 10]),
                               ("turn_rate_radps", om, [0, 0.25, 1.0, 2.0, 4.0, 20])):
            rows = []
            for lo, hi in zip(edges[:-1], edges[1:]):
                m = (v >= lo) & (v < hi) & ~gross
                if m.sum() >= 30:
                    rows.append({"range": [lo, hi], "n": int(m.sum()),
                                 "median_cm": round(100 * float(np.median(r[m])), 1),
                                 "p90_cm": round(100 * float(np.percentile(r[m], 90)), 1)})
            bins[name] = rows
        out[cam] = {"n": int(len(r)), "best_lag_ms": round(1000 * best, 1),
                    "gross_over_1m_pct": round(100 * float(gross.mean()), 2), "bins": bins}
    return out


def imu_metrics(sig):
    """Part B: needs IMU_ODOMETRY_LOGGING on."""
    ax = series(sig, "/OdometrySensors/AccelXG")
    if ax is None:
        return {"skipped": "no OdometrySensors/* (IMU_ODOMETRY_LOGGING was off)"}
    res = {}
    t = ax[0]
    en = enabled_mask(sig, t)

    def at(name):
        s = series(sig, name)
        return hold_last(s[0], s[1], t) if s is not None else np.full_like(t, np.nan)

    mx = (at("/OdometrySensors/AccelXG") - at("/OdometrySensors/GravityXG")) * G
    my = (at("/OdometrySensors/AccelYG") - at("/OdometrySensors/GravityYG")) * G
    wx, wy = at("/RealOutputs/Odometry/WheelAccelX"), at("/RealOutputs/Odometry/WheelAccelY")
    moving = en & (np.hypot(wx, wy) > 1.0)
    if moving.sum() > 50:
        res["mount_yaw_deg"] = round(fit_mount_yaw(mx[moving], my[moving], wx[moving], wy[moving]), 1)

    ar = series(sig, "/RealOutputs/Odometry/AccelResidual")
    if ar is not None:
        m = enabled_mask(sig, ar[0])
        tt, vv = ar[0][m], ar[1][m]
        res["accel_residual_mps2"] = {"p50": pct(vv, 50), "p90": pct(vv, 90), "p99": pct(vv, 99)}
        ev = events(tt, vv, 3.0, 0.04)
        res["slip_or_hit_events_over_3mps2_40ms"] = {"count": len(ev), "total_s": round(sum(e[1] for e in ev), 2),
                                                     "first": ev[:10]}
    yr = series(sig, "/RealOutputs/Odometry/YawRateResidualDegPerSec")
    if yr is not None:
        m = enabled_mask(sig, yr[0])
        res["yaw_rate_residual_degps"] = {"p50_abs": pct(np.abs(yr[1][m]), 50), "p99_abs": pct(np.abs(yr[1][m]), 99)}
    tilt = series(sig, "/RealOutputs/Odometry/TiltDeg")
    if tilt is not None:
        rest = pct(tilt[1][~enabled_mask(sig, tilt[0])], 50) or 0.0
        m = enabled_mask(sig, tilt[0])
        above = np.abs(tilt[1][m] - rest)
        res["tilt_above_rest_deg"] = {"rest": rest, "p99": pct(above, 99), "max": pct(above, 100),
                                      "share_over_2deg_pct": round(100 * float((above > 2).mean()), 2)}
    gap = series(sig, "/RealOutputs/Odometry/FusedMinusWheelOnlyMeters")
    wp = pose_series(sig, "/RealOutputs/Odometry/WheelOnlyPose")
    if gap is not None and wp is not None:
        m = enabled_mask(sig, gap[0])
        wt, wxp, wyp, _ = wp
        dist = np.concatenate([[0], np.cumsum(np.hypot(np.diff(wxp), np.diff(wyp)))])
        driven = float(dist[enabled_mask(sig, wt)].ptp()) if enabled_mask(sig, wt).any() else 0.0
        res["fused_minus_wheel_only"] = {
            "p50_m": pct(gap[1][m], 50), "p90_m": pct(gap[1][m], 90), "max_m": pct(gap[1][m], 100),
            "metres_driven": round(driven, 1),
            "end_gap_per_metre_pct": round(100 * float(gap[1][m][-1]) / driven, 2) if driven > 1 else None,
        }
    hd = series(sig, "/RealOutputs/Odometry/FusedMinusWheelOnlyDeg")
    if hd is not None:
        m = enabled_mask(sig, hd[0])
        res["fused_minus_gyro_heading_deg"] = {"p50_abs": pct(np.abs(hd[1][m]), 50), "max_abs": pct(np.abs(hd[1][m]), 100)}
    return res


def cost(sig):
    """Part C: monitor time and loop time with the switch on vs off."""
    out = {}
    mon = series(sig, "/RealOutputs/Timing/OdometryMonitorMs")
    if mon is not None:
        out["monitor_ms"] = {"mean": round(float(np.mean(mon[1])), 3), "p99": pct(mon[1], 99)}
    loop = series(sig, "/RealOutputs/LoggedRobot/FullCycleMS")
    sw = sig.get(find(sig, "ExperimentSwitches/IMU_ODOMETRY_LOGGING") or "", None)
    if loop is not None and sw:
        st = np.array([r[0] for r in sw]); sv = np.array([1.0 if r[1] else 0.0 for r in sw])
        on = hold_last(st, sv, loop[0]) > 0.5
        en = enabled_mask(sig, loop[0])
        for name, m in (("on", on & en), ("off", ~on & en)):
            if m.sum() > 100:
                out[f"loop_ms_{name}"] = {"mean": round(float(loop[1][m].mean()), 3), "p99": pct(loop[1][m], 99),
                                          "slow_over_20ms_pct": round(100 * float((loop[1][m] > 20).mean()), 3)}
    return out


def analyze_log(path):
    from wpilog_utils.decode import parse_wpilog
    raw = parse_wpilog(str(path))
    sig = {"/" + k.lstrip("/"): v for k, v in raw.items()}   # one spelling: leading '/'
    # Interval test, blackout drift, slip summary: the shared implementation LogBench uses (core/odometry.py).
    sys.path.insert(0, str(REPO / "tools" / "logbench" / "server"))
    import paths  # noqa: F401
    from core import odometry as odo
    return {"log": str(path), "vision_scatter_vs_motion": vision_scatter_vs_motion(sig),
            "imu": imu_metrics(sig), "cost": cost(sig), "odometry": odo.analyze(raw)}


# ---------------------------------------------------------------------------------------------- selftest

def selftest():
    rng = np.random.default_rng(1)
    wx, wy = rng.normal(0, 3, 500), rng.normal(0, 3, 500)
    th = math.radians(-90)
    ix = math.cos(-th) * wx - math.sin(-th) * wy
    iy = math.sin(-th) * wx + math.cos(-th) * wy
    assert abs(fit_mount_yaw(ix, iy, wx, wy) - (-90)) < 0.5, "mount yaw fit"
    t = np.arange(0, 1, 0.01); v = np.zeros_like(t); v[20:30] = 5
    ev = events(t, v, 3, 0.04)
    assert len(ev) == 1 and abs(ev[0][1] - 0.09) < 1e-6, ev
    assert abs(wpilib_gain(0.1, 0.1) - 0.5) < 1e-12
    assert abs(accel_drift_m(G * 0.01, 10) - 4.903) < 0.01
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("theory")
    sub.add_parser("selftest")
    lg = sub.add_parser("log")
    lg.add_argument("logs", nargs="+")
    lg.add_argument("--attempt")
    a = ap.parse_args()
    if a.cmd == "theory":
        out = theory()
        (HERE / "theory.json").write_text(json.dumps(out, indent=2))
        print(json.dumps(out, indent=2))
    elif a.cmd == "selftest":
        selftest()
    else:
        results = {"runs": [analyze_log(p) for p in a.logs]}
        text = json.dumps(results, indent=2, default=float)
        if a.attempt:
            d = HERE / "attempts" / a.attempt
            d.mkdir(parents=True, exist_ok=True)
            (d / "results.json").write_text(text)
            print(f"wrote {d / 'results.json'}")
        print(text)


if __name__ == "__main__":
    main()
