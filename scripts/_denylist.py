#!/usr/bin/env python3
"""One parser for a denylist file, because two of them is how a gate goes silent.

A denylist is read by at least two tools that must agree completely: the GATE that enforces it, and
the AUDIT that checks the gate's list is healthy. When each carries its own parser they drift, and
the drift is invisible in the worst direction -- the audit reporting every pattern live while the
gate matches nothing.

That is not hypothetical. A consumer's gate parser did not strip the trailing `# example:` comment
that this file's own format requires on every regex. Annotating the list per that requirement
appended the comment into each compiled pattern and disarmed the entire gate, while the audit
reported "142 entries, every one live". The optimistic tool was the one doing the reporting.

So the parse lives here, once, and is exported through `neurokeeper.lib` for engines in other
repositories. If you are writing a tool that reads a denylist, import this rather than splitting on
`:` yourself.

FORMAT
    literal term                       matched case-insensitively, escaped
    regex:<pattern>                    matched as a regular expression
    # comment                          a whole-line comment, dropped
    <entry>    # example: <text>       declares a value the entry MUST match, so its liveness is
                                       provable; the comment is NOT part of the pattern

The example comment is the only trailing comment recognised. A bare `#` is left alone, because a
literal term can legitimately contain one.
"""
import re

_EXAMPLE = re.compile(r"#\s*example:\s*(.+?)\s*$", re.I)


def parse_denylist(path):
    """Entries as dicts: raw, kind ('regex'|'literal'), pattern, example, line.

    `pattern` is always a regex SOURCE string: a literal entry is returned pre-escaped, so a caller
    can compile every entry the same way without needing to branch on kind. A literal's example
    defaults to itself, since a literal trivially matches itself and that keeps liveness checkable
    for every entry rather than only the regex ones.
    """
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = _EXAMPLE.search(line)
        example = m.group(1) if m else None
        body = line[:m.start()].strip() if m else stripped
        if not body:                     # a line carrying only an example comment declares nothing
            continue
        if body.startswith("regex:"):
            out.append({"raw": body, "kind": "regex", "pattern": body[len("regex:"):].strip(),
                        "example": example, "line": i})
        else:
            out.append({"raw": body, "kind": "literal", "pattern": re.escape(body),
                        "example": example or body, "line": i})
    return out


def compile_denylist(path, flags=re.IGNORECASE):
    """[(compiled, source)] ready to scan with. The shape a GATE wants.

    Provided so an enforcing tool never has to touch the entry dicts: the incident this module
    exists to prevent was a gate re-deriving 'which part of the line is the pattern'.
    """
    return [(re.compile(e["pattern"], flags), e["pattern"]) for e in parse_denylist(path)]


def dead_patterns(path):
    """Entries that do not match their own declared example, or do not compile.

    A non-empty result means the list is lying about its own coverage.
    """
    dead = []
    for e in parse_denylist(path):
        if e["example"] is None:
            continue                      # 'no example' is a separate finding; see denylist-audit
        try:
            if not re.search(e["pattern"], e["example"], re.IGNORECASE):
                dead.append((e["line"], e["raw"], e["example"], "does not match its example"))
        except re.error as exc:
            dead.append((e["line"], e["raw"], e["example"], f"does not compile: {exc}"))
    return dead
