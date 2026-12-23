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
  it('explains an inverted robot separately from recorded rejection reasons', () => {
    const html = render([{ camera: 'RightCam', raw: 80, accepted: 0, boundary: 79, velocity: 1,
      median_z: 1.49, median_abs_roll: 179.5, median_ambiguity: 0.03 }]);
    expect(html).toContain('pf-bad">0% accepted');
    expect(html).toContain('Outside ±0.75 m');
    expect(html).toContain('Upside down');
    expect(html).toContain('Low (&lt;0.20)');
    expect(html.indexOf('rejected 79')).toBeLessThan(html.indexOf('rejected 1'));
    expect(html).toContain('mounting roll');
  });
  it('keeps empty and missing samples neutral', () => {
    const html = render([{ camera: 'Empty', raw: 0, accepted: 0 }, { camera: 'Unknown', raw: 30 }]);
    expect(html).toContain('No raw poses');
    expect(html).toContain('Rate unavailable');
    expect(html).not.toContain('pf-bad');
  });
  it('respects the inclusive height and exclusive ambiguity pass limits', () => {
    const html = render([{ camera: 'LeftCam', raw: 20, accepted: 20, median_z: -0.75,
      median_abs_roll: 0.1, median_ambiguity: 0.2 }]);
    expect(html).toContain('Within ±0.75 m');
    expect(html).toContain('Near level');
    expect(html).toContain('High (≥0.20)');
    expect(html).toContain('No rejections');
  });
});
