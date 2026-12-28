"""FastAPI host for logbench: browse logs on disk, serve their specs, serve the
built front end.

    python -m server.main --logs ../../logs
    python server/main.py --logs ../../logs --port 8765

Parsing a large .wpilog takes a few seconds, so specs are cached by (path, mtime, spec
name) -- reopening a log you already looked at is instant, and editing the robot code and
re-recording invalidates the entry on its own.

This server is only one of three ways to run the player; the standalone export and the
Streamlit tab need nothing from this file (see export.py).
"""
import argparse
import collections
import dataclasses
import inspect
import io
import json
import logging
import pathlib
import re
import subprocess
import sys
import threading
import time
import zipfile
from typing import List, Optional

import paths  # noqa: F401  (side effect: sys.path bridges)

import bundles
import bundle_pairing
import vision_coverage
import nt_clients
import match_bundle
import app_logging
import compare_export
import battery
import battery_export as insight_export
import can_bus
import can_codes
import live_nt
import pairing
import pi_discovery
import connections
import remote_config
import remote_fetch
from remote_jobs import RemoteJobs
import specs
from cli import DEFAULT_METRICS
from core import categories
from core.compare import WindowSelector, compare, make_run
from core.composites import COMPOSITES
from core.log import Log
from core.metrics import METRICS
from core import signals as sig
from core import throughput
from core.runs import Run
from core.severity import BANDS as SEVERITY_BANDS
from health import config as health_config
from health import engine as health_engine
from encode import spec_to_dict

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vision_analyzer.parser import parse_wpilog

_HERE = pathlib.Path(__file__).resolve().parent
_DIST = _HERE.parent / 'web' / 'dist'
_BUNDLE = _HERE / 'assets' / 'player.singlefile.html'

app = FastAPI(title='Logbench')
# The spec payload is mostly repeated small integers (see encode.py) and compresses
# roughly 4:1 -- a 26-minute log goes from 3.8 MB to 0.83 MB.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# Set by main(); a module-level default keeps `uvicorn server.main:app` usable.
LOG_ROOT: pathlib.Path = pathlib.Path.cwd()

def _order_notice(stats: Optional[dict]) -> Optional[dict]:
    """For a log with records out of time order (plain WPILib FRC_*.wpilog): how many. None when the log is
    in order. logbench reads each signal separately, so nothing here is affected; the notice only tells the
    user the WPILog Janitor can clean the log up (a time-ordered copy, which it needs before trimming)."""
    if not stats or not stats.get('n_late'):
        return None
    return {
        'n_late': stats['n_late'],
        'late_pct': 100.0 * stats['n_late'] / max(1, stats.get('n_records', 0)),
        'max_late_ms': 1000.0 * stats.get('max_late_s', 0.0),
    }

_spec_cache: dict = {}

# Comparing two logs needs both parsed at once, unlike the single-log replay workflow
# _spec_cache is sized for -- an LRU keeps a handful of recently-opened logs around so
# switching which pair you're comparing doesn't re-parse one you already had loaded.
_LOG_CACHE_SIZE = 4
_log_cache: 'collections.OrderedDict[tuple, Log]' = collections.OrderedDict()
remote_jobs = RemoteJobs()
log = logging.getLogger('logbench.server')


@app.on_event('startup')
def _configure_app_logging() -> None:
    app_logging.configure()


@app.middleware('http')
async def _log_requests(request: Request, call_next):
    request_id = request.headers.get('X-Request-ID', '') or __import__('uuid').uuid4().hex[:8]
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        log.exception('%s %s request=%s failed after %.3fs', request.method, request.url.path,
                      request_id, time.monotonic() - started)
        raise
    response.headers['X-Request-ID'] = request_id
    log.info('%s %s request=%s status=%d duration=%.3fs', request.method, request.url.path,
             request_id, response.status_code, time.monotonic() - started)
    return response


def _load_log(path: pathlib.Path) -> Log:
    key = (str(path), path.stat().st_mtime)
    if key in _log_cache:
        _log_cache.move_to_end(key)
        return _log_cache[key]
    log = Log.load(str(path))
    _log_cache[key] = log
    if len(_log_cache) > _LOG_CACHE_SIZE:
        _log_cache.popitem(last=False)
    return log


def _resolve(rel: str) -> pathlib.Path:
    """Resolve a client-supplied path against LOG_ROOT, refusing anything that escapes
    it. The tool is meant for a laptop on a robot bench, but path traversal is cheap to
    close and there is no reason to leave it open."""
    p = (LOG_ROOT / rel).resolve()
    try:
        p.relative_to(LOG_ROOT.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail='path outside the log directory')
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail='no such log: %s' % rel)
    return p


@app.get('/api/logs')
def list_logs() -> dict:
    root = LOG_ROOT.resolve()
    out = []
    for p in sorted(root.rglob('*.wpilog')):
        if '.bundles' in p.relative_to(root).parts:
            continue  # prepared downloads are job artifacts, not additional input logs
        stat = p.stat()
        rel = p.relative_to(root)
        out.append({
            'path': rel.as_posix(),
            'name': p.name,
            'size': stat.st_size,
            'mtime': stat.st_mtime,
            'folder': rel.parent.as_posix() if rel.parent.parts else '',
            # Cheap directory listing only (no parsing): cameras that have a recorded .vision session.
            'vision_cameras': sorted(c or '(unnamed)' for c, sessions in bundles.list_vision_sessions(p).items() if sessions),
        })
    return {'root': str(root), 'logs': out, 'specs': specs.listing()}


# ── Changing the log root at runtime ───────────────────────────────────────────────
# The pages that list logs have a "Change folder" button. The server runs on the same
# laptop as the browser, so the native folder dialog is opened *here* -- a browser can
# only hand back the files inside a folder, never its path, and every other endpoint
# needs a path. The dialog runs in a child Python so tkinter gets its own main thread
# (FastAPI runs sync endpoints on a worker thread, which Tk dislikes).

