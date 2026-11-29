"""Pattern liveness: a pattern that has never been observed to MATCH is not known to match.

`gate-liveness` makes the argument one level up: a gate never observed to refuse is not known to
work, because every clean run it produces is consistent with "checked and found nothing" and with
"did not check". The same hole exists inside a gate, in its patterns, and it is harder to see:

    A detector whose patterns cannot match returns zero findings, and zero findings is exactly what
    a healthy subject looks like.

The measured case this module comes from. A set of identifier patterns was anchored `\\bCODE\\b`,
which is the obvious way to write it and is wrong for the text it was aimed at: `\\b` counts
underscore as a WORD CHARACTER, so `\\bCODE\\b` cannot match `PREFIX_CODE_Annex_v3.docx` at all.
Document exports carry their identifiers in filenames far more reliably than in prose, so the
patterns were blind precisely where the evidence was. Six collections returned zero identifiers and
every run looked clean. The same defect had been recorded once before, in the same deployment,
against a different pattern, and writing it down did not prevent the repeat. Hence a check.

## What is asserted

Each pattern is tested against a probe token embedded in CONTEXTS that really occur. Contexts are
split into two sets, and the split is the whole design:

  MUST MATCH     the token delimited by a separator that is not alphanumeric: a space, `_`, `-`,
                 `.`, `/`, a bracket, a quote, a line edge. A pattern failing one of these is blind
                 to a form its subject actually takes. `_` is the one that catches the real defect.

  MUST NOT MATCH the token glued to further alphanumerics. This is the precision a word boundary
                 was there for, and a pattern matching here is over-broad. It catches the other
                 half of the same mistake: reaching for a looser pattern after a miss, which trades
                 a blind spot for a flood of false candidates.

Both directions matter. A check that only looked for blindness would approve deleting the anchors.

## What it will not do

It does not guess. A pattern whose literal core cannot be extracted conservatively is DECLINED and
reported as such, never silently passed, because a check that quietly skips what it cannot handle is
the failure mode this module exists to name. Supply an example for those.
"""
import re

# Context templates. `{t}` is the probe token. Each is a form these patterns are actually applied to.
MUST_MATCH = [
    ("bare", "{t}"),
    ("spaced", "see {t} for detail"),
    # The one that produced the defect. Document exports name their subject in underscore-separated
    # filenames, and this is the context `\b` silently fails.
    ("snake_filename", "PREFIX_{t}_Annex_v3.docx"),
    ("kebab_filename", "PREFIX-{t}-Annex-v3.docx"),
    ("dotted", "PREFIX.{t}.Annex"),
    ("path", "exports/{t}/index.md"),
    ("parenthesised", "the annex ({t}) applies"),
    ("bracketed", "[{t}] line item"),
    ("quoted", 'subject "{t}" refers'),
    ("trailing_colon", "{t}: opening balance"),
    ("line_start", "{t} is the reference"),
    ("line_end", "the reference is {t}"),
]

MUST_NOT_MATCH = [
    ("glued_left", "X{t}"),
    ("glued_right", "{t}X"),
    ("glued_digit_right", "{t}7"),
]

_FLAGS = re.compile(r"^\(\?[aiLmsux]+\)")
_LEFT_GUARDS = [r"\b", r"(?<![A-Za-z0-9])", r"(?<![A-Za-z0-9_])", r"^"]
_RIGHT_GUARDS = [r"\b", r"(?![A-Za-z0-9])", r"(?![A-Za-z0-9_])", r"$"]
# A probe is only trusted when what remains after stripping guards is a plain literal. Anything with
# quantifiers, classes or backreferences is declined rather than guessed at.
_PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _/-]*$")


def _strip(text: str, guards) -> str:
    changed = True
    while changed:
        changed = False
        for g in guards:
            if guards is _LEFT_GUARDS and text.startswith(g):
                text, changed = text[len(g):], True
            elif guards is _RIGHT_GUARDS and text.endswith(g):
                text, changed = text[: -len(g)], True
    return text


def literal_probes(pattern: str, *, max_probes: int = 4):
    """Literal tokens a pattern is built around, or None when that cannot be established.

    Conservative on purpose. Returning None costs a DECLINED line in the ledger, which an author can
    answer with an example; returning a wrong guess costs a false finding, and a check that cries
    wolf is a check that gets removed.
    """
    if not isinstance(pattern, str) or not pattern.strip():
        return None
    body = _FLAGS.sub("", pattern.strip())
    body = _strip(body, _LEFT_GUARDS)
    body = _strip(body, _RIGHT_GUARDS)

    # A single wrapping group, `(?:A|B)` or `(A|B)`, is unwrapped once. Deeper nesting is declined.
    m = re.fullmatch(r"\((?:\?:)?(.+)\)", body)
    if m and "(" not in m.group(1) and ")" not in m.group(1):
        body = m.group(1)

    branches = body.split("|") if "|" in body else [body]
    probes = []
    for b in branches:
        b = _strip(b.strip(), _LEFT_GUARDS)
        b = _strip(b, _RIGHT_GUARDS)
        if not _PLAIN.match(b):
            # EVERY branch must be plain before the pattern counts as literal-cored. Truncating to
            # max_probes before finishing this loop let a pattern with literal branches first and
            # expression branches after it pass as literal, which then ran the over-broad check on a
            # pattern that was never a candidate for it and produced a false finding.
            return None
        probes.append(b)
    return probes[:max_probes] or None


