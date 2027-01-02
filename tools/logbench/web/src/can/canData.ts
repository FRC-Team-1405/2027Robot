// The shape of /api/can/live (server/can_bus.py) and the small decisions the page makes about it.
import type { Parsed } from '../lib/request';

/** A fault code, explained by server/can_codes.py. */
export interface CanFault { code: string; meaning: string; fix: string; problem: boolean }

export interface CanDevice {
  id: number;
  name: string;
  kind: string;
  connected: boolean;
  ever_seen: boolean;
  dropouts: number;
  reboots: number;
  age_sec: number | null;
  max_gap_ms: number;
  /** False when the device doesn't send its codes, so no faults listed doesn't mean no faults. */
  codes_known: boolean;
  faults: CanFault[];
  /** Codes seen since someone last cleared them, possibly days ago. */
  earlier: CanFault[];
  /** What its light should be showing (a key in lights.ts), or null when CAN can't tell. */
  light: string | null;
}

export interface CanGraph {
  now: number;
  seconds: number;
  /** Each sample covers the time since the previous one; `gone` devices dropped at some point in it. */
  samples: { time: number; answering: number; gone: number[] }[];
}

interface TrafficRate { label: string; hz: number; pct: number }

export interface CanBus {
  traffic?: null | { message: string } | {
    seconds: number;
    incomplete: boolean;
    pct: number;
    rows: (TrafficRate & { key: string; frames: TrafficRate[] })[];
  };
  bus: string;
  devices: CanDevice[];
  utilization_pct: number | null;
  rec: number | null;
  tec: number | null;
  tx_full: number | null;
  bus_off: number | null;
  stale: boolean;
  diagnosis: {
    status: 'ok' | 'warn' | 'fail';
    headline: string;
    advice: string[];
    break: { after: string; before: string; index: number; through: string[] } | null;
  };
  chain: { label: string; id: number | null }[] | null;
  unplaced: number[];
  ignored: number[];
  events: { time: number; names: string[]; utilization_pct: number | null; busy: boolean; bus_wide: boolean }[];
  graph: CanGraph;
}

export interface CanReport {
  connected: boolean;
  /** Whether the robot's monitor switch is on; null when the robot code doesn't have it. */
  monitoring: boolean | null;
  buses: CanBus[];
  pdh: { faults: CanFault[]; earlier: CanFault[]; light: string | null } | null;
}

export function parseCanReport(body: unknown): Parsed<CanReport> {
  if (!body || typeof body !== 'object' || !('buses' in body) || !Array.isArray(body.buses)) {
    throw new Error('The server returned an invalid CAN report.');
  }
  const report = body as CanReport & { config_errors?: string[] };
  if (!report.connected) throw new Error('Waiting for the robot NetworkTables connection.');
  return { value: report, warnings: report.config_errors ?? [] };
}

export type DeviceState = 'ok' | 'dropped' | 'missing' | 'ignored';

export function deviceState(device: CanDevice, ignored: number[]): DeviceState {
  if (ignored.includes(device.id)) return 'ignored';
  if (!device.connected) return 'missing';
  return device.dropouts > 0 || device.reboots > 0 || device.faults.some((f) => f.problem) ? 'dropped' : 'ok';
}

export const STATE_ICON: Record<DeviceState, string> = { ok: '✓', dropped: '!', missing: '✕', ignored: '–' };

export function stateText(device: CanDevice, state: DeviceState): string {
  if (state === 'ignored') return 'ignored';
  if (state === 'missing') {
    return device.ever_seen && device.age_sec !== null ? `missing for ${duration(device.age_sec)}` : 'never answered';
  }
  if (state === 'dropped') {
    const parts = [];
    if (device.dropouts > 0) parts.push(`dropped ${device.dropouts}×`);
    if (device.reboots > 0) parts.push(`rebooted ${device.reboots}×`);
    return parts.join(', ') || 'answering, with a fault';
  }
  return 'answering';
}

function duration(sec: number): string {
  return sec < 60 ? `${sec.toFixed(1)} s` : `${Math.floor(sec / 60)} min ${Math.floor(sec % 60)} s`;
}

/** The devices in the order the page lists them: along the wire when it is known, then by CAN ID. */
export function wireOrder(bus: CanBus): { label: string; device: CanDevice | null; breakBefore: boolean }[] {
  const byId = new Map(bus.devices.map((d) => [d.id, d]));
  if (!bus.chain) {
    return [...bus.devices].sort((a, b) => a.id - b.id).map((d) => ({ label: d.name, device: d, breakBefore: false }));
  }
  const at = bus.diagnosis.break?.index;
  return bus.chain.map((stop, i) => ({
    label: stop.label, device: stop.id === null ? null : byId.get(stop.id) ?? null, breakBefore: i === at,
  }));
}

/** Longer than this between samples means nobody was measuring, so the graph leaves a gap. */
const MAX_SAMPLE_SEC = 2;

export interface GraphStep { from: number; to: number; answering: number; gone: number[] }

/** The graph as steps in seconds before now (30 = left edge, 0 = right edge), oldest first. */
export function graphSteps(graph: CanGraph): GraphStep[] {
  const steps: GraphStep[] = [];
  graph.samples.forEach((s, i) => {
    const before = graph.samples[i - 1];
    if (!before || s.time - before.time > MAX_SAMPLE_SEC) return;
    const from = Math.min(graph.seconds, graph.now - before.time);
    const to = Math.max(0, graph.now - s.time);
    if (from > to) steps.push({ from, to, answering: s.answering, gone: s.gone });
  });
  return steps;
}

/** Stretches of time when something that had been answering was gone. */
export function dropBands(steps: GraphStep[]): { from: number; to: number }[] {
  const bands: { from: number; to: number }[] = [];
  for (const step of steps) {
    if (step.gone.length === 0) continue;
    const last = bands[bands.length - 1];
    if (last && Math.abs(last.to - step.from) < 0.001) last.to = step.to;
    else bands.push({ from: step.from, to: step.to });
  }
  return bands;
}

/** Codes that only appear in `earlier`; one that is on now is already listed. */
export function earlierOnly(source: { faults: CanFault[]; earlier: CanFault[] }): CanFault[] {
  const now = new Set(source.faults.map((f) => f.code));
  return source.earlier.filter((f) => f.problem && !now.has(f.code));
}
