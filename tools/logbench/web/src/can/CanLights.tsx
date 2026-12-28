// The "What does this light mean?" button: every light pattern on our CAN devices, blinking as it does for real.
import { useRef, useState } from 'react';

import { Led } from './Led';
import { LIGHT_GUIDES, WPILIB_LIGHTS_URL } from './lights';

const LEVEL = { fail: 'Broken', warn: 'Look into it', ok: 'Normal' };

export function CanLights() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [shown, setShown] = useState(0);
  const [open, setOpen] = useState(false);
  const guide = LIGHT_GUIDES[shown];
  return (
    <>
      <button className="health__btn" onClick={() => { setOpen(true); dialog.current?.showModal(); }}>What does this light mean?</button>
      <dialog ref={dialog} className="can-help can-lights" aria-labelledby="can-lights-title" onClose={() => setOpen(false)}
        onClick={(e) => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
        {open && <div className="can-help__body">
          <header>
            <h2 id="can-lights-title">What does this light mean?</h2>
            <button className="health__btn" onClick={() => dialog.current?.close()}>Close</button>
          </header>
          <p className="can-lights__tip"><strong>Red and orange (or yellow)?</strong> On a motor, CANcoder or Pigeon, a steady swap means damaged
            hardware. If it jumps between a red blink and its normal pattern, CAN is cutting in and out, so look for a loose wire.</p>
          <div className="can-lights__tabs" role="group" aria-label="Device">
            {LIGHT_GUIDES.map((g, i) => (
              <button key={g.device} className={`health__btn${i === shown ? ' health__btn--primary' : ''}`} aria-pressed={i === shown}
                onClick={() => setShown(i)}>{g.device}</button>
            ))}
          </div>
          <p className="health__hint">{guide.where}. <a href={guide.url} target="_blank" rel="noreferrer">Maker’s official guide</a></p>
          {(['fail', 'warn', 'ok'] as const).map((level) => (
            <div key={level} className={`can-lights__group can-lights__group--${level}`}>
              <h3>{LEVEL[level]}</h3>
              <ul>
                {guide.lights.filter((l) => l.level === level).map((l) => (
                  <li key={l.key}>
                    <span className="can-lights__led"><Led phases={l.phases} size={28} /></span>
                    <span>{l.look}</span>
                    <span><strong>{l.means}</strong>{l.fix && <small>{l.fix}</small>}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          <p className="health__hint">For the roboRIO and radio, see <a href={WPILIB_LIGHTS_URL} target="_blank" rel="noreferrer">WPILib’s light guide</a>.</p>
        </div>}
      </dialog>
    </>
  );
}
