// CAN Bus: which CAN devices on the live robot are answering, and where to look when one isn't.
// The verdict and advice come from server/can_bus.py; this page only draws them. Made for a wiggle
// test in the pits: hold a connector, wiggle it, and watch for a row that turns red or a new drop.
import { useCallback, useEffect, useState } from 'react';

import { HealthBoundary } from '../health/HealthBoundary';
import { errorMessage, requestJson } from '../lib/request';
import { usePolling } from '../lib/usePolling';
import { usePitConnection } from '../pit/usePitConnection';
import { STATE_ICON, deviceState, earlierOnly, parseCanReport, stateText, wireOrder, type CanBus, type CanDevice, type CanFault, type CanReport } from './canData';
import { AnsweringGraph } from './AnsweringGraph';
import { CanHelp } from './CanHelp';
import { CanLights } from './CanLights';
import { Led } from './Led';
import { lightFor } from './lights';
import '../health/health.css';
import './can.css';

const VERDICT_ICON = { ok: '✓', warn: '!', fail: '✕' };

export function CanBusPage() {
  return <HealthBoundary label="CAN Bus"><CanBusContent /></HealthBoundary>;
}

function CanBusContent() {
  const robot = usePitConnection();
  const [server, setServer] = useState('1405');
  const [actionError, setActionError] = useState<string | null>(null);
  const started = robot.status === 'connected';
  const poll = usePolling('/api/can/live', started, parseCanReport, 400);
  const report = poll.data;

  useEffect(() => {
    // Cancel StrictMode's probe mount, as Health Check does.
    let cancelled = false;
    void Promise.resolve().then(() => { if (!cancelled) void robot.connect('1405', 'AdvantageKit'); });
    return () => { cancelled = true; };
  }, []);

  const post = useCallback(async (path: string) => {
    try {
      await requestJson(path, { method: 'POST' });
      setActionError(null);
    } catch (e) { setActionError(errorMessage(e)); }
  }, []);

  const notices = [actionError, robot.status === 'error' ? robot.error : null, started ? poll.error : null, ...poll.warnings]
    .filter((m): m is string => Boolean(m));

  return (
    <div className="health can">
      <div className="health__head"><h1 className="health__title">CAN Bus</h1><CanHelp /><CanLights /></div>
      <div className="health__connect can__connect">
        <input className="health__input" aria-label="Team number or IP address" value={server}
          onChange={(e) => setServer(e.target.value)} disabled={started || robot.status === 'connecting'} />
        {started
          ? <button className="health__btn" onClick={() => void robot.disconnect()}>Disconnect</button>
          : <button className="health__btn health__btn--primary" disabled={!server.trim() || robot.status === 'connecting'}
              onClick={() => void robot.connect(server.trim(), 'AdvantageKit')}>
              {robot.status === 'connecting' ? 'Connecting…' : 'Connect'}
            </button>}
        {report?.monitoring != null && (
          <button className={`health__btn${report.monitoring ? '' : ' health__btn--primary'}`}
            onClick={() => void post(`/api/can/monitoring?on=${!report.monitoring}`)}>
            {report.monitoring ? 'Stop monitoring' : 'Start monitoring'}
          </button>
        )}
        {report?.monitoring && (
          <button className="health__btn" onClick={() => void post('/api/can/reset')}>Clear drops</button>
        )}
      </div>
      {notices.length > 0 && <div className="health__notification" role="alert"><ul>{notices.map((m) => <li key={m}>{m}</li>)}</ul></div>}

      {!started && robot.status !== 'connecting' && <div className="health__empty">Connect to the robot to see its CAN bus.</div>}
      {started && !report && !poll.error && <div className="health__empty">Waiting for the robot…</div>}
      {report && !poll.stale && report.monitoring === null && (
        <div className="health__empty">This robot code can’t report CAN devices yet. Deploy a build that has CanHealth.java.</div>
      )}
      {report && report.monitoring === false && <div className="health__empty">Start monitoring to see every CAN device.</div>}
      {report?.monitoring && report.buses.length === 0 && <div className="health__empty">Waiting for the first CAN report…</div>}

      {report?.monitoring && report.buses.map((bus) => (
        <HealthBoundary key={bus.bus} label={`Bus ${bus.bus}`} resetKey={bus}>
          <BusCard bus={bus} stale={bus.stale || poll.stale} onIgnore={(id, ignored) =>
            void post(`/api/can/ignore?${new URLSearchParams({ bus: bus.bus, id: String(id), ignored: String(ignored) })}`)} />
        </HealthBoundary>
      ))}
      {report?.monitoring && report.pdh && !poll.stale && <PdhCard pdh={report.pdh} />}
    </div>
  );
}

