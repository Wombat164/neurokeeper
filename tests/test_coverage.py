"""The coverage ledger, and the three kinds that must not collapse (issue #54).

The tests reproduce the four real defects that motivated the module, using the actual numbers from
the run that found them, so a regression here fails with a recognisable shape rather than an
abstract one.
"""
import importlib.util
import pathlib

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_cov", HERE / "scripts" / "_coverage.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


cov = _load()


def test_the_attachment_cap_defect_is_now_visible():
    """3392 members, 2661 never candidates, 208 eligible, 25 read under a cap of 25.

    Before the ledger this reported `attachments_parsed: 25` and nothing else.
    """
    L = cov.Ledger("attachments", scope=3392)
    L.skipped(cov.NOT_A_CANDIDATE, "inline image", n=2661)
    L.skipped(cov.DECLINED, "no registered extractor", n=386)
    L.skipped(cov.NOT_A_CANDIDATE, "tier: no signal", n=17)
    L.skipped(cov.NOT_A_CANDIDATE, "routed to vision, not read", n=120)
    L.examined(25)
    L.skipped(cov.LIMIT, "--max-parse 25", n=183)
    L.assert_balanced()

    d = L.to_dict()
    assert d["candidates"] == 3392 - (2661 + 17 + 120)
    assert d["skipped_detail"][0]["count"] == 2661
    line = L.render_line()
    assert "183 NOT examined because a limit was reached" in line
    assert "25 of 594 examined" in line


def test_the_rate_uses_candidates_not_raw_scope():
    """The fourfold inflation: 200 of 208 is 96 percent, not 200 of 3392."""
    L = cov.Ledger("attachments", scope=3392)
    L.skipped(cov.NOT_A_CANDIDATE, "inline image", n=3184)
    L.examined(200)
    L.skipped(cov.DECLINED, "unreadable", n=8)
    L.assert_balanced()
    assert L.candidates() == 208
    assert round(L.rate(), 3) == round(200 / 208, 3)


def test_a_declined_item_can_be_named():
    """The nested-mail defect hid because declines were counted and never named."""
    L = cov.Ledger("attachments", scope=3)
    L.examined(1)
    L.skipped(cov.DECLINED, "nested message format", name="forwarded-thread.msg")
    L.skipped(cov.DECLINED, "nested message format", name="another.eml")
    L.assert_balanced()
    detail = [s for s in L.to_dict()["skipped_detail"] if s["reason"] == "nested message format"][0]
    assert detail["count"] == 2
    assert "forwarded-thread.msg" in detail["names"]


def test_names_are_truncated_but_the_truncation_is_reported():
    L = cov.Ledger("s", scope=100)
    for i in range(100):
        L.skipped(cov.DECLINED, "bad", name=f"f{i}")
    d = L.to_dict(max_names=3)["skipped_detail"][0]
    assert len(d["names"]) == 3 and d["names_truncated"] == 97


def test_an_unbalanced_ledger_raises_with_the_arithmetic():
    """The core control: an item that entered and was neither processed nor accounted for."""
    L = cov.Ledger("stage", scope=10)
    L.examined(4)
    L.skipped(cov.DECLINED, "bad", n=2)
    assert not L.balanced()
    with pytest.raises(cov.CoverageError) as exc:
        L.assert_balanced()
    assert "scope 10" in str(exc.value) and "examined 4" in str(exc.value)


def test_render_says_so_when_the_ledger_does_not_balance():
    L = cov.Ledger("stage", scope=10)
    L.examined(1)
    assert "LEDGER DOES NOT BALANCE" in L.render_line()


def test_an_unknown_kind_is_refused():
    """Free-text kinds are how the three categories would collapse back into one."""
    L = cov.Ledger("s", scope=1)
    with pytest.raises(cov.CoverageError):
        L.skipped("skipped-ish", "whatever")


def test_empty_population_gives_none_not_a_perfect_rate():
    """Nothing to do and did everything are different facts."""
    L = cov.Ledger("s", scope=5)
    L.skipped(cov.NOT_A_CANDIDATE, "filtered upstream", n=5)
    L.assert_balanced()
    assert L.candidates() == 0
    assert L.rate() is None
    assert "nothing to examine" in L.render_line()


def test_full_coverage_reports_no_gap_language():
    L = cov.Ledger("s", scope=10)
    L.skipped(cov.NOT_A_CANDIDATE, "filtered", n=4)
    L.examined(6)
    L.assert_balanced()
    line = L.render_line()
    assert "6 of 6 examined" in line
    assert "limit" not in line and "declined" not in line


def test_compose_keeps_stages_separate_and_flags_the_unbalanced_one():
    """A blended rate would have hidden that the thin channel held the best content."""
    a = cov.Ledger("bodies", scope=100)
    a.examined(100)
    b = cov.Ledger("attachments", scope=100)
    b.examined(5)
    b.skipped(cov.LIMIT, "cap", n=95)
    c = cov.Ledger("broken", scope=10)
    c.examined(1)
    out = cov.compose(a, b, c)
    assert [s["stage"] for s in out["stages"]] == ["bodies", "attachments", "broken"]
    assert out["unbalanced"] == ["broken"]
    assert "rate" in out["stages"][0] and out["stages"][0]["rate"] == 1.0
    assert out["stages"][1]["rate"] == 0.05


