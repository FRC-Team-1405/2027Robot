import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PoseFilters, parsePoseFilters } from './PoseFilters';

const render = (value: unknown) => renderToStaticMarkup(<PoseFilters rows={parsePoseFilters(value)} />);

describe('Pose filters', () => {
  it('compares counts on each camera’s own raw total', () => {
    const html = render([
      { camera: 'LeftCam', raw: 1000, accepted: 999, velocity: 1 },
      { camera: 'RightCam', raw: 80, accepted: 4, boundary: 76, median_z: 1.4859, median_abs_roll: 179.95 },
    ]);
    expect(html).toContain('99.9%');
    expect(html).toContain('95%');
    expect(html).toContain('1.49 m');
    expect(html).toContain('179.9°');
    expect(html).not.toContain('Unattributed');
  });
  it('distinguishes missing counters, measured zeros and unaccounted poses', () => {
    const html = render([{ camera: 'Left', raw: 7, accepted: 3, timestamp: 0, ambiguity: NaN }]);
    expect(html).toContain('Unattributed');
    expect(html).toContain('>4<');
    expect(html).toContain('>0%<');
    expect(html).toContain('—');
    expect(html).not.toContain('NaN');
    expect(render([{ camera: 'Left', raw: 0, accepted: 0 }])).not.toContain('>0%<');
    expect(render([{ camera: 'Left', raw: 5, accepted: 7 }])).toContain('exceed raw');
    expect(render([null, {}])).toBe('');
  });
});
