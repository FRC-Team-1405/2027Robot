"""Odometry metrics for Compare: registered into core.metrics.METRICS like every other metric (whole-run, not per
camera). The math lives in core/odometry.py; these only pick numbers out of it. Each is None on a log recorded
without IMU_ODOMETRY_LOGGING."""
from typing import Optional

from . import categories as cat
from . import odometry as odo
from .metrics import register


def _window(run):
    return (run.window.lo, run.window.hi)


def _slip(field):
    def compute(run, camera) -> Optional[float]:
        s = odo.slip_summary(run.log.signals, _window(run))
        return s.get(field) if s else None
    return compute


def _interval(source, interval, field):
    def compute(run, camera) -> Optional[float]:
        r = odo.interval_test(run.log.signals, _window(run), intervals=[interval])
        if not r or not r['intervals']:
            return None
        return r['intervals'][0]['sources'].get(source, {}).get(field)
    return compute


def _drift(model, lo, hi):
    def compute(run, camera) -> Optional[float]:
        return odo.gap_drift_at(run.log.signals, model, lo, hi, _window(run))
    return compute


register('slip_time_pct', 'Wheel slip: share of time', '%', True, _slip('time_pct'),
         category=cat.CONTEXT, per_camera=False)
register('slip_events_per_min', 'Wheel slip events per minute', '/min', True, _slip('events_per_min'),
         category=cat.CONTEXT, per_camera=False)
for _src, _label in (('wheels', 'Wheels'), ('imu_from_filter', 'IMU (no wheels)'), ('hold', 'No odometry')):
    register(f'odo_{_src}_err_0_5s_cm', f'{_label}: error predicting vision 0.5 s ahead', 'cm', True,
             _interval(_src, 0.5, 'median_cm'), category=cat.QUALITY, per_camera=False)
register('odo_wheels_helped_0_5s_pct', 'Wheels beat doing nothing (0.5 s pairs)', '%', False,
         _interval('wheels', 0.5, 'helped_pct'), category=cat.QUALITY, per_camera=False)
register('odo_wheels_wrong_dir_0_5s_pct', 'Wheels pointed the wrong way (0.5 s pairs)', '%', True,
         _interval('wheels', 0.5, 'wrong_direction_pct'), category=cat.QUALITY, per_camera=False)
for _m in odo.MODELS:
    register(f'odo_drift_1s_{_m.lower()}_cm', f'{odo.MODEL_LABELS[_m]}: drift over a 1 s blackout', 'cm', True,
             _drift(_m, 0.75, 1.5), category=cat.QUALITY, per_camera=False)
