"""exprunner: run an experiment's plan, run by run, and record what ran.

    python experiment.py                     open the guided picker from the repo root
    python experiment.py analyze PLAN        analyze a saved attempt, including required replay
    python -m exprunner check  PLAN            validate the plan, show each run's command
    python -m exprunner sync   PLAN            build the bench bundle and copy it to the plan's Pis
    python -m exprunner run    PLAN [IDS...]   run the runs not done yet (or just IDS)
    python -m exprunner status PLAN            what's done, failed or still to run

Robot experiments (kind = "robot") also have:
    python -m exprunner doctor PLAN            check the robot, Pis, PhotonVision and LogBench are ready
    python -m exprunner apply  PLAN ID         set PhotonVision to a run's settings, without running it
    python -m exprunner fetch  PLAN            download the robot log for runs that don't have it (run does this once, at the end)
    python -m exprunner finish PLAN            put the cameras back to what they were before the session
    python -m exprunner pv-dump HOST           print what PhotonVision's web socket sends (to debug)
    python -m exprunner link [--board B]       each Pi's Ethernet speed and what the other end of the cable offers

Run python experiment.py at the root or python -m exprunner from tools/exprunner. PLAN is a runs.toml next to an experiment's README.
"""
from __future__ import annotations

import argparse
import sys

from . import attempts, bench, boards, build, guide, robot
from .logbench import DEFAULT_URL, LogBenchClient, LogBenchError
from .manifest import Manifest
from .plan import Plan, PlanError, load
from .remote import Pi, RemoteError


def _pis(plan: Plan, only: list[str] | None = None) -> dict[str, Pi]:
    known = boards.load(plan.robot)
    names = only or plan.boards
    missing = [n for n in names if n not in known]
    if missing:
        raise PlanError(f"boards {missing} aren't in coprocessor/robots.json for robot {plan.robot or '(default)'}")
    return {n: Pi(n, known[n].hosts) for n in names}


def _open(plan: Plan, args, create: bool = False) -> Manifest | None:
    """Pick the attempt folder (see attempts.py) and open its manifest. None if there is no attempt yet and create is False."""
    try:
        att = attempts.resolve(plan.folder, getattr(args, "attempt", None), create=create,
                               expected={r.id: plan.boards_for(r) for r in plan.runs}, force_new=getattr(args, "redo", False))
    except attempts.AttemptError as e:
        raise PlanError(str(e)) from None
    if att is None:
        return None
    plan.attempt_dir = att
    others = [a.name for a in attempts.list_attempts(plan.folder) if a != att]
    fresh = create and not (att / "manifest.json").exists()
    note = f"   (new attempt; earlier: {', '.join(others)})" if (fresh and others) else \
        f"   (others: {', '.join(others)})" if others else ""
    print(f"attempt: {att.name}{note}")
    return Manifest.open(att, plan.experiment)


def cmd_check(plan: Plan, args) -> int:
    if plan.kind == "robot":
        return _check_robot(plan)
    known = boards.load(plan.robot)
    print(f"{plan.experiment}  ({plan.kind}, boards: {', '.join(plan.boards)})")
    for b in plan.boards:
        if b not in known:
            print(f"  ! board {b} isn't in robots.json")
    for r in plan.runs:
        print(f"\n{r.id}  {r.what}")
        if r.prompt:
            print(f"  prompt: {r.prompt}")
        print(f"  on: {', '.join(plan.boards_for(r))}")
        print(f"  $ {bench.command(plan, r)}")
    return 0


def cmd_sync(plan: Plan, args) -> int:
    pis = _pis(plan, args.board)
    bench.sync(pis.values())
    print("synced: " + ", ".join(pis))
    return 0


