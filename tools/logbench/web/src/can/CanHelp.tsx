// The ? button: how to debug CAN with this page, in a few cards.
import { useRef } from 'react';

const CARDS: { title: string; points: string[] }[] = [
  { title: '1. Get ready', points: [
    'Keep the robot disabled. Connect, then click Start monitoring.',
    'Check that the count matches what is on the robot.',
    'Click Ignore for anything that isn’t installed.',
  ] },
  { title: '2. Wiggle the wires', points: [
    'Wiggle one connector at a time for about 5 seconds.',
    'Watch the graph. Red means something dropped out.',
    'Do it again to be sure it’s that connector.',
  ] },
  { title: '3. Read the drop', points: [
    'Several devices together: the CAN wire just before the first one.',
    'One device: its own CAN connector or power.',
    '“Rebooted”: it lost power, so check the power wires.',
  ] },
  { title: '4. Unplug to compare', points: [
    'Turn the robot off, unplug one CAN connector, then turn it back on.',
    'Start monitoring. Everything past that connector shows as missing.',
    'This is also how to work out the wiring order.',
  ] },
];

export function CanHelp() {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button className="can-help__open" aria-label="How to debug CAN with this page" title="How to use this page"
        onClick={() => dialog.current?.showModal()}>?</button>
      <dialog ref={dialog} className="can-help" aria-labelledby="can-help-title"
        onClick={(e) => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
        <div className="can-help__body">
          <header>
            <h2 id="can-help-title">Find a CAN problem</h2>
            <button className="health__btn" onClick={() => dialog.current?.close()}>Close</button>
          </header>
          <div className="can-help__cards">
            {CARDS.map((card) => (
              <section key={card.title}>
                <h3>{card.title}</h3>
                <ul>{card.points.map((p) => <li key={p}>{p}</li>)}</ul>
              </section>
            ))}
          </div>
        </div>
      </dialog>
    </>
  );
}
