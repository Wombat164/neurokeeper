"""#63: targets outside the collection are counted apart from broken links, by kind, never dropped."""
import json
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "vault-ref-audit.py")
BS = chr(92)

NOTE = (
    "[[missing-note]] and [[present]].\n\n"
    "[site](https://example.org/page) [file](file:///N:/share/contract.pdf) [mail](mailto:someone@example.org)\n\n"
    f"[share]({BS}{BS}server{BS}share{BS}doc.docx) [drive](C:/Users/x/doc.docx)\n"
)


def _vault(root, files):
    for rel, txt in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return root


def _json(vault):
    env = dict(os.environ, VAULT_ROOT=str(vault))
    for k in ("VAULT_SCAN_EXCLUDE", "VAULT_REFAUDIT_SOURCE_EXCLUDE", "VAULT_REFAUDIT_EXCLUDE"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, ENGINE, "--json"], capture_output=True, text=True, env=env)
    assert r.returncode in (0, 1), r.stderr
    return json.loads(r.stdout)


def test_external_targets_are_their_own_count_by_kind(tmp_path):
    d = _json(_vault(tmp_path / "v", {"notes/a.md": NOTE, "present.md": "x [[notes/a]]\n"}))
    assert [b["target"] for b in d["broken_links"]] == ["missing-note"]
    assert d["counts"]["external_refs"] == 5
    assert d["external_by_kind"] == {"drive-path": 1, "file-uri": 1, "other-uri": 1, "unc-path": 1,
                                               "url": 1}
    assert d["broken_links_by_folder"] == {"notes": 1}


def test_fixing_an_internal_link_moves_only_the_broken_count(tmp_path):
    v = _vault(tmp_path / "v", {"notes/a.md": NOTE, "present.md": "x [[notes/a]]\n"})
    before = _json(v)["counts"]
    (v / "missing-note.md").write_text("now here\n", encoding="utf-8")
    after = _json(v)["counts"]
    assert (before["broken_links"], after["broken_links"]) == (1, 0)
    assert before["external_refs"] == after["external_refs"] == 5