def cmd_status(plan: Plan, args) -> int:
    m = _open(plan, args)
    if m is None:
        print("no attempts yet: `run` starts one")
        return 0
    if plan.kind == "robot":
        return _status_robot(plan, args, m)
    width = max(len(r.id) for r in plan.runs)
    for r in plan.runs:
        cells = []
        for b in plan.boards_for(r):
            e = m.entry(r.id, b)
            cells.append(f"{b}: {e['status'] + ' ' + e['finished'] if e else 'to do'}")
        print(f"{r.id:<{width}}  {' | '.join(cells)}   {r.what}")
    return 0


def cmd_run(plan: Plan, args) -> int:
    if plan.kind == "robot":
        return _run_robot(plan, args)
    runs = [plan.run(i) for i in args.ids] if args.ids else plan.runs
    m = _open(plan, args, create=True)
    pis = _pis(plan, args.board)
    todo = []
    for r in runs:
        targets = [b for b in plan.boards_for(r) if b in pis and (args.ids or not m.done(r.id, b))]
        if targets:
            todo.append((r, targets))
    if not todo:
        print("nothing to run: every run is done (use `run PLAN ID` or --redo to run again)")
        return 0
    for p in pis.values():
        p.connect()
    if not args.no_sync:
        bench.sync(pis.values())
    git = build.git_describe()
    failed = 0
    for r, targets in todo:
        print(f"\n=== {r.id}: {r.what or r.step}")
        if r.prompt and not args.yes:
            input(f"► {r.prompt}\n  Press Enter when ready (Ctrl+C to stop) ")
        for b in targets:
            if not bench.run_on(plan, r, pis[b], m, git):
                failed += 1
                if not args.keep_going:
                    print("\nstopped after a failure (use --keep-going to carry on); `status` shows what's left")
                    return 1
    print(f"\ndone: {len(todo)} run(s), {failed} failed. Results under {plan.out_dir / 'data'}")
    return 1 if failed else 0


# ------------------------------------------------------------------------------ robot plans

def _check_robot(plan: Plan) -> int:
    known = boards.load(plan.robot)
    print(f"{plan.experiment}  (robot, routine {plan.routine})")
    for pi, cam in plan.cameras:
        flag = "" if pi in known else "   ! not in coprocessor/robots.json"
        print(f"  camera {pi}/{cam}{flag} (device {plan.video_nodes.get(cam, 'auto')})")
    if plan.require_calibration:
        print("  require matching PhotonVision calibration")
    if plan.cameras and not any(plan.settings_for(r) for r in plan.runs):
        print("  observe only: no camera changes")
    print("  defaults: " + (", ".join(f"{k}={v}" for k, v in plan.defaults.items()) or "(none)"))
    for name, st in plan.settings.items():
        print(f"  setting {name}: " + ", ".join(f"{k}={v}" for k, v in st.items()))
    for r in plan.runs:
        print(f"\n{r.id}  {r.what}")
        for cam, full in plan.settings_for(r).items():
            print(f"  {cam}: " + ", ".join(f"{k}={v}" for k, v in full.items()))
        if r.switches:
            print("  switches: " + ", ".join(f"{k}={v}" for k, v in r.switches.items()))
        if r.prompt:
            print(f"  prompt: {r.prompt}")
        for k, q in r.ask.items():
            print(f"  asks {k}: {q}")
    return 0


def _status_robot(plan: Plan, args, m: Manifest) -> int:
    width = max(len(r.id) for r in plan.runs)
    for r in plan.runs:
        e = m.entry(r.id, robot.BOARD)
        state = f"{e['status']} {e.get('finished', '')}" if e else "to do"
        if e and e.get("log_pending"):
            state += " (log not fetched)"
        log = (e or {}).get("log") or {}
        extra = f"  {log.get('name', '')}" if log else ""
        use = ", ".join([f"{c}={n}" for c, n in r.use.items()] + [f"{k}={v}" for k, v in r.switches.items()])
        print(f"{r.id:<{width}}  {state:<28}{use}{extra}")
    base = m.data.get("restore", m.data.get("baseline"))
    if base or m.data.get("baseline_switches"):
        print("\nCameras and switches were changed from their baseline; `finish` puts them back:")
        for cam, b in (base or {}).items():
            print(f"  {cam}: " + ", ".join(f"{k}={v}" for k, v in b.items()))
        for k, v in (m.data.get("baseline_switches") or {}).items():
            print(f"  switch {k}: {v}")
    return 0


