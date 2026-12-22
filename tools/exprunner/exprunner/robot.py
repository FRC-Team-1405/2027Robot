"""Robot experiments: set PhotonVision on the Pis, check it took, hand over for an auto, fetch the log.

Per run, in order:
  1. refuse to touch anything while the robot is enabled;
  2. work out each camera's full settings (the plan's defaults + the named setting);
  3. read what each camera is set to now (the Pi publisher, over NetworkTables) and send only the
     differences to PhotonVision's web socket;
  4. read them back until every value matches (or tell the person exactly what to set by hand and wait);
  5. if the run asks for numbers (``ask``, e.g. a tape-measured distance), ask for them;
  6. tell the person to close PhotonVision tabs and enable the auto; notice enable -> disable;
  7. fetch the newest log through LogBench;
  8. write the run into manifest.json: what was asked, what was read back, the enable window (robot time),
     the numbers typed in, the log, and anything that didn't match.

Everything outside the runner (NetworkTables, PhotonVision, LogBench, the keyboard, the clock) is passed
in, so the whole flow is tested end to end without a robot.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import capture, settings as S
from .logbench import LogBenchClient, LogBenchError
from .manifest import Manifest, now_utc
from .plan import Plan, Run
from .pv import PvClient, PvError

BOARD = "robot"            # the manifest "board" for robot plans (one entry per run)


class RobotRunError(RuntimeError):
    pass


@dataclass
class Session:
    plan: Plan
    link: Any                                      # NtLink-like: readback(), robot_state(), now()
    pi_hosts: dict[str, list[str]]                 # Pi name -> hostnames to try for PhotonVision
    logbench: LogBenchClient | None = None
    pv: Callable[[str], PvClient] = PvClient       # host -> client (a context manager)
    ask: Callable[[str], str] = input
    say: Callable[[str], None] = print
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    settle_timeout: float = 20.0                   # how long a setting may take to show up in the readback
    poll: float = 1.0
    fetch: str = "each"                            # "each": after every run (resumes, so cheap); "end": once, after the last
    with_pi: bool = False                          # also download the Pis' vision recordings (large)
    apply_settings: bool = True                    # False: don't send; just verify (and wait for the person)
    wait_for_person: bool = True                   # keep waiting for hand changes instead of failing
    enable_timeout: float = 300.0                  # say so if no enable is seen for this long
    formats: dict = field(default_factory=dict)
    log: list[str] = field(default_factory=list)

    def out(self, text: str) -> None:
        self.log.append(text)
        self.say(text)


# ---------------------------------------------------------------------------- reading the cameras

def readback_all(s: Session) -> dict[str, dict[str, Any]]:
    """{camera: settings} as the Pis report them now (friendly names, plus _unique_name)."""
    if s.link is None:
        return {}
    now = {cam: s.link.readback(pi, cam) for pi, cam in s.plan.cameras}
    if hasattr(s.link, "video_modes"):
        for pi in dict.fromkeys(pi for pi, _ in s.plan.cameras):
            capture.resolve_devices(s, pi, {c: now[c] for board, c in s.plan.cameras if board == pi})
    return now


def check_cameras(s, now, wanted):
    if s.link is None and s.plan.cameras and (s.plan.require_calibration or not wanted):
        raise RobotRunError("camera observation requires a NetworkTables connection")
    for cam, rb in now.items():
        issue = capture.problem(rb, s.plan.require_calibration, wanted.get(cam, {}).get(S.MODE_KEY))
        if issue:
            raise RobotRunError(f"{cam}: {issue}")


def snapshot(readbacks):
    """Keep the full publisher pipeline alongside the common fields, without printing it in doctor."""
    out = {}
    for cam, rb in readbacks.items():
        out[cam] = public(rb)
        if "_pipeline_json" in rb:
            out[cam]["pipeline_json"] = rb["_pipeline_json"]
    return out


def changes(previous, current):
    """Compare saved settings, including fields the plan never writes."""
    diff = {}
    for cam, old in previous.items():
        new = current.get(cam, {})
        changed = [f"{k}: {old.get(k)!r} -> {new.get(k)!r}" for k in sorted(old.keys() | new.keys())
                   if k != "pipeline_json" and not k.startswith("_") and old.get(k) != new.get(k)]
        if changed:
            diff[cam] = ", ".join(changed)
    return diff


def plan_switch_names(plan: Plan) -> list[str]:
    return sorted({n for r in plan.runs for n in r.switches})


def switches_now(s: Session, names: list[str]) -> dict[str, bool | None]:
    return {n: (s.link.switch(n) if s.link is not None else None) for n in names}


def apply_switches(s: Session, wanted: dict[str, bool]) -> dict[str, bool]:
    """Set robot-code experiment switches and wait until the robot reports them. Returns the read-back values."""
    if not wanted:
        return {}
    if s.link is None:
        raise RobotRunError("this run flips robot-code switches, which needs the robot link (don't use --no-robot)")
    now = switches_now(s, list(wanted))
    missing = [n for n, v in now.items() if v is None]
    if missing:
        raise RobotRunError(
            f"the robot isn't publishing {', '.join(S.SWITCH_PREFIX + n for n in missing)}: the code on the robot doesn't have "
            "that switch (deploy the branch that has it; look in ExperimentSwitches.java) or the robot code isn't running")
    for n, v in wanted.items():
        if now[n] != v:
            s.out(f"  switch {n}: {now[n]} -> {v}")
            s.link.set_switch(n, v)
    start = s.clock()
    while True:
        got = switches_now(s, list(wanted))
        if all(got[n] == v for n, v in wanted.items()):
            if any(now[n] != v for n, v in wanted.items()):
                s.out("  switches confirmed from the robot: " + ", ".join(f"{n}={v}" for n, v in wanted.items()))
            else:
                s.out("  switches already as asked: " + ", ".join(f"{n}={v}" for n, v in wanted.items()))
            return {n: bool(v) for n, v in got.items()}
        if s.clock() - start > min(s.settle_timeout, 10.0):
            raise RobotRunError("switches didn't take: " + ", ".join(
                f"{n} wanted {wanted[n]} but is {got[n]}" for n in wanted if got[n] != wanted[n]))
        s.sleep(0.2)


def public(settings: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in settings.items() if not k.startswith("_")}


def require_disabled(s: Session) -> None:
    if s.link is None:
        return
    st = s.link.robot_state()
    if st and st[0]:
        raise RobotRunError("the robot is enabled. Disable it first: the runner doesn't change cameras while it's enabled.")


# ---------------------------------------------------------------------------- applying settings

def _pending(wanted: dict[str, dict[str, Any]], now: dict[str, dict[str, Any]]) -> dict[str, list]:
    return {cam: d for cam, want in wanted.items() if (d := S.differences(want, now.get(cam, {})))}


def _hosts(s: Session, pi: str) -> list[str]:
    return s.pi_hosts.get(pi) or [pi + ".local"]


def send(s: Session, wanted: dict[str, dict[str, Any]], pending: dict[str, list]) -> list[str]:
    """Send the differing settings over PhotonVision's web socket. Returns problems (empty = sent)."""
    problems: list[str] = []
    now = readback_all(s)
    by_pi: dict[str, list[str]] = {}
    for pi, cam in s.plan.cameras:
        if cam in pending:
            by_pi.setdefault(pi, []).append(cam)
    for pi, cams in by_pi.items():
        last_err = ""
        for host in _hosts(s, pi):
            try:
                with s.pv(host) as pv:
                    pv.drain()
                    for cam in cams:
                        unique = now.get(cam, {}).get("_unique_name")
                        if not unique:
                            problems.append(f"{cam}: the Pi publisher hasn't reported its PhotonVision name "
                                            f"(is the publisher running on {pi}?)")
                            continue
                        change = {k: wanted[cam][k] for k, _w, _g in pending[cam]}
                        idx = pv.mode_index(unique, change[S.MODE_KEY]) if S.MODE_KEY in change else None
                        pv.apply(unique, change, idx)
                        s.out(f"  sent to {pi}/{cam}: " + ", ".join(f"{k}={v}" for k, v in change.items()))
                    pv.drain(0.5)
                last_err = ""
                break
            except PvError as e:
                last_err = str(e)
        if last_err:
            problems.append(f"{pi}: {last_err}")
    return problems


