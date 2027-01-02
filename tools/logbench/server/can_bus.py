"""What the CAN Bus page says about each bus: which devices are talking, and the likely cause when some aren't.

The robot (CanHealth.java) reports facts: when each device was last heard, how often it dropped, whether it
rebooted, and the bus counters. This module turns those into advice, using the wiring order in
can_wiring.toml. Everything here is a pure function of its inputs apart from History, so it is tested
without a robot.

What the pattern of missing devices means on a daisy chain:
  * everything from one point to the far end is missing -> the wire is open just before the first missing one
  * one device is missing but devices past it answer     -> the wire gets through, so it's that device's own
                                                            connection or its power
  * everything is missing                                -> the first stretch of wire, or a short
"""
import collections
import pathlib
import threading
import time
import tomllib
from typing import Dict, List, Optional, Tuple

import can_codes
import can_traffic

ROOT = 'CanHealth'
SIGNALS = (f'{ROOT}/*/*', *(f'PowerDistribution/{f}' for f in ('ChannelCount', 'Voltage', 'Faults', 'StickyFaults')))
SWITCH = 'CAN_HEALTH_LOGGING'
_PREFIX = f'RealOutputs/{ROOT}/'

BUSY_PCT = 80            # as in the October 2026 logs: encoders dropped at ~95 %, none did at ~54 %
ERROR_COUNT = 96         # the CAN spec's warning level for the REC/TEC error counters
TOGETHER_SEC = 1.0       # drops this close together are one event
STALE_SEC = 2.0          # the robot logs 5 times a second
EVENTS_KEPT = 50
GRAPH_SEC = 30         # the page's live graph


# -- Wiring order -----------------------------------------------------------------------------------

def load_wiring(path: pathlib.Path) -> Tuple[Dict[str, dict], List[str]]:
    """{bus name: {'start': str, 'order': [int | str]}}, and problems to show on the page."""
    try:
        raw = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, [f'{path.name}: {exc}']
    wiring, errors = {}, []
    for entry in raw.get('bus', []):
        name, order = entry.get('name'), entry.get('order', [])
        if not isinstance(name, str) or not isinstance(order, list):
            errors.append(f'{path.name}: every [[bus]] needs a name and an order list.')
            continue
        if not all(isinstance(x, (int, str)) and not isinstance(x, bool) for x in order):
            errors.append(f'{path.name}: bus "{name}": order may only hold CAN IDs (numbers) and names in quotes.')
            continue
        ids = [x for x in order if isinstance(x, int)]
        repeated = sorted({i for i in ids if ids.count(i) > 1})
        if repeated:
            errors.append(f'{path.name}: bus "{name}": CAN ID {", ".join(map(str, repeated))} is listed twice.')
            continue
        wiring[name] = {'start': str(entry.get('start', 'robot controller')), 'order': order}
    return wiring, errors


# -- Reading the robot's report ---------------------------------------------------------------------

