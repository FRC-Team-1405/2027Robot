"""Odometry analysis over a parsed .wpilog: how well each way of bridging camera frames did, and when the wheels
slipped. Stdlib only, like the rest of the spec/metric core, so LogBench (metrics, the odometry player) and the
experiment scripts (docs/experiments/drivetrain/*/analyze.py) share one implementation.

Reads what the robot's OdometryMonitor logs while IMU_ODOMETRY_LOGGING (or a switch that needs it) is on; see
docs/odometry/README.md for what each key means. Every function returns None/empty when the log predates it.

Three questions, three functions:

  interval_test   "Between two good vision readings, did the wheels (or the IMU) say the robot went where it
                   went?" For each pair of good vision samples dt apart, each motion source predicts the second
                   from the first; its error against the second sample is compared with doing nothing (hold).
                   Works from logged raw inputs, so new prediction ideas can be tried on old logs.
  gap_drift       The robot's own shadow estimators, starved of vision on a schedule: how far each had drifted when
                   vision came back, by gap length.
  slip_summary    How often, how long and why the SlipDetector fired.
"""
import bisect
import math
from statistics import median
from typing import Dict, List, Optional, Tuple

from . import signals as sig

MODELS = ['WHEELS', 'VISION_HOLD', 'VISION_CV', 'VISION_IMU', 'HYBRID']
MODEL_LABELS = {
    'WHEELS': 'Wheels (today)',
    'VISION_HOLD': 'Vision only (no odometry)',
    'VISION_CV': 'Vision only, constant velocity',
    'VISION_IMU': 'Vision + IMU',
    'HYBRID': 'Wheels, IMU during slip',
}
GOOD_SD = 0.15            # vision this good (XY stddev, m) counts as a "fantastic reading": ~2 m from a tag or closer
GAP_BINS = [(0.15, 0.4), (0.4, 0.75), (0.75, 1.5), (1.5, 3.0)]
INTERVALS = [0.1, 0.25, 0.5, 1.0]
SLIP_REASONS = {1: 'accel', 2: 'yaw', 4: 'modules'}


def _q(values: List[float], p: float) -> Optional[float]:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p
    lo = int(math.floor(k))
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def _series(signals: Dict, key: str):
    return sig.find_signal(signals, key)


def _in(t: float, window: Optional[Tuple[float, float]]) -> bool:
    return window is None or window[0] <= t <= window[1]


# ------------------------------------------------------------------------------------------------ inputs

def vision_samples(signals: Dict, window=None) -> List[Tuple[float, float, float, float]]:
    """(capture t, x, y, sd) of every accepted sample the shadows saw, time-ordered."""
    rows = _series(signals, 'Odometry/Shadow/Vision') or []
    out = []
    for _, arr in rows:
        arr = arr or []
        for i in range(0, len(arr) - 3, 4):
            if _in(arr[i], window):
                out.append((arr[i], arr[i + 1], arr[i + 2], arr[i + 3]))
    out.sort()
    return out


class _Track:
    """A logged per-loop vector (double[]), interpolated at any time."""

    def __init__(self, rows):
        rows = [(t, v) for t, v in (rows or []) if v]
        self.t = [t for t, _ in rows]
        self.v = [v for _, v in rows]

    def __bool__(self):
        return len(self.t) > 1

    def at(self, t: float) -> Optional[List[float]]:
        if not self or t < self.t[0] or t > self.t[-1]:
            return None
        i = bisect.bisect_right(self.t, t) - 1
        if i >= len(self.t) - 1:
            return list(self.v[-1])
        t0, t1 = self.t[i], self.t[i + 1]
        f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        return [a + f * (b - a) for a, b in zip(self.v[i], self.v[i + 1])]

    def integrate_twice(self, t1: float, t2: float, v0: List[float]) -> Optional[List[float]]:
        """Displacement from t1 to t2 starting at velocity v0, integrating this (acceleration) track."""
        if not self or t1 < self.t[0] or t2 > self.t[-1]:
            return None
        pts = [t1] + [t for t in self.t[bisect.bisect_right(self.t, t1):bisect.bisect_left(self.t, t2)]] + [t2]
        vx, vy = v0
        dx = dy = 0.0
        prev_a = self.at(pts[0])
        for a_t, b_t in zip(pts[:-1], pts[1:]):
            a = self.at(b_t)
            h = b_t - a_t
            ax = 0.5 * (prev_a[0] + a[0])
            ay = 0.5 * (prev_a[1] + a[1])
            dx += vx * h + 0.5 * ax * h * h
            dy += vy * h + 0.5 * ay * h * h
            vx += ax * h
            vy += ay * h
            prev_a = a
        return [dx, dy]


