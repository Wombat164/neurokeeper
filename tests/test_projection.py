"""A report must be a projection of its record (issue #53).

The failure: one count given as 12 in a summary and 4 under the matching heading, both correct over
different populations, neither reconstructible from the stored record.

These tests are mostly about renderers that LOOK fine. A renderer reading a clock, or iterating an
unordered set, produces a report nobody can regenerate, and it does so without erroring.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_proj", HERE / "scripts" / "_projection.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


proj = _load()

RECORD = {
    "stats": {"scanned": 95, "actionable": 58},
    "items": [{"name": "a"}, {"name": "b"}, {"name": "c"}],
}


def good_render(rec):
    return (f"scanned {rec['stats']['scanned']}\n"
            f"actionable {rec['stats']['actionable']}\n"
            f"items {len(rec['items'])}\n")


def test_a_pure_renderer_is_idempotent():
    same, a, b = proj.render_twice(good_render, RECORD)
    assert same and proj.digest(a) == proj.digest(b)


def test_a_renderer_that_reads_a_clock_is_caught():
    """The commonest way a report stops being regenerable."""
    import itertools
    counter = itertools.count()

    def clocked(rec):
        return good_render(rec) + f"generated at tick {next(counter)}\n"

    same, a, b = proj.render_twice(clocked, RECORD)
    assert not same, "a renderer with a moving part must fail idempotence"


def test_set_ordering_needs_a_CROSS_PROCESS_check_not_render_twice():
    """render_twice cannot catch this, and saying so is the finding.

    Within one process a set iterates stably, so rendering twice agrees and the report looks
    regenerable. Across processes the order changes with the hash seed, so the SAME record yields a
    different report tomorrow. My first version of this test asserted `a != x or a == x`, which
    cannot fail; that is worse than no test, because it reports coverage it does not have.

    The instrument that can see it is a subprocess with a different hash seed.
    """
    import os
    import subprocess
    import sys

    nl = chr(10)
    code = (f"import sys{nl}"
            f"tags = {{'alpha','beta','gamma','delta','epsilon','zeta','eta','theta'}}{nl}"
            f"sys.stdout.write(','.join(tags)){nl}")

    def run(seed):
        env = dict(os.environ, PYTHONHASHSEED=str(seed))
        return subprocess.run([sys.executable, "-c", code],
                              capture_output=True, text=True, env=env).stdout

    orders = {run(seed) for seed in (1, 2, 3, 4, 5)}
    assert len(orders) > 1, "expected set iteration order to vary across hash seeds"

    # And the fix a renderer should apply: sort, which is stable everywhere.
    sorted_code = code.replace("','.join(tags)", "','.join(sorted(tags))")

    def run_sorted(seed):
        env = dict(os.environ, PYTHONHASHSEED=str(seed))
        return subprocess.run([sys.executable, "-c", sorted_code],
                              capture_output=True, text=True, env=env).stdout

    assert len({run_sorted(seed) for seed in (1, 2, 3, 4, 5)}) == 1


def test_numbers_are_extracted_and_normalised():
    text = "scanned 2,727 files\nactionable 1 569\nrate 96"
    assert proj.numbers_in(text) == [2727, 1569, 96]


def test_versions_dates_and_identifiers_are_not_mistaken_for_asserted_numbers():
    """A check that cries wolf gets switched off, so the pattern stays narrow on purpose."""
    text = "neurokeeper 0.11.2 on 2026-08-18, run 951b7d29, file a/b/c.md, scanned 95"
    assert proj.numbers_in(text) == [95]


def test_every_number_in_a_good_report_is_supported_by_the_record():
    assert proj.unsupported_numbers(good_render(RECORD), RECORD) == []


def test_a_number_computed_at_render_time_is_flagged():
    """The exact defect: a count that exists in the report and nowhere in the record."""
    def drifting(rec):
        return good_render(rec) + "partially decoded 12\n"

    flagged = proj.unsupported_numbers(drifting(RECORD), RECORD)
    assert flagged == [12]


def test_a_list_length_counts_as_supported():
    """Aggregation at presentation is the point, not the problem."""
    rec = {"findings": [1, 2, 3, 4, 5]}
    assert proj.unsupported_numbers("found 5 findings", rec) == []


def test_allow_covers_a_legitimate_literal():
    text = "capped at 25 items\nscanned 95"
    assert proj.unsupported_numbers(text, RECORD, allow=(25,)) == []
    assert proj.unsupported_numbers(text, RECORD) == [25]


def test_nested_record_values_are_reachable():
    rec = {"a": {"b": {"c": [{"d": 42}]}}}
    assert proj.unsupported_numbers("deep 42", rec) == []


def test_a_cyclic_record_does_not_hang():
    rec = {"n": 7}
    rec["self"] = rec
    assert proj.unsupported_numbers("seven 7", rec) == []
