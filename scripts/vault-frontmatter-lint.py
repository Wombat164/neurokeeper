#!/usr/bin/env python3
# @capability:  frontmatter-lint
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/vault-frontmatter-lint.py
# @prompt:      (none)
# @adapters:    cli
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         docs/pattern-portable-core-and-adapters.md
"""Deterministic frontmatter linter. Validates vault notes against the
L2 schema (frontmatter-schema.yaml): off-vocab values (status/maturity/horizon/lang/note_type/
sphere), missing recommended axes (note_type/sphere), date-field redundancy, unknown fields.
Read-only. --json / --terse / --check (advisory: reports, exits 0 -- tighten later when vault is clean).
Usage: python scripts/vault-frontmatter-lint.py [--json|--terse|--check] [--schema P] [--vault P]
"""
import os, re, sys, json
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vault_lib import VAULT, md_files, parse_frontmatter, force_utf8_stdout   # shared core
try:
    import yaml
except Exception:
    yaml = None

SCHEMA = os.environ.get("FRONTMATTER_SCHEMA") or os.path.join(VAULT, ".claude/data/frontmatter-schema.yaml")
# Markdown that lives in a vault but is not a note: agent instructions, repo readme, memory index.
# Override with VAULT_NON_NOTES (comma-separated basenames).
NON_NOTES = set(z.strip() for z in (os.environ.get("VAULT_NON_NOTES")
                                    or "CLAUDE.md,README.md,MEMORY.md,AGENTS.md").split(",") if z.strip())
EXAMPLE_SCHEMA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "config.example", "frontmatter-schema.example.yaml")


def resolve_schema():
    """(path, used_example): the configured schema if present, else the bundled example, else None."""
    if os.path.isfile(SCHEMA):
        return SCHEMA, False
    if os.path.isfile(EXAMPLE_SCHEMA):
        return EXAMPLE_SCHEMA, True
    return None, False

def flatten(items):
    out = set()
    for it in items or []:
        for x in re.split(r"[,\s]+", str(it)):
            if x: out.add(x)
    return out