def parse(snapshot: Dict[str, Tuple[object, Optional[float]]]) -> Dict[str, dict]:
    """{bus name: report} from live_nt.health_snapshot(). A bus whose arrays disagree in length (caught
    mid-update) is left out for this poll."""
    fields: Dict[str, dict] = collections.defaultdict(dict)
    ages: Dict[str, Optional[float]] = {}
    for key, (value, age) in snapshot.items():
        if not key.startswith(_PREFIX):
            continue
        bus, _, field = key[len(_PREFIX):].partition('/')
        fields[bus][field] = value
        if field == 'UpdatedSec':
            ages[bus] = age
    out = {}
    for bus, f in fields.items():
        columns = [f.get(k) for k in ('Ids', 'Names', 'Kinds', 'Connected', 'EverSeen', 'Dropouts', 'Reboots',
                                      'AgeSec', 'MaxGapMs')]
        if any(c is None for c in columns) or len({len(c) for c in columns}) != 1:
            continue
        devices = [dict(id=int(i), name=n, kind=k, connected=bool(c), ever_seen=bool(e), dropouts=int(d),
                        reboots=int(r), age_sec=None if a < 0 else float(a), max_gap_ms=float(g))
                   for i, n, k, c, e, d, r, a, g in zip(*columns)]
        # Robot code from before the fault codes were added doesn't send these.
        codes = [f.get(k) for k in ('CodesKnown', 'Faults', 'StickyFaults', 'Enable', 'Magnet')]
        if any(c is None or len(c) != len(devices) for c in codes):
            codes = [[False] * len(devices)] + [[''] * len(devices)] * 4
        for d, known, faults, earlier, enable, magnet in zip(devices, *codes):
            d.update(codes_known=bool(known), faults=can_codes.explain_all(faults), enable=enable, magnet=magnet,
                     earlier=can_codes.explain_all(earlier))
            d['light'] = can_codes.light(d, f.get('RobotEnabled'))
        ok = bool(f.get('StatusOK', False))
        out[bus] = {
            'devices': devices,
            'traffic': can_traffic.summarize(f.get('Traffic'), devices),
            'utilization_pct': float(f['UtilizationPct']) if ok and 'UtilizationPct' in f else None,
            'rec': int(f['REC']) if ok and 'REC' in f else None,
            'tec': int(f['TEC']) if ok and 'TEC' in f else None,
            'tx_full': int(f['TxFullCount']) if ok and 'TxFullCount' in f else None,
            'bus_off': int(f['BusOffCount']) if ok and 'BusOffCount' in f else None,
            'updated_sec': f.get('UpdatedSec'),
            'stale': ages.get(bus) is None or ages[bus] > STALE_SEC,
        }
    return out


# -- Where on the wire ------------------------------------------------------------------------------

def _chain(devices: List[dict], wiring: Optional[dict], ignored: frozenset = frozenset()) -> Optional[List[dict]]:
    """The wire as a list of stops, or None if nobody has recorded the order. Ignored devices aren't on the
    robot, so they aren't stops."""
    if not wiring or not wiring['order']:
        return None
    by_id = {d['id']: d for d in devices}
    chain = [{'label': wiring['start'], 'device': None}]
    for item in wiring['order']:
        if isinstance(item, str):
            chain.append({'label': item, 'device': None})
        elif item in ignored:
            continue
        elif item in by_id:
            chain.append({'label': by_id[item]['name'], 'device': by_id[item]})
        else:
            chain.append({'label': f'ID {item} (not in the robot code)', 'device': None})
    return chain


def locate(chain: List[dict], down_ids: set) -> Optional[dict]:
    """Where the wire is open, if the missing devices are exactly those past one point. Returns
    {'after', 'before', 'through': [connectors in between], 'index': chain index of `before`}, or None."""
    stops = [i for i, stop in enumerate(chain) if stop['device']]
    down = [i for i in stops if chain[i]['device']['id'] in down_ids]
    if not down or down != stops[-len(down):]:
        return None
    first = down[0]
    last_ok = max((i for i in stops if i < first), default=0)
    return {'after': chain[last_ok]['label'], 'before': chain[first]['label'], 'index': first,
            'through': [s['label'] for s in chain[last_ok + 1:first]]}


def _where(spot: dict) -> str:
    text = f'between {spot["after"]} and {spot["before"]}'
    if spot['through']:
        text += f' (through {", ".join(spot["through"])})'
    return text


def _names(devices: List[dict]) -> str:
    names = [d['name'] for d in devices]
    if len(names) > 4:
        return f'{", ".join(names[:3])} and {len(names) - 3} more'
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


# -- The verdict ------------------------------------------------------------------------------------