_PICK_FOLDER_SCRIPT = r'''
import sys
import tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes('-topmost', True)
path = filedialog.askdirectory(parent=root, initialdir=sys.argv[1], mustexist=True,
                               title='Choose a folder to search for .wpilog files')
root.destroy()
sys.stdout.write(path or '')
'''

_pick_lock = threading.Lock()
_vision_static: Optional[StaticFiles] = None


class LogRootRequest(BaseModel):
    path: str


def _set_log_root(path: pathlib.Path) -> pathlib.Path:
    global LOG_ROOT
    new_root = path.expanduser().resolve()
    if not new_root.is_dir():
        raise HTTPException(status_code=400, detail='not a directory: %s' % new_root)
    LOG_ROOT = new_root
    _spec_cache.clear()
    _log_cache.clear()
    if _vision_static is not None:
        _vision_static.directory = str(new_root)
        _vision_static.all_directories = _vision_static.get_directories(str(new_root), None)
    log.info('log root changed to %s', new_root)
    return new_root


@app.post('/api/log-root')
def set_log_root(body: LogRootRequest) -> dict:
    return {'root': str(_set_log_root(pathlib.Path(body.path))), 'cancelled': False}


@app.post('/api/log-root/pick')
def pick_log_root() -> dict:
    """Opens the OS folder picker on this machine and, unless it was cancelled, makes
    the chosen folder the new log root. Blocks until the dialog closes."""
    if not _pick_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail='a folder dialog is already open')
    try:
        try:
            done = subprocess.run([sys.executable, '-c', _PICK_FOLDER_SCRIPT, str(LOG_ROOT)],
                                  capture_output=True, text=True)
        except OSError as exc:
            raise HTTPException(status_code=501, detail='could not open a folder dialog: %s' % exc)
        if done.returncode != 0:
            raise HTTPException(status_code=501, detail='could not open a folder dialog '
                                '(is tkinter installed?): %s' % done.stderr.strip()[-500:])
        chosen = done.stdout.strip()
        if not chosen:
            return {'root': str(LOG_ROOT), 'cancelled': True}
        return {'root': str(_set_log_root(pathlib.Path(chosen))), 'cancelled': False}
    finally:
        _pick_lock.release()


@app.get('/api/log-info')
def log_info(log: str = Query(..., description='log path relative to the log root')) -> dict:
    """Bounds, cameras, and DS-mode spans for one log -- what the compare page's window
    picker needs to render a mode dropdown with real numbers and sane manual-slice
    defaults, without shipping the whole parsed log to do it."""
    path = _resolve(log)
    parsed = _load_log(path)
    t0, t1 = parsed.bounds()
    return {
        'path': log,
        'bounds': [t0, t1],
        'duration': t1 - t0,
        'cameras': parsed.cameras(),
        'mode_spans': [
            {'lo': lo, 'hi': hi, 'mode': mode} for lo, hi, mode in parsed.mode_spans()
        ],
        'order': _order_notice(parsed.order_stats),
    }


def _last_value(parsed, name, empty=(None, '', 0)):
    """Latest non-empty value of a DriverStation signal, or None. Event and match fields start out blank
    and fill in once the robot connects to FMS, so the first sample is not the interesting one."""
    series = sig.find_signal(parsed.signals, name) or []
    for _, value in reversed(series):
        if value not in empty:
            return value
    return None


_MATCH_TYPES = {1: 'Practice', 2: 'Qualification', 3: 'Elimination'}


@app.get('/api/log-details')
def log_details(log: str = Query(..., description='log path relative to the log root')) -> dict:
    """What the log browser shows when asked to inspect a log: log-info plus the match identity the
    driver station recorded and how long the robot was enabled. Parses the log (cached like the rest)."""
    info = log_info(log)
    parsed = _load_log(_resolve(log))
    seconds = {'auto': 0.0, 'teleop': 0.0}
    for span in info['mode_spans']:
        if span['mode'] in seconds:
            seconds[span['mode']] += span['hi'] - span['lo']
    match_type = _last_value(parsed, 'DriverStation/MatchType')
    return {
        **info,
        'event': _last_value(parsed, 'DriverStation/EventName'),
        'match_type': _MATCH_TYPES.get(match_type) if isinstance(match_type, int) else None,
        'match_number': _last_value(parsed, 'DriverStation/MatchNumber'),
        'fms': bool(_last_value(parsed, 'DriverStation/FMSAttached', empty=(None, False))),
        'auto_sec': seconds['auto'],
        'teleop_sec': seconds['teleop'],
    }


@app.get('/api/metric-catalog')
def metric_catalog() -> dict:
    """Every registered Metric and Composite, so the compare page's metric picker never
    has to hardcode an id list that can drift from core/metrics.py and core/composites.py."""
    desc = compare_export.DESCRIPTIONS
    return {
        'defaults': DEFAULT_METRICS,
        'severity': SEVERITY_BANDS,
        # The category definitions (question, what a low reading means, whether it is scored),
        # so the page lays out and explains categories from the server's own words.
        'categories': categories.describe(),
        'metrics': (
            [{'id': m.id, 'label': m.label, 'unit': m.unit, 'lowerIsBetter': m.lower_is_better,
              'kind': 'metric', 'category': m.category, 'perCamera': m.per_camera,
              'description': desc.get(m.id, '')} for m in METRICS.values()]
            + [{'id': c.id, 'label': c.label, 'unit': '%', 'lowerIsBetter': c.lower_is_better,
                'kind': 'composite', 'category': c.category, 'perCamera': True,
                'description': desc.get(c.id, '')} for c in COMPOSITES.values()]
        ),
    }


@app.get('/api/vision-insights')
def vision_insights(log: str = Query(...), mode: str = Query('whole'),
                    window: Optional[str] = Query(None), rolling_sec: float = Query(1.0),
                    tracking_gap_sec: float = Query(throughput.DEFAULT_TRACKING_GAP_SEC)) -> dict:
    try:
        loaded = _load_log(_resolve(log))
        selector = WindowSelector(manual=_parse_manual_window(window)) if window else WindowSelector(mode=mode)
        result = throughput.analyze(make_run(loaded, selector), rolling_sec, tracking_gap_sec)
        result['order'] = _order_notice(loaded.order_stats)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get('/api/battery')
