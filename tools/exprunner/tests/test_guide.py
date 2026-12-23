"""No robot or saved attempts required."""
import importlib.util
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from exprunner import cli, guide, robot
from exprunner.manifest import Manifest
from tests.fakes import FakeLink, World


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    folder = tmp_path / "docs/experiments/vision/example"
    folder.mkdir(parents=True)
    (folder / "runs.toml").write_text('''experiment = "example"
kind = "robot"
routine = "Test"
cameras = []
[[runs]]
id = "A"
switches = { RIO_PROCESS_CPU_LOGGING = true }
''')
    (folder / "analyze.py").write_text('''import sys
from pathlib import Path
assert Path.cwd() == Path(__file__).resolve().parents[4]
assert sys.argv[1] == "--attempt"
(Path(__file__).parent / "attempts" / sys.argv[2] / "results.json").write_text("{}")
''')
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/test.wpilog").touch()
    monkeypatch.setattr(guide, "REPO", tmp_path)
    monkeypatch.setattr(guide, "logbench", nullcontext)
    link = FakeLink(World(), [(False, False)])
    link.close = lambda: None
    session = robot.Session(plan=None, link=link, pi_hosts={})
    monkeypatch.setattr(cli, "_robot_session", lambda *a, **kw: session)
    monkeypatch.setattr(robot, "doctor", lambda s: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    return folder, link


def test_picker_runs_then_restores_and_analyzes_same_attempt(experiment, monkeypatch):
    folder, link = experiment
    choices = iter(["invalid", "1", "1", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(choices))
    def run(s, r, m, git):
        m.data.update(baseline_recorded=True, baseline_switches={"RIO_PROCESS_CPU_LOGGING": False})
        link.set_switch("RIO_PROCESS_CPU_LOGGING", True)
        m.record(r.id, "robot", {"status": "ok", "log": {"name": "test.wpilog"}})
        return True
    monkeypatch.setattr(robot, "run_one", run)
    assert cli.main([]) == 0
    assert link.switch_writes == [("RIO_PROCESS_CPU_LOGGING", True), ("RIO_PROCESS_CPU_LOGGING", False)]
    assert len(list(folder.glob("attempts/*/results.json"))) == 1


@pytest.mark.parametrize("state", [(False, False), (True, True), None])
def test_interruption_restores_only_while_disabled(experiment, monkeypatch, state, capsys):
    folder, link = experiment
    link.states = [state]
    def stop(plan, args, m, s, todo):
        m.data.update(baseline_recorded=True, baseline_switches={"RIO_PROCESS_CPU_LOGGING": False})
        m.save()
        link.set_switch("RIO_PROCESS_CPU_LOGGING", True)
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "collect_robot", stop)
    result = cli.main(["guide", "example", "--attempt", "selected"])
    if state == (False, False):
        assert result == 130 and not link.switch("RIO_PROCESS_CPU_LOGGING")
    else:
        assert result == 2 and link.switch("RIO_PROCESS_CPU_LOGGING")
        assert '--attempt selected' in capsys.readouterr().out
    assert not (folder / "attempts/selected/results.json").exists()


def test_offline_analysis_pins_older_attempt_and_blocks_missing_logs(experiment, monkeypatch):
    folder, _ = experiment
    monkeypatch.setattr(cli, "_robot_session", lambda *a, **kw: pytest.fail("connected"))
    for name in ["older", "recent"]:
        path = folder / "attempts" / name
        path.mkdir(parents=True)
        Manifest.open(path, "example").record("A", "robot", {"status": "ok", "log": {"name": "test.wpilog"}})
    assert cli.main(["analyze", "example", "--attempt", "older"]) == 0
    assert (folder / "attempts/older/results.json").exists()
    (guide.REPO / "logs/test.wpilog").unlink()
    assert cli.main(["analyze", "example"]) == 2
    assert not (folder / "attempts/recent/results.json").exists()


def test_replay_once_per_raw_log_and_no_stale_output(tmp_path, monkeypatch):
    script = guide.REPO / "docs/experiments/vision/pose-solver-comparison/analyze.py"
    spec = importlib.util.spec_from_file_location("pose_analysis", script)
    solver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(solver)
    plan = {"runs": [{"id": i, "switches": {solver.RAW_SWITCH: i != "L"}} for i in "LAB"]}
    runs = {i: {"robot": {"status": "ok", "log": {"name": "one.wpilog"}}} for i in "AB"}
    p = tmp_path / "one.wpilog"
    p.write_bytes(b"synthetic")
    monkeypatch.setattr(solver.X, "find_log", lambda name: p)
    calls = []
    def gradle(command, cwd, env):
        calls.append(command)
        assert cwd == guide.REPO and command[-1] == "simulateJava"
        if len(calls) == 1:
            solver.sim_path(env["AKIT_LOG_PATH"]).write_bytes(b"new")
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(solver.subprocess, "run", gradle)
    solver.replay_logs(plan, runs)
    assert len(calls) == 1
    with pytest.raises(SystemExit, match="Replay failed"):
        solver.replay_logs(plan, runs)
    assert solver.sim_path(p).read_bytes() == b"new"


def test_failed_doctor_does_not_create_attempt(experiment, monkeypatch):
    folder, _ = experiment
    monkeypatch.setattr(robot, "doctor", lambda session: False)
    assert cli.main(["guide", "example"]) == 1
    assert not (folder / "attempts").exists()


def test_resume_failed_collection_skips_analysis(experiment, monkeypatch):
    folder, _ = experiment
    old = folder / "attempts/unfinished"
    old.mkdir(parents=True)
    Manifest.open(old, "example").record("A", "robot", {"status": "failed"})
    answers = iter(["1", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(cli, "collect_robot", lambda *args: 1)
    monkeypatch.setattr(guide, "analyze", lambda *args: pytest.fail("analyzed failed attempt"))
    assert cli.main(["guide", "example"]) == 1
    assert list(old.parent.iterdir()) == [old]


def test_offline_picker_reports_failed_analysis_without_reusing_old_output(experiment, monkeypatch):
    folder, _ = experiment
    attempt = folder / "attempts/saved"
    attempt.mkdir(parents=True)
    Manifest.open(attempt, "example").record("A", "robot", {"status": "ok", "log": {"name": "test.wpilog"}})
    (attempt / "results.json").write_text("{}")
    (folder / "analyze.py").write_text("pass")
    answers = iter(["1", "2", "1"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert cli.main([]) == 1
