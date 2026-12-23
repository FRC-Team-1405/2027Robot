"""Guided sessions and offline analysis. No robot connections in the analysis path."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from . import attempts, robot
from .boards import REPO
from .logbench import LogBenchClient, LogBenchError
from .plan import PlanError, load


def choose(title, labels):
    print(f"\n{title}")
    for i, label in enumerate(labels, 1):
        print(f"  {i:2}  {label}")
    while True:
        answer = input("Number or Q to quit > ").strip().lower()
        if answer == "q":
            return None
        if answer.isdecimal() and 1 <= int(answer) <= len(labels):
            return int(answer) - 1
        print(f"Choose 1–{len(labels)} or Q.")


def select_plan(value):
    if value and (Path(value).is_file() or value.endswith(".toml")):
        return load(value)
    base = REPO / "docs" / "experiments"
    paths = sorted(base.glob("*/*/runs.toml"))
    if value:
        matches = [p for p in paths if p.parent.name == value or p.parent.relative_to(base).as_posix() == value]
        if len(matches) != 1:
            raise PlanError(f"Unknown or ambiguous experiment {value!r}. Use the picker or a runs.toml path.")
        return load(matches[0])
    labels = []
    for path in paths:
        plan = load(path)
        analysis = "" if (plan.folder / "analyze.py").is_file() else " · collection only"
        labels.append(f"{path.parent.relative_to(base).as_posix()} · {plan.kind} · {len(plan.runs)} runs{analysis}")
    index = choose("Experiment Runner", labels)
    return load(paths[index]) if index is not None else None


@contextmanager
def logbench():
    """Reuse an existing server, or own a temporary one for the duration of collection."""
    client = LogBenchClient()
    server = None
    try:
        try:
            client.ping()
        except LogBenchError:
            print("Starting LogBench…", flush=True)
            server = subprocess.Popen([sys.executable, "logbench.py"], cwd=REPO,
                                      env={**os.environ, "LOGBENCH_QUIET": "1"})
            deadline = time.monotonic() + 25
            while True:
                if server.poll() is not None or time.monotonic() >= deadline:
                    raise PlanError("LogBench did not start. Check tools/logbench/requirements.txt and port 8765.")
                try:
                    client.ping()
                    break
                except LogBenchError:
                    time.sleep(.25)
        root = client.log_root().resolve()
        expected = (REPO / "logs").resolve()
        if not root.is_relative_to(expected):
            raise PlanError(f"LogBench is serving {root}. Select {expected} in LogBench before running.")
        yield
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def analyze(plan, manifest):
    script = plan.folder / "analyze.py"
    if not script.is_file():
        print(f"Collection only. Review {manifest.path} in the attempt folder.")
        return 0
    logs = {}
    for run in plan.runs:
        for board in plan.boards_for(run):
            entry = manifest.entry(run.id, board) or {}
            if entry.get("status") != "ok":
                raise PlanError(f"{run.id} on {board} is incomplete. Resume this attempt before analysis.")
            if board == robot.BOARD:
                name = (entry.get("log") or {}).get("name")
                if entry.get("log_pending"):
                    raise PlanError(f"{run.id} still needs a download. With the same robot log active, run "
                                    f"python experiment.py guide {plan.folder.name} --attempt {manifest.path.parent.name} --fetch end")
                if not name:
                    raise PlanError(f"{run.id} has no log. Check the download in {manifest.path}.")
                if name in logs:
                    continue
                hits = list((REPO / "logs").rglob(Path(name).name))
                if len(hits) != 1:
                    raise PlanError(f"Expected one copy of {name} under logs/, found {len(hits)}.")
                logs[name] = hits[0]
    folder = manifest.path.parent
    flags = ["--attempt", folder.name]
    output = folder / "results.json"
    if plan.experiment == "DRV-imu-vs-wheels":
        flags = ["log", *map(str, logs.values()), *flags]
    elif plan.experiment == "RIO-loop-overruns-process-cpu":
        flags.append("--manifest")
        output = folder / "results-process-cpu.json"
    print(f"\nAnalyzing {plan.folder.name} · {folder.name}", flush=True)
    previous = output.stat().st_mtime_ns if output.exists() else None
    result = subprocess.run([sys.executable, str(script), *flags], cwd=REPO)
    if result.returncode or not output.is_file() or output.stat().st_mtime_ns == previous:
        print(f"Analysis failed. Retry from the repo root without repeating the runs:\n"
              f"python experiment.py analyze {plan.folder.name} --attempt {folder.name}")
        return 1
    print(f"\nResults saved to {output}")
    return 0


def collect(plan, args):
    from . import cli
    with logbench():
        session = cli._robot_session(plan, args, need_logbench=True)
        try:
            print("\nChecking the robot, cameras and LogBench…")
            if not robot.doctor(session):
                return 1
            manifest = cli._open(plan, args, create=True)
            todo = [r for r in plan.runs if not manifest.done(r.id, robot.BOARD)]
            restored = False
            try:
                status = cli.collect_robot(plan, args, manifest, session, todo)
            finally:
                print("\nRestoring camera settings and robot switches…")
                try:
                    state = session.link.robot_state()
                    if not state or state[0]:
                        raise PlanError("Cannot confirm the robot is disabled.")
                    restored = cli.restore(session, manifest) == 0
                finally:
                    if not restored:
                        target = f"--nt {args.nt}" if args.nt else f"--team {args.team}"
                        print("Disable the robot and retry restoration from the repo root:\n"
                              f'python experiment.py finish "{plan.path}" --attempt {plan.out_dir.name} {target}')
            if status or not restored:
                if restored:
                    print(f"Collection stopped. Resume {plan.out_dir.name} from the picker.")
                return 1
        finally:
            session.link.close()
    return analyze(plan, manifest)


def dispatch(args):
    from . import cli
    plan = select_plan(args.plan)
    if plan is None:
        return 0
    if args.cmd == "guide" and not args.plan:
        options = ["Run and restore settings" if plan.kind == "robot" else "Run bench experiment"]
        if (plan.folder / "analyze.py").is_file():
            replay = plan.experiment == "VIS-pose-solver-comparison"
            options[0] += ", then replay and analyze" if replay else ", then analyze"
            options.append(("Replay and analyze" if replay else "Analyze") + " a saved attempt · no robot")
        action = choose(plan.experiment, options)
        if action is None:
            return 0
        if action == 1:
            args.cmd = "analyze"
    if args.cmd == "analyze":
        if not (plan.folder / "analyze.py").is_file():
            raise PlanError("This plan only collects data. It has no analyzer.")
        if not args.attempt and not args.plan:
            names = [a.name for a in reversed(attempts.list_attempts(plan.folder)) if (a / "manifest.json").exists()]
            if not names:
                raise PlanError("No saved attempts yet.")
            index = choose("Saved attempts", names)
            if index is None:
                return 0
            args.attempt = names[index]
        manifest = cli._open(plan, args)
        if not manifest or not manifest.path.exists():
            raise PlanError("No saved manifest for this attempt.")
        return analyze(plan, manifest)
    print(f"\n{plan.experiment} · {plan.routine or 'bench'} · {len(plan.runs)} planned runs")
    if plan.kind == "robot":
        downloads = "robot log + Pi recordings" if args.with_pi else "robot log only"
        timing = "after each run" if args.fetch == "each" else "at the end"
        print(f"Download {downloads} {timing}.")
        print("Keep the robot disabled until prompted. You control each enable and disable.")
    if args.attempt and args.redo:
        raise PlanError("Choose either --attempt or --redo.")
    if not args.attempt and not args.redo:
        resume = attempts.resumable(plan.folder, {r.id: plan.boards_for(r) for r in plan.runs})
        if resume:
            action = choose("Unfinished session", [f"Continue {resume.name}", "Start a new attempt"])
            if action is None:
                return 0
            if action == 0:
                args.attempt = resume.name
            else:
                args.redo = True
    if input("Press Enter to begin or Q to cancel > ").strip():
        return 0
    if plan.kind == "robot":
        return collect(plan, args)
    status = cli.cmd_run(plan, args)
    if status:
        return status
    args.attempt = plan.out_dir.name
    return analyze(plan, cli._open(plan, args))
