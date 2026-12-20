"""Tests for scripts/vault-relink.py: repair wikilinks to a renamed note, unique match only.

Each behaviour is proven in both directions: what it fixes, and what it must leave alone (an
ambiguous target, a link that already resolves, code, frontmatter, a forbidden zone, a dry run).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / "scripts" / "vault-relink.py"

NOTES = {
    "notes/datacenter-strategy.md": "---\ntitle: Datacenter Strategy\naliases:\n  - DC Strategy\n---\nbody\n",
    "notes/cafe-creme.md": "---\ntitle: x\n---\nbody\n",
    "notes/twin-a.md": "---\naliases: [Twin]\n---\n",
    "notes/twin-b.md": "---\naliases: [Twin]\n---\n",
    "notes/already-fine.md": "plain\n",
    "kept/legal.md": "see [[Datacenter Strategy]]\n",
    "hub.md": (
        "---\nrelated: \"[[Datacenter Strategy]]\"\n---\n"
        "plain [[Datacenter Strategy]]\n"
        "shown [[Datacenter Strategy|the strategy]]\n"
        "anchor [[DC Strategy#Goals]]\n"
        "embed ![[Datacenter Strategy]]\n"
        "| table | [[Datacenter Strategy\\|tbl]] |\n"
        "wrapped [[Datacenter\n  Strategy]]\n"
        "accent [[Café Crème]]\n"
        "ambiguous [[Twin]]\n"
        "fine [[already-fine]]\n"
        "gone [[Never Written]]\n"
        "code `[[Datacenter Strategy]]`\n"
        "```\n[[Datacenter Strategy]]\n```\n"
    ),
}


def _vault(tmp_path, zones=None):
    root = tmp_path / "v"
    for rel, body in NOTES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    env = os.environ.copy()
    env["VAULT_ROOT"] = str(root)
    env.pop("VAULT_SCAN_EXCLUDE", None)
    if zones:
        env["VAULT_FORBIDDEN_ZONES"] = zones
    else:
        env.pop("VAULT_FORBIDDEN_ZONES", None)
    return root, env


def _run(env, *args):
    return subprocess.run([sys.executable, str(ENGINE), *args], capture_output=True, text=True,
                          encoding="utf-8", env=env)


def test_dry_run_writes_nothing_and_counts(tmp_path):
    root, env = _vault(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*.md")}
    r = _run(env, "--json")
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert {p: p.read_bytes() for p in root.rglob("*.md")} == before
    # hub: plain, shown, anchor, embed, table, wrapped, accent = 7; kept/legal.md = 1
    assert d["links_fixable"] == 8
    assert d["ambiguous_targets"] == 1
    assert d["unresolved_in_frontmatter_skipped"] == 1
    assert d["files_written"] == 0


def test_apply_rewrites_and_keeps_what_the_reader_sees(tmp_path):
    root, env = _vault(tmp_path)
    r = _run(env, "--apply", "--force")
    assert r.returncode == 0, r.stderr
    hub = (root / "hub.md").read_text(encoding="utf-8")
    assert "plain [[datacenter-strategy|Datacenter Strategy]]" in hub
    assert "shown [[datacenter-strategy|the strategy]]" in hub
    assert "anchor [[datacenter-strategy#Goals|DC Strategy]]" in hub
    assert "embed ![[datacenter-strategy|Datacenter Strategy]]" in hub
    assert "[[datacenter-strategy\\|tbl]]" in hub                  # escaped pipe kept for tables
    assert "wrapped [[datacenter-strategy|Datacenter Strategy]]" in hub   # collapsed to one line
    assert "accent [[cafe-creme|Café Crème]]" in hub              # diacritics folded for matching


def test_apply_leaves_ambiguous_resolved_unmatched_code_and_frontmatter(tmp_path):
    root, env = _vault(tmp_path)
    _run(env, "--apply", "--force")
    hub = (root / "hub.md").read_text(encoding="utf-8")
    assert "ambiguous [[Twin]]" in hub
    assert "fine [[already-fine]]" in hub
    assert "gone [[Never Written]]" in hub
    assert "code `[[Datacenter Strategy]]`" in hub
    assert "```\n[[Datacenter Strategy]]\n```" in hub
    assert 'related: "[[Datacenter Strategy]]"' in hub


def test_apply_is_idempotent(tmp_path):
    root, env = _vault(tmp_path)
    _run(env, "--apply", "--force")
    after = {p: p.read_bytes() for p in root.rglob("*.md")}
    d = json.loads(_run(env, "--json").stdout)
    assert d["links_fixable"] == 0
    _run(env, "--apply", "--force")
    assert {p: p.read_bytes() for p in root.rglob("*.md")} == after


def test_forbidden_zone_held_unless_overridden(tmp_path):
    root, env = _vault(tmp_path, zones="kept")
    _run(env, "--apply", "--force")
    assert (root / "kept" / "legal.md").read_text(encoding="utf-8") == "see [[Datacenter Strategy]]\n"
    assert "[[datacenter-strategy|" in (root / "hub.md").read_text(encoding="utf-8")
    _run(env, "--apply", "--force", "--include-forbidden")
    assert "[[datacenter-strategy|Datacenter Strategy]]" in (root / "kept" / "legal.md").read_text(encoding="utf-8")


def test_only_limits_the_source_notes(tmp_path):
    root, env = _vault(tmp_path)
    _run(env, "--apply", "--force", "--only", "kept")
    assert "[[datacenter-strategy|" in (root / "kept" / "legal.md").read_text(encoding="utf-8")
    assert "plain [[Datacenter Strategy]]" in (root / "hub.md").read_text(encoding="utf-8")


def test_stem_collision_links_by_path(tmp_path):
    # The matched note's stem exists twice in the collection, so a bare [[stem]] would be ambiguous
    # to the editor: the rewrite must carry the vault-relative path instead.
    root, env = _vault(tmp_path)
    for folder, title in (("a", "Network Plan"), ("b", "Something Else")):
        p = root / folder / "plan.md"
        p.parent.mkdir(parents=True)
        p.write_text(f"---\ntitle: {title}\n---\n", encoding="utf-8")
    (root / "links.md").write_text("see [[Network Plan]]\n", encoding="utf-8")
    _run(env, "--apply", "--force", "--only", "links.md")
    assert (root / "links.md").read_text(encoding="utf-8") == "see [[a/plan|Network Plan]]\n"