def battery_analysis(log: str = Query(...), window: Optional[str] = Query(None),
                     low_voltage: float = Query(8.0)) -> dict:
    try:
        loaded = _load_log(_resolve(log))
        result = battery.analyze(loaded, _parse_manual_window(window), low_voltage)
        result['source_log'] = log
        result['order'] = _order_notice(loaded.order_stats)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get('/api/battery/export')
def battery_export(log: str = Query(...), window: Optional[str] = Query(None),
                   low_voltage: float = Query(8.0), format: str = Query('html', pattern='^(html|json)$'),
                   log_b: Optional[str] = Query(None), window_b: Optional[str] = Query(None),
                   low_voltage_b: float = Query(8.0)):
    report = battery_analysis(log, window, low_voltage)
    if log_b:
        report = insight_export.comparison(report, battery_analysis(log_b, window_b, low_voltage_b))
        body = insight_export.dumps(report) if format == 'json' else insight_export.render_html(report)
    else:                     # the insights and their evidence -- never the page's timeline
        body = insight_export.dumps(insight_export.export_json(report)) if format == 'json' else insight_export.render_html(report)
    return Response(body, media_type='application/json' if format == 'json' else 'text/html',
                    headers={'Content-Disposition': f'attachment; filename="battery-insights.{format}"'})


def _parse_manual_window(raw: Optional[str]) -> Optional[tuple]:
    """'lo,hi' (seconds relative to the log's own start) -> (lo, hi), or None."""
    if not raw:
        return None
    try:
        lo_s, hi_s = raw.split(',')
        return float(lo_s), float(hi_s)
    except ValueError:
        raise HTTPException(status_code=400, detail='window must be "lo,hi" in seconds, got %r' % raw)


def _run_comparison(log_a, log_b, mode, window_a, window_b, metric, camera):
    """The one place a comparison is computed, shared by /api/compare and its export so
    a downloaded report can never disagree with what the page just showed."""
    path_a = _resolve(log_a)
    path_b = _resolve(log_b)
    log_obj_a = _load_log(path_a)
    log_obj_b = _load_log(path_b)

    sel_a = WindowSelector(manual=_parse_manual_window(window_a)) if window_a else WindowSelector(mode=mode)
    sel_b = WindowSelector(manual=_parse_manual_window(window_b)) if window_b else WindowSelector(mode=mode)
    try:
        run_a = make_run(log_obj_a, sel_a, label=log_a)
        run_b = make_run(log_obj_b, sel_b, label=log_b)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    cameras = camera or sorted(set(log_obj_a.cameras()) | set(log_obj_b.cameras()))
    metric_ids = metric or DEFAULT_METRICS
    unknown = [m for m in metric_ids if m not in METRICS and m not in COMPOSITES]
    if unknown:
        raise HTTPException(status_code=400, detail='unknown metric id(s): %s' % ', '.join(unknown))
    deltas = compare(run_a, run_b, metric_ids, cameras)
    return run_a, run_b, cameras, metric_ids, deltas


@app.get('/api/compare')
def compare_logs(
    log_a: str = Query(...),
    log_b: str = Query(...),
    mode: str = Query('whole', description="DS-mode span to select in each log when no manual window is given"),
    window_a: Optional[str] = Query(None, description='manual "lo,hi" seconds for log A; overrides mode for A only'),
    window_b: Optional[str] = Query(None, description='manual "lo,hi" seconds for log B; overrides mode for B only'),
    metric: Optional[List[str]] = Query(None, description='repeatable; default: a standard set'),
    camera: Optional[List[str]] = Query(None, description='repeatable; default: every camera in either log'),
) -> dict:
    run_a, run_b, cameras, _, deltas = _run_comparison(
        log_a, log_b, mode, window_a, window_b, metric, camera)
    return {
        'a': {'log': log_a, 'window': dataclasses.asdict(run_a.window)},
        'b': {'log': log_b, 'window': dataclasses.asdict(run_b.window)},
        'cameras': cameras,
        'deltas': [dataclasses.asdict(d) for d in deltas],
    }


@app.get('/api/compare/export')
def export_comparison(
    log_a: str = Query(...),
    log_b: str = Query(...),
    format: str = Query('html', pattern='^(html|json)$',
                        description='html for people, json for LLMs (see compare_export.py)'),
    mode: str = Query('whole'),
    window_a: Optional[str] = Query(None),
    window_b: Optional[str] = Query(None),
    metric: Optional[List[str]] = Query(None),
    camera: Optional[List[str]] = Query(None),
) -> Response:
    """Same parameters as /api/compare, returned as a downloadable file."""
    run_a, run_b, cameras, metric_ids, deltas = _run_comparison(
        log_a, log_b, mode, window_a, window_b, metric, camera)
    report = compare_export.build_report(
        run_a, run_b, deltas, cameras, metric_ids,
        mode=mode, manual_a=bool(window_a), manual_b=bool(window_b))

    stem_a = pathlib.PurePosixPath(log_a.replace('\\', '/')).stem
    stem_b = pathlib.PurePosixPath(log_b.replace('\\', '/')).stem
    filename = re.sub(r'[^A-Za-z0-9._-]+', '_', 'compare-%s-vs-%s.%s' % (stem_a, stem_b, format))
    if format == 'json':
        body, media = compare_export.render_json(report), 'application/json'
    else:
        body, media = compare_export.render_html(report), 'text/html'
    return Response(body, media_type=media,
                    headers={'Content-Disposition': 'attachment; filename="%s"' % filename})