# ------------------------------------------------------------------------------------------------ interval test

def interval_test(signals: Dict, window=None, intervals=INTERVALS, good_sd=GOOD_SD) -> Optional[dict]:
    """Between two good vision readings dt apart, how wrong is each motion source's prediction of the second?

    Sources: hold (do nothing: what turning wheel odometry off means between frames), wheels (the wheel track),
    imu_from_wheels (IMU acceleration from the wheels' velocity at the first reading), imu_from_filter (IMU from
    the vision+IMU filter's velocity: no wheels at all), constant_velocity (the velocity from the two good
    readings before the first).

    Per interval: n, median/p90 error (cm) per source; for each source, the share of pairs where it beat hold
    ("helped"), was worse than hold by more than 5 cm ("hurt"), and where its predicted direction was more than
    45 deg off the direction vision says the robot went (only pairs that moved more than 10 cm).
    The floor is vision's own noise: two readings of ~2 cm noise disagree by ~3 cm with perfect odometry.
    """
    vis = [s for s in vision_samples(signals, window) if s[3] <= good_sd]
    wheel = _Track(_series(signals, 'Odometry/Shadow/WheelTrack'))
    wvel = _Track(_series(signals, 'Odometry/Shadow/WheelVelField'))
    acc = _Track(_series(signals, 'Odometry/Shadow/ImuAccelField'))
    kvel = _Track(_series(signals, 'Odometry/Shadow/VISION_IMU/Velocity'))
    if len(vis) < 10 or not wheel:
        return None
    times = [s[0] for s in vis]
    out = {'good_samples': len(vis), 'good_sd_m': good_sd, 'intervals': []}
    for target in intervals:
        errs: Dict[str, List[float]] = {}
        helped: Dict[str, int] = {}
        hurt: Dict[str, int] = {}
        wrong_dir: Dict[str, int] = {}
        moved = 0
        n = 0
        last_used = -math.inf
        for i, (t1, x1, y1, _) in enumerate(vis):
            if t1 < last_used + target:          # non-overlapping pairs
                continue
            j = bisect.bisect_left(times, t1 + target)
            if j >= len(vis) or vis[j][0] - t1 > 1.5 * target + 0.05:
                continue
            t2, x2, y2, _ = vis[j]
            last_used = t1
            dz = (x2 - x1, y2 - y1)
            preds = {'hold': (0.0, 0.0)}
            w1, w2 = wheel.at(t1), wheel.at(t2)
            if w1 and w2:
                preds['wheels'] = (w2[0] - w1[0], w2[1] - w1[1])
            v_w = wvel.at(t1)
            if acc and v_w:
                d = acc.integrate_twice(t1, t2, v_w)
                if d:
                    preds['imu_from_wheels'] = tuple(d)
            v_k = kvel.at(t1)
            if acc and v_k:
                d = acc.integrate_twice(t1, t2, v_k)
                if d:
                    preds['imu_from_filter'] = tuple(d)
            k = bisect.bisect_left(times, t1 - target)
            if 0 <= k < i and t1 - vis[k][0] > 0.05:
                h = t1 - vis[k][0]
                cv = ((x1 - vis[k][1]) / h, (y1 - vis[k][2]) / h)
                preds['constant_velocity'] = (cv[0] * (t2 - t1), cv[1] * (t2 - t1))
            n += 1
            hold_err = math.hypot(dz[0], dz[1])
            mv = hold_err > 0.10
            moved += mv
            for name, p in preds.items():
                e = math.hypot(dz[0] - p[0], dz[1] - p[1])
                errs.setdefault(name, []).append(e)
                if name == 'hold':
                    continue
                helped[name] = helped.get(name, 0) + (e < hold_err)
                hurt[name] = hurt.get(name, 0) + (e > hold_err + 0.05)
                if mv and math.hypot(*p) > 0.02:
                    cosang = (p[0] * dz[0] + p[1] * dz[1]) / (math.hypot(*p) * hold_err)
                    wrong_dir[name] = wrong_dir.get(name, 0) + (cosang < math.cos(math.radians(45)))
        row = {'interval_s': target, 'pairs': n, 'pairs_moving': moved, 'sources': {}}
        for name, e in errs.items():
            r = {'n': len(e), 'median_cm': round(100 * median(e), 1), 'p90_cm': round(100 * _q(e, 0.9), 1)}
            if name != 'hold':
                r['helped_pct'] = round(100 * helped.get(name, 0) / len(e), 1)
                r['hurt_pct'] = round(100 * hurt.get(name, 0) / len(e), 1)
                if moved:
                    r['wrong_direction_pct'] = round(100 * wrong_dir.get(name, 0) / moved, 1)
            row['sources'][name] = r
        out['intervals'].append(row)
    return out