function BusCard({ bus, stale, onIgnore }: { bus: CanBus; stale: boolean; onIgnore: (id: number, ignored: boolean) => void }) {
  const { diagnosis } = bus;
  const stops = wireOrder(bus);
  const silentCodes = bus.devices.filter((d) => d.connected && !d.codes_known && !bus.ignored.includes(d.id));
  const unplaced = bus.devices.filter((d) => bus.unplaced.includes(d.id) || (bus.chain && bus.ignored.includes(d.id)));
  return (
    <section className={`can-bus${stale ? ' can-bus--stale' : ''}`} aria-label={`CAN bus ${bus.bus}`}>
      <h2 className="can-bus__name">{bus.bus === 'rio' ? 'roboRIO bus' : bus.bus}</h2>
      {stale && <p className="health__warn">The robot stopped sending CAN reports. These are the last readings.</p>}
      <div className={`can-verdict can-verdict--${diagnosis.status}`} role="status">
        <span className="can-verdict__icon" aria-hidden>{VERDICT_ICON[diagnosis.status]}</span>
        <div>
          <strong>{diagnosis.headline}</strong>
          {diagnosis.advice.map((line) => <p key={line}>{line}</p>)}
        </div>
      </div>

      <AnsweringGraph bus={bus} />

      <dl className="can-stats">
        <Stat label="Bus use" value={bus.utilization_pct === null ? '—' : `${bus.utilization_pct.toFixed(0)}%`} />
        <Stat label="Receive errors" value={bus.rec} />
        <Stat label="Transmit errors" value={bus.tec} />
        <Stat label="TX full" value={bus.tx_full} />
        <Stat label="Bus-off count" value={bus.bus_off} />
      </dl>

      <Traffic traffic={bus.traffic} />

      <div className="can-columns">
        <div>
          <h3>{bus.chain ? 'Along the wire' : 'Devices by CAN ID'}</h3>
          {!bus.chain && <p className="health__hint">Add the wiring order to can_wiring.toml to see where a wire is open.</p>}
          <ol className="can-wire">
            {stops.map((stop, i) => (
              <li key={`${i}-${stop.label}`}>
                {stop.breakBefore && <div className="can-wire__break">✂ Check here</div>}
                {stop.device ? <DeviceRow device={stop.device} ignored={bus.ignored} onIgnore={onIgnore} />
                  : <div className="can-stop">{stop.label}</div>}
              </li>
            ))}
          </ol>
          {silentCodes.length > 0 && <p className="health__hint">{silentCodes.map((d) => d.name).join(', ')}: fault codes aren’t being sent,
            so a fault there won’t show here.</p>}
          {unplaced.length > 0 && <>
            <h3>Not in the wiring order</h3>
            <ol className="can-wire">{unplaced.map((d) => <li key={d.id}><DeviceRow device={d} ignored={bus.ignored} onIgnore={onIgnore} /></li>)}</ol>
          </>}
        </div>
        <div>
          <h3>Drops</h3>
          {bus.events.length === 0 ? <p className="health__hint">None yet. Wiggle a connector and watch here.</p> : (
            <ol className="can-events">
              {bus.events.map((e) => (
                <li key={e.time}>
                  <time>{new Date(e.time * 1000).toLocaleTimeString()}</time>
                  <span>{e.bus_wide ? 'Every device' : e.names.join(', ')}
                    {e.busy && e.utilization_pct !== null && <em> · bus {e.utilization_pct.toFixed(0)}% full</em>}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
    </section>
  );
}

function PdhCard({ pdh }: { pdh: NonNullable<CanReport['pdh']> }) {
  const earlier = earlierOnly(pdh);
  return (
    <section className="can-bus" aria-label="Power hub">
      <h2 className="can-bus__name">Power hub (PDH)</h2>
      {pdh.faults.length === 0 && <p className="can-pdh__ok">✓ No faults right now.</p>}
      <Codes faults={pdh.faults} earlier={earlier} light={pdh.light} />
    </section>
  );
}

/** Fault codes in words, and what the light should be doing so nobody has to read it. */
function Codes({ faults, earlier, light }: { faults: CanFault[]; earlier: CanFault[]; light: string | null }) {
  const pattern = lightFor(light);
  return (
    <ul className="can-codes">
      {faults.map((f) => <li key={f.code} className={f.problem ? 'can-codes__problem' : undefined}>{f.meaning}. {f.fix}</li>)}
      {earlier.length > 0 && <li>Earlier: {earlier.map((f) => f.meaning.charAt(0).toLowerCase() + f.meaning.slice(1)).join('; ')}</li>}
      {pattern && <li className="can-codes__light"><Led phases={pattern.phases} size={14} /> Light: {pattern.look.charAt(0).toLowerCase() + pattern.look.slice(1)}</li>}
    </ul>
  );
}

function Stat({ label, value }: { label: string; value: number | string | null }) {
  return <div className="can-stat"><dt>{label}</dt><dd>{value ?? '—'}</dd></div>;
}

function DeviceRow({ device, ignored, onIgnore }: { device: CanDevice; ignored: number[]; onIgnore: (id: number, ignored: boolean) => void }) {
  const state = deviceState(device, ignored);
  const earlier = earlierOnly(device);
  return (
    <div className={`can-device can-device--${state}`}>
      <span className="can-device__icon" aria-hidden>{STATE_ICON[state]}</span>
      <span className="can-device__name">{device.name}</span>
      <span className="can-device__id">{device.kind} {device.id}</span>
      <span className="can-device__state">{stateText(device, state)}</span>
      {(state === 'missing' || state === 'ignored') && (
        <button className="can-device__ignore" onClick={() => onIgnore(device.id, state !== 'ignored')}
          aria-label={`${state === 'ignored' ? 'Stop ignoring' : 'Ignore'} ${device.name}`}>
          {state === 'ignored' ? 'Stop ignoring' : 'Ignore'}
        </button>
      )}
      {(state === 'ok' || state === 'dropped') && (device.faults.length > 0 || earlier.length > 0) &&
        <Codes faults={device.faults} earlier={earlier} light={device.light} />}
    </div>
  );
}

function Traffic({ traffic }: Pick<CanBus, 'traffic'>) {
  if (!traffic) return null;
  if ('message' in traffic) return <p className="health__hint">{traffic.message}</p>;
  return (
    <details className="can-traffic">
      <summary>Captured traffic · ~{traffic.pct.toFixed(1)}% of bus
        · {traffic.rows[0].label} leads at ~{traffic.rows[0].pct.toFixed(1)}%
        {traffic.incomplete && <strong className="health__warn"> · Incomplete capture</strong>}
      </summary>
      <p className="health__hint">Last {traffic.seconds.toFixed(2)} s of received traffic. Expand an address to see its frame IDs.
        Estimates exclude bit stuffing, errors and any traffic the roboRIO missed. An address can include commands to a device.</p>
      {traffic.incomplete && <p className="health__warn">Capture limits reached. Missing frames can change the ranking.</p>}
      <div className="can-rate"><span>Address / frame</span><span>Frames/s</span><span>Est. bus</span></div>
      {traffic.rows.map(row => (
        <details key={row.key}>
          <summary className="can-rate">
            <span>{row.label}</span><span>{row.hz.toFixed(0)}</span><span>{row.pct.toFixed(2)}%</span>
          </summary>
          {row.frames.map(frame => (
            <div key={frame.label} className="can-rate">
              <code>{frame.label}</code><span>{frame.hz.toFixed(1)}</span><span>{frame.pct.toFixed(2)}%</span>
            </div>
          ))}
        </details>
      ))}
    </details>
  );
}