@app.post('/api/live/connect')
def live_connect(
    server: str = Query(..., description='team number or IP/hostname of the NT4 server'),
    root_table: str = Query(live_nt.DEFAULT_ROOT_TABLE),
) -> dict:
    """Connects (or reconnects, if settings changed) the process-wide NT4 client the Pit
    Check page polls. There is exactly one live connection at a time -- this tool runs on
    a laptop on a bench next to one robot, not a fleet."""
    try:
        _want_health_signals(_health_specs()[0])
        live_nt.connect(server, root_table)
    except ModuleNotFoundError as exc:
        raise HTTPException(status_code=501, detail=(
            'ntcore is not installed in this environment (%s). Install pyntcore/robotpy '
            'to use the live Pit Check page -- log replay and Compare do not need it.' % exc
        ))
    return {'connected': live_nt.is_connected()}


@app.get('/api/live/snapshot')
def live_snapshot() -> dict:
    """The Pit Check page polls this a few times a second (see live_nt.read()'s
    docstring) -- simple HTTP polling rather than a WebSocket, matching the
    st.fragment(run_every=...) polling the camera-calibration tab this replaces already
    used, and easy to test with a plain fetch()."""
    return live_nt.read()


@app.post('/api/live/disconnect')
def live_disconnect() -> dict:
    live_nt.disconnect()
    return {'connected': False}


# -- Health Check ------------------------------------------------------------------------------
# One configuration file (health_checks.toml, re-read when it changes) drives both a live robot
# and a finished log; see health/engine.py.

HEALTH_CONFIG_PATH = pathlib.Path(__file__).resolve().parent / 'health_checks.toml'
_health_latch = health_engine.Latch()


def _health_specs():
    specs_, errors = health_config.load(HEALTH_CONFIG_PATH)
    return specs_, errors


def _want_health_signals(specs_) -> None:
    """Tell the live client which topics' values the checks read, so it never subscribes to all."""
    live_nt.set_health_signals([s.signal for s in specs_] + [p for s in specs_ for _n, p in s.lookup]
                               + list(can_bus.SIGNALS))


@app.get('/api/health/config')
def health_config_info() -> dict:
    specs_, errors = _health_specs()
    return {'path': str(HEALTH_CONFIG_PATH), 'checks': len(specs_), 'errors': errors,
            'sections': sorted({s.section for s in specs_})}


@app.get('/api/health/log')
def health_for_log(path: str = Query(..., description='log path relative to the log root')) -> dict:
    """The health report for a finished log: every configured check over the log's own samples."""
    p = _resolve(path)
    log_ = _load_log(p)
    specs_, errors = _health_specs()
    source = health_engine.LogSource(log_.signals, log_.mode_spans())
    lo, hi = log_.bounds()
    # Rows that need the bundle's files, not just the log: how much of the match each Pi camera saw.
    coverage_rows = vision_coverage.for_log(p, log_.mode_spans(), lo, log_.cameras())
    coverage_rows += nt_clients.for_log(log_.signals, log_.mode_spans(), lo)
    report = health_engine.evaluate(specs_, source, extra_rows=coverage_rows)
    report['pose_filters'] = throughput.pose_filters(Run.whole(log_))
    report['config_errors'] = errors
    report['meta'] = {
        'log': path, 'duration': hi - lo,
        'modes': [{'mode': m, 'start': a, 'end': b} for a, b, m in log_.mode_spans()],
    }
    return report


@app.get('/api/health/live')
def health_live() -> dict:
    """The health report for the live robot (connect first with /api/live/connect). Each row also
    carries `worst` (and `peak` for numbers) since the last reset, so a red that came and went while
    the robot was enabled is still visible."""
    specs_, errors = _health_specs()
    if not live_nt.is_connected():
        return {'connected': False, 'config_errors': errors}
    _want_health_signals(specs_)
    data = live_nt.health_snapshot()
    report = health_engine.evaluate(specs_, health_engine.SnapshotSource(data), latch=_health_latch)
    enabled = data.get('DriverStation/Enabled', (None, None))[0]
    auto = data.get('DriverStation/Autonomous', (None, None))[0]
    report['connected'] = True
    report['config_errors'] = errors
    report['meta'] = {
        'topics': len(data),
        'robot': None if enabled is None else ('disabled' if not enabled else ('auto' if auto else 'teleop')),
    }
    return report


@app.post('/api/health/live/reset')
def health_live_reset() -> dict:
    _health_latch.reset()
    return {'reset': True}


# -- CAN Bus -------------------------------------------------------------------------------------
# Live only: which CAN devices are talking and where a wire is probably open (can_bus.py).

CAN_WIRING_PATH = pathlib.Path(__file__).resolve().parent / 'can_wiring.toml'
_can_history = can_bus.History()
_can_ignored: dict = {}


@app.get('/api/can/live')
def can_live() -> dict:
    wiring, errors = can_bus.load_wiring(CAN_WIRING_PATH)
    if not live_nt.is_connected():
        return {'connected': False, 'monitoring': None, 'buses': [], 'pdh': None, 'config_errors': errors}
    _want_health_signals(_health_specs()[0])
    snapshot = live_nt.health_snapshot()
    buses = can_bus.view(snapshot, wiring, _can_history, _can_ignored)
    return {'connected': True, 'monitoring': live_nt.switch_state(can_bus.SWITCH), 'buses': buses,
            'pdh': can_codes.pdh(snapshot), 'config_errors': errors}


@app.post('/api/can/monitoring')
def can_monitoring(on: bool = Query(...)) -> dict:
    """Turn the robot's CAN monitor on or off. It goes back to off when the robot code restarts."""
    if not live_nt.set_switch(can_bus.SWITCH, on):
        raise HTTPException(status_code=409, detail=(
            'The robot code has no %s switch, or the robot is not connected. Deploy a build that has '
            'CanHealth.java.' % can_bus.SWITCH))
    if on:
        _can_history.reset()
    return {'on': on}


@app.post('/api/can/reset')
def can_reset() -> dict:
    _can_history.reset()
    return {'reset': True}


@app.post('/api/can/ignore')
def can_ignore(bus: str = Query(...), id: int = Query(...), ignored: bool = Query(...)) -> dict:
    """Leave a device that isn't on the robot out of the verdict, until LogBench restarts."""
    current = _can_ignored.get(bus, frozenset())
    _can_ignored[bus] = current | {id} if ignored else current - {id}
    return {'ignored': sorted(_can_ignored[bus])}


