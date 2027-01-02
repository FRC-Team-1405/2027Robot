"""Offline paired-range tests. Synthetic fixtures are NOT hardware measurements."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from exprunner.boards import REPO
from exprunner.plan import load
from tests.test_robot import paired  # noqa: F401; shared-Pi fixture

HERE = REPO / "docs/experiments/vision/paired-range"


def analyzer():
    spec = importlib.util.spec_from_file_location("paired_range", HERE / "analyze.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_plan_observes_two_repeats_without_writes():
    plan = load(HERE / "runs.toml")
    assert plan.robot == "2027-paired" and plan.require_calibration
    assert plan.cameras == [("RightPi", "LeftCam"), ("RightPi", "RightCam")]
    assert not plan.defaults and not plan.settings
    assert [r.id for r in plan.runs] == [f"D{d}-R{r}" for d in (2, 4, 6, 8) for r in (1, 2)]
    for r in plan.runs:
        assert not plan.settings_for(r) and not r.switches
        assert set(r.ask) == ({"left_tape_m", "right_tape_m"} if r.id.endswith("R1") else set())
        assert "teleop" in r.prompt.lower() and "20–30" in r.prompt


def test_plan_runs_and_finishes_without_camera_or_switch_writes(paired):
    # Reuse the existing shared-Pi simulation (different modes/calibrations per camera).
    from exprunner import robot
    s, manifest = paired
    s.plan = load(HERE / "runs.toml")
    answers = iter(["2.03", "2.07"])
    s.ask = lambda q: next(answers)
    assert robot.run_one(s, s.plan.runs[0], manifest)
    e = manifest.entry("D2-R1", "robot")
    assert e["recorded"] == {"left_tape_m": 2.03, "right_tape_m": 2.07}
    assert e["read_back"]["LeftCam"]["video_node"] == "video2"
    assert e["read_back"]["LeftCam"]["exposure"] == 40
    assert robot.finish(s, manifest)
    assert not s.world.sent and not s.link.switch_writes


def synthetic_data():
    """One camera sees poses, the other receives results without a pose."""
    return {"log": "SYNTHETIC.wpilog", "window": [10.0, 30.0], "git_sha": "fixture",
            "git_dirty": False, "switches_in_log": {}, "pose": [], "cams": {
                "LeftCam": {"camera": "LeftCam", "rows": [
                    (11 + i, i * .001, 0, 0, 0, 2.1, .1, 1, 10) for i in range(5)],
                    "seq": [1, 2, 3, 4, 5], "latency_ms": [10, 20],
                    "log_settings": {"camera_mode": "1600x1304 MJPG @30"}},
                "RightCam": {"camera": "RightCam", "rows": [], "seq": [1, 2, 3, 4, 5],
                    "latency_ms": [20], "log_settings": {"camera_mode": "1280x800 MJPG @100"}}}}


def test_offline_report_keeps_no_pose_and_unrun_rows(tmp_path):
    a = analyzer()
    plan = __import__("tomllib").loads((HERE / "runs.toml").read_text())
    data = synthetic_data()
    a.P.write_extract(tmp_path / "data/D2-R1", data)
    manifest = {"runs": {"D2-R1": {"robot": {"status": "ok", "recorded": {
        "left_tape_m": 2.0, "right_tape_m": 2.03}, "read_back": {
            "LeftCam": {"video_node": "video2"}, "RightCam": {"video_node": "video0"}}}}}}
    report = a.analyze_manifest(plan, manifest, tmp_path, use_extract=True)
    assert len(report["runs"]) == 8
    run = report["runs"][0]
    left, right = run["cameras"]["LeftCam"], run["cameras"]["RightCam"]
    assert left["distance_error_m"] == pytest.approx(.1)
    assert left["noise_xy_mm"] == pytest.approx(2 ** .5)
    assert left["frames_per_s"] == .25
    assert left["latency_ms_median"] == 15
    assert right["status"] == "no_raw_pose"
    assert right["detection_pct"] == 0
    assert right["tape_m"] == 2.03
    assert right["distance_error_m"] is None
    assert report["runs"][1]["status"] == "not_run"
    assert set(report["runs"][1]["cameras"]) == {"LeftCam", "RightCam"}
    assert "no odometry" in " ".join(run["problems"])
    assert "vs_S0" not in report
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    result = subprocess.run([sys.executable, str(HERE / "analyze.py"), "--manifest", str(path),
                             "--from-extract"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "no_raw_pose" in result.stdout and "not_run" in result.stdout
    assert "NaN" not in (tmp_path / "results.json").read_text()
    assert (tmp_path / "report.md").exists()


def test_log_reader_uses_manifest_nodes_not_video0(monkeypatch):
    a = analyzer()
    sig = {"OrangePi/RightPi/Video/video2/Mode": [(0, "1600x1304 MJPG @30")],
           "OrangePi/RightPi/Video/video0/Mode": [(0, "1280x800 MJPG @100")]}
    monkeypatch.setattr(a.P, "parsed", lambda name: (Path(name), sig))
    plan = {"cameras": ["RightPi/LeftCam", "RightPi/RightCam"]}
    entry = {"log": {"name": "SYNTHETIC.wpilog"}, "enable_window": {"t_enable": 10, "t_disable": 30},
             "read_back": {"LeftCam": {"video_node": "video2"}, "RightCam": {"video_node": "video0"}}}
    data = a.P.read_log(entry, plan)
    assert data["cams"]["LeftCam"]["log_settings"]["camera_mode"] == "1600x1304 MJPG @30"
    assert data["cams"]["RightCam"]["log_settings"]["camera_mode"] == "1280x800 MJPG @100"
    entry["read_back"] = {}
    data = a.P.read_log(entry, plan)
    assert data["cams"]["LeftCam"]["log_settings"]["camera_mode"] is None


def test_missing_sequence_is_unknown_and_multitag_withholds_tape_error():
    a = analyzer()
    c = synthetic_data()["cams"]["LeftCam"]
    c["seq"] = []
    c["rows"] = [(*row[:7], 2, row[8]) for row in c["rows"]]
    out = a.camera_report(c, [10, 30], 2.0)
    assert out["detection_pct"] is None and out["frames_per_s"] is None
    assert out["frames_processed"] is None
    assert out["distance_error_m"] is None
    assert any("single tag" in p for p in out["problems"])


def test_held_last_poses_are_not_new_results():
    a = analyzer()
    c = synthetic_data()["cams"]["LeftCam"]
    c["rows"] += c["rows"]
    c["seq"] = [1, 1, 2, 3, 4, 5]
    out = a.camera_report(c, [10, 30], 2.0)
    assert out["results"] == 5 and out["frames_processed"] == 5
    assert out["detection_pct"] == 100


def test_failed_run_with_data_is_reported_and_no_attempt_is_not_a_baseline(tmp_path):
    a = analyzer()
    plan = __import__("tomllib").loads((HERE / "runs.toml").read_text())
    a.P.write_extract(tmp_path / "data/D2-R1", synthetic_data())
    entry = {"status": "failed", "drifted_during_run": {"LeftCam": "exposure changed"}}
    report = a.analyze_manifest(plan, {"runs": {"D2-R1": {"robot": entry}}}, tmp_path, True)
    assert report["runs"][0]["status"] == "failed"
    assert report["runs"][0]["cameras"]["LeftCam"]["results"] == 5
    assert "exposure changed" in " ".join(report["runs"][0]["problems"])
    custom_plan = tmp_path / "runs.toml"
    custom_plan.write_text((HERE / "runs.toml").read_text())
    result = subprocess.run([sys.executable, str(HERE / "analyze.py"), "--plan", str(custom_plan)],
                            capture_output=True, text=True)
    assert result.returncode != 0 and "no hardware results" in result.stderr
    assert not (tmp_path / "results.json").exists()
