"""Config that is present but meaningless must not count as configured (issue #51).

The failure this guards against ran undetected in a live deployment for two days: a settings file
wrote `${PROJECT_DIR}/...` into the environment block, nothing expanded it, and every engine
received a literal string as a path. Nothing went red. A record index returned zero records where
it now returns several hundred, and an empty result reads exactly like a clean one.

So these tests are mostly about the NEGATIVE cases: does an unusable value get rejected, and does
rejection say which of the three cases it was.
"""
import importlib.util
import os
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_env", HERE / "scripts" / "_env.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


env = _load()


@pytest.mark.parametrize("value", [
    "${PROJECT_DIR}/.claude/engines",
    "${VAULT_ROOT}",
    "%VAULT_ROOT%/data",
    "prefix-${X}-suffix",
])
def test_unexpanded_templates_are_not_configuration(value):
    assert not env.looks_expanded(value)


@pytest.mark.parametrize("value", ["", None])
def test_empty_is_not_configuration(value):
    assert not env.looks_expanded(value)


@pytest.mark.parametrize("value", [
    "/home/user/vault",
    "C:/Users/x/vault",
    "relative/path",
    "has spaces/in it",
    "money$ign-but-no-brace",
    "100% literal",            # a bare percent is not a %VAR% reference
])
def test_ordinary_values_are_configuration(value):
    assert env.looks_expanded(value)


def test_env_path_rejects_a_template(monkeypatch, tmp_path):
    monkeypatch.setenv("NK_TEST_PATH", "${NOPE}/x")
    assert env.env_path("NK_TEST_PATH", default="fallback") == "fallback"


def test_env_path_rejects_a_stale_path(monkeypatch, tmp_path):
    """The second way this fails: valid when written, naming nothing now."""
    monkeypatch.setenv("NK_TEST_PATH", str(tmp_path / "was-here-once"))
    assert env.env_path("NK_TEST_PATH", default="fallback") == "fallback"


def test_env_path_accepts_a_real_path(monkeypatch, tmp_path):
    monkeypatch.setenv("NK_TEST_PATH", str(tmp_path))
    assert env.env_path("NK_TEST_PATH", default="fallback") == str(tmp_path)


def test_env_path_can_allow_a_path_that_does_not_exist_yet(monkeypatch, tmp_path):
    target = tmp_path / "to-be-created"
    monkeypatch.setenv("NK_TEST_PATH", str(target))
    assert env.env_path("NK_TEST_PATH", must_exist=False) == str(target)


REQUIRE_SNIPPET = """
import sys
sys.path.insert(0, {scripts!r})
import importlib.util
spec = importlib.util.spec_from_file_location("nk_env", {mod!r})
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.require_env_path("NK_TEST_PATH", what="the register file")
"""


def _run_require(value, tmp_path):
    code = REQUIRE_SNIPPET.format(scripts=str(HERE / "scripts"),
                                  mod=str(HERE / "scripts" / "_env.py"))
    e = dict(os.environ)
    if value is None:
        e.pop("NK_TEST_PATH", None)
    else:
        e["NK_TEST_PATH"] = value
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=e)


def test_require_exits_2_when_unset(tmp_path):
    r = _run_require(None, tmp_path)
    assert r.returncode == 2 and "is not set" in r.stderr


def test_require_exits_2_and_names_the_template_case(tmp_path):
    """The three cases are reported separately: only this one tells the operator to fix a typo."""
    r = _run_require("${PROJECT_DIR}/x", tmp_path)
    assert r.returncode == 2
    assert "unexpanded variable reference" in r.stderr
    assert "${PROJECT_DIR}/x" in r.stderr


def test_require_exits_2_and_names_the_stale_path_case(tmp_path):
    r = _run_require(str(tmp_path / "gone"), tmp_path)
    assert r.returncode == 2 and "does not exist" in r.stderr


def test_require_returns_the_value_when_usable(tmp_path):
    r = _run_require(str(tmp_path), tmp_path)
    assert r.returncode == 0


def test_describe_reports_every_bad_setting_rather_than_dying_on_the_first(monkeypatch, tmp_path):
    """A health check must see all of them in one pass."""
    monkeypatch.setenv("NK_A", "${X}")
    monkeypatch.setenv("NK_B", str(tmp_path / "gone"))
    monkeypatch.setenv("NK_C", str(tmp_path))
    monkeypatch.delenv("NK_D", raising=False)
    verdicts = {k: v for k, _, v in env.describe("NK_A", "NK_B", "NK_C", "NK_D")}
    assert verdicts == {"NK_A": "unexpanded", "NK_B": "missing-path",
                        "NK_C": "ok", "NK_D": "unset"}