def main():
    force_utf8_stdout()
    args = sys.argv[1:]
    mode = ("json" if "--json" in args else "terse" if "--terse" in args
            else "check" if "--check" in args else "report")
    if not yaml:
        print("PyYAML required", file=sys.stderr); sys.exit(2)
    schema_path, used_example = resolve_schema()
    if schema_path is None:
        print(f"FRONTMATTER_SCHEMA not found (looked at: {SCHEMA}).\n"
              "Set FRONTMATTER_SCHEMA to your schema-as-code file -- copy + edit "
              "config.example/frontmatter-schema.example.yaml.", file=sys.stderr)
        sys.exit(2)
    if used_example:
        print(f"NOTE: FRONTMATTER_SCHEMA unset/missing; using the bundled example: {schema_path}",
              file=sys.stderr)
    sc = yaml.safe_load(open(schema_path, encoding="utf-8"))
    axes, state = sc.get("axes", {}), sc.get("state", {})
    nt_vals = set(axes.get("note_type", {}).get("values", []))
    sph_vals = set(axes.get("sphere", {}).get("values", []))
    # An axis declared `recommended: false` is still VALIDATED when present (off-vocab values are
    # reported) but its absence is no longer counted. Lets a vault define a vocabulary it has not
    # rolled out yet without a missing-count firing on nearly every note -- a warning that fires on
    # 95% of a vault is noise, and noise is why nobody reads the lint. Default stays true (report),
    # so existing schemas are unaffected.
    warn_missing = {ax: axes.get(ax, {}).get("recommended", True) for ax in ("note_type", "sphere")}
    # Per-axis `exempt_note_types`: note types for which a missing axis is by design, not a finding
    # (e.g. daily notes span every sphere). Present values are still validated.
    exempt = {ax: set(axes.get(ax, {}).get("exempt_note_types", [])) for ax in ("note_type", "sphere")}
    vocab = {k: set(state.get(k, {}).get("values", [])) for k in ("status", "maturity", "horizon", "lang")}
    outbox_status = set(state.get("status", {}).get("outbox_values", []))
    known = flatten(sc.get("known_fields"))

    c = Counter()
    offvocab = {k: Counter() for k in ("status", "maturity", "horizon", "lang", "note_type", "sphere")}
    unknown = Counter()
    # per-finding + per-offvocab-value file lists, so --json is actionable without a second grep pass (issue #3)
    files = {k: [] for k in ("no_fm", "parse_err", "missing_note_type", "missing_sphere", "unknown_fields")}
    offvocab_files = {k: {} for k in ("status", "maturity", "horizon", "lang", "note_type", "sphere")}

    for path, rel in md_files():
        # Repo-root config/readme files live in the vault but are not notes -- they have no note_type
        # and never will, so counting them as findings is a permanent false positive.
        if os.path.basename(path) in NON_NOTES:
            continue
        c["files"] += 1
        frel = os.path.join(rel, os.path.basename(path)).replace(os.sep, "/")  # note relpath (issue #3: md_files' rel is the reldir)
        try: text = open(path, encoding="utf-8", errors="replace").read()
        except Exception: continue
        fm = parse_frontmatter(text)
        if fm is None: c["no_fm"] += 1; files["no_fm"].append(frel); continue
        if fm.get("__parse_error__"): c["parse_err"] += 1; files["parse_err"].append(frel); continue
        if "note_type" not in fm:
            if warn_missing["note_type"]:
                c["missing_note_type"] += 1; files["missing_note_type"].append(frel)
        elif str(fm["note_type"]) not in nt_vals:
            c["offvocab_note_type"] += 1; offvocab["note_type"][str(fm["note_type"])] += 1
            offvocab_files["note_type"].setdefault(str(fm["note_type"]), []).append(frel)
        if "sphere" not in fm:
            if warn_missing["sphere"] and str(fm.get("note_type")) not in exempt["sphere"]:
                c["missing_sphere"] += 1; files["missing_sphere"].append(frel)
        else:
            for x in (fm["sphere"] if isinstance(fm["sphere"], list) else [fm["sphere"]]):
                if str(x) not in sph_vals:
                    c["offvocab_sphere"] += 1; offvocab["sphere"][str(x)] += 1
                    offvocab_files["sphere"].setdefault(str(x), []).append(frel)
        for key in ("status", "maturity", "horizon", "lang"):
            v = fm.get(key)
            if v is None: continue
            allowed = vocab[key] | (outbox_status if (key == "status" and fm.get("note_type") == "outbox") else set())
            for x in (v if isinstance(v, list) else [v]):
                if str(x) not in allowed:
                    c["offvocab_" + key] += 1; offvocab[key][str(x)] += 1
                    offvocab_files[key].setdefault(str(x), []).append(frel)
        # date+created coexistence is benign (2026-06-27 decision) -- not flagged
        if [k for k in fm.keys() if k not in known]:
            c["unknown_fields"] += 1; files["unknown_fields"].append(frel)
            for k in fm.keys():
                if k not in known: unknown[k] += 1

    # issue #3: offvocab.<field>.<value> = [file paths] (the raiser expects the paths HERE, not
    # in a side block); per-value count = len(list). `files` carries the non-offvocab per-finding
    # path lists (no_fm / parse_err / missing_note_type / missing_sphere / unknown_fields).
    result = {"counts": dict(c),
              "offvocab": {k: {val: paths for val, paths in v.items()} for k, v in offvocab_files.items()},
              "unknown_fields": dict(unknown.most_common(20)),
              "files": dict(files)}
    if mode == "json": print(json.dumps(result, indent=2, ensure_ascii=False)); return
    if mode == "terse":
        print(f"frontmatter: {c['files']} notes | missing note_type {c['missing_note_type']} / sphere "
              f"{c['missing_sphere']} | offvocab status {c['offvocab_status']}")
        return
    print(f"=== FRONTMATTER LINT ({c['files']} notes) ===")
    for k in ("no_fm","parse_err","missing_note_type","missing_sphere","offvocab_status",
              "offvocab_maturity","offvocab_horizon","offvocab_lang","offvocab_note_type",
              "offvocab_sphere","unknown_fields"):
        print(f"  {k}: {c[k]}")
    print("\noff-vocab STATUS values (-> reconcile via schema map):")
    for v, n in offvocab["status"].most_common(): print(f"  {v}: {n}")
    print("off-vocab MATURITY / HORIZON / LANG:")
    for cat in ("maturity","horizon","lang"):
        if offvocab[cat]: print(f"  {cat}: {dict(offvocab[cat])}")
    print("top UNKNOWN fields:")
    for k, n in unknown.most_common(15): print(f"  {k}: {n}")
    if mode == "check": sys.exit(0)  # advisory until the vault is reconciled

if __name__ == "__main__":
    main()