def apply_and_verify(s: Session, wanted: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Make every camera match `wanted`, confirmed by the readback. Returns the final readback.
    Raises RobotRunError if it can't (and the person isn't being waited for)."""
    if s.link is None:
        s.out("  no robot link, so nothing can be confirmed from the Pis. Set these in the PhotonVision UI:")
        for cam, want in wanted.items():
            s.out(f"      {cam}: " + ", ".join(f"{k} = {v}" for k, v in want.items()))
        s.ask("  Press Enter when both cameras are set ")
        return {}
    now = readback_all(s)
    pending = _pending(wanted, now)
    if not pending:
        s.out("  settings already match")
        return now
    for cam, diffs in pending.items():
        s.out(f"  {cam}: change " + S.describe(diffs))
    manual_note = ""
    if s.apply_settings:
        problems = send(s, wanted, pending)
        if problems:
            manual_note = "; ".join(problems)
            s.out(f"  couldn't set it automatically ({manual_note})")
    shown_manual = False
    start = s.clock()
    last_shown: dict[str, str] = {}
    while True:
        now = readback_all(s)
        pending = _pending(wanted, now)
        if not pending:
            s.out("  settings confirmed from the Pi publisher: " + ", ".join(
                f"{cam}: " + ", ".join(f"{k}={v}" for k, v in want.items()) for cam, want in wanted.items()))
            return now
        waited = s.clock() - start
        if waited > s.settle_timeout:
            if not s.wait_for_person:
                raise RobotRunError("settings didn't take: " + "; ".join(
                    f"{cam}: {S.describe(d)}" for cam, d in pending.items()))
            if not shown_manual:
                shown_manual = True
                s.out("  ► These didn't take. Set them by hand in the PhotonVision UI; the runner will see it "
                      "from the Pi publisher and carry on (Ctrl+C to stop):")
                for cam, d in pending.items():
                    for k, w, g in d:
                        s.out(f"      {cam}: {k} -> {w}   (now {g})")
        text = {cam: S.describe(d) for cam, d in pending.items()}
        if text != last_shown and waited > 3:
            last_shown = text
            s.out("  waiting for: " + "; ".join(f"{cam}: {t}" for cam, t in text.items()))
        s.sleep(s.poll)


# ---------------------------------------------------------------------------- numbers the person types in

def ask_values(s: Session, questions: dict[str, str]) -> dict[str, float | None]:
    """Ask for each number (a tape measurement, say). Blank means "none" (stored as null); anything else
    that isn't a number is asked again. Returns {key: value}."""
    out: dict[str, float | None] = {}
    for key, question in questions.items():
        while True:
            text = s.ask(f"  ► {question} (a number; blank if none): ").strip()
            if not text:
                out[key] = None
                break
            try:
                out[key] = float(text.replace(",", "."))
                break
            except ValueError:
                s.out(f"    {text!r} isn't a number")
    return out


