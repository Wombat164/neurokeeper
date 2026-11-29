"""Bounded, counted container recursion (issue #57).

The defect: mail forwarded as an attachment to mail was declined as not-parseable, a bucket that
reads like a capability limit. Twenty-one instances, on threads scoring 93 down to 86.

These tests care most about the boundary behaviour, because a recursion that stops silently is the
same failure with a different shape.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load(name, fname):
    spec = importlib.util.spec_from_file_location(name, HERE / "scripts" / fname)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rec = _load("nk_rec", "_recursion.py")
cov = _load("nk_cov", "_coverage.py")


def test_descends_within_the_depth_limit():
    b = rec.Budget(max_depth=2)
    assert b.may_descend(b"outer", depth=0)
    assert b.may_descend(b"inner", depth=1)
    assert b.descended == 2


def test_refuses_at_the_depth_limit_and_counts_it():
    b = rec.Budget(max_depth=2)
    b.may_descend(b"a", depth=0)
    b.may_descend(b"b", depth=1)
    assert not b.may_descend(b"c", depth=2)
    assert b.refused_depth == 1


def test_the_depth_refusal_reaches_the_ledger_with_a_name():
    """A decline counted but never named is what hid the defect in the first place."""
    L = cov.Ledger("attachments", scope=1)
    b = rec.Budget(max_depth=1, ledger=L, kind_limit=cov.LIMIT, kind_declined=cov.DECLINED)
    b.may_descend(b"outer", depth=0)
    assert not b.may_descend(b"deeper", depth=1, name="forwarded-thread.msg")
    detail = L.to_dict()["skipped_detail"][0]
    assert detail["kind"] == cov.LIMIT
    assert "depth limit 1" in detail["reason"]
    assert detail["names"] == ["forwarded-thread.msg"]


def test_the_same_content_is_not_opened_twice():
    """A thread forwarded back and forth carries the same message at several positions."""
    b = rec.Budget(max_depth=5)
    assert b.may_descend(b"same bytes", depth=0)
    assert not b.may_descend(b"same bytes", depth=1)
    assert b.refused_cycle == 1


def test_identity_is_content_not_name():
    b = rec.Budget(max_depth=5)
    assert b.may_descend(b"payload", depth=0, name="a.msg")
    assert not b.may_descend(b"payload", depth=1, name="renamed-copy.msg")


def test_different_content_still_descends():
    b = rec.Budget(max_depth=5)
    assert b.may_descend(b"one", depth=0)
    assert b.may_descend(b"two", depth=1)
    assert b.refused_cycle == 0


def test_an_explicit_decline_is_recorded(tmp_path):
    L = cov.Ledger("attachments", scope=1)
    b = rec.Budget(ledger=L, kind_declined=cov.DECLINED)
    b.declined("encrypted container", name="secure.p7m")
    d = L.to_dict()["skipped_detail"][0]
    assert d["kind"] == cov.DECLINED and d["names"] == ["secure.p7m"]


def test_a_bounded_walk_reports_its_boundary():
    b = rec.Budget(max_depth=1)
    b.may_descend(b"a", depth=0)
    b.may_descend(b"b", depth=1, name="x.msg")
    line = b.render_line()
    assert "depth limit 1" in line and "1 not opened at the depth limit" in line


def test_a_walk_that_hit_nothing_says_so_plainly():
    b = rec.Budget(max_depth=2)
    assert b.render_line() == "nested containers: 0 opened (depth limit 2)"


def test_a_realistic_two_level_walk_balances_in_the_ledger():
    """One mail, two attachments, one of which is a nested mail carrying one document."""
    L = cov.Ledger("attachments", scope=3)
    b = rec.Budget(max_depth=2, ledger=L, kind_limit=cov.LIMIT, kind_declined=cov.DECLINED)
    L.examined()                                    # an ordinary pdf
    assert b.may_descend(b"nested-mail-bytes", depth=0, name="fwd.msg")
    L.examined()                                    # the nested mail itself
    L.examined()                                    # the document inside it
    L.assert_balanced()
    assert L.to_dict()["examined"] == 3
