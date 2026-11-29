"""Redundant candidate generation and NIL mentions.

Codes here are SYNTHETIC. An earlier version used a real deployment's identifiers,
because they were what was in front of me, and the egress gate refused the commit. A
fixture headed for a shared repository is content headed for publication.

The measured failure this encodes: a shape covering 927 of 936 known codes still missed a real code
carrying a suffix, and it matched a product name that is not a record at all. The record-linkage
answer is a second generator with a different failure mode, not a looser shape, because anything
blocking excludes is invisible to every later stage.
"""
import importlib.util
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_cand", HERE / "scripts" / "_candidates.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


cand = _load()

KNOWN = ["K501", "K729", "K7BC", "K3QF", "B9301"]
# The shape that was in use: letter, digit, then two or three more. It is deliberately reproduced
# here so the test shows what it does and does not find.
SHAPE = re.compile(r"\b[A-Z]\d[A-Z0-9]{2,3}\b")


def test_the_shape_alone_misses_a_suffixed_code():
    text = "see K3QF-ZZZZ for the annex"
    assert not SHAPE.search("K3QF-ZZZZ") or SHAPE.findall(text) != ["K3QF-ZZZZ"]


def test_the_literal_generator_finds_the_suffixed_code_the_shape_missed():
    gen = cand.literal_generator(KNOWN)
    hits = cand.find("see K3QF-ZZZZ for the annex", {"literal": gen})
    assert hits["literal"] == ["K3QF-ZZZZ"]


def test_the_literal_generator_never_invents_a_candidate():
    """Its failure mode is the opposite of the shape's: it can only find what is registered."""
    gen = cand.literal_generator(KNOWN)
    assert cand.find("P123 and X999 are not records", {"literal": gen}) == {}


def test_two_generators_together_cover_what_neither_does_alone():
    gens = {"shape": SHAPE, "literal": cand.literal_generator(KNOWN)}
    text = "K501 and K3QF-ZZZZ and P123"
    hits = cand.find(text, gens)
    union = {f for v in hits.values() for f in v}
    assert "K501" in union
    assert "K3QF-ZZZZ" in union, "only the literal generator finds this"
    assert "P123" in union, "the shape finds it, and confirmation is what rejects it"


def test_confirmation_rejects_the_product_name_and_keeps_the_codes():
    gens = {"shape": SHAPE, "literal": cand.literal_generator(KNOWN)}
    hits = cand.find("K501 and K3QF-ZZZZ and P123", gens)
    confirmed, nil = cand.split_confirmed(hits, KNOWN)
    assert "K501" in confirmed
    assert "K3QF-ZZZZ" in confirmed
    assert confirmed["K3QF-ZZZZ"]["confirmed_as"] == "K3QF", "a suffixed form confirms on its head"
    assert "P123" in nil, "a surface form with no referent is a NIL mention, not a record"


def test_a_confirmed_form_records_which_generators_found_it():
    gens = {"shape": SHAPE, "literal": cand.literal_generator(KNOWN)}
    confirmed, _ = cand.split_confirmed(cand.find("K501", gens), KNOWN)
    assert set(confirmed["K501"]["generators"]) == {"shape", "literal"}


def test_an_empty_register_yields_no_literal_generator():
    assert cand.literal_generator([]) is None
    assert cand.find("anything", {"literal": None}) == {}


def test_a_nil_seen_once_is_not_reported():
    log = cand.NilLog()
    log.add("P123", where="a.md")
    assert log.recurring() == []


def test_a_nil_repeated_inside_one_document_is_not_reported():
    """Forty hits in one file is one author's habit, not a shared referent."""
    log = cand.NilLog()
    for _ in range(40):
        log.add("P123", where="a.md")
    assert log.recurring() == []


def test_a_nil_recurring_across_documents_IS_reported():
    """This is how a new entity announces itself, which is why NILs are not discarded."""
    log = cand.NilLog()
    for src in ("a.md", "b.md", "c.md"):
        log.add("Q7ZZ", where=src)
    rec = log.recurring()
    assert len(rec) == 1
    assert rec[0]["form"] == "Q7ZZ" and rec[0]["sources"] == 3


def test_the_log_reports_totals_as_well_as_recurring():
    log = cand.NilLog()
    log.add("A", where="1.md")
    log.add("B", where="1.md")
    log.add("B", where="2.md")
    d = log.to_dict()
    assert d["distinct_nil_forms"] == 2 and d["total_nil_mentions"] == 3


def test_a_code_inside_a_snake_case_filename_is_found():
    """`\b` treats underscore as a word character, so this form has no boundary beside the code.

    This is not a corner case. A document export names its dossier in the filename far more reliably
    than in prose, and underscore is the separator such exports use. A collection whose every member
    filename carried its code this way scored zero confirmed identifiers before this.
    """
    gen = cand.literal_generator(KNOWN)
    hits = cand.find("PREFIX_K501_Annex_v3.docx", {"literal": gen})
    assert hits["literal"] == ["K501"]


def test_the_separators_a_filename_actually_uses_all_work():
    gen = cand.literal_generator(KNOWN)
    for text in ("a_K501_b", "a-K501-b", "a.K501.b", "K501.docx", "(K501)"):
        assert cand.find(text, {"literal": gen}).get("literal") == ["K501"], text


def test_a_code_glued_to_more_alphanumerics_is_still_NOT_a_match():
    """The looser boundary must not cost the precision the word boundary was there for."""
    gen = cand.literal_generator(KNOWN)
    assert cand.find("XK501", {"literal": gen}) == {}
    assert cand.find("K5019", {"literal": gen}) == {}


def test_a_prose_word_after_a_hyphen_is_not_swallowed_as_a_suffix():
    """Confirmation would resolve `K501-Annex` on its head anyway, so this is about the REPORTED
    surface form: quoting a code-plus-prose-word span back to a reader misrepresents the evidence."""
    gen = cand.literal_generator(KNOWN)
    assert cand.find("K501-Annex_v3", {"literal": gen})["literal"] == ["K501"]


def test_a_genuine_upper_case_suffix_is_still_kept_whole():
    gen = cand.literal_generator(KNOWN)
    assert cand.find("K3QF-ZZZZ", {"literal": gen})["literal"] == ["K3QF-ZZZZ"]


def test_bounded_gives_a_callers_own_shape_the_right_edges():
    """The exported helper exists because `\b` fails identically for every generator, not just
    the literal one. A shape written the obvious way found nothing in filename-bearing text."""
    naive = re.compile(r"\b[A-Z]\d[A-Z0-9]{2,3}\b")
    fixed = cand.bounded(r"[A-Z]\d[A-Z0-9]{2,3}")
    text = "PREFIX_K501_Annex_v3.docx"
    assert naive.findall(text) == [], "this is the silent failure being fixed"
    assert fixed.findall(text) == ["K501"]


def test_bounded_keeps_the_precision_of_the_word_boundary():
    """`K5019` is deliberately absent from this test: it IS a valid instance of that shape, five
    characters inside its own {2,3} range, and a word boundary would match it too. The property
    worth asserting is that the looser edge never lets a match run past the shape's own extent."""
    fixed = cand.bounded(r"[A-Z]\d[A-Z0-9]{2,3}")
    assert fixed.findall("XK501") == [], "an alphanumeric on the left is still not a boundary"
    assert fixed.findall("K501ZZ") == [], "six characters exceed the shape, so nothing matches"
