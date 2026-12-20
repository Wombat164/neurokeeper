"""#52: canaries for git-state gates plant their fault in a scratch repository at run time (`setup`)."""
import os
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HARNESS, "scripts"))
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("gate_liveness", os.path.join(HARNESS, "scripts", "gate-liveness.py"))
gl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gl)
FIXTURES = os.path.join(HARNESS, "scripts", "fixtures", "canaries")


def _hooks_canary(setup):
    return {"gate": "hooks-audit", "setup": setup, "args": ["--root", "{fixture}", "--check"],
            "expect_exit": 1, "expect_names": ["hookspath-missing"]}


def test_a_planted_git_fault_makes_the_gate_live():
    state, detail = gl.run_canary(_hooks_canary([["git", "init", "-q"],
                                                 ["git", "config", "core.hooksPath", "gone"]]), FIXTURES)
    assert state == "LIVE", detail


def test_without_the_fault_the_same_canary_is_dead():
    # The control: a clean scratch repository must not satisfy the canary, or LIVE proves nothing.
    state, _ = gl.run_canary(_hooks_canary([["git", "init", "-q"]]), FIXTURES)
    assert state == "DEAD"


def test_a_failed_setup_is_an_error_never_a_verdict_on_the_gate():
    state, detail = gl.run_canary(_hooks_canary([["git", "no-such-subcommand"]]), FIXTURES)
    assert state == "ERROR" and "setup failed" in detail


def test_the_shipped_manifest_covers_the_git_state_gates():
    m = gl._load_manifest(os.path.join(HARNESS, "config.example", "gate-canaries.yaml"))
    results = {c["gate"]: gl.run_canary(c, FIXTURES)[0] for c in m
               if c["gate"] in ("hooks-audit", "path-audit", "custody-audit")}
    assert results == {"hooks-audit": "LIVE", "path-audit": "LIVE", "custody-audit": "LIVE"}
