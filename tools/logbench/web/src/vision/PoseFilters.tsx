import type { CameraReading } from '../pit/types';
import './poseFilters.css';

const stages = [
  ['timestamp', 'Timestamp', 'Capture time too far in the future'],
  ['ambiguity', 'Ambiguity', 'Single-tag ambiguity at or above 0.20'],
  ['boundary', 'Boundary (XY / Z)', 'Outside field margins or robot Z beyond ±0.75 m'],
  ['velocity', 'Velocity', 'Jump from this camera’s previous accepted pose implies excessive speed'],
] as const;
type Stage = typeof stages[number][0];
export type PoseFilterCamera = { camera: string } & Record<Stage | 'raw' | 'accepted' | 'median_z' | 'median_abs_roll' | 'median_ambiguity', number | null>;

export function parsePoseFilters(value: unknown): PoseFilterCamera[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap(row => {
    if (!row || typeof row.camera !== 'string' || !row.camera) return [];
    const count = (v: unknown) => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0 ? v : null;
    return [{
      camera: row.camera, raw: count(row.raw), accepted: count(row.accepted),
      timestamp: count(row.timestamp), ambiguity: count(row.ambiguity),
      boundary: count(row.boundary), velocity: count(row.velocity),
      median_abs_roll: Number.isFinite(row.median_abs_roll) ? row.median_abs_roll : null,
      median_z: Number.isFinite(row.median_z) ? row.median_z : null,
      median_ambiguity: Number.isFinite(row.median_ambiguity) ? row.median_ambiguity : null,
    }];
  });
}

function rate(n: number | null, raw: number | null) {
  return n != null && raw && n <= raw ? 100 * n / raw : null;
}

function percent(p: number) {
  if (p > 0 && p < 0.1) return '<0.1%';
  if (p > 99.9 && p < 100) return '>99.9%';
  return p.toFixed(Number.isInteger(p) ? 0 : 1) + '%';
}

function difference(c: PoseFilterCamera) {
  if (c.raw == null || c.accepted == null) return null;
  const other = c.raw - c.accepted - stages.reduce((n, [k]) => n + (c[k] ?? 0), 0);
  return other;
}

function amount(n: number | null) {
  return n == null ? '—' : n.toLocaleString();
}

// Reference values in Vision.java and VisionConstants.Filtering. Historical
// decisions always come from recorded counters, never from these comparisons.
const maxZ = 0.75;
const ambiguityLimit = 0.2;

function RawPose({ c }: { c: PoseFilterCamera }) {
  const { median_z: z, median_abs_roll: roll, median_ambiguity: ambiguity } = c;
  const outside = z != null && Math.abs(z) > maxZ;
  const inverted = roll != null && roll >= 165;
  if (z == null && roll == null && ambiguity == null) return <p>Raw medians unavailable</p>;
  return <div className="pf-raw">
    <h4>Raw pose medians</h4>
    <div className={outside ? 'pf-bad' : ''}>
      <span>Robot Z</span><b>{z == null ? '—' : z.toFixed(2) + ' m'}</b>
      <span>{z == null ? 'Unavailable' : outside ? 'Outside ±0.75 m' : 'Within ±0.75 m'}</span>
    </div>
    <div className={inverted ? 'pf-bad' : roll != null && roll > 10 ? 'pf-caution' : ''}>
      <span>Absolute roll</span><b>{roll == null ? '—' : roll.toFixed(1) + '°'}</b>
      <span>{roll == null ? 'Unavailable' : inverted ? 'Upside down' : roll > 10 ? 'Tilted' : 'Near level'}</span>
    </div>
    <div className={ambiguity != null && ambiguity >= ambiguityLimit ? 'pf-caution' : ''}>
      <span>Single-tag ambiguity</span><b>{ambiguity?.toFixed(3) ?? '—'}</b>
      <span>{ambiguity == null ? 'Unavailable' : ambiguity >= ambiguityLimit ? 'High (≥0.20)' : 'Low (<0.20)'}</span>
    </div>
    {inverted && <p>Check the camera’s mounting roll and image rotation. A 180° mismatch can flip the robot{outside && ' and shift its height'}.</p>}
  </div>;
}