@app.get('/api/spec')
def get_spec(
    log: str = Query(..., description='log path relative to the log root'),
    spec: str = Query(specs.DEFAULT),
) -> JSONResponse:
    path = _resolve(log)
    key = (str(path), path.stat().st_mtime, spec)
    if key not in _spec_cache:
        try:
            builder = specs.get(spec)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        order_stats: dict = {}
        signals = parse_wpilog(str(path), order_stats)
        build_kwargs = {'title': path.name}
        # Not every builder knows about vision bundles (only camera_health does) --
        # only pass log_path/log_root through to ones that declare them, so this stays
        # generic as more specs/*.py builders are added.
        build_params = inspect.signature(builder.build).parameters
        if 'log_path' in build_params:
            build_kwargs['log_path'] = path
        if 'log_root' in build_params:
            build_kwargs['log_root'] = LOG_ROOT
        player_spec, data = builder.build(signals, **build_kwargs)
        # Cache one log at a time: these are megabytes each, and the workflow is
        # "look at one log closely", not "flip between twenty".
        _spec_cache.clear()
        _spec_cache[key] = spec_to_dict(player_spec, data)
        _spec_cache[key]['order'] = _order_notice(order_stats)
    return JSONResponse(_spec_cache[key])


@app.get('/api/export')
def export(log: str = Query(...), spec: str = Query(specs.DEFAULT)) -> HTMLResponse:
    """The standalone single-file player for this log, as a download."""
    from export import render_single_file

    path = _resolve(log)
    payload = get_spec(log=log, spec=spec).body
    html = render_single_file(json.loads(payload))
    return HTMLResponse(
        html,
        headers={'Content-Disposition': 'attachment; filename="replay-%s.html"' % path.stem},
    )


# ── Remote fetch (RIO + Pi over SFTP) ───────────────────────────────────────────────
# Every endpoint below is guarded by "no remote_config.json found" -- see
# remote_config.py. Absence isn't an error: a laptop that only browses locally-copied
# logs never needs this file, so /api/remote/sessions reports {'configured': False}
# instead of a 4xx/5xx, and the Fetch Bundle tab shows a setup message for that case
# while every other tab is unaffected.

class ConnectionScanRequest(BaseModel):
    target: str = ''


@app.post('/api/connections/scan/jobs', status_code=202)
def start_connection_scan(body: ConnectionScanRequest) -> dict:
    try:
        connections.manual_targets(body.target)
        cfg = remote_config.load_remote_config()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def work(job_id):
        return connections.scan_connections(
            cfg, body.target, cancelled=lambda: remote_jobs.cancelled(job_id),
            phase=lambda text: remote_jobs.set_phase(job_id, text))

    return {'job_id': remote_jobs.start('connection-scan', work)}


class PiSessionRef(BaseModel):
    camera: str
    name: str
    # Which configured Orange Pi holds this session. Optional so a request that predates
    # multi-Pi support still works when the config has exactly one Pi.
    pi: str = ''


class BundleRequest(BaseModel):
    rio_log: str
    pi_sessions: List[PiSessionRef] = []
    # Manual pins the exact list, including an empty list for a log-only job.
    # Automatic jobs can add or remove sessions after reading the boot clock.
    manual: bool = False
    prepare_download: bool = False
    include_battery: bool = False


def _iso(d) -> Optional[str]:
    return d.isoformat() if d is not None else None


def _pi_for(cfg, ref: PiSessionRef):
    """The Pi a session was listed from. Uses the Pis resolved when the page listed them
    (discovered plus hand-listed), so a download goes where the listing found it."""
    resolution = pi_discovery.resolve_pis(cfg, refresh=False)
    try:
        return remote_config.pick_pi(resolution.pis, ref.pi, cfg.source_path.name)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc.args[0]))


def _list_all_pi_sessions(pis) -> tuple[list[dict], list[str]]:
    """Sessions from every given Pi, each tagged with the Pi's name, plus a note for each
    Pi that could not be listed. Listed in parallel. One unreachable board must not hide
    the others' recordings (or the RIO logs), but it must not vanish silently either -- a
    missing camera looks exactly like one that never recorded -- so it gets a note naming
    the board, its host and the error."""
    from concurrent.futures import ThreadPoolExecutor
    if not pis:
        return [], []
    out: list[dict] = []
    notes: list[str] = []
    with ThreadPoolExecutor(max_workers=len(pis)) as executor:
        futures = [(pi, executor.submit(remote_fetch.list_pi_sessions, pi)) for pi in pis]
        for pi, future in futures:
            try:
                sessions = future.result()
            except remote_fetch.RemoteFetchError as exc:
                log.warning('could not list Pi %s: %s', pi.name or pi.host, exc)
                notes.append('Orange Pi "%s" (%s) was found but its recordings could not be '
                             'listed, so its camera is missing below: %s'
                             % (pi.name or pi.host, pi.host, exc))
                continue
            if not sessions:
                notes.append('Orange Pi "%s" (%s) has no recording sessions under %s.'
                             % (pi.name or pi.host, pi.host, pi.path))
            for session in sessions:
                out.append({**session, 'pi': pi.name})
    out.sort(key=lambda s: s['name'], reverse=True)
    return out, notes


def _discover_and_list_pi_sessions(cfg) -> tuple[list[dict], list[str]]:
    """Resolve which Pis exist (remote_config.json + NetworkTables + network scan), then
    list their sessions. Returns (sessions, notes-for-the-UI)."""
    resolution = pi_discovery.resolve_pis(cfg, refresh=True)
    sessions, list_notes = _list_all_pi_sessions(resolution.pis)
    return sessions, list(resolution.notes) + list_notes


