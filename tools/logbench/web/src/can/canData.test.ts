import { describe, expect, it } from 'vitest';
import { deviceState, dropBands, earlierOnly, graphSteps, parseCanReport, stateText, wireOrder, type CanBus, type CanDevice } from './canData';
import { LIGHT_GUIDES, lightFor } from './lights';

const device = (over: Partial<CanDevice> = {}): CanDevice => ({
  id: 1, name: 'FL drive', kind: 'TalonFX', connected: true, ever_seen: true, dropouts: 0, reboots: 0,
  age_sec: 0.01, max_gap_ms: 20, codes_known: true, faults: [], earlier: [], light: null, ...over,
});
const bus = (over: Partial<CanBus> = {}): CanBus => ({
  bus: 'rio', devices: [device({ id: 2, name: 'B' }), device({ id: 1, name: 'A' })], utilization_pct: 50, rec: 0, tec: 0,
  tx_full: 0, bus_off: 0, stale: false, diagnosis: { status: 'ok', headline: '', advice: [], break: null },
  chain: null, unplaced: [], ignored: [], events: [], graph: { now: 0, seconds: 30, samples: [] }, ...over,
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

describe('fault codes', () => {
  const fault = (code: string, problem = true) => ({ code, meaning: code, fix: '', problem });
  it('marks a device with a problem, but not one at a limit', () => {
    const hot = device({ faults: [fault('DeviceTemp')] });
    expect(stateText(hot, deviceState(hot, []))).toBe('answering, with a fault');
    expect(deviceState(device({ faults: [fault('ForwardSoftLimit', false)] }), [])).toBe('ok');
  });
  it('lists an earlier code only once it has cleared', () => {
    expect(earlierOnly({ faults: [fault('A')], earlier: [fault('A'), fault('B')] }).map((f) => f.code)).toEqual(['B']);
  });
});

describe('light guide', () => {
  it('has one entry per key, and every step lights the same number of lamps', () => {
    const lights = LIGHT_GUIDES.flatMap((g) => g.lights);
    expect(new Set(lights.map((l) => l.key)).size).toBe(lights.length);
    for (const l of lights) expect(new Set(l.phases.map((p) => p.leds.length)).size).toBe(1);
    expect(lightFor('talonfx.off')?.means).toBe('No power');
    expect(lightFor(null)).toBeNull();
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

describe('the graph', () => {
  const at = (time: number, answering: number, gone: number[] = []) => ({ time, answering, gone });

  it('joins neighbouring drops into one band and keeps separate ones apart', () => {
    const steps = graphSteps({ now: 102, seconds: 30, samples: [at(100, 5), at(100.5, 4, [2]), at(101, 3, [2, 3]), at(101.5, 5), at(102, 4, [2])] });
    expect(dropBands(steps)).toEqual([{ from: 2, to: 1 }, { from: 0.5, to: 0 }]);
  });
  it('leaves a gap where nothing was measured, and clips to the window', () => {
    const steps = graphSteps({ now: 100, seconds: 30, samples: [at(69.5, 5), at(70.5, 5), at(90, 5), at(90.4, 5)] });
    expect(steps.map((s) => s.from)).toEqual([30, 10]);
  });
});
