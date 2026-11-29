"""Tests for the read-only reporters: vault-frontmatter-lint.py + vault-taxonomy-inventory.py.

Locks: lint is advisory (exit 0) and counts off-vocab values; outbox `pending` is exempt
only when note_type:outbox (the by-path one is still flagged -> count == 1); inventory
--json keys are stable and fenced inline tags are not counted.
"""
import json

LINT = "vault-frontmatter-lint.py"
INV = "vault-taxonomy-inventory.py"


def test_lint_offvocab_and_outbox_exemption(mini_vault, run_engine):
    r = run_engine(LINT, "--json", env=mini_vault["env"])
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout)

    status = res["offvocab"]["status"]
    # issue #3: offvocab.<field>.<value> is now the LIST of offending file paths (per-value count = len)
    assert isinstance(status.get("open"), list) and len(status["open"]) == 1
    assert len(status.get("in-review", [])) == 1
    assert len(status.get("approved", [])) == 1
    # Two notes have status:pending; the note_type:outbox one is EXEMPT, so only the
    # by-path outbox note is flagged. len==1 proves the note_type exemption works.
    assert len(status.get("pending", [])) == 1
    # the emitted values are actionable .md FILE paths (not the containing dir) - issue #3
    assert all(p.endswith(".md") for vals in status.values() for p in vals)

    assert res["counts"]["parse_err"] == 1          # malformed.md
    assert res["counts"]["missing_note_type"] >= 1


def test_lint_check_is_advisory_exit_zero(mini_vault, run_engine):
    r = run_engine(LINT, "--check", env=mini_vault["env"])
    assert r.returncode == 0


def test_inventory_json_keys_stable(mini_vault, run_engine):
    r = run_engine(INV, "--json", env=mini_vault["env"])
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)

    assert {"total_md", "by_top_dir", "naming", "frontmatter", "tags"} <= set(d)
    assert {"with_fm", "field_frequency", "status_values", "coverage_pct"} <= set(d["frontmatter"])
    assert {"distinct_total", "top_30", "merge_candidate_groups"} <= set(d["tags"])
    assert "with_ -- " in d["naming"]
    assert d["naming"]["with_ -- "] >= 1               # Foo Bar -- Baz
    assert d["naming"]["with_emdash_or_endash"] >= 1   # Alpha — Beta

    top = d["tags"]["top_30"]
    assert "project" in top        # inline tag counted
    assert "ignored" not in top    # fenced inline tag NOT counted (code-fence strip)


def test_lint_sphere_exempt_note_types(tmp_path, run_engine):
    """`exempt_note_types` on an axis: a missing sphere on a daily note is by design, not a finding;
    a missing sphere on an ordinary note still is, and a present value is still validated."""
    import os
    schema = tmp_path / "schema.yaml"
    schema.write_text(
        "axes:\n"
        "  note_type:\n    values: [note, daily]\n"
        "  sphere:\n    values: [personal]\n    recommended: true\n    exempt_note_types: [daily]\n"
        "state:\n  status:\n    values: [active]\n", encoding="utf-8")
    vault = tmp_path / "v"; vault.mkdir()
    (vault / "day.md").write_text("---\nnote_type: daily\nstatus: active\n---\n# d\n", encoding="utf-8")
    (vault / "note.md").write_text("---\nnote_type: note\nstatus: active\n---\n# n\n", encoding="utf-8")
    (vault / "bad.md").write_text("---\nnote_type: daily\nsphere: work\nstatus: active\n---\n# b\n", encoding="utf-8")
    env = dict(os.environ, VAULT_ROOT=str(vault), FRONTMATTER_SCHEMA=str(schema))
    r = run_engine(LINT, "--json", env=env)
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout)
    assert res["files"]["missing_sphere"] == ["note.md"]
    assert "work" in res["offvocab"]["sphere"]
