"""hooks-audit: a fallback dispatcher in .git/hooks is not a shadowed hook (issue #73)."""
import json
import os
import stat
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "hooks-audit.py")
LIVE = "#!/usr/bin/env bash\nexit 0\n"
DISPATCH = ("#!/bin/sh\n# Fallback dispatcher: runs the versioned hook when core.hooksPath is not set.\n"
            'exec sh "$(git rev-parse --show-toplevel)/tools/hooks/pre-commit" "$@"\n')


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _repo(tmp_path, live=True):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    (r / "tools" / "hooks").mkdir(parents=True)
    if live:
        h = r / "tools" / "hooks" / "pre-commit"
        h.write_text(LIVE, encoding="utf-8")
        h.chmod(h.stat().st_mode | stat.S_IEXEC)
        _git(r, "add", "tools/hooks/pre-commit")
    _git(r, "config", "core.hooksPath", "tools/hooks")
    return r


def _put(repo, name, body):
    p = repo / ".git" / "hooks" / name
    p.write_text(body, encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


def _audit(repo):
    r = subprocess.run([sys.executable, ENGINE, "--root", str(repo), "--json"],
                       capture_output=True, text=True, timeout=60)
    return r.returncode, json.loads(r.stdout)


def test_fallback_dispatcher_is_information_not_a_finding(tmp_path):
    repo = _repo(tmp_path)
    _put(repo, "pre-commit", DISPATCH)
    code, out = _audit(repo)
    assert [f["state"] for f in out["findings"]] == []
    assert [i["state"] for i in out["info"]] == ["fallback"]
    assert code == 0


def test_fallback_to_a_missing_hook_is_a_finding(tmp_path):
    repo = _repo(tmp_path, live=False)
    _put(repo, "pre-commit", DISPATCH)
    code, out = _audit(repo)
    assert "fallback-broken" in [f["state"] for f in out["findings"]] and code != 0


def test_a_real_hook_left_in_dot_git_is_still_shadowed(tmp_path):
    repo = _repo(tmp_path)
    _put(repo, "pre-push", "#!/bin/sh\ngitleaks protect --staged\nexit $?\n")
    _code, out = _audit(repo)
    assert [f["state"] for f in out["findings"]] == ["shadowed"]
