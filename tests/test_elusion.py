"""Elusion sampling arithmetic.

Written after a sample was drawn without doing the arithmetic first: 25 draws per stratum, zero
misses, reported as bounding the error. It bounds it at about 12 percent. These tests pin the
numbers that make that sentence say what it means.
"""
import importlib.util
import pathlib

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_el", HERE / "scripts" / "_elusion.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


el = _load()


def test_the_sample_we_actually_drew_bounds_almost_nothing():
    """25 clean draws. The claim it supports is far weaker than it sounded."""
    assert 0.10 < el.zero_miss_bound(25) < 0.13


def test_the_sample_size_a_two_percent_assertion_needs():
    """The number that should have been computed BEFORE sampling."""
    n = el.sample_size_for_bound(0.02)
    assert 145 <= n <= 155


@pytest.mark.parametrize("rate,lo,hi", [(0.10, 25, 32), (0.05, 55, 62), (0.01, 295, 302)])
def test_sample_size_scales_as_expected(rate, lo, hi):
    assert lo <= el.sample_size_for_bound(rate) <= hi


def test_bound_and_size_are_inverses():
    for rate in (0.02, 0.05, 0.10):
        n = el.sample_size_for_bound(rate)
        assert el.zero_miss_bound(n) <= rate + 1e-9


def test_zero_misses_does_not_produce_a_zero_width_interval():
    """The single most misleading output this module could give, so it is tested directly."""
    low, high = el.wilson_interval(0, 25)
    assert low == 0.0
    assert high > 0.10, "a clean small sample must still show substantial upper uncertainty"


def test_an_observed_miss_gives_an_interval_containing_the_point_rate():
    low, high = el.wilson_interval(3, 100)
    assert low < 0.03 < high


def test_a_larger_clean_sample_tightens_the_bound():
    assert el.zero_miss_bound(150) < el.zero_miss_bound(25)


def test_confidence_must_be_one_we_have_a_quantile_for():
    """A wrong quantile is a silent error, so an unknown confidence raises rather than guesses."""
    with pytest.raises(ValueError):
        el.sample_size_for_bound(0.05, confidence=0.93)


def test_a_stratum_smaller_than_the_needed_sample_is_a_census_not_a_number():
    p = el.plan({"noise": 594, "tail": 75, "unparsed": 0}, 0.02)
    assert p["assertion"]["n_per_stratum"] == el.sample_size_for_bound(0.02)
    assert p["strata"]["noise"]["method"] == "sample"
    assert p["strata"]["tail"]["method"] == "census", "75 < 150, so sampling cannot support it"
    assert p["strata"]["tail"]["draws"] == 75
    assert p["strata"]["unparsed"]["method"] == "empty"


def test_report_says_zero_found_is_not_zero_present():
    line = el.report("noise", 0, 25)
    assert "0 misses in 25" in line
    assert "Zero found is not zero present" in line


def test_report_of_a_real_miss_gives_an_interval():
    line = el.report("tail", 2, 60)
    assert "2 miss(es) in 60" in line and "interval" in line
