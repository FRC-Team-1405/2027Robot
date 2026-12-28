// A device's lights, blinking with the real timing. With reduced motion on, it shows each step side by side.
import { useEffect, useState } from 'react';

import type { LedColor, Phase } from './lights';

const FILL: Record<LedColor, string> = {
  off: '#0b0f16', red: '#ff3b30', orange: '#ff9500', yellow: '#ffe14d', green: '#30d158', blue: '#2f7bff', magenta: '#ff4fd8',
  cyan: '#4fe3ff', white: '#ffffff', 'dim-red': '#7a1f1a', 'dim-orange': '#7a4a08', 'dim-green': '#1b6330',
};
const STILL = '(prefers-reduced-motion: reduce)';

export function Led({ phases, size = 22 }: { phases: Phase[]; size?: number }) {
  const [still, setStill] = useState(() => window.matchMedia(STILL).matches);
  useEffect(() => {
    const query = window.matchMedia(STILL);
    const update = () => setStill(query.matches);
    query.addEventListener('change', update);
    return () => query.removeEventListener('change', update);
  }, []);
  if (!still || phases.length === 1) return <Lamps phases={phases} size={size} />;
  return <span className="can-led__steps">{phases.map((p, i) => <Lamps key={i} phases={[p]} size={size} />)}</span>;
}

function Lamps({ phases, size }: { phases: Phase[]; size: number }) {
  const count = phases[0].leds.length;
  const total = phases.reduce((sum, p) => sum + p.ms, 0);
  let elapsed = 0;
  const keyTimes = phases.map((p) => { const at = elapsed / total; elapsed += p.ms; return at; }).join(';');
  return (
    <svg className="can-led" width={size * count} height={size} viewBox={`0 0 ${20 * count} 20`} aria-hidden>
      {phases[0].leds.map((color, i) => (
        <circle key={i} cx={10 + 20 * i} cy={10} r={7.5} fill={FILL[color]}>
          {phases.length > 1 && <animate attributeName="fill" calcMode="discrete" repeatCount="indefinite" dur={`${total}ms`}
            keyTimes={keyTimes} values={phases.map((p) => FILL[p.leds[i]]).join(';')} />}
        </circle>
      ))}
    </svg>
  );
}