# ------------------------------------------------------------------------------------------------ shadows

def shadow_events(signals: Dict, model: str, gapped: bool, window=None) -> List[Tuple[float, float, float, float]]:
    """(loop t, innovation m, gap s, vision sd m) for every correction one shadow made."""
    key = f'Odometry/Shadow/{"Gapped/" if gapped else ""}{model}/Events'
    out = []
    for t, arr in _series(signals, key) or []:
        if not _in(t, window):
            continue
        arr = arr or []
        for i in range(0, len(arr) - 2, 3):
            out.append((t, arr[i], arr[i + 1], arr[i + 2]))
    return out


def gap_drift(signals: Dict, window=None, good_sd=GOOD_SD) -> Optional[dict]:
    """Per model, per gap bin: how far the starved (gapped) shadow had drifted when good vision came back, and
    the full shadow's ordinary innovation (frame to frame) for scale."""
    out = {}
    for m in MODELS:
        ev = [e for e in shadow_events(signals, m, True, window) if e[3] <= good_sd]
        full = [e[1] for e in shadow_events(signals, m, False, window) if e[3] <= good_sd]
        if not ev and not full:
            continue
        bins = []
        for lo, hi in GAP_BINS:
            d = [e[1] for e in ev if lo <= e[2] < hi]
            if d:
                bins.append({'gap_s': [lo, hi], 'n': len(d), 'median_cm': round(100 * median(d), 1),
                             'p90_cm': round(100 * _q(d, 0.9), 1)})
        out[m] = {'label': MODEL_LABELS[m], 'gaps': bins,
                  'frame_to_frame_median_cm': round(100 * median(full), 1) if full else None}
    return out or None


def gap_drift_at(signals: Dict, model: str, lo: float, hi: float, window=None) -> Optional[float]:
    """Median drift (cm) of one gapped shadow over gaps in [lo, hi)."""
    d = [e[1] for e in shadow_events(signals, model, True, window) if e[3] <= GOOD_SD and lo <= e[2] < hi]
    return 100 * median(d) if d else None


# ------------------------------------------------------------------------------------------------ slip

def slip_summary(signals: Dict, window=None) -> Optional[dict]:
    active = _series(signals, 'Odometry/Slip/Active')
    if not active:
        return None
    reasons = _series(signals, 'Odometry/Slip/Reasons') or []
    lo = window[0] if window else active[0][0]
    hi = window[1] if window else active[-1][0]
    pieces = sig.hold_intervals([(t, 1.0 if v else 0.0) for t, v in active], lo, hi)
    total = sum(b - a for a, b, _ in pieces)
    on = sum(b - a for a, b, v in pieces if v)
    events = []
    start = None
    for t, v in active:
        if not _in(t, window):
            continue
        if v and start is None:
            start = t
        elif not v and start is not None:
            events.append((start, t - start))
            start = None
    by_reason = {name: 0 for name in SLIP_REASONS.values()}
    for t, r in reasons:
        if _in(t, window) and r:
            for bit, name in SLIP_REASONS.items():
                if int(r) & bit:
                    by_reason[name] += 1
    return {'time_pct': round(100 * on / total, 2) if total > 0 else None,
            'events': len(events),
            'events_per_min': round(60 * len(events) / total, 2) if total > 0 else None,
            'longest_s': round(max((d for _, d in events), default=0.0), 3),
            'loops_by_reason': by_reason,
            'event_starts': [round(s, 3) for s, _ in events[:200]]}


def analyze(signals: Dict, window=None) -> dict:
    """Everything above, for one log (or a window of it)."""
    return {'interval_test': interval_test(signals, window), 'gap_drift': gap_drift(signals, window),
            'slip': slip_summary(signals, window)}