def _remote_sessions_result(cfg, rio_raw: list[dict], pi_raw: list[dict], pi_notes=()) -> dict:
    """Build the stable wire shape shared by the legacy and tracked list endpoints."""
    rio_infos = [pairing.RioLogInfo(name=r['name'], wall_clock=r['wall_clock']) for r in rio_raw]
    pi_infos = [pairing.PiSessionInfo(camera=s['camera'], name=s['name'], wall_clock=s['wall_clock'],
                                      pi=s['pi'], epoch=s.get('epoch'), t_first=s.get('t_first'),
                                      t_last=s.get('t_last'))
                for s in pi_raw]
    suggestions = pairing.suggest_pairings(rio_infos, pi_infos)

    root = LOG_ROOT.resolve()
    rio_out = [{
        'name': r['name'], 'size': r['size'], 'mtime': r['mtime'],
        'wall_clock': _iso(r['wall_clock']),
        'status': bundles.local_status(root / r['name']),
    } for r in rio_raw]
    pi_out = [{'camera': s['camera'], 'name': s['name'], 'pi': s['pi'],
               'wall_clock': _iso(s['wall_clock']), 'epoch': _iso(s.get('epoch'))}
              for s in pi_raw]
    pairings_out = [{
        'rio_log': p.rio_log,
        'pi_sessions': [{'camera': s.camera, 'name': s.name, 'pi': s.pi} for s in p.pi_sessions],
        'confidence': p.confidence,
        'reason': p.reason,
        'method': p.method,
    } for p in suggestions]
    return {'configured': True, 'rio_logs': rio_out, 'pi_sessions': pi_out, 'pairings': pairings_out,
            'pi_notes': list(pi_notes)}


def _job_or_404(job_id: str) -> dict:
    snapshot = remote_jobs.snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail='remote job not found or has expired')
    return snapshot


def _refine_sessions(cfg, local_log: pathlib.Path, requested: List[PiSessionRef],
                     job_id: str) -> tuple[list[PiSessionRef], str]:
    """The automatic pick, redone from the downloaded log's own boot clock (bundle_pairing.refine).
    Anything that stops that (no clock in the log, a Pi that cannot be listed) keeps the suggestion."""
    remote_jobs.set_phase(job_id, "Matching Orange Pi sessions to this log's boot")
    try:
        resolution = pi_discovery.resolve_pis(cfg, refresh=False)
        pi_raw, _notes = _list_all_pi_sessions(resolution.pis)
        refined = bundle_pairing.refine(local_log, [{'camera': r.camera, 'name': r.name, 'pi': r.pi} for r in requested], pi_raw)
    except Exception as exc:  # noqa: BLE001 -- the file-name pick is still a usable answer
        log.warning('could not refine Pi sessions by boot clock: %s', exc)
        return requested, 'kept the file-name suggestion (boot-clock match failed: %s)' % exc
    log.info('bundle %s: %s', local_log.name, refined.note)
    return [PiSessionRef(camera=s['camera'], name=s['name'], pi=s['pi']) for s in refined.sessions], refined.note


@app.post('/api/remote/sessions/jobs', status_code=202)
def start_remote_sessions_job(rio_only: bool = False) -> dict:
    """Start remote metadata discovery; polling exposes real connection/list phases."""
    cfg = remote_config.load_remote_config()
    if cfg is None:
        return {'configured': False}

    def work(job_id: str) -> dict:
        from concurrent.futures import ThreadPoolExecutor
        if rio_only:
            remote_jobs.set_phase(job_id, 'Reading roboRIO log directory')
            return _remote_sessions_result(cfg, remote_fetch.list_rio_logs(cfg.rio), [])
        remote_jobs.set_phase(job_id, 'Connecting to roboRIO and finding Orange Pis')
        # These independent hosts are intentionally listed in parallel.  On a weak
        # robot network this removes the avoidable serial wait from page load.
        with ThreadPoolExecutor(max_workers=2) as executor:
            rio_future = executor.submit(remote_fetch.list_rio_logs, cfg.rio)
            pi_future = executor.submit(_discover_and_list_pi_sessions, cfg)
            remote_jobs.set_phase(job_id, 'Reading remote log and vision directories')
            rio_raw = rio_future.result()
            pi_raw, pi_notes = pi_future.result()
        if remote_jobs.cancelled(job_id):
            raise RuntimeError('cancelled by user')
        remote_jobs.set_phase(job_id, 'Matching logs and sessions')
        result = _remote_sessions_result(cfg, rio_raw, pi_raw, pi_notes)
        log.info('remote session job %s found %d RIO logs and %d Pi sessions', job_id,
                 len(rio_raw), len(pi_raw))
        return result

    job_id = remote_jobs.start('list-sessions', work)
    return {'configured': True, 'job_id': job_id}


@app.get('/api/remote/jobs/{job_id}')
def remote_job_status(job_id: str) -> dict:
    return _job_or_404(job_id)


@app.delete('/api/remote/jobs/{job_id}', status_code=202)
def cancel_remote_job(job_id: str) -> dict:
    _job_or_404(job_id)
    return {'cancelled': remote_jobs.cancel(job_id)}