# ---------------------------------------------------------------------------- handing over

def wait_for_enable_window(s: Session) -> tuple[float | None, float | None, bool | None]:
    """Block until the robot enables and then disables. Returns (t_enable, t_disable, was_auto) in robot time.
    Without a robot link, press Enter when the run starts and again when it ends (times are None)."""
    if s.link is None or s.link.robot_state() is None:
        s.ask("  Press Enter when the run starts ")
        s.ask("  Press Enter when it's finished ")
        return None, None, None
    start = s.clock()
    warned = False
    while True:
        st = s.link.robot_state()
        if st and st[0]:
            t0, was_auto = s.link.now(), st[1]
            s.out(f"  enabled ({'auto' if was_auto else 'teleop/test'}) ...")
            break
        if not warned and s.clock() - start > s.enable_timeout:
            warned = True
            s.out("  (still waiting for the robot to enable. Ctrl+C to stop, or rerun with --no-robot "
                  "to mark the run with Enter instead)")
        s.sleep(0.1)
    while True:
        st = s.link.robot_state()
        if st and not st[0]:
            t1 = s.link.now()
            break
        s.sleep(0.1)
    s.out(f"  disabled ({t1 - t0:.1f} s)")
    return t0, t1, was_auto


def fetch_log(s: Session) -> tuple[dict | None, str | None]:
    if s.logbench is None:
        return None, None
    try:
        res = s.logbench.fetch_newest(on_phase=lambda t: s.out(f"  {t}"), with_pi=s.with_pi)
        return res, None
    except LogBenchError as e:
        return None, str(e)