def diagnose(report: dict, wiring: Optional[dict] = None, ignored: frozenset = frozenset(),
             events: Tuple[dict, ...] = ()) -> dict:
    """{'status': ok|warn|fail, 'headline', 'advice': [str], 'break': locate() result or None}.
    Current problems outrank past ones; past ones (since the last reset) still show, because a loose
    wire usually works again by the time someone looks."""
    devices = [d for d in report['devices'] if d['id'] not in ignored]
    chain = _chain(devices, wiring, ignored)
    down = [d for d in devices if not d['connected']]
    advice: List[str] = []
    spot = None

    busy = report['utilization_pct'] is not None and report['utilization_pct'] >= BUSY_PCT
    errors = max(report['rec'] or 0, report['tec'] or 0) >= ERROR_COUNT
    rebooted = [d for d in devices if d['reboots']]
    # Codes from a silent device are old news.
    faulty = [(d, f) for d in devices if d['connected'] for f in d['faults'] if f['problem']]

    if not devices:
        return {'status': 'warn', 'headline': 'No devices are being watched on this bus.', 'advice': [], 'break': None}

    if down:
        status = 'fail'
        if len(down) == len(devices):
            headline = 'Nothing on this bus is answering.'
            advice.append('Check that the robot is powered, then the first stretch of wire from the robot '
                          'controller, then for CAN high and low touching or swapped.')
        else:
            headline = f'{len(down)} of {len(devices)} devices missing: {_names(down)}.'
            spot = locate(chain, {d['id'] for d in down}) if chain else None
            if spot and len(down) > 1:
                advice.append(f'The wire is probably open {_where(spot)}. Everything past that point is missing.')
            elif spot:
                advice.append(f'{down[0]["name"]} is the last device on the wire, so check the wire '
                              f'{_where(spot)}, and its power.')
            elif chain:
                for d in down:
                    advice.append(f'Devices past {d["name"]} still answer, so the main wire gets through. Check '
                                  f'{d["name"]}\'s own CAN connection, its power, and its CAN ID.')
            else:
                advice.append('Check their power and CAN connections. Fill in can_wiring.toml and this page can '
                              'say where on the wire to look.')
        if len(down) < len(devices):
            advice.append(f'Look at the light on {down[0]["name"]}. Off means no power. Blinking red means it has '
                          'power but no CAN.')
        never = [d for d in down if not d['ever_seen']]
        if never and len(down) < len(devices):
            advice.append(f'{_names(never)} {"has" if len(never) == 1 else "have"} not answered since watching '
                          'started. If not on the robot, choose Ignore.')
    elif errors:
        status, headline = 'fail', 'Every device answers, but the bus is full of errors.'
    elif events or rebooted:
        status, headline = 'warn', 'Everything answers now, but something dropped out earlier.'
    elif faulty:
        names = _names(list({d['id']: d for d, _f in faulty}.values()))
        status, headline = 'warn', f'Every device answers, but there is a problem on {names}.'
    elif busy:
        status, headline = 'warn', 'Every device answers, but the bus is very busy.'
    else:
        status, headline = 'ok', f'All {len(devices)} devices are answering.'

    for d, f in faulty[:4]:
        advice.append(f'{d["name"]}: {f["meaning"]}. {f["fix"]}'.strip())
    if errors:
        advice.append(f'The error counters are high (receive {report["rec"]}, transmit {report["tec"]}). That is '
                      'electrical: a loose or shorted wire, or a missing terminator.')
    if rebooted:
        advice.append(f'{_names(rebooted)} rebooted while being watched, so power was lost, not just CAN. Check the '
                      'power wires and connectors.')
    drops = [e for e in events if e['bus_wide'] or not set(e['ids']) <= {d['id'] for d in rebooted}]
    if drops and not down:
        last = drops[-1]
        dropped = [d for d in devices if d['id'] in last['ids']]
        past = locate(chain, set(last['ids'])) if chain else None
        if last['busy'] and not errors:
            pass      # explained by the busy-bus line below
        elif past and len(dropped) > 1 and not last['bus_wide']:
            spot = past
            advice.append(f'The last drop took out {_names(dropped)} together. That points at the wire {_where(past)}.')
        elif dropped:
            advice.append(f'The last drop was {_names(dropped)}. Wiggle the connectors there and watch the graph.')
    if busy or any(e['busy'] for e in events):
        worst = max([report['utilization_pct'] or 0] + [e['utilization_pct'] or 0 for e in events])
        advice.append(f'The bus has been {worst:.0f}% full. Above {BUSY_PCT}%, devices can drop out with perfect wiring. '
                      'Lower the status signal rates before you blame a wire.')
    return {'status': status, 'headline': headline, 'advice': advice, 'break': spot}


# -- What happened since the last reset ---------------------------------------------------------------

