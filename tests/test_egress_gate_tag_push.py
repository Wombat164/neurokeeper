"""#75: pushing only a tag for a commit the remote already has was blocked as 'nothing to scan', and the hook
called it a denylist hit. Now a push with nothing new passes and says so, and an annotated tag's message and tagger
(which leave with the push) are scanned."""
import os
import subprocess
import sys

import pytest

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "egress-gate.py")
ZERO = "0" * 40


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    """A repository whose one commit is already on a remote (a remote-tracking ref), as after a merged release."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.name", "Tester")
    _git(r, "config", "user.email", "tester@example.org")
    _git(r, "config", "tag.gpgsign", "false")
    (r / "a.txt").write_text("plain text\n", encoding="utf-8")
    _git(r, "add", "a.txt")
    _git(r, "commit", "-q", "-m", "first")
    head = _git(r, "rev-parse", "HEAD")
    _git(r, "update-ref", "refs/remotes/origin/main", head)
    return r, head


def _gate(tmp_path, repo, stdin):
    d = tmp_path / "denylist.txt"
    d.write_text("ACMESECRET\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "EGRESS_GATE_CONFIG"}
    env["EGRESS_DENYLIST"] = str(d)
    return subprocess.run([sys.executable, ENGINE, "--push-stdin"], input=stdin, capture_output=True, text=True,
                          timeout=90, env=env, cwd=repo)


def _tag_line(repo, name):
    oid = _git(repo, "rev-parse", f"refs/tags/{name}")
    return f"refs/tags/{name} {oid} refs/tags/{name} {ZERO}\n"


def test_a_lightweight_tag_for_a_commit_on_the_remote_passes_and_says_nothing_new(tmp_path):
    repo, _ = _repo(tmp_path)
    _git(repo, "tag", "v1.0.0")
    r = _gate(tmp_path, repo, _tag_line(repo, "v1.0.0"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "nothing new to push" in r.stdout


def test_an_annotated_tag_with_a_clean_message_passes(tmp_path):
    repo, _ = _repo(tmp_path)
    _git(repo, "tag", "-a", "v1.0.0", "-m", "Release 1.0.0")
    r = _gate(tmp_path, repo, _tag_line(repo, "v1.0.0"))
    assert r.returncode == 0, r.stdout + r.stderr


def test_an_annotated_tag_whose_message_holds_a_denylisted_term_is_blocked(tmp_path):
    repo, _ = _repo(tmp_path)
    _git(repo, "tag", "-a", "v1.0.0", "-m", "Release for ACMESECRET")
    r = _gate(tmp_path, repo, _tag_line(repo, "v1.0.0"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refs/tags/v1.0.0 <message>" in r.stdout + r.stderr


def test_the_pre_push_hook_does_not_call_a_refusal_a_denylist_hit():
    hook_path = os.path.join(HARNESS, "bootstrap", "hooks", "pre-push")
    if not os.path.isfile(hook_path):
        # The public snapshot leaves the candid repository's own pre-push hook out (scripts/flip-to-public.py).
        pytest.skip("no bootstrap/hooks/pre-push in this tree")
    with open(hook_path, encoding="utf-8") as f:
        hook = f.read()
    assert "found denylisted vocabulary -> REFUSING push" not in hook
    assert "reason above" in hook
