"""core/odometry.py and specs/odometry.py on a synthetic log shaped like OdometryMonitor's output."""
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'server'))

import paths  # noqa: F401,E402  (puts vision_analyzer on sys.path)

from core import odometry as odo
from core import metrics as metrics_mod
import specs


def _synthetic(wheel_scale=1.05, seconds=20.0, slip_at=(5.0, 5.3)):
    """Robot drives +x at 1 m/s then -x, cameras perfect at 50 Hz, wheels read 5% long, IMU exact."""
    sig = {k: [] for k in ('RealOutputs/Odometry/Shadow/Vision', 'RealOutputs/Odometry/Shadow/WheelTrack',
                           'RealOutputs/Odometry/Shadow/WheelVelField', 'RealOutputs/Odometry/Shadow/ImuAccelField',
                           'RealOutputs/Odometry/Shadow/VISION_IMU/Velocity', 'RealOutputs/Odometry/Slip/Active',
                           'RealOutputs/Odometry/Slip/Reasons', 'RealOutputs/Odometry/Shadow/Gapped/WHEELS/Events',
                           'RealOutputs/Odometry/Shadow/WHEELS/Events', 'RealOutputs/Drivetrain/Pose')}
    t, x, wx = 0.0, 0.0, 0.0
    dt = 0.02
    while t < seconds:
        t += dt
        v = 1.0 if (t % 8) < 4 else -1.0
        x += v * dt
        wx += v * dt * wheel_scale
        sig['RealOutputs/Odometry/Shadow/Vision'].append((t, [t, x, 0.0, 0.05]))
        sig['RealOutputs/Odometry/Shadow/WheelTrack'].append((t, [wx, 0.0]))
        sig['RealOutputs/Odometry/Shadow/WheelVelField'].append((t, [v * wheel_scale, 0.0]))
        sig['RealOutputs/Odometry/Shadow/VISION_IMU/Velocity'].append((t, [v, 0.0]))
        sig['RealOutputs/Odometry/Shadow/ImuAccelField'].append((t, [0.0, 0.0]))
        sig['RealOutputs/Odometry/Slip/Active'].append((t, slip_at[0] <= t < slip_at[1]))
        sig['RealOutputs/Odometry/Slip/Reasons'].append((t, 1 if slip_at[0] <= t < slip_at[1] else 0))
        sig['RealOutputs/Odometry/Shadow/Gapped/WHEELS/Events'].append((t, [0.05 * 1.0, 1.0, 0.05]))
        sig['RealOutputs/Odometry/Shadow/WHEELS/Events'].append((t, [0.002, 0.02, 0.05]))
        sig['RealOutputs/Drivetrain/Pose'].append((t, [{'x': x, 'y': 0.0, 'rot': 0.0}]))
    return sig


def test_interval_test_measures_wheel_scale_error():
    r = odo.interval_test(_synthetic())
    half = next(i for i in r['intervals'] if i['interval_s'] == 0.5)
    s = half['sources']
    # 0.5 m driven per pair; hold is off by 50 cm, wheels by 5% of it, the IMU from the true velocity by ~0.
    assert abs(s['hold']['median_cm'] - 50) < 4
    assert abs(s['wheels']['median_cm'] - 2.5) < 0.6
    assert s['imu_from_filter']['median_cm'] < 0.5
    assert s['wheels']['helped_pct'] > 95
    assert s['wheels']['wrong_direction_pct'] == 0


def test_slip_summary_and_gap_drift():
    sig = _synthetic()
    s = odo.slip_summary(sig)
    assert s['events'] == 1
    assert abs(s['time_pct'] - 1.5) < 0.3
    assert s['loops_by_reason']['accel'] > 10
    g = odo.gap_drift(sig)
    assert g['WHEELS']['gaps'][0]['gap_s'] == [0.75, 1.5]
    assert g['WHEELS']['gaps'][0]['median_cm'] == 5.0


def test_spec_builds_and_metrics_are_registered():
    spec, data = specs.get('odometry').build(_synthetic())
    assert 'pose/fused' in data and 'slip/active' in data and 'drift/WHEELS' in data
    assert any('No Odometry/Shadow' in w for w in spec.warnings)   # no shadow poses in this synthetic log
    for mid in ('slip_time_pct', 'odo_wheels_err_0_5s_cm', 'odo_drift_1s_vision_imu_cm'):
        assert mid in metrics_mod.METRICS


def test_old_log_degrades_quietly():
    assert odo.analyze({}) == {'interval_test': None, 'gap_drift': None, 'slip': None}
