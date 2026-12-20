#!/usr/bin/env python3
# @capability:  relink
# @compute:     deterministic
# @effect:      mutating (dry run by default; --apply writes)
# @engine:      scripts/vault-relink.py
# @prompt:      (none)
# @adapters:    cli
# @portability: L1a-generic
# @forbidden:   honours VAULT_FORBIDDEN_ZONES; --include-forbidden is the attended override
# @audit:       git
# @status:      active
# @doc:         wiki/content/reference/index.md
"""vault-relink.py -- repair wikilinks that point at a note which still exists under another name.

ref-audit finds broken links; name-reconcile keeps links intact during a rename it performs itself.
Neither repairs links that are ALREADY broken because a note was renamed some other way (by hand, by
an editor without link updating, before a naming convention existed). In Obsidian a link does not
resolve through `aliases:`, so a renamed note that kept its old name as an alias still leaves every
`[[Old Name]]` broken while autocomplete keeps offering it.

What it does, per unresolved wikilink (code fences, inline code and frontmatter are never touched):

  1. EXACT   the target equals another note's title or alias (case-insensitive, whitespace collapsed)
  2. NORMAL  the target equals a note's stem, title or alias after normalising case, punctuation,
             `--` separators and diacritics

A fix is proposed only when exactly ONE note matches. Ambiguous and unmatched targets are reported,
never touched: the engine does not choose between candidates and never invents a link. The target
note already exists and the collection itself declared the name (filename, title or alias), which is
what keeps this deterministic.

The rewrite keeps what the reader sees: `[[Old Name]]` becomes `[[new-stem|Old Name]]`; an existing
display text, a `#heading` anchor, an embed `!` and the escaped pipe used in tables are preserved, and
a link title wrapped across lines is collapsed to one line. Only wikilinks: markdown `[x](y.md)` links
are counted, not rewritten.

  python scripts/vault-relink.py                 # dry run: proposal table, ambiguous list
  python scripts/vault-relink.py --json
  python scripts/vault-relink.py --only "03 - Domains"
  python scripts/vault-relink.py --apply         # editor must be closed (or --force)
  python scripts/vault-relink.py --apply --include-forbidden   # attended run into VAULT_FORBIDDEN_ZONES

Exit: 0 reported or applied; 2 not configured / bad arguments / editor open on --apply;
      3 the collection could not be read.
"""
import argparse
import collections
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vault_lib import (VAULT, FORBIDDEN_ZONES, in_forbidden_zone, md_files,   # noqa: E402
                        parse_frontmatter, safe_write, force_utf8_stdout, VaultWriteError)
from _backend import get_backend  # noqa: E402

WIKILINK = re.compile(r"(!?)\[\[([^\[\]]+?)\]\]")
FENCE = re.compile(r"```.*?```|~~~.*?~~~", re.S)
INLINE_CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)")
URI = re.compile(r"^[a-z][a-z0-9+.\-]*:", re.I)
MDLINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
TRANSLIT = str.maketrans({"ß": "ss", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
                          "œ": "oe", "Œ": "OE", "đ": "d", "Đ": "D", "þ": "th"})


def collapse(s):
    return re.sub(r"\s+", " ", s).strip()


def exact_key(s):
    return collapse(s).lower()