def _log_entry(res: dict) -> dict:
    return {"name": res.get("name"), "path": res.get("log"), "pi_sessions": res.get("pi_sessions"),
            "warnings": res.get("warnings"), "size_bytes": res.get("rio_size_bytes"),
            "fetch_seconds": res.get("seconds")}


def fetch_pending(s: Session, manifest: Manifest) -> bool:
    """One download for every ok run that doesn't have its log yet. All runs of a session are in the same
    log (the robot code wasn't restarted), told apart by their enable windows in the manifest. Returns True
    if there was nothing pending or the fetch worked."""
    pending = [(rid, b[BOARD]) for rid, b in manifest.data["runs"].items()
               if BOARD in b and b[BOARD].get("status") == "ok" and b[BOARD].get("log_pending")]
    if not pending or s.logbench is None:
        return True
    s.out(f"\nfetching the robot log once for {len(pending)} run(s) ...")
    res, err = fetch_log(s)
    for rid, entry in pending:
        if res:
            entry["log"] = _log_entry(res)
            entry.pop("log_pending", None)
            entry.pop("fetch_error", None)
        else:
            entry["fetch_error"] = err
    manifest.save()
    if res:
        size = res.get("rio_size_bytes")
        s.out(f"  fetched {res.get('name')}" + (f" ({size / 1e6:.1f} MB)" if size else "") + f" in {res.get('seconds')} s")
        # a robot restart between runs puts them in different logs; the newest one can only hold the later ones
        t_max = max((e.get("enable_window") or {}).get("t_enable") or 0 for _r, e in pending)
        t_min = min((e.get("enable_window") or {}).get("t_enable") or 0 for _r, e in pending)
        if t_min and t_max and t_min > t_max:
            s.out("  (note: robot time ran backwards between runs: the robot restarted. Earlier runs are in an older log)")
        return True
    s.out(f"  !! couldn't fetch the log: {err}. `python -m exprunner fetch PLAN` retries it.")
    return False


# ---------------------------------------------------------------------------- one run

def save_restore(s, run, manifest, before):
    """Save each controlled field before its first use, including standalone apply commands."""
    data = manifest.data
    if not data.get("baseline_recorded"):
        data["baseline_recorded"] = True
        data["baseline"] = {c: public(v) for c, v in before.items()}
        data["baseline_switches"] = {}
    for name, value in switches_now(s, list(run.switches)).items():
        if value is not None:
            data["baseline_switches"].setdefault(name, value)
    restore = data.setdefault("restore", {})
    for cam, values in s.plan.settings_for(run).items():
        for key in values:
            if key not in before[cam]:
                raise RobotRunError(f"{cam}: cannot save {key} for restoration")
            restore.setdefault(cam, {}).setdefault(key, before[cam][key])
    manifest.save()


