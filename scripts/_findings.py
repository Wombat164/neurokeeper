#!/usr/bin/env python3
# @capability:  findings-ir
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/_findings.py
# @prompt:      (none)
# @adapters:    import (shared helper)
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         docs/adr-0001-backend-contract.md
"""Findings IR: one canonical representation for what an engine found, so output formats (SARIF today;
JUnit / a Bases view later) become thin renderers over the same data instead of an N-engines x M-formats
matrix of bespoke serializers.

A Finding is (engine, rule, severity, path, line, message, fingerprint):
  - engine       the emitting engine, e.g. "ref-audit"
  - rule         a stable kebab rule id, e.g. "broken-link" / "orphan"
  - severity     "error" | "warning" | "note"  (the SARIF levels)
  - path         the note/file the finding is about (vault-relative posix), or None
  - line         a 1-based line number, or None
  - message      one human-readable sentence
  - fingerprint  a stable id for baseline / dedup, or None
"""
from collections import namedtuple

Finding = namedtuple("Finding", "engine rule severity path line message fingerprint")

SEVERITIES = ("error", "warning", "note")

# Severities that assert something is WRONG WITH A SPECIFIC THING, and therefore must name it.
# `note` is exempt because a note is legitimately corpus-level ("142 entries scanned, all live").
ACTIONABLE = ("error", "warning")

INFO_URI = "https://github.com/Wombat164/neurokeeper"


class FindingContractError(ValueError):
    """A finding that cannot be acted on. Raised at EMIT, not discovered by a reader."""


def validate(f):
    """Refuse a finding that a human could not act on. Returns the finding, or raises.

    THE SUBJECT IS MANDATORY FOR AN ACTIONABLE SEVERITY. This is the whole point of the contract.
    A triage engine once reported a handling marking as `body: <MARKING> x1` with no filename, in
    both its report and its JSON, while its own per-record structure held the filename all along.
    An operator reading that learns something in the corpus needs attention and has no way to find
    it, and the two possible readings (a genuinely marked document, a requirement quoted in a
    tender) have OPPOSITE handling. The count was the cheap half of the job.

    A non-empty message is mandatory for the same reason at a smaller scale: a gate that refuses
    and will not say why turns a ten-second fix into a guessing session.

    Deliberately NOT enforced: `line`, which is meaningless for a file-level or corpus-level fact,
    and `fingerprint`, which only baselining needs. Requiring fields that engines cannot supply is
    how a contract gets bypassed rather than met.
    """
    if f.severity not in SEVERITIES:
        raise FindingContractError(
            f"{f.engine}: severity {f.severity!r} is not one of {SEVERITIES}. A severity outside "
            f"the closed set cannot be compared, filtered, or gated on.")
    if not (f.message or "").strip():
        raise FindingContractError(
            f"{f.engine}/{f.rule}: empty message. A finding that does not say what is wrong costs "
            f"the reader the same attention as one that does.")
    if f.severity in ACTIONABLE and not (f.path or "").strip():
        raise FindingContractError(
            f"{f.engine}/{f.rule}: severity {f.severity!r} with no path. An actionable finding must "
            f"name its subject: without it the reader cannot act, and a count of unnamed findings "
            f"is indistinguishable from a report that nothing is wrong. Use severity 'note' for a "
            f"genuinely corpus-level observation.")
    return f


def finding(engine, rule, severity, path, message, line=None, fingerprint=None):
    """Construct a VALIDATED finding. Prefer this over the raw namedtuple at emission sites."""
    return validate(Finding(engine=engine, rule=rule, severity=severity, path=path, line=line,
                            message=message, fingerprint=fingerprint))


def pkg_version():
    """neurokeeper version for a report envelope: the version of the code that ACTUALLY RAN.

    A pyproject beside this file means we are running from a checkout, and it wins over installed
    distribution metadata. An EDITABLE install serves code straight from the checkout while pinning
    the version recorded at `pip install` time, so a report gets stamped with the PREVIOUS release
    while the new code produced it. Fixed in the doctor receipt earlier today; the same shape was
    here. It matters more here: this stamp is what makes two reports comparable, so a provenance
    field that can name the wrong version is worse than no field, because other checks trust it.
    """
    import os
    try:
        pp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "pyproject.toml")
        with open(pp, encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if s.startswith("version") and "=" in s:
                    return s.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    try:
        from importlib.metadata import version
        return version("neurokeeper")
    except Exception:
        return "0"


def to_sarif(findings, tool_version="0"):
    """Render Findings as SARIF 2.1.0 (the GitHub code-scanning format): one run, rules deduped by id."""
    rules, results = {}, []
    for f in findings:
        rules.setdefault(f.rule, {"id": f.rule, "name": f.rule,
                                  "shortDescription": {"text": f.rule.replace("-", " ")}})
        loc = []
        if f.path:
            phys = {"artifactLocation": {"uri": f.path}}
            if f.line:
                phys["region"] = {"startLine": f.line}
            loc = [{"physicalLocation": phys}]
        r = {"ruleId": f.rule, "level": f.severity, "message": {"text": f.message}, "locations": loc}
        if f.fingerprint:
            r["partialFingerprints"] = {"neurokeeper/v1": f.fingerprint}
        results.append(r)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "neurokeeper", "version": str(tool_version),
                                "informationUri": INFO_URI, "rules": list(rules.values())}},
            "results": results,
        }],
    }