@app.post('/api/remote/bundle/jobs', status_code=202)
def start_remote_bundle_job(body: BundleRequest) -> dict:
    """Start a bundled download and expose byte/file/throughput progress by polling."""
    cfg = remote_config.load_remote_config()
    if cfg is None:
        raise HTTPException(status_code=400, detail='no remote_config.json configured -- see remote_config.json.example')

    def work(job_id: str) -> dict:
        remote_jobs.set_phase(job_id, 'Inspecting selected remote files')
        rio_size = remote_fetch.rio_log_size(cfg.rio, body.rio_log)

        def pi_inventory(refs: list[PiSessionRef]):
            listed, inv = [], []
            for ref in refs:
                files = remote_fetch.pi_session_files(_pi_for(cfg, ref), ref.camera, ref.name)
                listed.append((ref, files))
                inv.extend((f'{ref.camera or "vision"}/{ref.name}/{item["name"]}', item['size'])
                           for item in files)
            return listed, inv

        # A hand-picked set is fetched as chosen, so its size is known up front. An automatic one
        # is re-picked from the log's own clock after the download (below), so only the log counts yet.
        pi_files, pi_inv = pi_inventory(body.pi_sessions) if body.manual else ([], [])
        inventory = [(body.rio_log, rio_size)] + pi_inv
        remote_jobs.set_inventory(job_id, inventory)
        log.info('bundle job %s inventory: %d files, %d bytes', job_id, len(inventory),
                 sum(size for _, size in inventory))

        def rio_progress(name: str, done: int, total: int) -> None:
            remote_jobs.file_progress(job_id, name, done, total)

        log_warnings: List[str] = []

        def still_growing(copied: int, remote_size: int) -> None:
            log_warnings.append(
                'The robot was still writing %s, so this bundle has it up to the moment of the '
                'download (%.1f of %.1f MB so far). Fetch it again after the robot code restarts '
                'to get the rest.' % (body.rio_log, copied / 1e6, remote_size / 1e6))

        remote_jobs.set_phase(job_id, 'Downloading RoboRIO log', body.rio_log)
        local_log = remote_fetch.fetch_rio_log(
            cfg.rio, body.rio_log, LOG_ROOT, progress=rio_progress,
            idle_timeout_seconds=cfg.transfer_idle_timeout_seconds,
            on_still_growing=still_growing)
        remote_jobs.file_complete(job_id, body.rio_log)

        pairing_note = None
        if not body.manual:
            refs, pairing_note = _refine_sessions(cfg, local_log, body.pi_sessions, job_id)
            pi_files, pi_inv = pi_inventory(refs)
            remote_jobs.set_inventory(job_id, [(body.rio_log, rio_size)] + pi_inv)
        fetched: List[dict] = []
        fetched_dirs = []
        if pi_files:
            vision_dir = bundles.vision_dir_for(local_log)
            for ref, files in pi_files:
                remote_jobs.set_phase(job_id, 'Downloading Orange Pi vision session', ref.name)

                def pi_progress(name: str, done: int, total: int, ref=ref) -> None:
                    filename = name.rsplit('/', 1)[-1]
                    remote_jobs.file_progress(job_id, f'{ref.camera or "vision"}/{ref.name}/{filename}', done, total)

                session_dir = remote_fetch.fetch_pi_session(
                    _pi_for(cfg, ref), ref.camera, ref.name, vision_dir, progress=pi_progress,
                    idle_timeout_seconds=cfg.transfer_idle_timeout_seconds)
                fetched_dirs.append(session_dir)
                # Empty files do not produce an SFTP byte callback; mark every file
                # idempotently so the completed count stays accurate in that case too.
                for item in files:
                    remote_jobs.file_complete(job_id,
                                              f'{ref.camera or "vision"}/{ref.name}/{item["name"]}')
                fetched.append({'camera': ref.camera, 'name': ref.name, 'pi': ref.pi,
                                'path': session_dir.relative_to(LOG_ROOT.resolve()).as_posix()})
        if remote_jobs.cancelled(job_id):
            raise RuntimeError('cancelled by user')
        result = {'log': local_log.relative_to(LOG_ROOT.resolve()).as_posix(),
                  'pi_sessions': fetched, 'manual': body.manual}
        if pairing_note:
            result['pairing_note'] = pairing_note
        if body.prepare_download or body.include_battery:
            prepared = match_bundle.prepare(
                local_log, fetched_dirs, LOG_ROOT / '.bundles' / job_id,
                phase=lambda text: remote_jobs.set_phase(job_id, text),
                cancelled=lambda: remote_jobs.cancelled(job_id), include_battery=body.include_battery)
            result.update(prepared)
            result['download_url'] = f'/api/remote/jobs/{job_id}/download'
        if log_warnings:
            result['warnings'] = log_warnings + list(result.get('warnings') or [])
        remote_jobs.set_phase(job_id, 'Ready')
        return result

    job_id = remote_jobs.start('bundle', work)
    return {'job_id': job_id}


@app.get('/api/remote/jobs/{job_id}/download')
def download_remote_bundle(job_id: str):
    job = _job_or_404(job_id)
    result = job.get('result') or {}
    if job['status'] != 'complete' or not result.get('archive'):
        raise HTTPException(status_code=409, detail='bundle download is not ready')
    archive = LOG_ROOT / '.bundles' / job_id / result['archive']
    if not archive.is_file():
        raise HTTPException(status_code=404, detail='prepared bundle is no longer available; fetch it again')
    return FileResponse(archive, media_type='application/zip', filename=archive.name)


@app.get('/api/remote/sessions')
def remote_sessions() -> dict:
    """RIO logs + Pi sessions + suggested pairings + each RIO log's local bundle status
    (bundles.local_status, via LOG_ROOT/<name>.vision), so the Fetch Bundle page can
    render its two lists and the pairing rows in one round trip."""
    cfg = remote_config.load_remote_config()
    if cfg is None:
        return {'configured': False}

    try:
        rio_raw = remote_fetch.list_rio_logs(cfg.rio)
        pi_raw, pi_notes = _discover_and_list_pi_sessions(cfg)
    except remote_fetch.RemoteFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return _remote_sessions_result(cfg, rio_raw, pi_raw, pi_notes)


@app.post('/api/remote/bundle')
def remote_bundle(body: BundleRequest) -> dict:
    """Fetches one RIO log and its paired Pi session(s) into LOG_ROOT, following
    bundles.py's <name>.vision/<camera>/<session>/ convention -- what "Bundle & Open"
    calls before navigating to the newly-local log."""
    cfg = remote_config.load_remote_config()
    if cfg is None:
        raise HTTPException(status_code=400, detail='no remote_config.json configured -- see remote_config.json.example')

    try:
        local_log = remote_fetch.fetch_rio_log(cfg.rio, body.rio_log, LOG_ROOT)
        fetched: List[dict] = []
        if body.pi_sessions:
            vision_dir = bundles.vision_dir_for(local_log)
            for ref in body.pi_sessions:
                session_dir = remote_fetch.fetch_pi_session(_pi_for(cfg, ref), ref.camera, ref.name, vision_dir)
                fetched.append({'camera': ref.camera, 'name': ref.name, 'pi': ref.pi,
                                 'path': session_dir.relative_to(LOG_ROOT.resolve()).as_posix()})
    except remote_fetch.RemoteFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return {
        'log': local_log.relative_to(LOG_ROOT.resolve()).as_posix(),
        'pi_sessions': fetched,
        'manual': body.manual,
    }