def test_an_unsupported_format_is_DECLINED_not_never_a_candidate():
    """The classification I got wrong on first contact with real data, and it matters.

    Nested mail attachments land in the "no extractor" bucket. Filing that as never-a-candidate
    relabels an actionable gap as "nothing to see", which is the exact collapse this module
    exists to prevent, and it is what kept 21 documents on the highest-scoring threads in a
    corpus invisible for months.

    Only items that never entered the population at all, such as inline signature images, are
    never-candidates. An unsupported format entered and was refused. So did an item refused by
    policy.
    """
    L = cov.Ledger("attachments", scope=184)
    L.skipped(cov.NOT_A_CANDIDATE, "inline image", n=157)
    L.skipped(cov.DECLINED, "tier: not-parseable", n=7, name="forwarded-thread.msg")
    L.skipped(cov.DECLINED, "tier: no-signal", n=7)
    L.examined(4)
    L.skipped(cov.LIMIT, "--max-parse 4", n=9)
    L.assert_balanced()

    assert L.candidates() == 27, "declined items are candidates; only non-entrants are excluded"
    assert round(L.rate(), 2) == 0.15
    kinds = L.skipped_by_kind()
    assert kinds[cov.DECLINED] == 14
    line = L.render_line()
    assert "4 of 27 examined" in line and "14 declined" in line


def test_misfiling_declines_as_non_candidates_inflates_the_rate():
    """The same run, classified the wrong way, looks twice as good."""
    wrong = cov.Ledger("attachments", scope=184)
    wrong.skipped(cov.NOT_A_CANDIDATE, "inline image", n=157)
    wrong.skipped(cov.NOT_A_CANDIDATE, "tier: not-parseable", n=7)
    wrong.skipped(cov.NOT_A_CANDIDATE, "tier: no-signal", n=7)
    wrong.examined(4)
    wrong.skipped(cov.LIMIT, "cap", n=9)
    wrong.assert_balanced()
    assert wrong.candidates() == 13 and round(wrong.rate(), 2) == 0.31
    # both ledgers balance; only the classification differs, which is why the KIND is not free text


def test_capped_keeps_the_highest_ranked_not_the_first_seen():
    """The defect: a cap spent in arrival order. Sorting turns it into the anytime property."""
    items = [("low", 1), ("best", 99), ("mid", 50), ("worst", 0)]
    kept = cov.capped(items, 2, key=lambda x: x[1])
    assert [n for n, _ in kept] == ["best", "mid"]


def test_capped_records_what_it_dropped_with_names():
    L = cov.Ledger("attachments", scope=4)
    items = [("a", 10), ("b", 99), ("c", 5), ("d", 1)]
    kept = cov.capped(items, 1, key=lambda x: x[1], ledger=L,
                      reason="--max-parse 1", name_of=lambda x: x[0])
    L.examined(len(kept))
    L.assert_balanced()
    detail = L.to_dict()["skipped_detail"][0]
    assert detail["kind"] == cov.LIMIT and detail["count"] == 3
    assert set(detail["names"]) == {"a", "c", "d"}


def test_capped_is_a_no_op_below_the_limit():
    L = cov.Ledger("s", scope=2)
    kept = cov.capped([("a", 1), ("b", 2)], 5, key=lambda x: x[1], ledger=L)
    assert len(kept) == 2 and L.skipped_count == 0


def test_raising_the_cap_by_one_admits_exactly_the_next_ranked_item():
    """The acceptance criterion from the issue, stated as a test."""
    items = [(f"i{n}", n) for n in range(10)]
    a = cov.capped(items, 3, key=lambda x: x[1])
    b = cov.capped(items, 4, key=lambda x: x[1])
    assert b[:3] == a
    assert b[3][0] == "i6"


def test_a_limit_skip_is_a_defect_and_a_decline_is_a_gap():
    """Both large coverage wins that week were silent limits, so a limit outranks a decline."""
    L = cov.Ledger("attachments", scope=100)
    L.examined(25)
    L.skipped(cov.LIMIT, "--max-parse 25", n=60)
    L.skipped(cov.DECLINED, "no extractor", n=10)
    L.skipped(cov.NOT_A_CANDIDATE, "inline image", n=5)
    L.assert_balanced()
    d = cov.defects(L)
    assert [e["severity"] for e in d] == ["defect", "gap"], "a limit must rank above a decline"
    assert d[0]["count"] == 60
    assert not any(e["kind"] == cov.NOT_A_CANDIDATE for e in d), \
        "a never-candidate is not a gap at all"


def test_health_line_leads_with_the_defect():
    L = cov.Ledger("s", scope=10)
    L.examined(1)
    L.skipped(cov.LIMIT, "cap 1", n=8)
    L.skipped(cov.DECLINED, "bad format", n=1)
    line = cov.health_line(L)
    assert line.index("DEFECT") < line.index("gap")
    assert "8 item(s) stopped by a limit" in line


def test_a_clean_run_says_so_plainly():
    L = cov.Ledger("s", scope=3)
    L.examined(3)
    L.assert_balanced()
    assert cov.health_line(L) == "coverage: no limits hit, nothing declined"


def test_defects_compose_across_stages():
    a = cov.Ledger("bodies", scope=2); a.examined(2)
    b = cov.Ledger("attachments", scope=5); b.examined(1); b.skipped(cov.LIMIT, "cap", n=4)
    d = cov.defects(a, b)
    assert len(d) == 1 and d[0]["stage"] == "attachments"
