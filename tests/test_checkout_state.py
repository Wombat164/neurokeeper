"""#81: report the branch the engines run from and how far it is behind, offline, as advice."""
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HARNESS, "scripts"))
import _checkout  # noqa: E402


def _git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.name", "T")
    _git(r, "config", "user.email", "t@example.org")
    for i in range(3):
        (r / "f.txt").write_text(str(i), encoding="utf-8")
        _git(r, "add", "f.txt")
        _git(r, "commit", "-qm", f"c{i}")
    _git(r, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    return r


def test_not_a_checkout_is_none(tmp_path):
    assert _checkout.checkout_state(str(tmp_path)) is None


def test_on_the_default_branch_and_current_there_is_no_advice(tmp_path):
    s = _checkout.checkout_state(str(_repo(tmp_path)))
    assert s["branch"] == "main" and s["behind"] == 0 and s["advisory"] == []
    assert "as last fetched" in _checkout.describe(s)


def test_an_old_feature_branch_is_flagged_with_how_far_behind(tmp_path):
    r = _repo(tmp_path)
    _git(r, "switch", "-q", "-c", "old-feature", "HEAD~2")
    s = _checkout.checkout_state(str(r))
    assert s["branch"] == "old-feature" and s["behind"] == 2
    assert any("not the default branch" in a for a in s["advisory"])
    assert any("2 behind origin/main" in a for a in s["advisory"])
    assert "working tree clean" in _checkout.describe(s)
