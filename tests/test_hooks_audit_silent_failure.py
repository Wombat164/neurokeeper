"""#83: an agent-harness hook whose broad except exits 0 silently is a note, never a finding."""
import json
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "hooks-audit.py")

SILENT = """import sys
try:
    import missing_module
except Exception:
    sys.exit(0)
"""

SAYS_IT = """import sys
try:
    import missing_module
except Exception as exc:
    print(f"guard could not run: {exc}", file=sys.stderr)
    sys.exit(0)
"""

NARROW = """try:
    import missing_module
except ImportError:
    pass
"""


def _repo(tmp_path, scripts):
    r = tmp_path / "repo"
    (r / ".claude" / "hooks").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(r)], check=True, capture_output=True)
    hooks = []
    for name, body in scripts.items():
        (r / ".claude" / "hooks" / name).write_text(body, encoding="utf-8")
        hooks.append({"type": "command", "command": f'python "$CLAUDE_PROJECT_DIR/.claude/hooks/{name}"'})
    settings = {"hooks": {"PostToolUse": [{"matcher": "Edit", "hooks": hooks}]}}
    (r / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return r


def _audit(repo):
    r = subprocess.run([sys.executable, ENGINE, "--root", str(repo), "--json"], capture_output=True, text=True,
                       timeout=60)
    return r.returncode, json.loads(r.stdout)


def test_a_silent_broad_except_is_a_note_and_not_a_finding(tmp_path):
    rc, out = _audit(_repo(tmp_path, {"guard.py": SILENT}))
    notes = [i for i in out["info"] if i["state"] == "silent-failure"]
    assert [(n["hook"], n["line"]) for n in notes] == [(".claude/hooks/guard.py", 4)]
    assert rc == 0 and out["findings"] == []


def test_a_handler_that_says_why_or_catches_narrowly_is_not_noted(tmp_path):
    _, out = _audit(_repo(tmp_path, {"says.py": SAYS_IT, "narrow.py": NARROW}))
    assert [i for i in out["info"] if i["state"] == "silent-failure"] == []