def _robot_session(plan: Plan, args, need_logbench: bool = False) -> robot.Session:
    from .robotlink import LinkError, NtLink

    known = boards.load(plan.robot)
    missing = [pi for pi, _c in plan.cameras if pi not in known]
    if missing:
        raise PlanError(f"boards {missing} aren't in coprocessor/robots.json for robot {plan.robot or '(default)'}")
    link = None
    if not args.no_robot:
        try:
            host, _, port = (args.nt or "").partition(":")      # --nt HOST or HOST:PORT
            link = NtLink(host=host or None, team=args.team, port=int(port) if port else 0)
        except LinkError as e:
            raise PlanError(str(e)) from None
        print(f"connected to the robot's NetworkTables ({link.target})")
    lb = None
    if need_logbench and not args.no_fetch and getattr(args, "fetch", "each") != "none":
        lb = LogBenchClient(args.logbench)
        try:
            lb.ping()
        except LogBenchError as e:
            raise PlanError(str(e)) from None
    s = robot.Session(plan=plan, link=link, pi_hosts={n: list(b.hosts) for n, b in known.items()}, logbench=lb)
    s.apply_settings = not getattr(args, "manual", False)
    s.fetch = getattr(args, "fetch", "each")
    s.with_pi = getattr(args, "with_pi", False)
    return s


def _run_robot(plan: Plan, args) -> int:
    runs = [plan.run(i) for i in args.ids] if args.ids else plan.runs
    m = _open(plan, args, create=True)
    todo = [r for r in runs if args.ids or not m.done(r.id, robot.BOARD)]
    if not todo:
        print("nothing to run: every run is done (use `run PLAN ID` or --redo to run again)")
        return 0
    s = _robot_session(plan, args, need_logbench=True)
    return collect_robot(plan, args, m, s, todo)


def collect_robot(plan, args, m, s, todo):
    if s.link is None:
        print("(no robot link: settings can't be checked from the Pis; you mark each run with Enter)")
    git = build.git_describe()
    failed = 0
    guided = getattr(args, "cmd", None) == "guide"
    for number, r in enumerate(todo, 1):
        if guided:
            print(f"\nRun {number} of {len(todo)}")
        if not robot.run_one(s, r, m, git):
            failed += 1
            if not args.keep_going:
                if not guided:
                    print("\nstopped after a failure (use --keep-going to carry on); `status` shows what's left")
                return 1
    if s.fetch == "end" and not robot.fetch_pending(s, m):
        return 1
    print(f"\ndone: {len(todo)} run(s), {failed} failed.")
    if guided:
        return 1 if failed else 0
    if m.data.get("restore") or m.data.get("baseline_switches"):
        print("Run `finish` to restore the controlled settings and switches.")
    print("Check logs and run windows before leaving the robot.")
    return 1 if failed else 0


def cmd_fetch(plan: Plan, args) -> int:
    if plan.kind != "robot":
        raise PlanError("`fetch` is for robot plans")
    m = _open(plan, args)
    if m is None:
        raise PlanError("no attempts yet: nothing to fetch")
    args.no_robot = True                  # fetching needs LogBench, not the robot link
    s = _robot_session(plan, args, need_logbench=True)
    if s.logbench is None:
        raise PlanError("fetching is switched off (--no-fetch / --fetch none)")
    return 0 if robot.fetch_pending(s, m) else 1


def cmd_doctor(plan: Plan, args) -> int:
    if plan.kind != "robot":
        raise PlanError("`doctor` is for robot plans")
    s = _robot_session(plan, args, need_logbench=True)
    return 0 if robot.doctor(s) else 1


