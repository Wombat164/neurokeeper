"""One parser for a denylist, because two of them is how a gate goes silent.

A denylist is read by the tool that ENFORCES it and the tool that AUDITS it. When each carries its
own parser they drift, and the drift is invisible in the worst direction: a consumer's gate did not
strip the trailing `# example:` comment this format requires, so annotating the list per the audit's
own rule compiled the comment into every pattern. The gate then matched nothing while the audit
reported all 142 entries live. The optimistic tool was the one reporting.

The example comment is the load-bearing case here, so it gets the most tests.
"""
import re

import pytest

from neurokeeper.lib import compile_denylist, dead_patterns, parse_denylist

pytestmark = pytest.mark.skipif(parse_denylist is None, reason="denylist helpers not available")


def _write(tmp_path, text):
    p = tmp_path / "denylist.txt"
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_a_trailing_example_comment_is_not_part_of_the_pattern(tmp_path):
    """THE regression. The comment must not reach the compiled pattern."""
    path = _write(tmp_path, "regex:\\bC0[0-9A-Z]{2,3}\\b    # example: C0ZZ\n")
    entries = parse_denylist(path)
    assert len(entries) == 1
    assert "#" not in entries[0]["pattern"], entries[0]["pattern"]
    assert entries[0]["example"] == "C0ZZ"
    compiled, _src = compile_denylist(path)[0]
    assert compiled.search("C0ZZ"), "the annotation disarmed the pattern"


def test_a_hash_inside_a_literal_term_survives(tmp_path):
    """Only `# example:` is a comment. A literal may legitimately contain a bare '#'."""
    path = _write(tmp_path, "channel #ops\n")
    entries = parse_denylist(path)
    assert len(entries) == 1
    assert re.search(entries[0]["pattern"], "channel #ops")


def test_whole_line_comments_and_blanks_are_dropped(tmp_path):
    path = _write(tmp_path, "# a heading\n\n   \nreal-term\n")
    assert [e["raw"] for e in parse_denylist(path)] == ["real-term"]


def test_a_literal_is_escaped_and_its_example_defaults_to_itself(tmp_path):
    path = _write(tmp_path, "a.b+c\n")
    e = parse_denylist(path)[0]
    assert e["kind"] == "literal"
    assert e["example"] == "a.b+c"
    assert re.search(e["pattern"], "a.b+c")
    assert not re.search(e["pattern"], "axbxc"), "the literal was not escaped"


def test_dead_patterns_finds_an_entry_that_does_not_match_its_example(tmp_path):
    path = _write(tmp_path, "regex:\\bFOO\\d+\\b    # example: BAR99\n")
    dead = dead_patterns(path)
    assert len(dead) == 1 and "does not match" in dead[0][3]


def test_dead_patterns_finds_an_entry_that_does_not_compile(tmp_path):
    path = _write(tmp_path, "regex:[unclosed    # example: whatever\n")
    dead = dead_patterns(path)
    assert len(dead) == 1 and "does not compile" in dead[0][3]


def test_dead_patterns_is_quiet_on_a_healthy_list(tmp_path):
    path = _write(tmp_path, "regex:\\bC0[0-9A-Z]{2,3}\\b    # example: C0ZZ\nplain-term\n")
    assert dead_patterns(path) == []


def test_a_line_carrying_only_an_example_declares_nothing(tmp_path):
    """Guard against an annotation-only line becoming an empty pattern that matches everything."""
    path = _write(tmp_path, "   # example: stray\nreal-term\n")
    assert [e["raw"] for e in parse_denylist(path)] == ["real-term"]


def test_compile_denylist_returns_the_shape_a_gate_wants(tmp_path):
    path = _write(tmp_path, "regex:\\bX\\d\\b    # example: X1\nliteral-term\n")
    out = compile_denylist(path)
    assert len(out) == 2
    for compiled, src in out:
        assert hasattr(compiled, "search") and isinstance(src, str)
    assert out[0][0].search("x1"), "compile_denylist must be case-insensitive by default"
