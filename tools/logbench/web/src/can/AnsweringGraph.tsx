// How many devices answered over the last 30 seconds. Made to be read from across the robot during a
// wiggle test: any drop paints a full-height red band that stays until it scrolls off the left edge,
// so one device out of twenty, gone for a moment, is as easy to spot as half the bus.
import { useState } from 'react';

import { dropBands, graphSteps, type CanBus } from './canData';

const W = 1000;
const H = 150;
const MIN_BAND = 10; // so the shortest drop is still easy to see

export function AnsweringGraph({ bus }: { bus: CanBus }) {
  const [hoverAgo, setHoverAgo] = useState<number | null>(null);
  const { seconds } = bus.graph;
  const watched = bus.devices.filter((d) => !bus.ignored.includes(d.id));
  const total = Math.max(1, watched.length);
  const answering = watched.filter((d) => d.connected).length;
  const steps = graphSteps(bus.graph);
  const bands = dropBands(steps);
  const x = (ago: number) => W - (ago / seconds) * W;
  const y = (count: number) => 6 + (1 - count / total) * (H - 12);

  let path = '';
  steps.forEach((s, i) => {
    const joined = i > 0 && Math.abs(steps[i - 1].to - s.from) < 0.001;
    path += `${joined ? 'L' : 'M'}${x(s.from)},${y(s.answering)}L${x(s.to)},${y(s.answering)}`;
  });

  const hovered = hoverAgo === null ? undefined : steps.find((s) => hoverAgo <= s.from && hoverAgo >= s.to);
  const names = hovered?.gone.map((id) => bus.devices.find((d) => d.id === id)?.name ?? `ID ${id}`);

  return (
    <figure className="can-graph" aria-label={`${answering} of ${total} devices answering. ${bands.length} drops in the last ${seconds} seconds.`}>
      <div className={`can-graph__now${answering < total ? ' can-graph__now--short' : ''}`}>
        <strong>{answering}<small> of {total}</small></strong>
        <span>answering now</span>
      </div>
      <div className="can-graph__main">
        <div className="can-graph__plot"
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            setHoverAgo((1 - (e.clientX - box.left) / box.width) * seconds);
          }}
          onPointerLeave={() => setHoverAgo(null)}>
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden>
            <line className="can-graph__total" x1={0} x2={W} y1={y(total)} y2={y(total)} />
            <line className="can-graph__zero" x1={0} x2={W} y1={y(0)} y2={y(0)} />
            {bands.map((b, i) => {
              const width = Math.max(MIN_BAND, x(b.to) - x(b.from));
              return <rect key={i} className="can-graph__band" x={x(b.to) - width} y={0} width={width} height={H} />;
            })}
            <path className="can-graph__line" d={path} />
            {hovered && hoverAgo !== null && <line className="can-graph__cursor" x1={x(hoverAgo)} x2={x(hoverAgo)} y1={0} y2={H} />}
          </svg>
          {hovered && hoverAgo !== null && (
            <div className={`can-graph__tip${hoverAgo < seconds / 2 ? ' can-graph__tip--left' : ''}`} style={{ left: `${(1 - hoverAgo / seconds) * 100}%` }}>
              <strong>{hovered.answering} of {total}</strong> · {hoverAgo.toFixed(0)} s ago
              {names && names.length > 0 && <div>Gone: {names.length > 4 ? `${names.slice(0, 3).join(', ')} and ${names.length - 3} more` : names.join(', ')}</div>}
            </div>
          )}
        </div>
        <figcaption><span>{seconds} s ago</span><span>Red = something dropped out</span><span>now</span></figcaption>
      </div>
    </figure>
  );
}