def cmd_apply(plan: Plan, args) -> int:
    if plan.kind != "robot":
        raise PlanError("`apply` is for robot plans")
    s = _robot_session(plan, args)
    robot.apply_only(s, plan.run(args.id), _open(plan, args, create=True))
    return 0


def cmd_finish(plan: Plan, args) -> int:
    if plan.kind != "robot":
        raise PlanError("`finish` is for robot plans")
    m = _open(plan, args)
    if m is None:
        raise PlanError("no attempts yet: nothing to restore")
    s = _robot_session(plan, args)
    return restore(s, m)


def restore(s, m):
    ok = robot.finish(s, m)
    if ok and m.data.get("baseline_recorded"):
        for k in ("baseline", "baseline_switches", "baseline_recorded", "restore", "last_read_back"):
            m.data.pop(k, None)
        m.save()
    return 0 if ok else 1


def cmd_link(args) -> int:
    from . import link

    known = boards.load(None)
    names = args.board or list(known)
    missing = [n for n in names if n not in known]
    if missing:
        raise PlanError(f"boards {missing} aren't in coprocessor/robots.json")
    for n in names:
        pi = Pi(n, known[n].hosts)
        try:
            links = link.check(pi)
        except RemoteError as e:
            print(f"{n}: {e}")
            continue
        print(f"{n} ({pi.host}):")
        for lk in links or []:
            print("  " + lk.summary())
            partner = sorted(lk.modes("Link partner advertised link modes"))
            mine = sorted(lk.modes("Advertised link modes"))
            if mine or partner:
                print(f"    this Pi advertises up to {max(mine) if mine else '?'}; "
                      f"the other end up to {max(partner) if partner else 'nothing readable'} Mbit/s")
            v = lk.verdict()
            if v:
                print("    -> " + v)
        if not links:
            print("  no wired interface found")
    return 0


