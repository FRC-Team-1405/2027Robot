"""server/can_bus.py: the verdicts the CAN Bus page gives, from made-up robot reports."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'server'))

import paths  # noqa: F401

from fastapi.testclient import TestClient

import can_bus
import live_nt
import main

NAMES = {1: 'FL drive', 21: 'FL steer', 31: 'FL encoder', 2: 'FR drive', 22: 'FR steer'}
WIRING = {'start': 'roboRIO', 'order': [1, 21, 31, 'Right connector', 2, 22, 'Terminator']}


def report(down=(), util=50.0, rec=0, tec=0, dropouts=None, reboots=None, never=()):
    return {'devices': [dict(id=i, name=n, kind='TalonFX', connected=i not in down, ever_seen=i not in never,
                             dropouts=(dropouts or {}).get(i, 0), reboots=(reboots or {}).get(i, 0),
                             age_sec=0.01, max_gap_ms=20.0) for i, n in NAMES.items()],
            'utilization_pct': util, 'rec': rec, 'tec': tec, 'tx_full': 0, 'bus_off': 0, 'updated_sec': 1.0,
            'stale': False}


def text(d):
    return d['headline'] + ' ' + ' '.join(d['advice'])


def test_all_answering():
    d = can_bus.diagnose(report(), WIRING)
    assert (d['status'], d['break'], d['advice']) == ('ok', None, [])


def test_everything_past_a_point_missing_names_the_gap_and_the_connector_in_it():
    d = can_bus.diagnose(report(down=(2, 22)), WIRING)
    assert d['status'] == 'fail'
    assert d['break']['after'] == 'FL encoder' and d['break']['before'] == 'FR drive'
    assert 'between FL encoder and FR drive (through Right connector)' in text(d)


def test_a_middle_device_missing_is_its_own_connection_not_the_wire():
    d = can_bus.diagnose(report(down=(21,)), WIRING)
    assert d['break'] is None and "FL steer's own CAN connection" in text(d)


def test_scattered_missing_devices_do_not_claim_a_break():
    assert can_bus.diagnose(report(down=(21, 22)), WIRING)['break'] is None


def test_everything_missing():
    assert 'Nothing on this bus' in can_bus.diagnose(report(down=tuple(NAMES)), WIRING)['headline']


@pytest.mark.parametrize('wiring', [None, {'start': 'roboRIO', 'order': []}])
def test_without_a_wiring_order_it_never_guesses_where(wiring):
    d = can_bus.diagnose(report(down=(2, 22)), wiring)
    assert d['break'] is None and 'can_wiring.toml' in text(d) and 'between' not in text(d)


def test_an_ignored_device_neither_fails_nor_hides_a_break():
    assert can_bus.diagnose(report(down=(22,)), WIRING, frozenset({22}))['status'] == 'ok'
    d = can_bus.diagnose(report(down=(2, 22)), WIRING, frozenset({22}))
    assert d['break']['before'] == 'FR drive'


def test_a_reboot_is_reported_as_power():
    assert 'power was lost' in text(can_bus.diagnose(report(reboots={2: 1}), WIRING))


def test_error_counters_are_reported_as_electrical():
    d = can_bus.diagnose(report(rec=100), WIRING)
    assert d['status'] == 'fail' and 'electrical' in text(d)


def test_drops_on_a_full_bus_blame_the_load_not_a_wire():
    """The October 2026 case: encoders dropping at ~95 % with every error counter at 0."""
    h = can_bus.History(clock=lambda: 0.0)
    h.apply('rio', report(util=95))
    events = h.apply('rio', report(util=95, dropouts={2: 1, 22: 1}))
    d = can_bus.diagnose(report(util=95), WIRING, frozenset(), events)
    assert '95% full' in text(d) and 'points at the wire' not in text(d) and d['break'] is None


def test_an_intermittent_wire_is_still_located_after_it_recovers():
    h = can_bus.History(clock=lambda: 0.0)
    h.apply('rio', report())
    events = h.apply('rio', report(dropouts={2: 1, 22: 1}))
    d = can_bus.diagnose(report(), WIRING, frozenset(), events)
    assert d['status'] == 'warn' and d['break']['after'] == 'FL encoder'


def test_history_groups_drops_and_counts_from_the_reset():
    now = [0.0]
    h = can_bus.History(clock=lambda: now[0])
    assert h.apply('rio', report(dropouts={1: 7})) == ()          # drops from before we looked
    h.apply('rio', report(dropouts={1: 7, 2: 1}))
    now[0] = 0.5
    assert [e['ids'] for e in h.apply('rio', report(dropouts={1: 7, 2: 1, 22: 1}))] == [[2, 22]]
    now[0] = 10.0
    r = report(dropouts={1: 8, 2: 1, 22: 1})
    assert [e['ids'] for e in h.apply('rio', r)] == [[2, 22], [1]]
    assert {d['id']: d['dropouts'] for d in r['devices']}[1] == 1
    h.reset()
    assert h.apply('rio', report(dropouts={1: 8, 2: 1, 22: 1})) == ()


def test_history_survives_the_robot_code_restarting():
    h = can_bus.History(clock=lambda: 0.0)
    h.apply('rio', report(dropouts={1: 5}))
    r = report(dropouts={1: 1})
    assert [e['ids'] for e in h.apply('rio', r)] == [[1]]
    assert r['devices'][0]['dropouts'] == 1


def snapshot(**over):
    f = dict(Ids=[1, 2], Names=['A', 'B'], Kinds=['TalonFX'] * 2, Connected=[True, False], EverSeen=[True, False],
             Dropouts=[0, 0], Reboots=[0, 0], AgeSec=[0.01, -1.0], MaxGapMs=[20.0, 0.0], StatusOK=True,
             UtilizationPct=54.0, REC=0, TEC=0, TxFullCount=0, BusOffCount=0, UpdatedSec=9.0)
    f.update(over)
    return {f'RealOutputs/CanHealth/rio/{k}': (v, 0.1) for k, v in f.items() if v is not None}


def test_parse():
    r = can_bus.parse(snapshot())['rio']
    assert r['devices'][1]['age_sec'] is None and r['utilization_pct'] == 54.0 and not r['stale']


def test_parse_skips_a_half_updated_bus_and_hides_numbers_from_a_failed_status_read():
    assert can_bus.parse(snapshot(Names=['A'])) == {}
    assert can_bus.parse(snapshot(Names=None)) == {}
    assert can_bus.parse(snapshot(StatusOK=False))['rio']['utilization_pct'] is None


def test_the_committed_wiring_file_loads():
    wiring, errors = can_bus.load_wiring(main.CAN_WIRING_PATH)
    assert errors == [] and 'rio' in wiring


def test_a_bad_wiring_file_is_an_error_message(tmp_path):
    p = tmp_path / 'can_wiring.toml'
    p.write_text('[[bus]]\nname = "rio"\norder = [1, 1]\n')
    assert 'listed twice' in can_bus.load_wiring(p)[1][0]
    p.write_text('not toml')
    assert can_bus.load_wiring(p)[1]


def test_endpoints_without_a_robot():
    live_nt.disconnect()
    client = TestClient(main.app)
    assert client.get('/api/can/live').json()['connected'] is False
    r = client.post('/api/can/monitoring', params={'on': True})
    assert r.status_code == 409 and 'Deploy' in r.json()['detail']


def test_the_graph_shows_a_drop_that_was_over_before_the_page_looked():
    now = [0.0]
    h = can_bus.History(clock=lambda: now[0])
    for t, r in ((0.0, report()), (0.4, report(dropouts={2: 1})), (0.8, report(dropouts={2: 1}))):
        now[0] = t
        h.apply('rio', r)
    g = h.graph('rio')
    assert [(s['answering'], s['gone']) for s in g['samples']] == [(5, []), (4, [2]), (5, [])]
    assert [s['answering'] for s in h.graph('rio', frozenset({2}))['samples']] == [4, 4, 4]
    assert h.graph('rio', frozenset({2}))['samples'][1]['gone'] == []


def test_the_graph_forgets_old_samples_and_skips_stale_reports():
    now = [0.0]
    h = can_bus.History(clock=lambda: now[0])
    h.apply('rio', report())
    now[0] = 100.0
    h.apply('rio', report())
    h.apply('rio', {**report(), 'stale': True})
    assert [s['time'] for s in h.graph('rio')['samples']] == [100.0]


def test_a_device_that_never_answered_is_not_a_drop_on_the_graph():
    h = can_bus.History(clock=lambda: 0.0)
    h.apply('rio', report(down=(22,), never=(22,)))
    assert h.graph('rio')['samples'][0] == {'time': 0.0, 'answering': 4, 'gone': []}
