import { describe, expect, it } from 'vitest';
import { deviceState, parseCanReport, stateText, wireOrder, type CanBus, type CanDevice } from './canData';

const device = (over: Partial<CanDevice> = {}): CanDevice => ({
  id: 1, name: 'FL drive', kind: 'TalonFX', connected: true, ever_seen: true, dropouts: 0, reboots: 0,
  age_sec: 0.01, max_gap_ms: 20, ...over,
});
const bus = (over: Partial<CanBus> = {}): CanBus => ({
  bus: 'rio', devices: [device({ id: 2, name: 'B' }), device({ id: 1, name: 'A' })], utilization_pct: 50, rec: 0, tec: 0,
  tx_full: 0, bus_off: 0, stale: false, diagnosis: { status: 'ok', headline: '', advice: [], break: null },
  chain: null, unplaced: [], ignored: [], events: [], ...over,
});

describe('device states', () => {
  it('ignored beats missing, and missing beats earlier drops', () => {
    const gone = device({ connected: false, dropouts: 3, age_sec: 75 });
    expect(deviceState(gone, [1])).toBe('ignored');
    expect(deviceState(gone, [])).toBe('missing');
    expect(stateText(gone, 'missing')).toBe('missing for 1 min 15 s');
    expect(stateText(device({ connected: false, ever_seen: false, age_sec: null }), 'missing')).toBe('never answered');
  });
  it('keeps a recovered drop visible', () => {
    const back = device({ dropouts: 2, reboots: 1 });
    expect(stateText(back, deviceState(back, []))).toBe('dropped 2×, rebooted 1×');
  });
});

describe('wireOrder', () => {
  it('sorts by CAN ID when the wiring is unknown', () => {
    expect(wireOrder(bus()).map((s) => s.label)).toEqual(['A', 'B']);
  });
  it('follows the wire and marks the break', () => {
    const stops = wireOrder(bus({
      chain: [{ label: 'roboRIO', id: null }, { label: 'B', id: 2 }, { label: 'Plug', id: null }, { label: 'A', id: 1 }],
      diagnosis: { status: 'fail', headline: '', advice: [], break: { after: 'B', before: 'A', index: 3, through: ['Plug'] } },
    }));
    expect(stops.map((s) => s.breakBefore)).toEqual([false, false, false, true]);
    expect(stops[1].device?.name).toBe('B');
  });
});

describe('parseCanReport', () => {
  it('treats a lost robot as an error so the last readings stay up', () => {
    expect(() => parseCanReport({ connected: false, monitoring: null, buses: [] })).toThrow(/Waiting/);
    expect(() => parseCanReport({})).toThrow(/invalid/);
  });
});
