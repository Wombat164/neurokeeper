"""The liveness harness must itself be observed to fire, or it is one more unproven gate.

It exists because five defects in one week were gates that had stopped being REACHABLE: a term list
eaten by a parser, a severity keyed on a never-emitted string, an auditor unwired from its config, a
roll-up counting skips as passes, forked engines drifted behind upstream. Unit tests saw none of
them, because a unit test constructs the world the gate expects and every one of those failures was
a change to that world.

So the tests below are mostly about the harness's own failure modes: does it call a dead gate dead,
does it call a mute gate mute, and does it refuse to let an untested gate look tested.
"""
import importlib.util
import os
import subprocess
import sys

import pytest

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "gate-liveness.py")
yaml = pytest.importorskip("yaml")


def _load():
    spec = importlib.util.spec_from_file_location("gl", ENGINE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fake_gate(tmp_path, name, body):
    p = tmp_path / f"{name}.py"
    p.write_text(body, encoding="utf-8")
    return p


def test_a_gate_that_refuses_and_names_its_subject_is_LIVE(tmp_path, monkeypatch):
    m = _load()
    _fake_gate(tmp_path, "good", 'import sys\nprint("MISSING ghost.sh")\nsys.exit(1)\n')
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    state, _ = m.run_canary({"gate": "good", "expect_exit": 1,
                             "expect_names": ["ghost.sh"]}, str(tmp_path))
    assert state == "LIVE"


def test_a_gate_that_does_not_refuse_is_DEAD(tmp_path, monkeypatch):
    """The headline case: the gate saw a planted fault and said nothing."""
    m = _load()
    _fake_gate(tmp_path, "dead", 'import sys\nprint("all clear")\nsys.exit(0)\n')
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    state, detail = m.run_canary({"gate": "dead", "expect_exit": 1}, str(tmp_path))
    assert state == "DEAD" and "did not refuse" in detail


def test_a_gate_that_refuses_without_naming_the_subject_is_MUTE(tmp_path, monkeypatch):
    """The other half of the same defect: a marking counted with no document named."""
    m = _load()
    _fake_gate(tmp_path, "mute", 'import sys\nprint("1 finding")\nsys.exit(1)\n')
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    state, detail = m.run_canary({"gate": "mute", "expect_exit": 1,
                                  "expect_names": ["the-actual-file.md"]}, str(tmp_path))
    assert state == "MUTE" and "never named" in detail


def test_a_missing_engine_is_an_ERROR_not_a_pass(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    state, _ = m.run_canary({"gate": "absent", "expect_exit": 1}, str(tmp_path))
    assert state == "ERROR"


def test_a_missing_fixture_is_an_ERROR_not_a_pass(tmp_path, monkeypatch):
    """A canary whose planted fault vanished proves nothing and must not read as proof."""
    m = _load()
    _fake_gate(tmp_path, "g", "import sys\nsys.exit(1)\n")
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    state, _ = m.run_canary({"gate": "g", "fixture": "nope", "expect_exit": 1}, str(tmp_path))
    assert state == "ERROR"


def test_a_gate_that_crashes_is_an_ERROR_with_its_reason_not_a_refusal(tmp_path, monkeypatch):
    """A crash exits 1, like a refusal. Read as one, it hid a Windows PermissionError behind MUTE."""
    m = _load()
    _fake_gate(tmp_path, "crash", 'raise PermissionError("graph.json is in use")\n')
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    for names in ([], ["gamma.md"]):
        state, detail = m.run_canary({"gate": "crash", "expect_exit": 1, "expect_names": names}, str(tmp_path))
        assert state == "ERROR" and "graph.json is in use" in detail


def test_a_gate_writes_in_its_own_copy_of_the_fixture(tmp_path, monkeypatch):
    """Two runs at once shared one output file in the fixture, so on Windows one of them could fail."""
    m = _load()
    (tmp_path / "fx").mkdir()
    (tmp_path / "fx" / "in.txt").write_text("fault", encoding="utf-8")
    _fake_gate(tmp_path, "writer", "import pathlib, sys\nd = pathlib.Path(sys.argv[1])\n"
               "(d / 'out.json').write_text('x')\nprint((d / 'in.txt').read_text())\nsys.exit(1)\n")
    monkeypatch.setattr(m, "HERE", str(tmp_path))
    state, _ = m.run_canary({"gate": "writer", "fixture": "fx", "args": ["{fixture}"], "expect_exit": 1,
                             "expect_names": ["fault"]}, str(tmp_path))
    assert state == "LIVE" and not (tmp_path / "fx" / "out.json").exists()


def test_no_manifest_is_NOT_CONFIGURED_not_clean(tmp_path):
    """2, not 0. 'I found no canaries' must never read as 'every gate is live'."""
    r = subprocess.run([sys.executable, ENGINE, "--manifest", str(tmp_path / "none.yaml")],
                       capture_output=True, text=True)
    assert r.returncode == 2


def test_the_real_manifest_reports_unproven_gates_rather_than_hiding_them():
    """Coverage must be visible: the gap is the finding, not an omission."""
    r = subprocess.run([sys.executable, ENGINE, "--json"], capture_output=True, text=True)
    assert r.returncode == 0
    import json
    d = json.loads(r.stdout)
    assert d["counts"]["unproven"] > 0, "expected uncovered gates to be reported, not omitted"
    assert d["counts"]["gates_total"] >= d["counts"]["declared"]
    assert isinstance(d["unproven"], list) and d["unproven"], "unproven gates must be NAMED"


def test_every_declared_canary_in_the_shipped_manifest_is_live():
    """If this fails, a real gate has stopped firing. That is the point of the engine."""
    r = subprocess.run([sys.executable, ENGINE, "--check"], capture_output=True, text=True)
    assert r.returncode == 0, f"a shipped canary failed:\n{r.stdout}\n{r.stderr}"
