// The shape of /api/can/live (server/can_bus.py) and the small decisions the page makes about it.
import type { Parsed } from '../lib/request';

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
}

export interface CanBus {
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
}

export interface CanReport {
  connected: boolean;
  /** Whether the robot's monitor switch is on; null when the robot code doesn't have it. */
  monitoring: boolean | null;
  buses: CanBus[];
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
  return device.dropouts > 0 || device.reboots > 0 ? 'dropped' : 'ok';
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
    return parts.join(', ');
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
