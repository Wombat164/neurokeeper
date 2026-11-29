"""Tests for vault-doctor.py -- aggregate health with an HONEST tri-state roll-up (ADR-0002).

Locks the anti-false-assurance contract: unconfigured engines are SKIPPED (never silently passed); skips
never fail --check; a real gate failure (broken canvas via ref-audit) DOES fail the roll-up; an engine
becomes applicable when its config is present.
"""
import json
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "vault-doctor.py")
EXAMPLE_SCHEMA = os.path.join(HARNESS, "config.example", "frontmatter-schema.example.yaml")


def _vault(root, files):
    root.mkdir(parents=True, exist_ok=True)
    for rel, txt in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return root


def _env(vault, **extra):
    e = dict(os.environ, VAULT_ROOT=str(vault))
    # Deterministic regardless of the caller's real env. NEUROKEEPER_ENGINE_PATH and
    # IDENTIFIER_REGISTER were not stripped, so on any machine configured for a real vault its
    # external engines and register joined this clean temp vault's run and failed the roll-up:
    # the suite passed only where nothing was configured.
    for k in ("FRONTMATTER_SCHEMA", "CLAUDE_MEMORY_DIR", "NEUROKEEPER_ENGINE_PATH",
              "IDENTIFIER_REGISTER", "SPL_MODEL", "SKILL_REFS_DIRS"):
        e.pop(k, None)
    e.update(extra)
    return e


def _run(vault, *args, **extra):
    return subprocess.run([sys.executable, ENGINE, *args], capture_output=True, text=True,
                          env=_env(vault, **extra))


def _states(vault, *args, **extra):
    r = _run(vault, "--json", *args, **extra)
    assert r.returncode in (0, 1), r.stderr
    d = json.loads(r.stdout)
    return {e["engine"]: e["state"] for e in d["engines"]}, d, r.returncode


def test_clean_vault_skips_unconfigured(tmp_path):
    v = _vault(tmp_path / "v", {"a.md": "[[b]]\n", "b.md": "text\n"})
    states, d, _ = _states(v)
    assert states["ref-audit"] == "ok"
    assert states["taxonomy-inventory"] == "ok"
    assert states["frontmatter-lint"] == "skipped"      # no FRONTMATTER_SCHEMA
    assert states["memory-consolidate"] == "skipped"    # no CLAUDE_MEMORY_DIR
    assert d["failed"] == []
    assert _run(v, "--check").returncode == 0           # skips never fail the roll-up


def test_broken_canvas_fails_rollup(tmp_path):
    v = _vault(tmp_path / "v", {
        "a.md": "x\n",
        "c.canvas": json.dumps({"nodes": [{"type": "file", "file": "gone.md"}]})})
    states, d, rc = _states(v, "--check")
    assert states["ref-audit"] == "fail" and "ref-audit" in d["failed"]
    assert rc == 1
    assert _run(v, "--check").returncode == 1


def test_frontmatter_lint_applicable_with_schema(tmp_path):
    v = _vault(tmp_path / "v", {"a.md": "---\n---\ntext\n"})
    states, _, _ = _states(v, FRONTMATTER_SCHEMA=EXAMPLE_SCHEMA)
    assert states["frontmatter-lint"] != "skipped"      # config present -> runs (advisory, cannot fail)


def _norm(p):
    return os.path.normcase(os.path.normpath(p))


def test_run_receipt_records_what_ran(tmp_path):
    v = _vault(tmp_path / "v", {"a.md": "[[b]]\n", "b.md": "x\n"})
    r = json.loads(_run(v, "--json").stdout)["receipt"]
    assert r["tool"] == "neurokeeper"
    assert r["files_scanned"] == 2                       # the actual scanned count
    assert _norm(r["root"]) == _norm(str(v))             # the actual root, absolute
    assert "taxonomy-inventory" in r["engines_run"] and "ref-audit" in r["engines_run"]
    assert isinstance(r["duration_ms"], int)


def test_run_receipt_zero_files_is_loud(tmp_path):
    # a wrong/empty root scans nothing; the receipt surfaces it instead of a silently-green run
    empty = _vault(tmp_path / "empty", {})
    assert json.loads(_run(empty, "--json").stdout)["receipt"]["files_scanned"] == 0
    assert "0 files: check VAULT_ROOT" in _run(empty).stdout


# --- issue #30: configured-but-wrong is not the same as not-configured -------------------------

def test_configured_but_missing_memory_store_fails_the_rollup(tmp_path):
    # The hole this closes: has_mem tested isdir(), so a mistyped or moved store was classified as
    # "required config not set", skipped, and rolled up OK. The operator HAD configured the check,
    # it was pointing at nothing, and doctor said everything was fine.
    v = _vault(tmp_path / "v", {"a.md": "text\n"})
    states, d, _ = _states(v, CLAUDE_MEMORY_DIR=str(tmp_path / "does-not-exist"))
    assert states["memory-consolidate"] == "error", states
    assert "memory-consolidate" in d["failed"]


def test_unconfigured_memory_store_still_skips_cleanly(tmp_path):
    # The NEGATIVE case: not configuring the memory checks is legitimate and must stay a skip,
    # never an error. Widening the failure must not punish people who never opted in.
    v = _vault(tmp_path / "v", {"a.md": "text\n"})
    states, d, rc = _states(v)
    assert states["memory-consolidate"] == "skipped", states
    assert "memory-consolidate" not in d["failed"]
    assert rc == 0


def test_configured_and_present_memory_store_runs(tmp_path):
    # And the ordinary path still works: a real store is audited, not skipped.
    v = _vault(tmp_path / "v", {"a.md": "text\n"})
    store = tmp_path / "mem"
    store.mkdir()
    (store / "MEMORY.md").write_text("# index\n- [a](a.md) - x\n", encoding="utf-8")
    (store / "a.md").write_text("body\n", encoding="utf-8")
    states, _, _ = _states(v, CLAUDE_MEMORY_DIR=str(store))
    assert states["memory-consolidate"] == "ok", states
