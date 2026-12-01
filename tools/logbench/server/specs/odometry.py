"""Builds a PlayerSpec for odometry: where each estimate put the robot, when the wheels slipped, and how far each
shadow estimator was off whenever vision came in.

Open it with ?spec=odometry in the player. Needs a log recorded with IMU_ODOMETRY_LOGGING on (OdometryMonitor);
an older log still shows the fused pose and the cameras, with a warning.

What to look for (docs/odometry/README.md has the long version):
  - Field: the fused pose (white), the wheels-only pose and each shadow. Shadows that leave the fused path while
    the cameras are still running are the interesting ones.
  - Slip: the three slip signals against their thresholds, and the slip flag. A slip should line up with a hard
    start, a hit or a push you can see on the field.
  - Innovation: per loop, how far each full shadow was from the vision that just arrived (largest this loop).
    Wheels and the IMU should stay low; vision-only rises with speed.
  - Gap drift: the starved copies, at the moment vision came back. The difference between models is the answer to
    "what carries the pose best when the cameras can't see".
"""
from vision_analyzer.constants import APRILTAG_POSITIONS, FIELD_LENGTH, FIELD_WIDTH, _cam_color

from core import odometry as odo
from core.signals import discover_cameras, find_signal, flatten_pose_signal
from core.severity import BANDS as SEVERITY
from model import Group, Panel, PlayerSpec, Track

NAME = 'odometry'
LABEL = 'Odometry'

COLORS = {
    'fused': '#f5f5f5',
    'wheel_only': '#8d99ae',
    'WHEELS': '#3987e5',
    'VISION_HOLD': '#e74c3c',
    'VISION_CV': '#e67e22',
    'VISION_IMU': '#2ecc71',
    'HYBRID': '#9b59b6',
}
SLIP_SIGNALS = [
    ('slip/accel', 'Accel residual', 'm/s²', 'Odometry/AccelResidual', '#e67e22'),
    ('slip/yaw', 'Yaw-rate residual / 10', 'deg/s ÷10', 'Odometry/YawRateResidualDegPerSec', '#3987e5'),
    ('slip/modules', 'Module residual ×10', 'm/s ×10', 'Odometry/ModuleResidualMps', '#9b59b6'),
]
SCALE = {'slip/yaw': 0.1, 'slip/modules': 10.0}


def _events_track(signals, model, gapped):
    """Per loop with corrections: the largest innovation that loop, cm."""
    out = []
    for t, arr in find_signal(signals, f'Odometry/Shadow/{"Gapped/" if gapped else ""}{model}/Events') or []:
        vals = [arr[i] for i in range(0, len(arr or []) - 2, 3) if arr[i + 2] <= odo.GOOD_SD]
        if vals:
            out.append((t, 100.0 * max(vals)))
    return out


