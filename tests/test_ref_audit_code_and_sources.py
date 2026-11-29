"""ref-audit: links inside code are not links (#71); attachment folders are targets, not link sources (#72)."""
import json
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "vault-ref-audit.py")


def _vault(root, files):
    root.mkdir(parents=True, exist_ok=True)
    for rel, txt in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return root


def _json(vault, **env):
    full = dict(os.environ, VAULT_ROOT=str(vault))
    for k in ("VAULT_SCAN_EXCLUDE", "VAULT_REFAUDIT_SOURCE_EXCLUDE", "VAULT_REFAUDIT_EXCLUDE"):
        full.pop(k, None)
    full.update(env)
    r = subprocess.run([sys.executable, ENGINE, "--json"], capture_output=True, text=True, env=full)
    assert r.returncode in (0, 1), r.stderr
    return json.loads(r.stdout)


def _targets(d):
    return sorted(b["target"] for b in d["broken_links"])


def test_links_in_inline_code_and_fences_are_not_collected(tmp_path):
    v = _vault(tmp_path / "v", {
        "style.md": (
            "A real link to [[missing-prose]].\n\n"
            "Validate every generated `[[wikilink]]` before writing.\n\n"
            "Double backticks: ``a [[double-ticked]] link``.\n\n"
            "```\n[[in-backtick-fence]]\n```\n\n"
            "~~~\n[[in-tilde-fence]]\n~~~\n"),
    })
    assert _targets(_json(v)) == ["missing-prose"]


def test_heading_with_inline_code_still_resolves_as_an_anchor(tmp_path):
    v = _vault(tmp_path / "v", {
        "a.md": "See [[b#Using `init` safely]].\n",
        "b.md": "# Using `init` safely\ntext\n",
    })
    d = _json(v)
    assert d["broken_links"] == [] and d["broken_anchors"] == []


def test_attachment_notes_are_targets_but_not_sources(tmp_path):
    v = _vault(tmp_path / "v", {
        "note.md": "Saved page: [[Attachments/saved-page]]\n",
        "Attachments/saved-page.md": "[home](/news) [up](../) [[nowhere]]\n",
        "Attachments/unlinked-page.md": "nothing links here\n",
    })
    d = _json(v, VAULT_SCAN_EXCLUDE=".obsidian,.git,Attachments")
    assert d["broken_links"] == []                              # the saved page is not audited as a source
    assert "Attachments/unlinked-page.md" not in d["orphans"]   # nor counted as an orphan
    assert "note.md" not in d["dead_ends"]                      # but it still resolves as a target
    assert d["counts"]["sources"] == 1 and d["counts"]["source_excluded"] == 2


def test_source_exclude_override_and_default_without_config(tmp_path):
    files = {"note.md": "[[Attachments/page]]\n", "Attachments/page.md": "[[nowhere]]\n"}
    v = _vault(tmp_path / "v", files)
    assert _targets(_json(v)) == ["nowhere"]                    # no scan excludes: everything is a source
    d = _json(v, VAULT_SCAN_EXCLUDE="Attachments", VAULT_REFAUDIT_SOURCE_EXCLUDE="")
    assert _targets(d) == ["nowhere"]                           # explicit empty override audits everything