# A word-boundary-anchored literal sitting INSIDE a larger pattern. Matched against the pattern's
# own source text, so the `\b` is two characters there.
_EMBEDDED = re.compile(r"\\b([A-Za-z0-9][A-Za-z0-9_-]{1,20})\\b")


def embedded_anchors(pattern: str):
    """`\\bLITERAL\\b` anchors inside a larger pattern, each checkable on its own.

    Without this the check covers only patterns that are literal end to end, and real pattern sets
    are not written that way: a topic rule is typically an alternation of an anchored code and some
    prose. Measured on one such set, whole-pattern extraction reached 20 of 60 rules and left 40
    unchecked, several of which carried exactly the anchored literal this engine exists to catch.
    Declining those would have reported a third of the set as the set.
    """
    return list(dict.fromkeys(_EMBEDDED.findall(pattern or "")))


def check(pattern: str, *, probes=None, flags=re.I) -> dict:
    """Test one pattern. Returns a verdict dict; `status` is ok / blind / broad / declined."""
    try:
        rx = re.compile(pattern, flags)
    except re.error as exc:
        return {"status": "declined", "reason": f"does not compile: {exc}",
                "blind_in": [], "broad_in": []}

    derived = literal_probes(pattern)
    probes = probes or derived
    if not probes:
        return {"status": "declined",
                "reason": "no literal token could be extracted conservatively; supply an example",
                "blind_in": [], "broad_in": [], "broad_checked": False}

    # The over-broad half is only meaningful for a LITERAL-cored pattern, and this cost a false
    # finding before it was understood. A variable-length shape such as `[A-Z]\d[A-Z0-9]{2,3}` will
    # match its own probe with a character appended, because the longer string is ANOTHER VALID
    # INSTANCE of that shape rather than evidence of a missing boundary. Asserting otherwise makes
    # the check the thing that is wrong, which for a check is fatal. Blindness is still assertable,
    # since a pattern that cannot find its token beside a separator is blind whatever its extent.
    broad_checked = derived is not None
    blind, broad = [], []
    for token in probes:
        for name, tpl in MUST_MATCH:
            if not rx.search(tpl.format(t=token)):
                blind.append((name, token))
        if broad_checked:
            for name, tpl in MUST_NOT_MATCH:
                if rx.search(tpl.format(t=token)):
                    broad.append((name, token))

    status = "ok"
    if blind:
        status = "blind"
    elif broad:
        status = "broad"
    return {"status": status, "reason": "", "blind_in": blind, "broad_in": broad,
            "probes": probes, "broad_checked": broad_checked}


def repair(pattern: str) -> str:
    """The same pattern with the boundary that identifier text needs. Suggestion only, never applied.

    Only rewrites the guards. A pattern is the author's, and a check that edits one loses the right
    to be trusted about the next.
    """
    body = _FLAGS.sub("", (pattern or "").strip())
    stripped = _strip(body, _LEFT_GUARDS)
    stripped = _strip(stripped, _RIGHT_GUARDS)
    if not stripped or stripped == body and not body.startswith("\\b"):
        return f"(?<![A-Za-z0-9])(?:{body})(?![A-Za-z0-9])"
    return f"(?<![A-Za-z0-9])(?:{stripped})(?![A-Za-z0-9])"


def repair_anchors(pattern: str) -> str:
    """Replace every `\\b` in a pattern with the side-correct alphanumeric boundary.

    For real pattern sets this is the repair that applies, because they are alternations rather than
    bare literals: `\\bCODE\\b|prose|\\bOTHER\\b` needs each anchor converted in place, not the whole
    expression wrapped. Whether a given `\\b` is a left or a right boundary is decided by what
    FOLLOWS it in the pattern source, which is unambiguous in practice: an anchor followed by
    something that can begin a match is a left edge, and one followed by `|`, `)` or end is a right
    edge.

    Returns the pattern unchanged when it carries no `\\b`, so it is safe to run over a whole set.
    """
    if not pattern or "\\b" not in pattern:
        return pattern
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("\\b", i):
            nxt = pattern[i + 2: i + 3]
            nxt2 = pattern[i + 2: i + 4]
            left = bool(nxt) and (nxt.isalnum() or nxt in "[(_" or nxt2 in ("\\d", "\\w"))
            out.append("(?<![A-Za-z0-9])" if left else "(?![A-Za-z0-9])")
            i += 2
            continue
        if pattern[i] == "\\" and i + 1 < len(pattern):
            out.append(pattern[i:i + 2])
            i += 2
            continue
        out.append(pattern[i])
        i += 1
    return "".join(out)


def explain(name: str, verdict: dict) -> str:
    """One finding, phrased so the reader knows what it costs rather than which rule tripped."""
    if verdict["status"] == "blind":
        ctx = sorted({c for c, _ in verdict["blind_in"]})
        note = ""
        if "snake_filename" in ctx:
            note = ("\n      `\\b` counts underscore as a word character, so this cannot match its "
                    "own token\n      inside a snake_case filename. Zero hits will read as a clean "
                    "corpus.")
        return (f"  {name}: cannot match its own token in {len(ctx)} context(s): "
                f"{', '.join(ctx)}{note}")
    if verdict["status"] == "broad":
        ctx = sorted({c for c, _ in verdict["broad_in"]})
        return (f"  {name}: matches its token glued to further alphanumerics ({', '.join(ctx)}), "
                f"so it will\n      also match longer tokens that are not this one")
    return f"  {name}: {verdict.get('reason', '')}"
