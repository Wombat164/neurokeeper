"""An actionable finding must name its subject, and the rule is enforced at EMIT.

A triage engine once reported a handling marking as `body: <MARKING> x1`, naming no file, in both
its human report and its JSON, while its own per-record structure held the filename all along. The
operator learns something in a 22-file corpus needs attention and cannot find it. Worse, the two
readings (a genuinely marked document, a requirement quoted in a tender) have OPPOSITE handling, so
the report converted a decidable question into an undecidable one.

The envelope to prevent that already existed and was used by 1 of 39 engines, and `path` was
optional, so adopting it as-is would not have prevented the defect. These tests pin the tightened
contract, including what it deliberately does NOT require.
"""
import importlib.util
import os

import pytest

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _mod():
    spec = importlib.util.spec_from_file_location(
        "findings_mod", os.path.join(HARNESS, "scripts", "_findings.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_an_actionable_finding_without_a_subject_is_refused():
    m = _mod()
    for sev in ("error", "warning"):
        with pytest.raises(m.FindingContractError) as e:
            m.finding("demo", "some-rule", sev, None, "something is wrong")
        assert "name its subject" in str(e.value)


def test_a_note_may_be_corpus_level():
    """`142 entries scanned, all live` is a real and useful finding with no single subject."""
    m = _mod()
    f = m.finding("demo", "scan-summary", "note", None, "142 entries scanned, every one live")
    assert f.path is None


def test_an_empty_message_is_refused():
    """The render-gate defect at a smaller scale: refusing without saying why."""
    m = _mod()
    with pytest.raises(m.FindingContractError):
        m.finding("demo", "some-rule", "error", "a/b.md", "   ")


def test_a_severity_outside_the_closed_set_is_refused():
    """The inert-gate class: a severity nothing else recognises cannot be gated on."""
    m = _mod()
    with pytest.raises(m.FindingContractError) as e:
        m.finding("demo", "some-rule", "critical", "a/b.md", "boom")
    assert "closed set" in str(e.value) or "not one of" in str(e.value)


def test_line_and_fingerprint_stay_optional():
    """Requiring fields engines cannot supply is how a contract gets bypassed instead of met."""
    m = _mod()
    f = m.finding("demo", "r", "error", "a/b.md", "msg")
    assert f.line is None and f.fingerprint is None


def test_a_valid_finding_passes_through_unchanged():
    m = _mod()
    f = m.finding("demo", "broken-link", "warning", "notes/a.md", "target does not resolve", line=12)
    assert (f.engine, f.rule, f.severity, f.path, f.line) == (
        "demo", "broken-link", "warning", "notes/a.md", 12)


def test_the_existing_sarif_renderer_still_accepts_validated_findings():
    """The contract must not break the one consumer that already exists."""
    m = _mod()
    fs = [m.finding("demo", "broken-link", "error", "notes/a.md", "no target", line=3),
          m.finding("demo", "scan-summary", "note", None, "12 notes scanned")]
    sarif = m.to_sarif(fs)
    assert sarif["runs"][0]["results"], "SARIF renderer produced no results"


def test_the_validator_is_observed_to_fire_on_the_real_defect_shape():
    """The exact shape of the original defect: a marking counted, with no document named."""
    m = _mod()
    with pytest.raises(m.FindingContractError):
        m.finding("corpus-triage", "handling-marking", "error", None,
                  "body: MARKING x1")
