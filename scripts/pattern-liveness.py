#!/usr/bin/env python3
# @capability:  pattern-liveness
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/pattern-liveness.py
# @prompt:      (none)
# @adapters:    cli, ci, hook
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         wiki/content/reference/index.md
"""pattern-liveness.py -- prove each pattern can still MATCH, by making it find a planted token.

`gate-liveness` proves a gate can refuse. This proves a pattern can match, and the gap it closes is
the same one a level down: a detector whose patterns are blind returns zero findings, and zero
findings is indistinguishable from a healthy subject.

THE MEASURED CASE. A set of identifier patterns was written `\\bCODE\\b`, which is the obvious way
and is wrong for the text it was pointed at. `\\b` counts underscore as a WORD CHARACTER, so
`\\bCODE\\b` cannot match `PREFIX_CODE_Annex_v3.docx` at all. Document exports carry identifiers in
filenames far more reliably than in prose, so the patterns were blind exactly where the evidence
lived. Six collections returned zero identifiers. Every run exited clean. The same defect had been
recorded once already in the same deployment against a different pattern, and writing it down did
not prevent the repeat, which is the argument for a check rather than a note.

WHAT IT ASSERTS. Each pattern is tested against a probe token embedded in contexts that really
occur. A pattern that cannot find its own token beside a separator is BLIND. A literal pattern that
matches its token glued to further alphanumerics is BROAD, which is the opposite error and the one a
blindness-only check would encourage. See `_patterns.py` for why the broad half is skipped for
variable-length shapes: gluing a character to a shape's probe can produce another valid instance of
that shape, and asserting otherwise made the check the thing that was wrong.

WHAT IT WILL NOT DO. It does not guess. A pattern whose literal core cannot be extracted
conservatively is DECLINED and counted, never silently passed, because quietly skipping the hard
cases is the failure mode this engine exists to name. Supply `--example NAME=TOKEN` for those.

EXIT: 0 clean, 1 findings, 2 not configured, 3 unreachable.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _patterns as P                                                        # noqa: E402

try:
    import _coverage as COVERAGE
except Exception:                                                            # pragma: no cover
    COVERAGE = None

SCANNABLE = {".py", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini"}

# A quoted string is treated as a candidate pattern when it carries a word boundary next to
# something a pattern would anchor. Deliberately narrow: this runs on every save, and a guard that
# fires on prose gets switched off. Comment lines are excluded because documentation ABOUT this
# defect necessarily contains the defect.
LITERAL = re.compile(r"""(['"])((?:\\.|(?!\1).)*?)\1""")
LOOKS_LIKE_PATTERN = re.compile(r"\\b[\[\(A-Za-z0-9]|[\[\(A-Za-z0-9]\\b")


def _dig(obj, dotted: str):
    cur = obj
    for part in [p for p in dotted.split(".") if p]:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def load_pattern_set(path: pathlib.Path, key: str):
    """{name: pattern} from a YAML or JSON config, or None when the key is absent."""
    text = path.read_text(encoding="utf-8")
    # Sniffed rather than decided by suffix. A config copied aside for comparison keeps its content
    # and loses its extension, and routing a `.bak` of a YAML file to the JSON parser reported
    # UNREACHABLE for a file that was perfectly readable.
    try:
        data = json.loads(text)
    except Exception:
        import yaml
        data = yaml.safe_load(text)
    node = _dig(data, key) if key else data
    if node is None:
        return None
    if isinstance(node, dict):
        return {k: v for k, v in node.items() if isinstance(v, str)}
    if isinstance(node, list):
        return {f"[{i}]": v for i, v in enumerate(node) if isinstance(v, str)}
    return None


def scan_source(path: pathlib.Path):
    """[(line_no, literal)] for quoted strings in a source file that look like anchored patterns."""
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for m in LITERAL.finditer(line):
            body = m.group(2)
            if "\\b" in body and LOOKS_LIKE_PATTERN.search(body):
                out.append((n, body))
    return out


def added_lines(path: pathlib.Path):
    """Line numbers this working tree adds versus HEAD, or None when git cannot say.

    A guard that fires on a pre-existing backlog is a guard that gets switched off, so findings are
    restricted to what the current edit introduced. `None` means unknown, and the caller must then
    report the backlog as a COUNT rather than pretending it is new.
    """
    try:
        r = subprocess.run(["git", "diff", "-U0", "HEAD", "--", str(path)],
                           capture_output=True, text=True, cwd=str(path.parent), timeout=20)
        if r.returncode != 0:
            return None
    except Exception:
        return None
    lines, cur = set(), None
    for ln in r.stdout.splitlines():
        m = re.match(r"^@@ -\S+ \+(\d+)(?:,(\d+))?", ln)
        if m:
            cur = int(m.group(1))
            continue
        if cur is None:
            continue
        if ln.startswith("+") and not ln.startswith("+++"):
            lines.add(cur)
            cur += 1
        elif not ln.startswith("-"):
            cur += 1
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="Prove each pattern can still match.")
    ap.add_argument("--config", action="append", default=[],
                    help="YAML/JSON file holding a pattern set. Repeatable.")
    ap.add_argument("--key", default="",
                    help="Dotted key of the pattern set inside --config (default: whole document).")
    ap.add_argument("--scan", action="append", default=[],
                    help="Source file to scan for anchored pattern literals. Repeatable.")
    ap.add_argument("--pattern", action="append", default=[], help="A pattern, checked directly.")
    ap.add_argument("--example", action="append", default=[],
                    help="NAME=TOKEN, for a pattern whose literal core cannot be derived.")
    ap.add_argument("--new-only", action="store_true",
                    help="With --scan, report only findings on lines this edit added.")
    ap.add_argument("--suggest", action="store_true", help="Print a repaired pattern per finding.")
    ap.add_argument("--strict", action="store_true",
                    help="Fail on over-broad patterns too, not only blind ones.")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="Print nothing when clean.")
    args = ap.parse_args()

    if not (args.config or args.scan or args.pattern):
        print("pattern-liveness: NOT CONFIGURED -- give --config, --scan or --pattern",
              file=sys.stderr)
        return 2

    examples = {}
    for e in args.example:
        if "=" in e:
            k, v = e.split("=", 1)
            examples[k.strip()] = [v.strip()]

    ledger = COVERAGE.Ledger("patterns") if COVERAGE else None
    items = []          # (label, pattern, line_no or None, source)

    for c in args.config:
        p = pathlib.Path(c)
        if not p.is_file():
            print(f"pattern-liveness: UNREACHABLE -- no such config: {c}", file=sys.stderr)
            return 3
        try:
            pset = load_pattern_set(p, args.key)
        except Exception as exc:
            print(f"pattern-liveness: UNREACHABLE -- cannot read {c}: {exc}", file=sys.stderr)
            return 3
        if pset is None:
            print(f"pattern-liveness: NOT CONFIGURED -- key {args.key!r} absent from {c}",
                  file=sys.stderr)
            return 2
        for name, pat in pset.items():
            items.append((name, pat, None, p.name))

    for s in args.scan:
        p = pathlib.Path(s)
        if not p.is_file():
            print(f"pattern-liveness: UNREACHABLE -- no such file: {s}", file=sys.stderr)
            return 3
        if p.suffix not in SCANNABLE:
            continue
        found = scan_source(p)
        keep = None
        if args.new_only:
            keep = added_lines(p)
        backlog = 0
        for line_no, lit in found:
            if keep is not None and line_no not in keep:
                backlog += 1
                continue
            items.append((f"{p.name}:{line_no}", lit, line_no, p.name))
        if backlog and not args.quiet:
            print(f"  ({backlog} anchored pattern(s) already in {p.name}, not from this edit)")

    for i, pat in enumerate(args.pattern):
        items.append((f"--pattern[{i}]", pat, None, "argv"))

    if ledger:
        ledger.set_scope(len(items))

    findings, declined = [], []
    for label, pat, line_no, src in items:
        v = P.check(pat, probes=examples.get(label))
        if v["status"] == "declined" and not examples.get(label):
            # Before declining, look for `\bLITERAL\b` anchors INSIDE the pattern. Real pattern sets
            # are alternations, not bare literals, and requiring whole-pattern extraction reached
            # only a third of one measured set while leaving anchored literals unchecked in the
            # rest. Each embedded anchor is checkable on its own, and it is the anchor that is blind.
            anchors = P.embedded_anchors(pat)
            if anchors:
                if ledger:
                    ledger.examined()
                bad = [a for a in anchors if P.check(rf"\b{re.escape(a)}\b")["status"] == "blind"]
                if bad:
                    v = P.check(rf"\b{re.escape(bad[0])}\b")
                    findings.append((f"{label} [anchor {', '.join(bad[:4])}]", pat, v))
                continue
        if v["status"] == "declined":
            declined.append((label, pat, v))
            if ledger:
                ledger.skipped(COVERAGE.DECLINED, v["reason"], name=label)
            continue
        if ledger:
            ledger.examined()
        if v["status"] != "ok":
            findings.append((label, pat, v))

    if ledger:
        ledger.assert_balanced()

    # The two failure modes are NOT equally severe, and treating them alike makes this noisy enough
    # to get switched off. Blindness is silent: the pattern finds nothing and nothing distinguishes
    # that from a clean subject. Over-breadth is loud: it shows up as false positives in the results
    # a person is already reading. So blind fails by default and broad is reported, unless --strict.
    blind = [f for f in findings if f[2]["status"] == "blind"]
    broad = [f for f in findings if f[2]["status"] == "broad"]
    fails = blind + (broad if args.strict else [])

    if args.json:
        print(json.dumps({
            "findings": [{"name": n, "pattern": p, "status": v["status"],
                          "blind_in": sorted({c for c, _ in v["blind_in"]}),
                          "broad_in": sorted({c for c, _ in v["broad_in"]}),
                          "suggested": P.repair(p)} for n, p, v in findings],
            "declined": [{"name": n, "pattern": p, "reason": v["reason"]}
                         for n, p, v in declined],
            "coverage": ledger.to_dict() if ledger else None,
        }, indent=2))
        return 1 if fails else 0

    if not findings and not declined:
        if not args.quiet:
            print(f"pattern-liveness OK: {len(items)} pattern(s) can match their own token")
        return 0

    if blind:
        print(f"pattern-liveness: {len(blind)} of {len(items)} pattern(s) CANNOT MATCH their own "
              f"token")
        for name, pat, v in blind:
            print(P.explain(name, v))
            print(f"      pattern: {pat}")
            if args.suggest:
                # The backslash is hoisted OUT of the f-string expression deliberately. An escape
                # sequence inside `{...}` is a SyntaxError before Python 3.12, and this project
                # declares requires-python >= 3.9 - so on a supported interpreter the whole module
                # failed to import, taking the pattern-boundary guard that delegates to it with
                # it. ruff reported it as `invalid-syntax` under E9, not as style.
                suggestion = P.repair_anchors(pat) if "\\b" in pat else P.repair(pat)
                print(f"      try:     {suggestion}")
    if broad and not args.quiet:
        head = "over-broad" if not args.strict else "over-broad (failing, --strict)"
        print(f"  {len(broad)} pattern(s) {head}: they match their token glued to further")
        print("  alphanumerics. Loud rather than silent, so this reports without failing by default.")
        for name, pat, v in broad[:6]:
            print(f"    {name}")
    if declined and not args.quiet:
        print(f"  {len(declined)} pattern(s) DECLINED: no literal token could be derived, so these "
              f"are unchecked,")
        print("  not passed. Give each one --example NAME=TOKEN to bring it into scope.")
        for name, pat, _v in declined[:8]:
            print(f"    {name}: {pat}")
    if ledger and not args.quiet:
        print("  " + ledger.render_line())
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(3)