function CameraSummary({ c, reading }: { c: PoseFilterCamera; reading?: CameraReading }) {
  const { raw, accepted } = c;
  const p = rate(accepted, raw);
  const unknown = difference(c);
  const inconsistent = unknown != null && unknown < 0;
  const losses = stages.filter(([key]) => c[key]).sort(([a], [b]) => c[b]! - c[a]!);
  const status = inconsistent ? 'Conflicting counts' : raw === 0 ? 'No raw poses'
    : p == null ? 'Rate unavailable' : percent(p) + ' accepted';
  return <article className="pf-camera">
    <h3>{c.camera}{reading && <small>{!reading.connected ? 'Disconnected'
      : reading.visible_tag_ids.length ? 'Tags ' + reading.visible_tag_ids.join(', ') : 'No tags in view'}</small>}</h3>
    <div className="pf-totals">
      <strong className={p === 0 && !inconsistent ? 'pf-bad' : ''}>{status}</strong>
      {raw !== 0 && <span>{amount(accepted)} of {amount(raw)} poses</span>}
    </div>
    <div className="pf-track" aria-hidden="true">
      {p != null && !inconsistent && <>
        <i style={{width: p + '%'}} />
        <i style={{width: (100 - p) + '%'}} />
      </>}
    </div>
    <div className="pf-reasons">
      {inconsistent ? 'Recorded outcomes exceed raw poses. Check log coverage.'
        : raw === 0 ? 'No poses reached the filters.'
        : p === 100 ? 'No rejections'
        : <>
          {losses.map(([key, name]) => {
            const share = rate(c[key], raw);
            return <div key={key}>
              <b>{name}</b> rejected {amount(c[key])}
              {share != null && ' (' + percent(share) + ')'}
            </div>;
          })}
          {unknown != null && unknown > 0 && <div>Unattributed rejections · {amount(unknown)} — {stages.some(([key]) => c[key] == null) ? 'Incomplete filter data' : 'Counts do not match'}</div>}
          {!losses.length && unknown == null && 'Rejection total unavailable'}
        </>}
    </div>
    <RawPose c={c} />
  </article>;
}

export function PoseFilters({ rows, label, link, cameras }: { rows: PoseFilterCamera[]; cameras?: Record<string, CameraReading>; label?: string; link?: boolean }) {
  if (!rows.length) return null;
  const unattributed = rows.some(c => (difference(c) ?? 0) > 0);
  return <section className="pose-filters" aria-label="Camera pose filters">
    <header>
      <h2>Pose filters{label && ' · ' + label}</h2>
      {link && <a href="?view=vision">Select interval</a>}
    </header>
    <div className="pf-cameras">
      {rows.map(c => <CameraSummary key={c.camera} c={c} reading={cameras?.[c.camera]} />)}
    </div>
    <details>
      <summary>Filter breakdown and limits</summary>
      <div className="pf-scroll">
        <table>
          <thead><tr><th scope="col">Rejected by</th>{rows.map(c => <th key={c.camera} scope="col">{c.camera}</th>)}</tr></thead>
          <tbody>
            {stages.map(([key, name, hint]) => <tr key={key}>
              <th scope="row">{name}<small>{hint}</small></th>
              {rows.map(c => {
                const p = rate(c[key], c.raw);
                return <td key={c.camera}>
                  <b>{amount(c[key])}</b>{p != null && <small>{percent(p)}</small>}
                </td>;
              })}
            </tr>)}
            {unattributed && <tr><th scope="row">Unattributed</th>
              {rows.map(c => {
                const other = difference(c);
                return <td key={c.camera}>{other == null || other < 0 ? '—' : amount(other)}</td>;
              })}
            </tr>}
          </tbody>
        </table>
      </div>
      <p>Each pose counts at its first failed filter. Percentages use all raw poses from that camera. A dash means missing data.</p>
      <p>Medians describe poses before filtering. Current limits may differ in older logs. Boundary combines field position and robot height, so the count alone cannot separate XY from Z.</p>
      <p>On flat ground, expect robot Z near 0 m and roll near 0°. Roll is a clue only. Low ambiguity means the solver favors one tag solution. It cannot verify the camera mount.</p>
    </details>
  </section>;
}
