"""A report must be a pure PROJECTION of the stored record.

Issue #53. A report gave one count as 12 in its summary and listed 4 under the matching heading.
Both were right, over different populations, and neither was reconstructible from the stored record.
A reader could not tell a scoping difference from a bug, and neither could a test.

The general failure is that reports COMPUTE alongside the record rather than FROM it. Once that is
true, the two can drift, and the drift is silent because both halves look plausible on their own.

The discipline this module enforces is one property: **rendering the same record twice produces
byte-identical output**, and rendering a record produces output whose every number can be traced to
a field in that record. The first half is mechanical and testable here. The second half is a review
rule, and the helper below makes it checkable by extracting the numbers a report asserts so a test
can compare them against the record.

Underlying principle, borrowed from observability practice: aggregation is a one-way function, so it
belongs at PRESENTATION and never at the point of record. Take the projection discipline; the event
sourcing that usually comes with it is not needed here.
"""
import hashlib
import re

# A number a report asserts. Deliberately narrow: bare integers with optional thousands separators,
# not versions, not dates, not identifiers. A pattern that also matched "2026-08-18" or "v0.11.2"
# would report drift that does not exist, and a check that cries wolf gets switched off.
ASSERTED_NUMBER = re.compile(r"(?<![\w.\-/])(\d{1,3}(?:[ ,]\d{3})+|\d+)(?![\w.\-/])")


def render_twice(render, record) -> tuple:
    """(identical, first, second). The core idempotence property, stated as a function.

    A renderer that reads a clock, a filesystem, or an unordered set will fail this, which is the
    point: each of those makes a report that cannot be regenerated from its record.
    """
    a = render(record)
    b = render(record)
    return a == b, a, b


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def numbers_in(text: str) -> list:
    """Every integer a rendered report asserts, in order, normalised."""
    return [int(m.group(1).replace(",", "").replace(" ", ""))
            for m in ASSERTED_NUMBER.finditer(text)]


def unsupported_numbers(text: str, record: dict, *, allow=()) -> list:
    """Numbers in the report that no value in the record can account for.

    Not a proof of correctness: a number can coincide with an unrelated field. It is a cheap smell
    detector for the specific failure that motivated the issue, a count computed at render time that
    exists nowhere in the record. `allow` covers legitimate literals such as a cap or a version
    fragment that a report prints as prose.
    """
    supported = set(_flatten_numbers(record)) | set(allow)
    return [n for n in numbers_in(text) if n not in supported]


def _flatten_numbers(obj, depth: int = 0):
    """Every integer reachable in the record, including list lengths.

    Lengths count as supported because "3 findings" is a legitimate projection of a three-item list;
    that is aggregation at presentation, which is exactly what this module argues for.
    """
    if depth > 12:
        return
    if isinstance(obj, bool):
        return
    if isinstance(obj, int):
        yield obj
    elif isinstance(obj, float):
        if obj.is_integer():
            yield int(obj)
    elif isinstance(obj, dict):
        yield len(obj)
        for v in obj.values():
            yield from _flatten_numbers(v, depth + 1)
    elif isinstance(obj, (list, tuple, set)):
        yield len(obj)
        for v in obj:
            yield from _flatten_numbers(v, depth + 1)
    elif isinstance(obj, str):
        for m in ASSERTED_NUMBER.finditer(obj):
            yield int(m.group(1).replace(",", "").replace(" ", ""))
