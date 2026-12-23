import './poseFilters.css';

const stages = [
  ['timestamp', 'Timestamp', 'Capture time too far in the future'],
  ['ambiguity', 'Ambiguity', 'Single-tag solve with competing pose estimates'],
  ['boundary', 'Boundary (XY / Z)', 'Outside the field limits or too far above or below the floor'],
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

function Meter({ count, raw }: { count: number | null; raw: number | null }) {
  const p = rate(count, raw);
  return <div className="pf-meter">
    <span>{amount(count)}</span>
    {p != null && <>
      <span className="pf-track" aria-hidden="true"><i style={{ width: p + '%' }} /></span>
      <strong>{percent(p)}</strong>
    </>}
  </div>;
}

export function PoseFilters({ rows, label, link }: { rows: PoseFilterCamera[]; label?: string; link?: boolean }) {
  if (!rows.length) return null;
  const missing = rows.some(c => stages.some(([k]) => c[k] == null) || c.accepted == null || c.raw == null);
  const inconsistent = rows.some(c => (difference(c) ?? 0) < 0);
  return <section className="pose-filters" aria-label="Camera pose filters">
    <header>
      <h2>Pose filters{label && ' · ' + label}</h2>
      <span>% of raw poses</span>
      {link && <a href="?view=vision">Select interval</a>}
    </header>
    <div className="pf-scroll">
      <table style={{ minWidth: 108 + 114 * rows.length }}>
        <colgroup><col className="pf-label" /><col span={rows.length} /></colgroup>
        <thead><tr><th scope="col">Camera</th>{rows.map(c => <th key={c.camera} scope="col">{c.camera}</th>)}</tr></thead>
        <tbody>
          <tr><th scope="row">Raw poses</th>{rows.map(c => <td key={c.camera}>{amount(c.raw)}</td>)}</tr>
          <tr className="pf-accepted"><th scope="row">Accepted</th>
            {rows.map(c => <td key={c.camera}><Meter count={c.accepted} raw={c.raw} /></td>)}
          </tr>
        </tbody>
        <tbody className="pf-loss">
          <tr><th colSpan={rows.length + 1} className="pf-group">Rejected by filter</th></tr>
          {stages.map(([key, name, hint]) => <tr key={key}>
            <th scope="row" title={hint}>{name}</th>
            {rows.map(c => <td key={c.camera} className={c[key] ? 'pf-active' : ''}>
              <Meter count={c[key]} raw={c.raw} />
            </td>)}
          </tr>)}
          {rows.some(c => (difference(c) ?? 0) > 0) && <tr><th scope="row">Unattributed</th>
            {rows.map(c => <td key={c.camera}>{c.raw == null || c.accepted == null || (difference(c) ?? 0) < 0
              ? '—' : amount(difference(c) ?? 0)}</td>)}
          </tr>}
        </tbody>
        {rows.some(c => c.median_z != null || c.median_abs_roll != null || c.median_ambiguity != null) && <tbody className="pf-geometry">
          <tr><th colSpan={rows.length + 1} className="pf-group">Raw pose medians</th></tr>
          {rows.some(c => c.median_z != null) && <tr><th scope="row" title="Estimated height of the robot origin above the floor">Robot Z</th>
            {rows.map(c => <td key={c.camera}>{c.median_z == null ? '—' : c.median_z.toFixed(2) + ' m'}</td>)}</tr>}
          {rows.some(c => c.median_abs_roll != null) && <tr><th scope="row">Absolute roll</th>
            {rows.map(c => <td key={c.camera}>{c.median_abs_roll == null ? '—' : c.median_abs_roll.toFixed(1) + '°'}</td>)}</tr>}
          {rows.some(c => c.median_ambiguity != null) && <tr><th scope="row">Single-tag ambiguity</th>
            {rows.map(c => <td key={c.camera}>{c.median_ambiguity?.toFixed(3) ?? '—'}</td>)}</tr>}
        </tbody>}
      </table>
    </div>
    {inconsistent && <div className="pf-warning">Recorded outcomes exceed raw poses. Check log coverage.</div>}
    {missing && <div className="pf-note">— Unavailable in this log or interval</div>}
  </section>;
}