def norm_key(s):
    s = unicodedata.normalize("NFKD", s.translate(TRANSLIT)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def skipped_spans(text):
    """Spans no rewrite may touch: frontmatter, fenced code, inline code."""
    spans = []
    if text.startswith("---"):
        m = re.match(r"---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
        if m:
            spans.append((0, m.end()))
    spans += [(m.start(), m.end()) for m in FENCE.finditer(text)]
    spans += [(m.start(), m.end()) for m in INLINE_CODE.finditer(text)]
    return spans


def inside(pos, spans):
    return any(a <= pos < b for a, b in spans)


def split_inner(inner):
    """(target, anchor, display, escaped_pipe) from the text between [[ and ]]."""
    display, escaped = None, False
    m = re.search(r"\\?\|", inner)
    if m:
        escaped = m.group(0) == "\\|"
        display = inner[m.end():]
        inner = inner[:m.start()]
    anchor = None
    if "#" in inner:
        inner, anchor = inner.split("#", 1)
    return inner, anchor, display, escaped


def build_index(vault, notes):
    """Name tables over every note: what resolves already, and which keys point at which notes."""
    stems = collections.defaultdict(set)      # lower stem -> relpaths
    paths = set()                             # lower relpath without .md
    exact = collections.defaultdict(set)      # title/alias exact key -> relpaths
    normal = collections.defaultdict(set)     # normalised stem/title/alias -> relpaths
    for abspath, _ in notes:
        rel = os.path.relpath(abspath, vault).replace(os.sep, "/")
        stem = os.path.basename(rel)[:-3]
        stems[stem.lower()].add(rel)
        paths.add(rel[:-3].lower())
        normal[norm_key(stem)].add(rel)
        try:
            with open(abspath, encoding="utf-8", errors="replace") as fh:
                head = fh.read(65536)
        except OSError:
            continue
        fm = parse_frontmatter(head) or {}
        if fm.get("__parse_error__"):
            continue
        names = []
        if isinstance(fm.get("title"), str):
            names.append(fm["title"])
        al = fm.get("aliases")
        if isinstance(al, str):
            names.append(al)
        elif isinstance(al, list):
            names += [str(a) for a in al if a]
        for n in names:
            exact[exact_key(n)].add(rel)
            normal[norm_key(n)].add(rel)
    assets = set()
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if not f.endswith(".md"):
                assets.add(f.lower())
    return stems, paths, exact, normal, assets


def resolves(target, stems, paths, assets):
    t = collapse(target)
    if t.lower().endswith(".md"):
        t = t[:-3]
    low = t.lower().strip("/")
    return (os.path.basename(low) in stems or low in paths or
            os.path.basename(low) in assets)


def match(target, exact, normal):
    t = collapse(target)
    if t.lower().endswith(".md"):
        t = t[:-3]
    base = os.path.basename(t)
    for rule, table, key in (("exact", exact, exact_key(base)), ("exact", exact, exact_key(t)),
                             ("normal", normal, norm_key(base))):
        hits = table.get(key)
        if hits:
            return rule, sorted(hits)
    return None, []


def main():
    force_utf8_stdout()
    ap = argparse.ArgumentParser(description="Repair wikilinks that point at a renamed note (unique match only).")
    ap.add_argument("--apply", action="store_true", help="write the fixes (default: dry run)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only", default="", help="limit SOURCE notes to this vault-relative folder prefix")
    ap.add_argument("--include-forbidden", action="store_true",
                    help="also write inside VAULT_FORBIDDEN_ZONES (attended runs only)")
    ap.add_argument("--force", action="store_true", help="skip the editor-closed guard on --apply")
    a = ap.parse_args()

    vault = VAULT
    if not os.path.isdir(vault):
        print(f"relink: VAULT_ROOT is not a directory: {vault}", file=sys.stderr)
        return 2
    try:
        notes = list(md_files(vault))
    except OSError as exc:
        print(f"relink: cannot read the collection: {exc}", file=sys.stderr)
        return 3
    stems, paths, exact, normal, assets = build_index(vault, notes)
    unique_stem = {s for s, rels in stems.items() if len(rels) == 1}
    only = a.only.replace("\\", "/").strip("/")

    proposals, ambiguous, unmatched = [], collections.defaultdict(set), collections.Counter()
    skipped_frontmatter = md_unresolved = forbidden_files = 0
    edits = {}                                                # abspath -> new text
    for abspath, reldir in notes:
        rel = os.path.relpath(abspath, vault).replace(os.sep, "/")
        if only and not (rel == only or rel.startswith(only + "/")):
            continue
        try:
            with open(abspath, encoding="utf-8", newline="") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        spans = skipped_spans(text)
        fm_end = spans[0][1] if spans and spans[0][0] == 0 and text.startswith("---") else 0
        for m in MDLINK.finditer(text):
            tgt = m.group(1).strip().strip("<>")
            if tgt.lower().endswith(".md") and not URI.match(tgt) and not inside(m.start(), spans) \
                    and not resolves(tgt, stems, paths, assets):
                md_unresolved += 1
        new_text, changed = text, []
        for m in sorted(WIKILINK.finditer(text), key=lambda x: x.start(), reverse=True):
            target, anchor, display, escaped = split_inner(m.group(2))
            if not target.strip() or target.startswith("#") or URI.match(target.strip()):
                continue
            if resolves(target, stems, paths, assets):
                continue
            if inside(m.start(), spans):
                if m.start() < fm_end:
                    skipped_frontmatter += 1
                continue
            rule, hits = match(target, exact, normal)
            if not hits:
                unmatched[collapse(target)] += 1
                continue
            if len(hits) > 1:
                ambiguous[collapse(target)].update(hits)
                continue
            dest = hits[0]
            stem = os.path.basename(dest)[:-3]
            new_target = stem if stem.lower() in unique_stem else dest[:-3]
            shown = collapse(display) if display is not None else collapse(target)
            sep = "\\|" if escaped else "|"
            body = new_target + ("#" + anchor if anchor else "")
            if shown and shown != body:
                body += sep + shown
            repl = m.group(1) + "[[" + body + "]]"
            new_text = new_text[:m.start()] + repl + new_text[m.end():]
            changed.append({"source": rel, "from": collapse(m.group(0)), "to": repl, "rule": rule,
                            "target": collapse(target), "resolves_to": dest})
        if changed:
            zone = in_forbidden_zone(os.path.dirname(rel)) if FORBIDDEN_ZONES else False
            for c in changed:
                c["forbidden_zone"] = bool(zone)
            proposals.extend(reversed(changed))
            if zone and not a.include_forbidden:
                forbidden_files += 1
            else:
                edits[abspath] = new_text

    by_rule = collections.Counter(p["rule"] for p in proposals)
    by_target = collections.defaultdict(lambda: {"links": 0, "files": set(), "resolves_to": ""})
    for p in proposals:
        e = by_target[p["target"]]
        e["links"] += 1
        e["files"].add(p["source"])
        e["resolves_to"] = p["resolves_to"]

    written = 0
    if a.apply and edits:
        try:
            get_backend(vault=vault).assert_safe_to_write(a.force)
        except SystemExit:
            print("relink: the editor is running; close it or pass --force", file=sys.stderr)
            return 2
        for path, text in edits.items():
            try:
                safe_write(path, text, root=vault)
                written += 1
            except VaultWriteError as exc:
                print(f"relink: refused {path}: {exc}", file=sys.stderr)

    summary = {
        "mode": "apply" if a.apply else "dry-run",
        "links_fixable": len(proposals),
        "targets_fixable": len(by_target),
        "files_with_fixes": len({p["source"] for p in proposals}),
        "files_written": written,
        "files_held_forbidden_zone": forbidden_files,
        "by_rule": dict(by_rule),
        "ambiguous_targets": len(ambiguous),
        "unmatched_links": sum(unmatched.values()),
        "unresolved_in_frontmatter_skipped": skipped_frontmatter,
        "unresolved_markdown_links_not_handled": md_unresolved,
    }
    if a.json:
        print(json.dumps({**summary, "proposals": proposals,
                          "ambiguous": {k: sorted(v) for k, v in ambiguous.items()}}, indent=1))
        return 0
    print(f"=== RELINK ({summary['mode']}) ===")
    for k, v in summary.items():
        if k != "mode":
            print(f"  {k:40s} {v}")
    print("\nfixable targets (links, files) -> note:")
    for t, e in sorted(by_target.items(), key=lambda kv: -kv[1]["links"]):
        print(f"  {e['links']:4d} {len(e['files']):3d}  {t[:70]!r} -> {e['resolves_to']}")
    if ambiguous:
        print("\nambiguous (never touched):")
        for t, hits in sorted(ambiguous.items())[:40]:
            print(f"  {t[:70]!r}: {', '.join(sorted(hits)[:4])}")
    if not a.apply:
        print("\ndry run: nothing written. Re-run with --apply (editor closed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