class History:
    """Turns the robot's running dropout counts into events ("FR steer and FR encoder dropped together").
    A drop shorter than the page's polling still shows, because the robot counted it."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._counts: Dict[str, Dict[int, Tuple[int, int]]] = {}
            self._base: Dict[str, Dict[int, Tuple[int, int]]] = {}
            self._events: Dict[str, collections.deque] = {}
            self._samples: Dict[str, collections.deque] = {}

    def apply(self, bus: str, report: dict) -> Tuple[dict, ...]:
        """Record this report, rewrite its dropout/reboot counts to "since the last reset", and return the
        events so far, oldest first."""
        with self._lock:
            now = {d['id']: (d['dropouts'], d['reboots']) for d in report['devices']}
            before = self._counts.get(bus)
            restarted = before is not None and any(now[i][k] < before[i][k] for i in now if i in before for k in (0, 1))
            if before is None or restarted or set(before) != set(now):
                self._base[bus] = {i: (0, 0) for i in now} if restarted else dict(now)
                before = self._base[bus]
            self._counts[bus] = now
            events = self._events.setdefault(bus, collections.deque(maxlen=EVENTS_KEPT))
            dropped = [i for i in now if now[i][0] > before[i][0]]
            if dropped:
                self._add(events, dropped, report)
            if not report['stale']:
                self._sample(bus, report, dropped)
            base = self._base[bus]
            for d in report['devices']:
                d['dropouts'] = max(0, d['dropouts'] - base[d['id']][0])
                d['reboots'] = max(0, d['reboots'] - base[d['id']][1])
            return tuple(dict(e) for e in events)

    def _sample(self, bus: str, report: dict, dropped: List[int]) -> None:
        t = self._clock()
        samples = self._samples.setdefault(bus, collections.deque())
        up = {d['id'] for d in report['devices'] if d['connected']}
        gone = {d['id'] for d in report['devices'] if d['ever_seen'] and not d['connected']}
        samples.append((t, frozenset(up - set(dropped)), frozenset(gone | set(dropped))))
        while t - samples[0][0] > GRAPH_SEC + 2:      # a little extra, so the line reaches the left edge
            samples.popleft()

    def graph(self, bus: str, ignored: frozenset = frozenset()) -> dict:
        """The last GRAPH_SEC seconds of how many devices answered. Each sample covers the time since the one
        before it, and counts a device as gone if it dropped at any point in that time, even if it was back
        by the end. That keeps a drop too short to see live visible on the graph."""
        with self._lock:
            return {'now': self._clock(), 'seconds': GRAPH_SEC, 'samples': [
                {'time': t, 'answering': len(up - ignored), 'gone': sorted(gone - ignored)}
                for t, up, gone in self._samples.get(bus, ())]}

    def _add(self, events, dropped: List[int], report: dict) -> None:
        t = self._clock()
        util = report['utilization_pct']
        if events and t - events[-1]['time'] <= TOGETHER_SEC:
            event = events[-1]
            event['ids'] = sorted(set(event['ids']) | set(dropped))
        else:
            event = {'time': t, 'ids': sorted(dropped), 'utilization_pct': util}
            events.append(event)
        names = {d['id']: d['name'] for d in report['devices']}
        event['names'] = [names[i] for i in event['ids'] if i in names]
        event['utilization_pct'] = max(event['utilization_pct'] or 0, util or 0) if util is not None else event['utilization_pct']
        event['busy'] = (event['utilization_pct'] or 0) >= BUSY_PCT
        event['bus_wide'] = len(event['ids']) == len(report['devices'])


def view(snapshot, wiring: Dict[str, dict], history: History, ignored: Dict[str, frozenset]) -> List[dict]:
    """Everything the page draws, one entry per bus."""
    out = []
    for bus, report in sorted(parse(snapshot).items()):
        skip = ignored.get(bus, frozenset())
        events = tuple(e for e in history.apply(bus, report) if not set(e['ids']) <= skip)
        chain = _chain(report['devices'], wiring.get(bus), skip)
        listed = {s['device']['id'] for s in chain or [] if s['device']}
        out.append({
            'bus': bus, **{k: v for k, v in report.items() if k != 'updated_sec'},
            'diagnosis': diagnose(report, wiring.get(bus), skip, events),
            'chain': [{'label': s['label'], 'id': s['device']['id'] if s['device'] else None} for s in chain] if chain else None,
            'unplaced': [d['id'] for d in report['devices'] if d['id'] not in listed | skip] if chain else [],
            'ignored': sorted(skip),
            'events': list(reversed(events)),
            'graph': history.graph(bus, skip),
        })
    return out
