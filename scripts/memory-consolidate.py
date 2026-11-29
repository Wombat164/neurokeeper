#!/usr/bin/env python3
# @capability:  memory-audit
# @compute:     hybrid
# @effect:      mutating
# @engine:      scripts/memory-consolidate.py
# @prompt:      prompts/memory-audit.md
# @adapters:    skill:memory-audit, cli
# @portability: L1a-generic
# @forbidden:   enforced
# @audit:       dream-log
# @status:      active
# @doc:         docs/pattern-portable-core-and-adapters.md
"""
memory-consolidate.py -- DETERMINISTIC analyzer for /vault-memory-audit --consolidate.

WHY THIS EXISTS: the --consolidate analysis (importance curve, 5-metric health score,
orphan/broken-link/stale/dead-end detection, proposal table) was previously LLM-eyeballed,
which is the documented never-hallucinate failure class (fabricated counts, hallucinated filenames,
undetected orphans). This computes every number from the real filesystem so the proposal
is reproducible and cannot be hallucinated. Output is read-only; it proposes, never writes.

Implements the consolidation spec (see prompts/memory-audit.md):
  half_life_days = 90 + 90*log2(reference_count + 1)
  recency        = exp(-days_since_mtime / half_life_days)
  importance     = recency * base_weight     (2.0 if PERMANENT tag, 1.5 if HIGH, else 1.0)
  archive candidate: importance < 0.15

Usage: python scripts/memory-consolidate.py [MODE] [--today YYYY-MM-DD]   (--help for the full text)
  --lint         : advisory index-compression + size-cap + link-integrity check (R11). Never blocks (exit 0).
  --candidates   : deterministic MERGE + CONTRADICTION candidate pairs (R14) as JSON, a narrowing
                   pre-filter for a gated judge; the engine proposes candidates, never verdicts.
  --verify-links : compare two versions of an index; exit 1 if a markdown link target was lost.
                   The deterministic rail around an editorial compaction (see run_verify_links).
"""
import os, re, sys, json, math
from collections import Counter
from datetime import datetime, timezone

MEM_DIR = os.environ.get("CLAUDE_MEMORY_DIR") or os.path.expanduser("~/.claude/memory")
INBOX_DIR = os.environ.get("VAULT_INBOX_DIR", "")   # optional: inbox-pressure metric (skipped if unset)
VAULT_ROOT = os.environ.get("VAULT_ROOT", "")        # optional: Phase-E vault-note count (skipped if unset)
STALE_THRESHOLD = 0.15
MEMORY_LINE_LIMIT = 180   # warn threshold; HARD harness cap = 200 lines
# HARNESS READ CAP (verified 2026-07-04 vs Claude Code memory loader + docs):
# MEMORY.md loads ONLY the first 200 lines OR 25000 bytes, whichever first; anything past
# either axis is silently dropped from context. The prior 45000 was 1.8x the real cap, so
# this reported "OK" while the loader truncated the index. Aim <=17500 / <=140 for headroom.
BYTES_BUDGET = 25000  # HARD harness cap; aim <=17500 for headroom
LINE_CAP, LINE_TARGET = 200, 140        # hard harness cap / headroom target (for --lint)
BYTES_CAP, BYTES_TARGET = 25000, 17500  # hard harness cap / headroom target (for --lint)
CAVEMAN_MAX_ENTRY_CHARS = 260           # dense archive-rollup pointers may run long; flag only outliers
# Per-note-type BASE half-life (days); the reference-count bonus multiplies on top:
#   half_life = base * (1 + log2(refs + 1)).  Default base 90 reproduces the prior
#   90 + 90*log2(refs+1) curve EXACTLY, so untyped stores are unchanged.
TYPE_HALFLIFE = {"user": 365, "reference": 270, "feedback": 180, "project": 90}
SNOOZE_DEFAULT_DAYS = 120  # a `reviewed:` stamp suppresses the stale flag for this long, unless `ttl:` overrides


def _frontmatter(text):
    """Flat key->value of the leading YAML block (captures nested keys like metadata.type too)."""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    fm = {}
    if m:
        for line in m.group(1).splitlines():
            mm = re.match(r"\s*([A-Za-z_][\w-]*):\s*(\S.*?)\s*$", line)
            if mm:
                fm[mm.group(1).lower()] = mm.group(2).strip().strip("\"'")
    return fm


