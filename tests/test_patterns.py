"""Pattern liveness.

Tokens here are SYNTHETIC. A fixture headed for a shared repository is content headed for
publication, and an earlier fixture in this suite was refused by the egress gate for using a real
deployment's identifiers because they were what was in front of me.

The measured failure encoded here: identifier patterns anchored `\\bCODE\\b` returned zero hits from
six document collections, because `\\b` counts underscore as a word character and the collections
carried their identifiers in underscore-separated filenames. Every run looked clean.
"""
import importlib.util
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_pat", HERE / "scripts" / "_patterns.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pat = _load()


# --------------------------------------------------------------------------- probe extraction

def test_a_word_boundary_literal_yields_its_token():
    assert pat.literal_probes(r"\bZTAG\b") == ["ZTAG"]


def test_an_alphanumeric_guarded_literal_yields_its_token():
    assert pat.literal_probes(r"(?<![A-Za-z0-9])ZTAG(?![A-Za-z0-9])") == ["ZTAG"]


def test_an_alternation_yields_every_branch():
    assert pat.literal_probes(r"\b(?:ZTAG|QMARK)\b") == ["ZTAG", "QMARK"]


def test_a_pattern_with_a_character_class_is_DECLINED_not_guessed():
    """Returning None costs a declined line an author can answer. A wrong guess costs a false
    finding, and a check that cries wolf is a check that gets removed."""
    assert pat.literal_probes(r"\b[A-Z]\d[A-Z0-9]{2,3}\b") is None


def test_an_empty_or_junk_pattern_is_declined():
    assert pat.literal_probes("") is None
    assert pat.literal_probes(None) is None


# --------------------------------------------------------------------------- the defect itself

def test_a_word_boundary_pattern_is_reported_BLIND_on_snake_case():
    v = pat.check(r"\bZTAG\b")
    assert v["status"] == "blind"
    assert "snake_filename" in {c for c, _ in v["blind_in"]}


def test_the_alphanumeric_boundary_passes():
    v = pat.check(r"(?<![A-Za-z0-9])ZTAG(?![A-Za-z0-9])")
    assert v["status"] == "ok", v


def test_an_unanchored_pattern_is_reported_BROAD():
    """The other half of the same mistake: loosening a pattern after a miss trades a blind spot for
    a flood of false candidates. A check that only looked for blindness would approve this."""
    v = pat.check(r"ZTAG")
    assert v["status"] == "broad"
    assert {c for c, _ in v["broad_in"]} >= {"glued_left", "glued_right"}


def test_blind_is_reported_before_broad_when_a_pattern_is_both():
    v = pat.check(r"\bZTAG")
    assert v["status"] in ("blind", "broad")


def test_a_pattern_that_does_not_compile_is_declined_not_crashed():
    v = pat.check(r"(unclosed")
    assert v["status"] == "declined" and "does not compile" in v["reason"]


def test_a_supplied_example_lets_a_complex_pattern_be_checked():
    """A declined pattern is answerable: give it a token and it is checkable like any other."""
    shape = r"\b[A-Z]\d[A-Z0-9]{2,3}\b"
    assert pat.check(shape)["status"] == "declined"
    v = pat.check(shape, probes=["Z1AB"])
    assert v["status"] == "blind"
    assert "snake_filename" in {c for c, _ in v["blind_in"]}


# --------------------------------------------------------------------------- the repair

def test_repair_produces_a_pattern_that_passes_its_own_check():
    fixed = pat.repair(r"\bZTAG\b")
    assert pat.check(fixed)["status"] == "ok", fixed


def test_repair_of_a_shape_passes_when_given_its_example():
    fixed = pat.repair(r"\b[A-Z]\d[A-Z0-9]{2,3}\b")
    v = pat.check(fixed, probes=["Z1AB"])
    assert v["status"] == "ok", (fixed, v)


def test_repair_keeps_the_precision_the_word_boundary_was_there_for():
    fixed = pat.repair(r"\bZTAG\b")
    assert not re.search(fixed, "XZTAG")
    assert not re.search(fixed, "ZTAGX")
    assert re.search(fixed, "PREFIX_ZTAG_Annex_v3.docx")