@app.get('/api/remote/bundle-zip')
def remote_bundle_zip(log: str = Query(..., description='log path relative to the log root')):
    """Zips the wpilog + its .vision/ dir (if any) on the fly -- the shareable download
    for a teammate without SSH access, re-imported elsewhere via /api/import/zip."""
    path = _resolve(log)
    vision_dir = bundles.vision_dir_for(path)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.write(path, arcname=path.name)
        if vision_dir.is_dir():
            for f in sorted(vision_dir.rglob('*')):
                if f.is_file():
                    arcname = pathlib.Path(vision_dir.name) / f.relative_to(vision_dir)
                    zf.write(f, arcname=str(arcname))
    buf.seek(0)

    return StreamingResponse(buf, media_type='application/zip', headers={
        'Content-Disposition': 'attachment; filename="%s-bundle.zip"' % path.stem,
    })


@app.post('/api/import/zip')
async def import_zip(file: UploadFile = File(...)) -> dict:
    """Multipart upload for teammates without SSH access to the RIO/Pi. Validates the
    zip has one original .wpilog, optionally its .trimmed.wpilog and .trim.json,
    and that log's own <name>.vision/ tree, then extracts it into LOG_ROOT.
    409s on a name collision so the client can prompt for a rename rather than silently
    overwriting someone's existing log."""
    contents = await file.read()
    try:
        zf = zipfile.ZipFile(io.BytesIO(contents))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail='not a valid zip file')

    names = [n for n in zf.namelist() if not n.endswith('/')]
    top_level_logs = [n for n in names if n.endswith('.wpilog') and '/' not in n]
    # New match bundles contain the original plus its explicitly named derived copy.
    originals = [n for n in top_level_logs
                 if not any(match_bundle.trimmed_name(other) == n for other in top_level_logs if other != n)]
    if len(originals) != 1:
        raise HTTPException(
            status_code=400,
            detail='zip must contain exactly one original top-level .wpilog, optionally its trimmed copy (found %d logs)' % len(top_level_logs),
        )
    wpilog_name = originals[0]
    allowed_logs = {wpilog_name, match_bundle.trimmed_name(wpilog_name)}
    allowed_reports = {match_bundle.report_name(wpilog_name), *match_bundle.battery_report_names(wpilog_name)}
    if not set(top_level_logs).issubset(allowed_logs):
        raise HTTPException(status_code=400, detail='zip contains unrelated wpilog files')
    vision_prefix = pathlib.Path(wpilog_name).stem + bundles.VISION_SUFFIX + '/'
    for n in names:
        parts = pathlib.PurePosixPath(n).parts
        if ('\\' in n or n.startswith('/') or '..' in parts
                or (n not in allowed_logs and n not in allowed_reports
                    and not n.startswith(vision_prefix))):
            raise HTTPException(
                status_code=400,
                detail='unexpected entry in zip: %r (expected only %r and %r*)' % (n, wpilog_name, vision_prefix),
            )

    for n in names:
        if (LOG_ROOT / n).exists():
            raise HTTPException(status_code=409, detail='%s already exists in the log root' % n)

    zf.extractall(LOG_ROOT, members=names)
    return {'log': wpilog_name, 'imported': names}


def _register_static_mounts() -> None:
    """The front end bundle and /vision-video, both mounted here (rather than at import
    time) so /vision-video always serves the real LOG_ROOT the server was started
    against, never the module-level default. Called once from main().

    /vision-video MUST be registered before the '/' front-end mount: Starlette matches
    mounted routes in registration order by prefix, and a StaticFiles mount at '/'
    matches every path underneath it -- registering it first would swallow every
    /vision-video/* request before this one ever got a chance to match."""
    global _vision_static
    # Kept so _set_log_root can repoint it when the log root changes at runtime.
    _vision_static = StaticFiles(directory=str(LOG_ROOT))
    app.mount('/vision-video', _vision_static, name='vision-video')

    # Without an embedded replay the single-file build runs the full app.
    # A fresh pull can supersede an older, ignored web/dist on the laptop.
    index = _DIST / 'index.html'
    if _BUNDLE.is_file() and (not index.is_file() or _BUNDLE.stat().st_mtime_ns > index.stat().st_mtime_ns):
        @app.get('/', include_in_schema=False)
        def _web_app() -> FileResponse:
            return FileResponse(_BUNDLE, media_type='text/html', headers={'Cache-Control': 'no-cache'})
    elif index.is_file():
        app.mount('/', StaticFiles(directory=str(_DIST), html=True), name='web')
    else:
        @app.get('/')
        def _needs_build() -> HTMLResponse:
            return HTMLResponse(
                '<pre style="font:13px ui-monospace;padding:24px">'
                'The front end has not been built yet.\n\n'
                '  cd tools/logbench/web &amp;&amp; npm install &amp;&amp; npm run build\n\n'
                'Or run the Vite dev server (npm run dev) and use http://localhost:5173 '
                'instead -- it proxies /api here.</pre>',
                status_code=503,
            )


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--logs', default='.', help='directory to search for .wpilog files')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--host', default='127.0.0.1')
    args = ap.parse_args(argv)

    global LOG_ROOT
    LOG_ROOT = pathlib.Path(args.logs).resolve()
    if not LOG_ROOT.is_dir():
        print('not a directory: %s' % LOG_ROOT, file=sys.stderr)
        return 2

    _register_static_mounts()

    import uvicorn

    print('log root: %s' % LOG_ROOT)
    print('open:     http://%s:%d/' % (args.host, args.port))
    uvicorn.run(app, host=args.host, port=args.port, log_level='warning')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