def cmd_pv_dump(args) -> int:
    import json

    from .pv import PvClient, PvError, find_modes

    try:
        with PvClient(args.host) as pv:
            msgs = pv.drain(args.seconds)
    except PvError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"{len(msgs)} message(s) from ws://{args.host}:5800/websocket_data")
    for i, m in enumerate(msgs, 1):
        text = json.dumps(m, default=repr)
        keys = list(m)[:8] if isinstance(m, dict) else type(m).__name__
        print(f"\n[{i}] keys: {keys}\n{text[:args.chars]}{' ...' if len(text) > args.chars else ''}")
    uniques = sorted({d.get("uniqueName") for m in msgs for d in _walk(m) if isinstance(d, dict) and d.get("uniqueName")})
    for u in uniques:
        modes = find_modes(msgs, u)
        print(f"\ncamera {u}: " + (", ".join(f"{i}: {v['width']}x{v['height']} @{v['fps']}" for i, v in sorted(modes.items()))
                                   or "no mode list found"))
    return 0


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _walk(v)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="exprunner", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for mode in ("guide", "analyze"):
        p = sub.add_parser(mode, help="guided session" if mode == "guide" else "analyze a saved attempt offline")
        p.add_argument("plan", nargs="?", help="experiment folder name or runs.toml path")
        p.add_argument("--attempt", help="use this attempt instead of the default")
        if mode == "guide":
            p.add_argument("--redo", action="store_true", help="start a new attempt")
            p.add_argument("--fetch", choices=("each", "end"), default="each")
            p.add_argument("--with-pi", action="store_true")
            p.add_argument("--team", type=int, default=1405)
            p.add_argument("--nt")
            p.set_defaults(ids=[], board=None, no_sync=False, yes=False, keep_going=False,
                           no_robot=False, manual=False, no_fetch=False, logbench=DEFAULT_URL)
    for name, helptext in (("check", "validate the plan and show each run's command or settings"),
                           ("sync", "build the bench bundle and copy it to the Pis"),
                           ("status", "show what's done"),
                           ("run", "run the runs"),
                           ("doctor", "robot plans: check everything a session needs is ready"),
                           ("fetch", "robot plans: download the robot log for runs that don't have it yet"),
                           ("apply", "robot plans: set PhotonVision to a run's settings"),
                           ("finish", "robot plans: put the cameras back to their baseline")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("plan", help="path to runs.toml")
        if name in ("sync", "run"):
            p.add_argument("--board", action="append", help="bench plans: only this board (repeatable)")
        if name == "apply":
            p.add_argument("id", help="the run whose settings to apply")
        if name in ("run", "status", "apply", "finish", "fetch"):
            p.add_argument("--attempt", metavar="NAME", help="the attempt folder under attempts/ (default: `run` continues the "
                           "latest unfinished one or starts today's; the others use the latest)")
        if name == "run":
            p.add_argument("ids", nargs="*", help="run only these run IDs (runs them again if done)")
            p.add_argument("--redo", action="store_true", help="start a new attempt even if the latest one is unfinished")
            p.add_argument("--yes", action="store_true", help="bench plans: don't wait at prompts")
            p.add_argument("--no-sync", action="store_true", help="bench plans: don't copy the bench bundle first")
            p.add_argument("--keep-going", action="store_true", help="carry on after a failed run")
        if name in ("run", "apply", "finish", "doctor", "fetch"):
            g = p.add_argument_group("robot plans")
            g.add_argument("--nt", metavar="HOST", help="the robot's NetworkTables host (default: team 1405; "
                                                       "localhost for the simulator)")
            g.add_argument("--team", type=int, default=1405)
            g.add_argument("--no-robot", action="store_true",
                           help="don't connect to the robot: nothing is checked from the Pis, you press Enter per run")
            g.add_argument("--manual", action="store_true",
                           help="don't send settings to PhotonVision; say what to change and wait for the Pi to show it")
            g.add_argument("--no-fetch", action="store_true", help="don't fetch the log through LogBench (same as --fetch none)")
            g.add_argument("--fetch", choices=("each", "end", "none"), default="each",
                           help="when to download the robot log: after every run (default: each download only "
                                "fetches what the robot wrote since the last, and a crash loses nothing), once after "
                                "the last run, or never")
            g.add_argument("--with-pi", action="store_true",
                           help="include matching Pi JPEGs and manifests (default: robot log only, sufficient for pose solver replay)")
            g.add_argument("--logbench", default=DEFAULT_URL, metavar="URL", help=f"LogBench address ({DEFAULT_URL})")
    lk = sub.add_parser("link", help="each Pi's Ethernet speed, duplex and errors, and what the other end offers")
    lk.add_argument("--board", action="append", help="only this board (repeatable)")
    d = sub.add_parser("pv-dump", help="print what PhotonVision's web socket sends (to debug the runner)")
    d.add_argument("host", help="the Pi, e.g. LeftPi.local")
    d.add_argument("--seconds", type=float, default=2.0)
    d.add_argument("--chars", type=int, default=1500, help="how much of each message to print")
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["run"]:
        argv = ["guide"]
    args = ap.parse_args(argv or ["guide"])
    try:
        if args.cmd in ("guide", "analyze"):
            return guide.dispatch(args)
        if args.cmd == "pv-dump":
            return cmd_pv_dump(args)
        if args.cmd == "link":
            return cmd_link(args)
        plan = guide.select_plan(args.plan)
        return {"check": cmd_check, "sync": cmd_sync, "status": cmd_status, "run": cmd_run,
                "apply": cmd_apply, "finish": cmd_finish, "doctor": cmd_doctor, "fetch": cmd_fetch}[args.cmd](plan, args)
    except (LogBenchError, OSError, PlanError, RemoteError, build.BuildError, robot.RobotRunError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("\nstopped; `status` shows what's done", file=sys.stderr)
        return 130