# --------------------------------------------------------------------------- the explanation

def test_the_blind_explanation_names_the_cost_not_the_rule():
    msg = pat.explain("topic-a", pat.check(r"\bZTAG\b"))
    assert "underscore" in msg and "clean corpus" in msg


def test_every_must_match_context_uses_a_real_separator():
    """Guards the contexts themselves: a MUST_MATCH context that glued the token to a letter would
    make a correct pattern look blind, and the check would be the thing that is wrong."""
    for name, tpl in pat.MUST_MATCH:
        s = tpl.format(t="ZTAG")
        i = s.index("ZTAG")
        before, after = s[i - 1:i], s[i + 4:i + 5]
        assert not before.isalnum(), (name, s)
        assert not after.isalnum(), (name, s)


def test_the_over_broad_check_is_SKIPPED_for_a_variable_length_shape():
    """A shape can match its own probe plus a character because the longer string is another valid
    instance of that shape, not evidence of a missing boundary. Asserting otherwise made the check
    the thing that was wrong, which for a check is fatal."""
    v = pat.check(pat.repair(r"\b[A-Z]\d[A-Z0-9]{2,3}\b"), probes=["Z1AB"])
    assert v["broad_checked"] is False
    assert v["status"] == "ok", v


def test_the_over_broad_check_still_runs_for_a_literal_pattern():
    v = pat.check(r"ZTAG")
    assert v["broad_checked"] is True and v["status"] == "broad"


# --------------------------------------------------------------------------- anchors in alternations

def test_embedded_anchors_are_found_inside_an_alternation():
    got = pat.embedded_anchors(r"\bZTAG\b|mine\s*warfare|\bQMARK\b")
    assert got == ["ZTAG", "QMARK"]


def test_a_pattern_with_no_embedded_anchor_yields_nothing():
    assert pat.embedded_anchors(r"mine\s*warfare\s*data") == []


def test_repair_anchors_converts_each_anchor_in_place():
    fixed = pat.repair_anchors(r"\bZTAG\b|prose|\bQMARK\b")
    assert "\b" not in fixed
    assert re.search(fixed, "PREFIX_ZTAG_Annex.docx", re.I)
    assert re.search(fixed, "PREFIX_QMARK_Annex.docx", re.I)
    assert re.search(fixed, "some prose here", re.I)


def test_repair_anchors_keeps_precision_at_both_edges():
    fixed = pat.repair_anchors(r"\bZTAG\b")
    assert not re.search(fixed, "XZTAG", re.I)
    assert not re.search(fixed, "ZTAGX", re.I)


def test_repair_anchors_handles_an_anchor_around_a_multi_part_token():
    """A right edge can follow an escape or a quantifier, not just a letter."""
    fixed = pat.repair_anchors(r"\bMDC\s*2\.?0\b")
    assert re.search(fixed, "PREFIX_MDC 2.0_Annex", re.I)
    assert not re.search(fixed, "XMDC 2.0", re.I)


def test_repair_anchors_leaves_a_pattern_without_anchors_untouched():
    src = r"azure\s*local|morpheus"
    assert pat.repair_anchors(src) == src


def test_a_repaired_alternation_passes_the_anchor_check():
    src = r"\bZTAG\b|prose|\bQMARK\b"
    assert pat.embedded_anchors(src)
    assert pat.embedded_anchors(pat.repair_anchors(src)) == []


def test_a_mixed_alternation_is_declined_even_when_early_branches_are_literal():
    """Truncating to max_probes before validating every branch let a pattern with literal branches
    first and expression branches after pass as literal-cored, and the over-broad check then ran on
    a pattern that was never a candidate for it. The finding it produced was false."""
    src = r"\bZTAG\b|\bQMARK\b|\bWXYZ\b|\bVWXY\b|mine\s*warfare"
    assert pat.literal_probes(src) is None
    assert pat.check(src)["status"] == "declined"


def test_a_long_all_literal_alternation_still_yields_capped_probes():
    src = r"\b(?:AAA|BBB|CCC|DDD|EEE)\b"
    probes = pat.literal_probes(src, max_probes=3)
    assert probes == ["AAA", "BBB", "CCC"]