def build(signals: dict, title: str = 'Odometry', log_path=None, log_root=None) -> tuple:
    data, tracks, groups, panels, layout, warnings = {}, [], [], [], [], []
    field_tracks = []

    def pose_track(tid, label, key, color, group, hidden=False):
        series = flatten_pose_signal(find_signal(signals, key) or [])
        if not series:
            return False
        if not any(g.id == group for g in groups):
            groups.append(Group(id=group, label=label, color=color))
        tracks.append(Track(id=tid, label=label, kind='pose2d', group=group, color=color, hidden=hidden))
        data[tid] = series
        field_tracks.append(tid)
        return True

    has_fused = pose_track('pose/fused', 'Fused (what the robot used)', 'Drivetrain/Pose', COLORS['fused'], 'fused')
    pose_track('pose/wheel_only', 'Wheels + gyro only', 'Odometry/WheelOnlyPose', COLORS['wheel_only'], 'wheel_only')
    has_shadow = False
    for m in odo.MODELS:
        has_shadow |= pose_track(f'pose/{m}', odo.MODEL_LABELS[m], f'Odometry/Shadow/{m}/Pose', COLORS[m], m,
                                 hidden=m == 'WHEELS')
    for cam in discover_cameras(signals):
        pose_track(f'pose/cam/{cam}', f'{cam} camera', f'Vision/{cam}/AcceptedPoses', _cam_color(cam), f'cam/{cam}',
                   hidden=True)

    # Slip
    slip_tracks = []
    for tid, label, unit, key, color in SLIP_SIGNALS:
        s = find_signal(signals, key)
        if s:
            k = SCALE.get(tid, 1.0)
            data[tid] = [(t, abs(v) * k) for t, v in s if v is not None and v == v]
            tracks.append(Track(id=tid, label=label, kind='scalar', group='slip', unit=unit, color=color))
            slip_tracks.append(tid)
    active = find_signal(signals, 'Odometry/Slip/Active')
    if active:
        data['slip/active'] = [(t, 5.0 if v else 0.0) for t, v in active]
        tracks.append(Track(id='slip/active', label='Slip detected (5 = yes)', kind='scalar', group='slip',
                            color='#e74c3c'))
        slip_tracks.append('slip/active')
    tilt = find_signal(signals, 'Odometry/TiltDeg')
    if tilt:
        data['slip/tilt'] = tilt
        tracks.append(Track(id='slip/tilt', label='Tilt', kind='scalar', group='slip', unit='deg', color='#f2c14e',
                            hidden=True))
        slip_tracks.append('slip/tilt')
    if slip_tracks:
        groups.append(Group(id='slip', label='Wheel slip', color='#e74c3c'))

    # Innovation and gap drift
    innov, drift = [], []
    for m in odo.MODELS:
        for gapped, bucket, prefix in ((False, innov, 'innov'), (True, drift, 'drift')):
            s = _events_track(signals, m, gapped)
            if s:
                tid = f'{prefix}/{m}'
                data[tid] = s
                tracks.append(Track(id=tid, label=odo.MODEL_LABELS[m], kind='scalar', group=m, unit='cm',
                                    color=COLORS[m]))
                bucket.append(tid)

    readout = []
    for key, tid, label in (('Odometry/Slip/Events', 'readout/slip_events', 'Slip events so far'),
                            ('Odometry/DrivePoseSource', 'readout/source', 'Shootout drives on')):
        s = find_signal(signals, key)
        if s:
            kind = 'string' if isinstance(s[0][1], str) else 'scalar'
            data[tid] = s
            tracks.append(Track(id=tid, label=label, kind=kind, group='slip'))
            if kind == 'scalar':
                readout.append(tid)

    panels.append(Panel(id='field', type='field', title='Where each estimate put the robot', tracks=field_tracks,
                        options={'trail_sec': 4.0, 'pose_tracks': field_tracks, 'tag_tracks': []}))
    if readout:
        panels.append(Panel(id='readout', type='readout', title='Counts', tracks=readout,
                            options={'reason_for': {}, 'legend': []}))
        layout.append(['field', 'readout'])
    else:
        layout.append(['field'])
    if slip_tracks:
        panels.append(Panel(id='slip', type='timeseries', title='Wheel slip signals (over ~4 = slipping)',
                            tracks=slip_tracks, options={}))
        layout.append(['slip'])
    if innov:
        panels.append(Panel(id='innov', type='timeseries',
                            title='How far each estimate was from each new vision reading (cm)',
                            tracks=innov, options={'unit': 'cm'}))
        layout.append(['innov'])
    if drift:
        panels.append(Panel(id='drift', type='timeseries',
                            title='Drift after a vision blackout, when vision came back (cm; blackout copies)',
                            tracks=drift, options={'unit': 'cm'}))
        layout.append(['drift'])

    if not has_fused:
        warnings.append('No Drivetrain/Pose in this log.')
    if not has_shadow:
        warnings.append('No Odometry/Shadow/* in this log: record with the IMU_ODOMETRY_LOGGING experiment switch on '
                        '(OdometryMonitor) to see the shadow estimators, slip and drift here.')

    lo = min((s[0][0] for s in data.values() if s), default=0.0)
    hi = max((s[-1][0] for s in data.values() if s), default=0.0)
    spec = PlayerSpec(title=title, t0=lo, t1=hi, groups=groups, tracks=tracks, panels=panels, layout=layout,
                      static={'field': {'length': FIELD_LENGTH, 'width': FIELD_WIDTH,
                                        'tags': {str(k): list(v) for k, v in APRILTAG_POSITIONS.items()}},
                              'severity': SEVERITY, 'staleness_sec': 1.0},
                      warnings=warnings)
    return spec, data