def _snoozed(fm, now):
    """True if a recent `reviewed:` stamp (within `ttl:` days, else SNOOZE_DEFAULT_DAYS) suppresses staleness."""
    try:
        rdate = datetime.strptime(fm.get("reviewed", "")[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return False
    ttl = fm.get("ttl", "")
    ttl_days = int(ttl) if ttl.isdigit() else SNOOZE_DEFAULT_DAYS
    return (now - rdate).total_seconds() / 86400.0 <= ttl_days

def _strip_protected(s):
    # Remove [[wikilink targets]], `backtick spans`, and ](link-target) so the separator/arrow
    # checks do NOT false-positive on ' -- ' that is legitimately part of a real note name or path.
    # Display text of links is KEPT, so a ' -- ' inside [Display Title] IS still flagged.
    s = re.sub(r"\[\[[^\]]*\]\]", "", s)   # wikilink targets
    s = re.sub(r"`[^`]*`", "", s)           # backtick spans (paths/code)
    s = re.sub(r"\]\([^)]*\)", "]", s)      # markdown link targets, keep display
    return s

def caveman_lint(mem_text):
    """Deterministic index-compression + entry-shape check on the entrypoint index.
    Returns list of (lineno, kind, message). Advisory; never mutates."""
    findings = []
    for i, line in enumerate(mem_text.splitlines(), 1):
        if not line.startswith("- "):
            continue  # only list entries; headers/blockquotes exempt
        probe = _strip_protected(line)
        if " -- " in probe:
            findings.append((i, "dash-sep", "use ' - ' not ' -- '"))
        if " -> " in probe:
            findings.append((i, "arrow", "use ' > ' not ' -> '"))
        if len(line) > CAVEMAN_MAX_ENTRY_CHARS:
            findings.append((i, "long", f"{len(line)} chars > {CAVEMAN_MAX_ENTRY_CHARS}; compress"))
    return findings

# --- R14: deterministic candidate detection. A cheap pre-filter that narrows the LLM's (or a human's)
# read set from the whole store to a handful; the same deterministic-first + gated-judgment shape as the
# R9 tag fuzzy-gate, on memory FILES instead of tags. These are CANDIDATES, never verdicts.
_STOP_TOKENS = {"feedback", "reference", "project", "archive", "note", "the", "and", "for", "with"}
_STANCE_PAIRS = [("always", "never"), ("must", "forbidden"), ("prefer", "avoid"),
                 ("enable", "disable"), ("required", "prohibited"), ("keep", "remove"),
                 ("allow", "block"), ("include", "exclude")]


def _stem_tokens(fn):
    return {t for t in re.split(r"[-_]", fn[:-3]) if len(t) > 2} - _STOP_TOKENS


def _candidates(files):
    """Deterministic MERGE + CONTRADICTION candidate pairs over the memory store.

    MERGE: filename-stem token overlap (>=2 shared discriminating tokens) or a shared
    `originSessionId` (two notes born of the same session). CONTRADICTION: feedback-rule pairs that
    share a domain keyword AND carry opposite stance words (always/never, prefer/avoid, ...). Both are
    narrowing pre-filters; the residue goes to a gated judge, not straight to an apply.
    """
    names = [n for n in files if n != "MEMORY.md" and not n.startswith("archive-")]
    toks = {n: _stem_tokens(n) for n in names}
    sess = {n: _frontmatter(files[n]["text"]).get("originsessionid", "") for n in names}

    # Co-session is a TIEBREAKER, never sufficient on its own (issue #31). Two notes share a session
    # id because they share a clock, not a subject: one long working session writes many memories
    # about unrelated things. Measured on a real store of 317 files, admitting co-session alone
    # produced 1846 pairs of which 1806 (98%) had no topical relationship at all. A pre-filter whose
    # output is quadratic in the size of the busiest session is not narrowing anything, and the cost
    # lands on whatever judge reads the residue.
    #
    # So a pair must carry at least one CONTENT signal to be emitted; co-session then rides along to
    # raise its rank. Suppressed pairs are counted and reported rather than dropped quietly: a
    # silent cap reads as "nothing more to find", which is the failure mode that makes a narrowing
    # filter dangerous rather than merely noisy.
    CONTENT_SIGNALS = ("stem_overlap",)
    merge, suppressed_cosession_only = [], 0
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            signals = {}
            shared = sorted(toks[a] & toks[b])
            if len(shared) >= 2:
                signals["stem_overlap"] = shared
            if sess[a] and sess[a] == sess[b]:
                signals["same_session"] = sess[a][:12]
            if not signals:
                continue
            if not any(k in signals for k in CONTENT_SIGNALS):
                suppressed_cosession_only += 1
                continue
            merge.append({"a": a, "b": b, "signals": signals})

    def _stances(text):
        low = text.lower()
        out = set()
        for pos, neg in _STANCE_PAIRS:
            if re.search(rf"\b{re.escape(pos)}\b", low):
                out.add(pos)
            if re.search(rf"\b{re.escape(neg)}\b", low):
                out.add(neg)
        return out

    feedbacks = [n for n in names if n.startswith("feedback") or files[n].get("type") == "feedback"]
    contra = []
    for i, a in enumerate(feedbacks):
        for b in feedbacks[i + 1:]:
            shared = sorted(toks[a] & toks[b])
            if not shared:
                continue
            sa, sb = _stances(files[a]["text"]), _stances(files[b]["text"])
            opp = [f"{pos}/{neg}" for pos, neg in _STANCE_PAIRS
                   if (pos in sa and neg in sb) or (neg in sa and pos in sb)]
            if opp:
                contra.append({"a": a, "b": b, "shared_keywords": shared, "opposite_stances": opp})

    return {"merge_candidates": merge,
            "contradiction_candidates": contra,
            # Reported, not hidden: a consumer can see how much was filtered and on what grounds,
            # so "40 candidates" is never mistaken for "40 is all there was".
            "suppressed": {"cosession_only": suppressed_cosession_only,
                           "rule": "a pair needs a content signal; co-session alone is a "
                                   "tiebreaker, not evidence of relatedness"}}


# --- link-target extraction, shared by --verify-links and by --lint's floor report.
# INLINE markdown links only: `[text](target)`, images included. An earlier hand-rolled version of
# this check (in a consumer, which is why the rail belongs here) matched bare `(...)` groups and so
# read ordinary parenthetical prose as a link target, refusing six correct rewrites. The
# bracket-then-paren shape is the whole point.
#
# Known blind spots, deliberate and documented rather than half-covered: reference-style links
# (`[text][ref]` + `[ref]: target`), `[[wikilinks]]`, and links whose display text itself contains
# `]` are NOT seen, a `)` inside a target ends it, and links inside fenced code blocks ARE counted.
# Both files are read with the same eyes, so the comparison stays consistent; but an index written
# in a shape this regex cannot see gets a vacuous "0 link targets preserved" pass, which is why the
# human output states the link count it worked from.
MD_LINK = re.compile(r"\[[^\]]*\]\(([^)]*)\)")

# A SECOND SHAPE, because an index is not always a markdown link table.
#
# The rail was built for a memory index, where references are inline links. Other files an agent
# loads every session carry them differently, and against those the inline-only reader finds
# nothing and reports a vacuous pass.
WIKILINK = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")

# A dedicated exit code, not a reuse of 1. A caller must be able to tell "a pointer was lost"
# from "I could not look" without parsing prose, because they need opposite responses: the first
# is a bad edit, the second is a bad reader.
EXIT_INSUFFICIENT = 4

# NO `path` SHAPE HERE, DELIBERATELY. A first draft of this change added one, matching backticked
# and bare relative paths, so the rail could guard instruction files and runbooks. Adversarial
# review killed it, and the reason is worth keeping so nobody re-adds it casually:
#
#   requiring "a separator or a known extension" is satisfied by a slash in any English sentence.
#   `and/or`, `TCP/IP`, `24/7`, `km/h`, `he/she`, `N/A`, `CI/CD`, `client/server`, `pass/fail`,
#   `cost/benefit`, `input/output` and `2/3` all matched as references. A prose rewrite therefore
#   "loses" them and FAILS the gate - refusing exactly the editorial edits this rail exists to
#   permit, which is how a gate gets switched off.
#
# It also silently mangled what it did match: paths with spaces truncated on both ends, a trailing
# sentence period folded into the target, Windows backslash paths reduced to a basename, and any
# non-ASCII path invisible. Half of it (bare paths) had no test coverage at all.
#
# A path shape is still worth having. It needs its own issue, its own regex work, and those
# thirteen counter-examples as acceptance criteria - not a bullet in a fix for something else.
REF_SHAPES = {
    "inline": lambda t: MD_LINK.findall(t),
    "wikilink": lambda t: WIKILINK.findall(t),
}
DEFAULT_SHAPES = ("inline",)


def normalise_shapes(shapes):
    """De-duplicated, order-preserving. `--ref-shape inline,inline` must not double-count.

    Overlapping or repeated shapes inflated every count: `('inline','inline')` returned each
    target twice, so the human line, the `lost` list and the JSON `links` figure all doubled and
    a single lost target was reported as two.
    """
    seen, out = set(), []
    for s in shapes:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return tuple(out)


def link_targets(text, shapes=DEFAULT_SHAPES):
    """Every reference target in `text`, as a list, for the requested SHAPES.

    Duplicates within one shape are KEPT: a lost duplicate is a lost pointer too. Duplicate
    SHAPES are collapsed first, which is a different thing. Default is inline markdown links
    only, which is what this engine has always read.
    """
    out = []
    for name in normalise_shapes(shapes):
        try:
            out.extend(REF_SHAPES[name](text))
        except KeyError:
            raise ValueError(f"unknown reference shape {name!r}; known: "
                             f"{', '.join(sorted(REF_SHAPES))}") from None
    return out


def unread_shapes(text, shapes):
    """Shapes NOT selected that nonetheless match something in `text`, as {name: count}.

    THE REASON THIS EXISTS. Refusing only when the reader recognised NOTHING closes the
    all-or-nothing case and leaves the graduated one, which is the case a mixed-notation file is
    actually in: one inline link and a hundred wikilinks reads as `all 1 link targets preserved`
    after the hundred are deleted. A coverage signal that only fires at zero is a smoke alarm
    that only rings in an empty house.

    So coverage is not a threshold on how many were read - thresholds here would be arbitrary -
    it is a question with a real answer: ARE THERE REFERENCES IN THIS FILE THAT I WAS NOT ASKED
    TO READ? If yes, this reader cannot vouch for the file, whatever it did manage to compare.
    """
    selected = set(normalise_shapes(shapes))
    found = {}
    for name, fn in REF_SHAPES.items():
        if name in selected:
            continue
        n = len(fn(text))
        if n:
            found[name] = n
    return found


def link_markup_bytes(text):
    """UTF-8 size of the markdown link markup itself: the irreducible floor of an index.

    An index is a link table. Its links cannot be compressed without deleting or demoting an
    entry, so a byte target below this floor is unreachable by rewriting hooks, however hard one
    compresses. Reporting the floor next to a byte-cap breach is what separates 'compress harder'
    from 'this cannot be compressed further'.
    """
    return sum(len(m.group(0).encode("utf-8")) for m in MD_LINK.finditer(text))


USAGE = """usage: memory-consolidate [MODE] [--today YYYY-MM-DD]

Deterministic analyzer for a file-based memory store. Read-only: it proposes, never writes.
Reads the store named by CLAUDE_MEMORY_DIR.

modes (default: the full human report)
  --json                     the full analysis as JSON
  --terse                    one line, for a session-start hook
  --check                    gate mode: exit 1 on broken links or orphans
  --lint                     advisory index shape, size caps and link integrity; never blocks
  --candidates               merge/contradiction candidate pairs as JSON, a narrowing pre-filter
  --verify-links BEFORE AFTER
                             compare two versions of an index and exit 1 if any reference
                             target was lost. The deterministic rail around an EDITORIAL
                             compaction: which hook survives is a judgement, but whether a
                             pointer survived is not. INSUFFICIENT (exit 4) if BEFORE carries no
                             reference of the chosen shape, OR carries references of a shape you
                             did not ask for: either way this reader cannot vouch for the file.

options
  --ref-shape LIST           which reference shapes to read, comma-separated. Default `inline`.
                             inline    [text](target), images included
                             wikilink  [[target]] and [[target|label]]
                             Repeating the flag is refused rather than last-wins, because a
                             silently narrowed reader is the vacuous pass in a new costume.
  --allow-insufficient       waive the coverage GATE, not the observation: the run exits 0 and
                             still reports what it could not read. For a caller that has decided
                             to compact without the rail on purpose.
                             Both options apply ONLY to --verify-links and are refused elsewhere.
  --today YYYY-MM-DD         freeze 'now' (reproducible decay figures in tests)
  -h, --help                 this text

exit codes
  0  reached the store, or a --verify-links comparison that lost nothing
  1  a gate failed (--check defects, or --verify-links lost a target)
  2  usage error (unknown option, stray argument, missing value), or no store configured;
     a doctor run treats the no-store 2 as SKIPPED, not as a pass
  3  a store WAS configured and could not be read, or a --verify-links file that cannot be
  4  --verify-links could not vouch for BEFORE: no references of the chosen shape, or references
     of a shape it was not asked to read. Distinct from 1 on purpose: 1 is a bad edit to revert,
     4 is a reader to widen. A real loss outranks a coverage complaint, so 1 wins over 4"""

def parse_args():
    """Parse argv by hand, but reject what it does not understand.

    Kept hand-rolled (several engines are, and the wiki-coverage gate scrapes flag literals rather
    than reading argparse), with the two silences removed: `--help` used to fall through this loop
    and run the DEFAULT REPORT, and an unknown flag did the same. So `--lnt` printed a full healthy
    analysis and looked like an answer. A mode flag that is silently ignored is worse than one that
    does not exist, because the output is indistinguishable from success.
    """
    today, as_json, check, terse, lint, candidates = None, False, False, False, False, False
    verify = None
    shapes, allow_insufficient, shapes_given = DEFAULT_SHAPES, False, False
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            print(USAGE)
            sys.exit(0)
        elif a == "--json": as_json = True
        elif a == "--check": check = True
        elif a == "--terse": terse = True
        elif a == "--lint": lint = True
        elif a == "--candidates": candidates = True
        elif a == "--verify-links":
            if i + 2 >= len(argv):
                print("memory-consolidate: --verify-links needs two paths: BEFORE and AFTER.\n"
                      "  It compares the link targets of two versions of the same index.",
                      file=sys.stderr)
                sys.exit(2)
            verify = (argv[i + 1], argv[i + 2])
            i += 2
        elif a == "--ref-shape":
            if shapes_given:
                # Last-wins would SILENTLY NARROW coverage, which is the vacuous pass in a new
                # costume - the very thing this change exists to stop.
                print("memory-consolidate: --ref-shape given more than once. Refusing rather "
                      "than letting the last one silently narrow coverage.\n"
                      "  Pass one comma-separated list instead.", file=sys.stderr)
                sys.exit(2)
            if i + 1 >= len(argv):
                print("memory-consolidate: --ref-shape needs a comma-separated list, e.g. "
                      f"{','.join(sorted(REF_SHAPES))}.", file=sys.stderr)
                sys.exit(2)
            names = tuple(s.strip() for s in argv[i + 1].split(",") if s.strip())
            unknown = [n for n in names if n not in REF_SHAPES]
            if not names or unknown:
                # Refuse rather than silently reading fewer shapes than asked for: a typo'd shape
                # that quietly falls back to the default is the vacuous pass in a new costume.
                print(f"memory-consolidate: unknown reference shape(s) "
                      f"{', '.join(repr(u) for u in unknown) or '(none given)'}.\n"
                      f"  Known: {', '.join(sorted(REF_SHAPES))}", file=sys.stderr)
                sys.exit(2)
            shapes, shapes_given = names, True
            i += 1
        elif a == "--allow-insufficient":
            allow_insufficient = True
        elif a == "--today":
            if i + 1 < len(argv):
                today = argv[i + 1]
                i += 1
            else:
                print("memory-consolidate: --today needs a YYYY-MM-DD value.", file=sys.stderr)
                sys.exit(2)
        elif a.startswith("-"):
            print(f"memory-consolidate: unknown option {a!r}.\n"
                  f"  Refusing rather than running the default report, which would look like an "
                  f"answer to the question you asked.\n"
                  f"  Run with --help for the modes.", file=sys.stderr)
            sys.exit(2)
        else:
            print(f"memory-consolidate: unexpected argument {a!r}; this engine takes options only.",
                  file=sys.stderr)
            sys.exit(2)
        i += 1
    # A flag that only applies to one mode must be REFUSED elsewhere, not ignored. This engine
    # already refuses `--lnt` because a silently-ignored option prints a healthy-looking report;
    # two new options quietly doing nothing in four other modes is the same defect.
    if verify is None and (shapes_given or allow_insufficient):
        bad = ", ".join(n for n, on in (("--ref-shape", shapes_given),
                                        ("--allow-insufficient", allow_insufficient)) if on)
        print(f"memory-consolidate: {bad} applies only to --verify-links.\n"
              f"  Refusing rather than accepting an option that would do nothing here.",
              file=sys.stderr)
        sys.exit(2)
    return today, as_json, check, terse, lint, candidates, verify, shapes, allow_insufficient


def run_verify_links(before_path, after_path, as_json=False, shapes=DEFAULT_SHAPES,
                     allow_insufficient=False):
    """Exit 1 if compacting BEFORE into AFTER lost any reference target.

    Deliberately a pure two-file comparison: it needs no memory store, so it also works on an
    index that lives somewhere else, and it can run before the store is even reachable.

    Prose may be rewritten freely; that is the editorial half and no engine should arbitrate it.
    A lost link target is different in kind: it removes a memory from reach while the file still
    looks healthy and gets SMALLER, which reads as progress. That asymmetry is the whole reason
    this is worth a flag.

    ZERO REFERENCES IN BEFORE IS NOT A PASS. It used to be: the engine printed
    `verify-links OK: all 0 link targets preserved` and exited 0, having checked nothing. The
    limitation was documented in --help and the exit code did not honour it, so a hook, a CI job
    or an agent scripting this saw success whether 197 references were verified or none. That is
    the failure this project guards against everywhere else - MISSING IS A FAILURE, NOT A PASS -
    applied to the rail's own coverage.

    It is now INSUFFICIENT with its own exit code, so "nothing was lost" and "I could not look"
    are distinguishable by a caller that only reads the status. `allow_insufficient` restores the
    old behaviour for a caller that has decided, deliberately, to compact without the rail.
    """
    texts = {}
    for label, path in (("before", before_path), ("after", after_path)):
        try:
            with open(path, encoding="utf-8") as fh:
                texts[label] = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            # UnicodeDecodeError is caught explicitly: without it a non-UTF-8 file tracebacked and
            # the interpreter's exit 1 read as "a link target was lost", which is a verdict, not
            # the I/O failure it actually was. Unreadable-for-any-reason is exit 3.
            print(f"memory-consolidate: cannot read {label} file {path}: {exc}", file=sys.stderr)
            sys.exit(3)

    before = link_targets(texts["before"], shapes)
    after = link_targets(texts["after"], shapes)
    b_counts, a_counts = Counter(before), Counter(after)
    lost = sorted((b_counts - a_counts).elements())
    added = sorted((a_counts - b_counts).elements())

    # COVERAGE IS DECIDED ON BEFORE ALONE, and on two questions, not one:
    #   was anything recognised at all, and
    #   are there references here I was not asked to read.
    # The second is what closes the graduated case: one inline link plus a hundred wikilinks used
    # to report "all 1 link targets preserved" after the hundred were deleted.
    unread = unread_shapes(texts["before"], shapes)
    insufficient = (not before) or bool(unread)

    payload = {
        "before": {"path": before_path, "links": len(before), "bytes": len(texts["before"].encode("utf-8"))},
        "after": {"path": after_path, "links": len(after), "bytes": len(texts["after"].encode("utf-8"))},
        "shapes": list(normalise_shapes(shapes)),
        "lost": lost,
        "added": added,
        # THE FACT, NOT THE POLICY. `--allow-insufficient` used to be folded in here, so the one
        # field whose documented purpose is "a consumer that cares about coverage reads this"
        # reported false on a file where nothing had been recognised. The flag now gates only the
        # EXIT CODE; the observation is reported either way.
        "insufficient": insufficient,
        "unread_shapes": unread,
        "allow_insufficient": bool(allow_insufficient),
        # `ok` stays "nothing was lost" so an existing JSON consumer is not silently re-pointed at
        # a different question. A consumer that cares about coverage reads `insufficient`.
        "ok": not lost,
    }
    gated = insufficient and not allow_insufficient
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        # A real loss outranks a coverage complaint: if a target went missing, say so.
        sys.exit(1 if lost else (EXIT_INSUFFICIENT if gated else 0))

    saved = payload["before"]["bytes"] - payload["after"]["bytes"]
    if lost:
        print(f"verify-links FAIL: {len(lost)} link target(s) lost")
        for t in lost:
            print(f"  lost  {t}")
        for t in added:
            print(f"  added {t}")
        print(f"  {len(before)} -> {len(after)} links, {saved} bytes saved. Saving bytes by "
              f"dropping a pointer is not compression.")
        sys.exit(1)
    if gated:
        shown = ",".join(normalise_shapes(shapes))
        if not before:
            print(f"verify-links INSUFFICIENT: no references of shape {shown} found in "
                  f"{before_path}.")
            print("  Nothing was compared, so this is NOT a pass: a file whose references this "
                  "reader cannot see would look identical after losing all of them.")
        else:
            detail = ", ".join(f"{n} {k}" for k, n in sorted(unread.items()))
            print(f"verify-links INSUFFICIENT: {len(before)} {shown} reference(s) were compared, "
                  f"but {before_path} also contains {detail}.")
            print("  Those were not read, so they cannot have been checked - and a file can lose "
                  "every one of them while this reader reports a clean pass.")
        print(f"  Either widen the reader (--ref-shape {','.join(sorted(REF_SHAPES))}) or accept "
              f"an unguarded compaction on purpose (--allow-insufficient).")
        sys.exit(EXIT_INSUFFICIENT)
    if insufficient and allow_insufficient:
        # Said out loud even when waved through: the opt-out silences the GATE, not the fact.
        print("  (coverage waived by --allow-insufficient; this run verified "
              f"{len(before)} reference(s))")
    note = f", {len(added)} added" if added else ""
    print(f"verify-links OK: all {len(before)} link targets preserved{note}, "
          f"{saved} bytes saved")
    sys.exit(0)

def main():
    for _s in (sys.stdout, sys.stderr):            # cross-platform UTF-8 (Windows defaults cp1252)
        try: _s.reconfigure(encoding="utf-8")
        except Exception: pass
    today_str, as_json, check, terse, lint, candidates, verify, shapes, allow_insuff = parse_args()
    # Before the store is required: --verify-links compares two files and needs no store at all.
    # Demanding CLAUDE_MEMORY_DIR for a pure file comparison would make the rail unavailable in
    # exactly the situation it is for, which is a consumer rewriting an index somewhere else.
    if verify:
        run_verify_links(verify[0], verify[1], as_json=as_json, shapes=shapes,
                         allow_insufficient=allow_insuff)
    # ABSENT is not EMPTY (issue #30). This used to print a note and exit 0, so a store that could
    # not be reached was indistinguishable from a store with nothing in it, and the unreachable case
    # is the one that looks fine. --terse feeds a SessionStart hook that stays silent on a zero exit,
    # so a mistyped or moved path produced a cheerful, permanently healthy session.
    #
    # The general rule, which recurs across engines: an engine that could not reach its subject must
    # not return the same signal as one that reached it and found nothing. An EMPTY store that
    # exists is legitimate (a new collection) and still reports normally on exit 0.
    # Exit codes distinguish three states that used to collapse into one cheerful zero:
    #   0  reached the store (even if it is empty: a new collection is legitimate)
    #   2  NOT CONFIGURED  -- no CLAUDE_MEMORY_DIR and no default store. Nothing was asked of us.
    #   3  UNREACHABLE     -- a store WAS configured and could not be read. That is a defect.
    # The 2/3 split matters because vault-doctor treats 2 as "skipped, not a health failure", which
    # is right for "you did not turn this on" and badly wrong for "you turned it on and it is
    # pointing at nothing".
    configured = bool(os.environ.get("CLAUDE_MEMORY_DIR"))
    if not os.path.isdir(MEM_DIR):
        if not configured:
            print(f"memory: no store configured and no default at {MEM_DIR}; nothing to audit.\n"
                  f"  Set CLAUDE_MEMORY_DIR to enable the memory checks.", file=sys.stderr)
            sys.exit(2)
        print(f"memory: store not found at {MEM_DIR} (from CLAUDE_MEMORY_DIR).\n"
              f"  This is an ERROR, not an empty store: the analyzer could not reach its subject,\n"
              f"  so it has no answer to give, and 'nothing to audit' would be a lie.\n"
              f"  Fix the path, or create the directory if this collection is genuinely new. An\n"
              f"  EMPTY store that exists reports normally and exits 0.", file=sys.stderr)
        sys.exit(3)
    if not os.access(MEM_DIR, os.R_OK):
        print(f"memory: store at {MEM_DIR} exists but is not readable.\n"
              f"  Same class as a missing store: no answer is available, so none is reported.",
              file=sys.stderr)
        sys.exit(3)
    now = (datetime.strptime(today_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
           if today_str else datetime.now(timezone.utc))

    # ---- gather memory files (top-level only; _shared is its own repo) ----
    # META_EXCLUDE: repo-meta, not memories (don't count as orphans/stale).
    META_EXCLUDE = {"README.md"}
    files = {}  # name -> {path, text, mtime_days, refs_out, base_weight}
    for fn in sorted(os.listdir(MEM_DIR)):
        if not fn.endswith(".md"): continue
        if fn in META_EXCLUDE: continue
        p = os.path.join(MEM_DIR, fn)
        if not os.path.isfile(p): continue
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
        except Exception:
            text = ""
        mtime = datetime.fromtimestamp(os.path.getmtime(p), tz=timezone.utc)
        days = max(0.0, (now - mtime).total_seconds() / 86400.0)
        # base_weight escape hatch = an EMOJI-tagged marker matched on a WORD BOUNDARY (so "higher"/
        # "highlight"/casual "permanent" prose do not trigger it): require the emoji AND the whole word.
        if "⚠️" in text and re.search(r"\bPERMANENT\b", text):
            bw = 2.0
        elif "🔥" in text and re.search(r"\bHIGH\b", text):
            bw = 1.5
        else:
            bw = 1.0
        fm = _frontmatter(text)
        files[fn] = {"path": p, "text": text, "days": days, "base_weight": bw,
                     "type": fm.get("type", ""), "snoozed": _snoozed(fm, now)}

    names = list(files)
    if candidates:                                  # R14: emit deterministic merge/contradiction candidates
        print(json.dumps(_candidates(files), indent=2, ensure_ascii=False))
        sys.exit(0)
    index_files = ["MEMORY.md"] + [f for f in names if f.startswith("archive-")]
    index_text = "\n".join(files[f]["text"] for f in index_files if f in files)

    # ---- reference counting ----
    # A wikilink to `stem` in ANY form: [[stem]], [[stem|alias]], [[stem#heading]], [[stem\|alias]].
    def ref_pat(stem):
        return re.compile(r"\[\[" + re.escape(stem) + r"(?:[|#\\][^\]]*)?\]\]")
    # referenced-in-index: appears as (name.md), any [[stem...]] link form, OR a bare full-filename
    # mention (e.g. "companion: aa-docx-workflow.md" prose) in MEMORY.md or any archive-*.md.
    def referenced_in(text, fn):
        stem = fn[:-3]
        return (f"({fn})" in text) or bool(ref_pat(stem).search(text)) or (fn in text)
    referenced_index = {fn for fn in names if referenced_in(index_text, fn)}

    # inbound reference_count across the WHOLE corpus (for the forgetting curve), excluding self.
    # Counts (fn) plus every [[stem...]] link form (alias/heading/escaped-pipe); undercounting here
    # would shorten the half-life and overstate staleness.
    def inbound(fn):
        stem = fn[:-3]; pat = ref_pat(stem); c = 0
        for other in names:
            if other == fn: continue
            t = files[other]["text"]
            c += t.count(f"({fn})") + len(pat.findall(t))
        return c

    # outbound links present? ([[...]] OR a (path/file.md) ref, any case / subdir)
    link_re = re.compile(r"\[\[[^\]]+\]\]|\([A-Za-z0-9_][\w./-]*\.md\)")
    def has_outbound(fn):
        return bool(link_re.search(files[fn]["text"]))

    # ---- per-file metrics ----
    rows = []
    for fn in names:
        if fn == "MEMORY.md": continue
        rc = inbound(fn)
        base = TYPE_HALFLIFE.get(files[fn]["type"].lower(), 90)
        half_life = base * (1 + math.log2(rc + 1))   # base 90 == prior 90 + 90*log2(rc+1)
        recency = math.exp(-files[fn]["days"] / half_life)
        importance = recency * files[fn]["base_weight"]
        rows.append({
            "file": fn, "refs": rc, "days": round(files[fn]["days"]),
            "importance": round(importance, 3),
            "referenced_in_index": fn in referenced_index,
            "is_archive": fn.startswith("archive-"),
            "outbound": has_outbound(fn),
            "note_type": files[fn]["type"], "snoozed": files[fn]["snoozed"],
        })

    # ---- categories ----
    orphans = [r["file"] for r in rows
               if not r["referenced_in_index"] and not r["is_archive"]]
    # broken links in MEMORY.md. A store can legitimately exist without an index yet: that is a new
    # collection, not a defect, and it must not traceback (it used to raise KeyError here, which is
    # why "an empty store exits 0" was only ever true on paper).
    mem_text = files.get("MEMORY.md", {}).get("text", "")
    broken = []
    for m in re.finditer(r"\(([A-Za-z0-9_][\w./-]*\.md)\)", mem_text):   # any case / underscore-lead / subdir
        ref = m.group(1)
        if ref not in names and ref not in META_EXCLUDE and not ref.startswith("_shared"):
            broken.append(ref)
    broken = sorted(set(broken))
    stale = [r for r in rows if r["importance"] < STALE_THRESHOLD
             and not r["referenced_in_index"] and not r["snoozed"]]
    snoozed = [r["file"] for r in rows if r["snoozed"]]
    dead_ends = [r for r in rows if not r["outbound"] and r["refs"] == 0
                 and not r["is_archive"]]
    underscored = [fn for fn in names
                   if re.match(r"(feedback|project|reference)_", fn)]

    # ---- 5-metric health score ----
    total = len([r for r in rows])
    inbox_n = -1
    if INBOX_DIR and os.path.isdir(INBOX_DIR):
        try:
            inbox_n = len([f for f in os.listdir(INBOX_DIR)
                           if os.path.isfile(os.path.join(INBOX_DIR, f))])
        except Exception:
            inbox_n = -1
    inbox_pressure = (inbox_n / 25.0) if inbox_n >= 0 else None
    stale_frac = len(stale) / total if total else 0
    dead_frac = len(dead_ends) / total if total else 0
    def band(v, g, y):
        return "GREEN" if v < g else ("YELLOW" if v <= y else "RED")
    score = {
        "inbox_pressure": (round(inbox_pressure, 2) if inbox_pressure is not None else "n/a",
                           band(inbox_pressure, 0.4, 1.0) if inbox_pressure is not None else "n/a"),
        "orphan_count": (len(orphans), band(len(orphans), 1, 3)),
        "broken_links": (len(broken), band(len(broken), 1, 2)),
        "stale_fraction": (round(stale_frac, 3), band(stale_frac, 0.05, 0.15)),
        "dead_end_fraction": (round(dead_frac, 3), band(dead_frac, 0.10, 0.25)),
    }
    mem_lines = mem_text.count("\n") + 1

    # ---- Phase E proximity (active vault notes) ----
    excluded = ("00 - Inbox", "Sources", "08 - Archive", "10 - Attachments", ".obsidian", ".git", ".claude")
    active_notes = -1
    for root, dirs, fs in (os.walk(VAULT_ROOT) if (VAULT_ROOT and os.path.isdir(VAULT_ROOT)) else []):
        if active_notes < 0: active_notes = 0
        rel = os.path.relpath(root, VAULT_ROOT)
        if any(rel == e or rel.startswith(e + os.sep) for e in excluded):
            dirs[:] = []
            continue
        active_notes += sum(1 for f in fs if f.endswith(".md"))

    result = {
        "memory_lines": mem_lines, "memory_limit": MEMORY_LINE_LIMIT,
        "total_memory_files": total,
        "score": score,
        "orphans": orphans,
        "broken_links": broken,
        "stale": sorted(stale, key=lambda r: r["importance"])[:40],
        "dead_ends": sorted(dead_ends, key=lambda r: r["importance"]),
        "underscored": underscored,
        "snoozed": snoozed,
        "active_vault_notes": active_notes,
        "heaviest_files": sorted(
            ({"file": fn, "chars": len(files[fn]["text"])} for fn in names if fn != "MEMORY.md"),
            key=lambda x: -x["chars"])[:10],
        "lowest_importance": sorted(rows, key=lambda r: r["importance"])[:25],
    }

    mem_bytes = len(mem_text.encode("utf-8"))
    defects = len(broken) + len(orphans)
    # The summary modes used to report only the defects THEY count, so `--check` printed
    # "memory OK: 21KB, 0 defects" on the same file, in the same state, for which `--lint`
    # printed two cap breaches and 17 findings. Both were accurate about their own scope and the
    # pair was useless: --check is the mode wired into automated health reporting, so its verdict
    # is the one that gets seen, and "0 defects" was read as "nothing to do".
    #
    # The fix is to carry the sibling's count, NOT to change what gates. Exit codes are untouched:
    # lint findings stay advisory, because they are index SHAPE and shape is an editorial call.
    # A health line may not claim clean while a sibling check disagrees; that is separate from
    # what it is entitled to fail on.
    # The count covers everything --lint reports as a finding: caveman shape findings PLUS the
    # size-target breaches. Counting only the caveman findings left the original disagreement
    # alive in a narrower form: an 18KB caveman-clean index printed "memory OK: 18KB, 0 defects"
    # here while --lint reported a target breach on the same file.
    lint_findings = len(caveman_lint(mem_text))
    if mem_lines > LINE_TARGET:
        lint_findings += 1
    if mem_bytes > BYTES_TARGET:
        lint_findings += 1
    lint_note = f", {lint_findings} lint findings (run --lint)" if lint_findings else ""
    if terse:
        flag = "OK" if (mem_bytes <= BYTES_BUDGET and defects == 0) else "REVIEW"
        print(f"memory: MEMORY.md {mem_bytes//1024}KB/{mem_lines}L (budget {BYTES_BUDGET//1024}KB) "
              f"| orphans {len(orphans)} broken {len(broken)} stale {len(stale)}"
              f"{lint_note} [{flag}]")
        return
    if check:
        # hard defects block the commit; size over budget warns only (legitimate growth)
        if defects:
            print(f"MEMORY DISCIPLINE FAIL: {len(broken)} broken-links, {len(orphans)} orphans "
                  f"(run: python scripts/memory-consolidate.py)")
            sys.exit(1)
        if mem_bytes > BYTES_BUDGET:
            print(f"memory WARN: MEMORY.md {mem_bytes//1024}KB > 25KB harness cap (TRUNCATING) "
                  f"- run consolidation (not blocking){lint_note}")
        else:
            print(f"memory OK: {mem_bytes//1024}KB, 0 defects{lint_note}")
        sys.exit(0)

    if lint:
        # ADVISORY index-compression + health + cap check (R11). Never blocks: exit 0.
        issues = caveman_lint(mem_text)
        caps = []
        if mem_lines > LINE_CAP:      caps.append(f"{mem_lines} lines > {LINE_CAP} HARD CAP (TRUNCATING)")
        elif mem_lines > LINE_TARGET: caps.append(f"{mem_lines} lines > {LINE_TARGET} headroom target")
        if mem_bytes > BYTES_CAP:      caps.append(f"{mem_bytes//1024}KB > 25KB HARD CAP (TRUNCATING)")
        elif mem_bytes > BYTES_TARGET: caps.append(f"{mem_bytes//1024}KB > 17.5KB headroom target")
        # A byte breach has two very different causes and the same message was reported for both.
        # An index is a link table: its links cannot be shortened without deleting or demoting an
        # entry. Once the link markup alone exceeds the target, "compress" is no longer advice,
        # it is an instruction to remove knowledge, and repeating it every run trains the reader
        # to satisfy the number by cutting content that was fine.
        floor = link_markup_bytes(mem_text)
        n_links = len(link_targets(mem_text))
        # n_links == 0 is excluded: a link-free index over target is pure prose, the floor is 0,
        # and "0 links leave 17500 bytes per entry" is arithmetic wearing a straight face.
        if mem_bytes > BYTES_TARGET and n_links:
            if floor > BYTES_TARGET:
                caps.append(f"UNREACHABLE by compression: {n_links} links are a {floor//1024}KB "
                            f"floor, above the {BYTES_TARGET/1000:g}KB target. Demote entries to an "
                            f"archive index; compressing hooks cannot get there")
            else:
                room = BYTES_TARGET - floor
                caps.append(f"{n_links} links are a {floor//1024}KB floor, leaving {room} bytes "
                            f"for hooks ({room//n_links} per entry) to reach the target")
        if defects: caps.append(f"{len(broken)} broken-links, {len(orphans)} orphans")
        if not caps and not issues:
            print(f"memory-lint OK: {mem_lines}L/{mem_bytes//1024}KB, caveman-clean, 0 defects")
            sys.exit(0)
        print("memory-lint (advisory - not blocking):")
        for m in caps:
            print(f"  CAP   {m}")
        for ln, kind, msg in issues[:25]:
            print(f"  L{ln:<4} {kind:<9} {msg}")
        if len(issues) > 25:
            print(f"  ... +{len(issues)-25} more caveman findings")
        sys.exit(0)

    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False)); return

    # ---- human report ----
    def b(v): return f"[{v[1]}]"
    print(f"MEMORY.md size : {mem_lines} lines (limit {MEMORY_LINE_LIMIT}) "
          f"[{'OK' if mem_lines<=MEMORY_LINE_LIMIT else 'OVER'}]")
    print(f"Memory files   : {total}")
    print("--- 5-metric health score ---")
    print(f"  inbox-pressure   : {score['inbox_pressure'][0]} {b(score['inbox_pressure'])}")
    print(f"  orphan-count     : {score['orphan_count'][0]} {b(score['orphan_count'])}")
    print(f"  broken-links     : {score['broken_links'][0]} {b(score['broken_links'])}")
    print(f"  stale-fraction   : {score['stale_fraction'][0]} {b(score['stale_fraction'])}")
    print(f"  dead-end-fraction: {score['dead_end_fraction'][0]} {b(score['dead_end_fraction'])}")
    print(f"Phase E proximity: {active_notes} / 5000 active vault notes "
          f"({round(active_notes/5000*100)}%)")
    print(f"\nOrphans ({len(orphans)}): " + (", ".join(orphans) if orphans else "none"))
    print(f"Broken links ({len(broken)}): " + (", ".join(broken) if broken else "none"))
    print(f"Underscored filenames ({len(underscored)}): " +
          (", ".join(underscored) if underscored else "none"))
    if snoozed:
        print(f"Snoozed (recent reviewed:/ttl: -- excluded from stale) ({len(snoozed)}): " + ", ".join(snoozed))
    print(f"\nStale (importance<{STALE_THRESHOLD} AND unreferenced) -- {len(stale)}:")
    for r in result["stale"]:
        print(f"  {r['importance']:.3f}  {r['days']:>4}d  refs={r['refs']}  {r['file']}")
    print(f"\nDead-ends (no outbound + 0 inbound) -- {len(dead_ends)}:")
    for r in result["dead_ends"][:20]:
        print(f"  {r['importance']:.3f}  {r['file']}")
    print("\nHeaviest memory files (chars):")
    for r in result["heaviest_files"]:
        print(f"  {r['chars']:>6}  {r['file']}")

if __name__ == "__main__":
    main()