def run_one(s: Session, run: Run, manifest: Manifest, git: dict | None = None) -> bool:
    plan = s.plan
    wanted = plan.settings_for(run)
    s.out(f"\n=== {run.id}: {run.what or ', '.join(f'{c}={n}' for c, n in run.use.items())}")
    entry: dict[str, Any] = {"status": "failed", "kind": "robot", "routine": plan.routine, "use": run.use,
                             "asked": wanted, "started": now_utc(), "git": git or {}}
    try:
        require_disabled(s)
        before = readback_all(s)
        check_cameras(s, before, wanted)
        if s.link is not None:
            save_restore(s, run, manifest, before)
            drift = changes(manifest.data.get("last_read_back", {}), before)
            if drift:
                entry["drifted_between_runs"] = drift
                s.out(f"  !! settings changed between runs: {drift}")
        if run.switches:
            entry["switches_asked"] = dict(run.switches)
        final = apply_and_verify(s, wanted) if wanted else before
        check_cameras(s, final, wanted)
        entry["read_back"] = snapshot(final)
        if run.switches:
            entry["switches_read_back"] = apply_switches(s, run.switches)
        if run.prompt:
            s.out(f"  {run.prompt}")
        if run.ask:
            entry["recorded"] = ask_values(s, run.ask)
        s.out(f"  ► Close any PhotonVision tabs. Enable {plan.routine} now; disable when it's done.")
        t0, t1, was_auto = wait_for_enable_window(s)
        entry["enable_window"] = {"t_enable": t0, "t_disable": t1, "autonomous": was_auto}
        # the readback again: the settings must still be what we asked for after the run
        after = readback_all(s) if s.link is not None else {}
        entry["read_back_after"] = snapshot(after)
        if s.link is not None:
            manifest.data["last_read_back"] = entry["read_back_after"]
        drift = changes(entry["read_back"], after)
        for cam, rb in after.items():
            issue = capture.problem(rb, plan.require_calibration)
            if issue:
                drift[cam] = issue
        if run.switches and s.link is not None:
            for n, v in run.switches.items():
                if s.link.switch(n) != v:
                    drift[f"switch {n}"] = f"wanted {v} but is {s.link.switch(n)}"
        if drift:
            entry["drifted_during_run"] = drift
            s.out("  !! settings changed during the run: " + "; ".join(f"{c}: {t}" for c, t in drift.items()))
        res = err = None
        if s.fetch == "each":
            res, err = fetch_log(s)
            if res:
                entry["log"] = _log_entry(res)
                s.out(f"  fetched {res.get('name')} in {res.get('seconds')} s")
            elif err:
                entry["fetch_error"] = err
                s.out(f"  !! couldn't fetch the log: {err}")
        elif s.fetch == "end" and s.logbench is not None:
            entry["log_pending"] = True           # fetched once after the last run (or by `fetch`)
        entry["status"] = "ok" if (res or s.logbench is None or entry.get("log_pending")) and not drift else "failed"
    except (RobotRunError, PvError) as e:
        entry["error"] = str(e)
        s.out(f"  !! {e}")
    finally:
        entry["finished"] = now_utc()
        manifest.record(run.id, BOARD, entry)
    s.out(f"{run.id}: {entry['status']}")
    return entry["status"] == "ok"


# ---------------------------------------------------------------------------- the other commands

def apply_only(s: Session, run: Run, manifest: Manifest | None = None) -> None:
    require_disabled(s)
    before = readback_all(s)
    check_cameras(s, before, s.plan.settings_for(run))
    if manifest is not None and s.link is not None:
        save_restore(s, run, manifest, before)
    if s.plan.settings_for(run):
        final = apply_and_verify(s, s.plan.settings_for(run))
        check_cameras(s, final, s.plan.settings_for(run))
    apply_switches(s, run.switches)


def finish(s: Session, manifest: Manifest) -> bool:
    """Restore only fields controlled by this session."""
    base = manifest.data.get("restore")
    if base is None and manifest.data.get("baseline"):
        # Older manifests only recorded the complete baseline and per-run requests.
        base = {}
        for run in manifest.data["runs"].values():
            for cam, values in run.get(BOARD, {}).get("asked", {}).items():
                saved = manifest.data["baseline"].get(cam, {})
                base.setdefault(cam, {}).update({k: saved[k] for k in values if k in saved})
    base_sw = manifest.data.get("baseline_switches")
    if not base and not base_sw:
        s.out("nothing to restore")
        return True
    require_disabled(s)
    if base:
        wanted = {cam: {k: v for k, v in b.items() if k in S.SETTING_KEYS} for cam, b in base.items()}
        s.out("restoring the settings the cameras had before the first run:")
        check_cameras(s, readback_all(s), wanted)
        apply_and_verify(s, wanted)
    if base_sw:
        s.out("restoring the robot-code switches to what they were before the first run:")
        apply_switches(s, base_sw)
    return True


# ---------------------------------------------------------------------------- doctor

def doctor(s: Session) -> bool:
    """Check everything a session needs before the robot is involved. Prints one line per check and
    returns True if all passed. Run it first: it is the quickest way to find what is not set up."""
    ok_all = True

    def line(ok: bool, text: str) -> None:
        nonlocal ok_all
        ok_all = ok_all and ok
        s.out(("  ok   " if ok else "  FAIL ") + text)

    s.out("checking what a session needs:")
    if s.link is None:
        line(False, "robot NetworkTables: not connected (--no-robot), so settings can't be confirmed from the Pis")
    else:
        line(True, f"robot NetworkTables: connected ({getattr(s.link, 'target', '')})")
        st = s.link.robot_state()
        line(st is not None, "Driver Station control word (/FMSInfo): " +
             (f"enabled={st[0]}" if st else "not published; the runner can't see enable/disable (use --no-robot)"))
        if st and st[0]:
            line(False, "the robot is ENABLED; disable it before a session")
    requests = [s.plan.settings_for(run) for run in s.plan.runs]
    if not any(requests):
        line(True, "no camera changes requested")
    names = plan_switch_names(s.plan)
    if names and s.link is not None:
        for n, v in switches_now(s, names).items():
            line(v is not None, f"switch {n}: " + (f"the robot reports {v}" if v is not None else
                 f"the robot isn't publishing {S.SWITCH_PREFIX}{n}: deploy the code that has this switch, and start it"))
    now = readback_all(s) if s.link else {}
    for pi, cam in s.plan.cameras:
        rb = now.get(cam, {})
        if not rb.get("_unique_name"):
            line(False, f"{pi}/{cam}: the Pi publisher isn't reporting this camera (is orangepi-nt-publisher running on {pi}?)")
            continue
        values = [request[cam] for request in requests if cam in request]
        modes = sorted({v[S.MODE_KEY] for v in values if S.MODE_KEY in v})
        missing = sorted({key for v in values for key in v if key not in rb})
        if missing:
            line(False, f"{pi}/{cam}: cannot save for restoration: {', '.join(missing)}")
        details = ", ".join(f"{k}={v}" for k, v in public(rb).items() if k != S.MODE_KEY)
        issue = capture.problem(rb, s.plan.require_calibration)
        line(not issue, f"{pi}/{cam}: reports {rb.get('camera_mode')}, {details}" +
             (f" ({issue})" if issue else " (calibration matches)" if s.plan.require_calibration else ""))
        if s.plan.require_calibration:
            for mode in modes:
                problem = capture.problem(rb, True, mode)
                if problem:
                    line(False, f"{pi}/{cam}: {problem}")
        if values and s.apply_settings:
            for host in _hosts(s, pi):
                try:
                    with s.pv(host) as pv:
                        pv.drain()
                        found = []
                        for mode in modes:
                            found.append(f"{mode} = #{pv.mode_index(rb['_unique_name'], mode)}")
                    line(True, f"{pi}: PhotonVision reachable at {host}; camera modes: " + "; ".join(found))
                    break
                except PvError as e:
                    last = str(e)
            else:
                line(False, f"{pi}: {last}   (--manual still works: you change settings in the UI, the runner checks)")
    if s.logbench is None:
        line(False, "LogBench: not checked (--no-fetch)")
    else:
        try:
            s.logbench.ping()
            line(True, f"LogBench: running at {s.logbench.base}")
        except LogBenchError as e:
            line(False, str(e))
    s.out("all good" if ok_all else "fix the FAIL lines above, then run again")
    return ok_all
