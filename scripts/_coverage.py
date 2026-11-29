"""Coverage ledger: a result with no denominator is not a result.

Four defects in one week turned out to be one defect wearing different clothes. Every engine
reports what it DID. None reports what it was ASKED to do.

  * An attachment stage printed `attachments_parsed: 25`. A cap defaulting to 25 had dropped 183
    further eligible documents, and nothing distinguished that from a collection containing 25.
  * A format an extractor declined was recorded as not-parseable with no count and no name. The
    declined format was the tool's own input format, nested inside itself.
  * A report gave a count as 12 in a summary and listed 4 under the matching heading. Both were
    probably right over different populations, and neither was reconstructible from the record.
  * An audit script written to measure the first defect drew its sample from a pool three quarters
    of which were never candidates, inflating the gap fourfold. The mistake was made inside the
    instrument built to catch the mistake, by someone who knew what they were looking for.

That last one is why this is a module and not a convention. Discipline did not survive contact
with the problem it was aimed at.

THE CENTREPIECE IS THE INVARIANT, not the reporting: scope == examined + skipped. A stage that
cannot account for every item it was given has lost track of something, and losing track is the
whole bug class. `balanced()` is the assertion; `render_line()` is a convenience.

THE THREE KINDS ARE NOT INTERCHANGEABLE. Collapsing them is exactly how a 96 percent coverage rate
reads as 6 percent, and both directions of that error happened here in one day:

  LIMIT          a cap, timeout or budget stopped work that was otherwise eligible.
                 Actionable: raise the limit and the work happens.
  DECLINED       the item was eligible and could not be processed (unsupported format, unreadable,
                 refused by policy). Actionable: teach the engine, or accept the gap knowingly.
  NOT_A_CANDIDATE  the item never entered this stage's population at all (filtered upstream,
                 wrong type, inline attachment). NOT a gap, and counting it as one is the fourfold
                 inflation described above.

See issue #54.
"""
import collections

LIMIT = "limit"
DECLINED = "declined"
NOT_A_CANDIDATE = "not-a-candidate"
KINDS = (LIMIT, DECLINED, NOT_A_CANDIDATE)


class CoverageError(Exception):
    """The ledger does not balance, or a caller used a kind that does not exist."""


class Ledger:
    """Per-stage accounting. One ledger per stage; compose them for a run."""

    def __init__(self, stage: str, scope: int = 0):
        self.stage = stage
        self._scope = int(scope)
        self._examined = 0
        self._skipped = collections.Counter()      # (kind, reason) -> count
        self._named = collections.defaultdict(list)  # (kind, reason) -> item names

    # --- recording ---------------------------------------------------------------

    def set_scope(self, n: int) -> None:
        self._scope = int(n)

    def add_scope(self, n: int = 1) -> None:
        self._scope += int(n)

    def examined(self, n: int = 1) -> None:
        self._examined += int(n)

    def skipped(self, kind: str, reason: str, n: int = 1, name=None) -> None:
        """Record a skip. `reason` is free text; `kind` is not.

        `name` is optional and cheap to pass. The nested-mail defect stayed invisible for months
        because the engine counted declines without ever naming what it declined, so nobody could
        see that the declined format was the engine's own input format.
        """
        if kind not in KINDS:
            raise CoverageError(f"unknown coverage kind {kind!r}; expected one of {KINDS}")
        self._skipped[(kind, reason)] += int(n)
        if name is not None:
            self._named[(kind, reason)].append(str(name))

    # --- reading -----------------------------------------------------------------

    @property
    def scope(self) -> int:
        return self._scope

    @property
    def examined_count(self) -> int:
        return self._examined

    @property
    def skipped_count(self) -> int:
        return sum(self._skipped.values())

    def skipped_by_kind(self) -> dict:
        out = collections.Counter()
        for (kind, _reason), n in self._skipped.items():
            out[kind] += n
        return dict(out)

    def candidates(self) -> int:
        """Items that genuinely entered this stage: scope minus the never-candidates.

        This is the denominator a coverage RATE should use. Using raw scope instead is what turned
        200-of-208 into an apparent 200-of-3392.
        """
        return self._scope - self.skipped_by_kind().get(NOT_A_CANDIDATE, 0)

    def rate(self):
        """examined / candidates, or None when there were no candidates.

        None rather than 1.0 on an empty population, deliberately: "nothing to do" and "did
        everything" are different facts and a rate cannot express the difference.
        """
        c = self.candidates()
        return (self._examined / c) if c else None

    def balanced(self) -> bool:
        return self._scope == self._examined + self.skipped_count

    def assert_balanced(self) -> None:
        if not self.balanced():
            raise CoverageError(
                f"coverage ledger for stage {self.stage!r} does not balance: "
                f"scope {self._scope} != examined {self._examined} + skipped "
                f"{self.skipped_count}. Something entered the stage and was neither processed nor "
                f"accounted for, which is the failure this ledger exists to make visible.")

    # --- output ------------------------------------------------------------------

    def to_dict(self, *, max_names: int = 10) -> dict:
        skips = []
        for (kind, reason), n in sorted(self._skipped.items(), key=lambda kv: -kv[1]):
            entry = {"kind": kind, "reason": reason, "count": n}
            names = self._named.get((kind, reason))
            if names:
                entry["names"] = names[:max_names]
                if len(names) > max_names:
                    entry["names_truncated"] = len(names) - max_names
            skips.append(entry)
        return {
            "stage": self.stage,
            "scope": self._scope,
            "candidates": self.candidates(),
            "examined": self._examined,
            "skipped": self.skipped_count,
            "skipped_detail": skips,
            "rate": self.rate(),
            "balanced": self.balanced(),
        }

    def render_line(self) -> str:
        """One line for a console or a report header. Says the denominator every time."""
        c = self.candidates()
        if not c:
            return f"{self.stage}: nothing to examine ({self._scope} in scope, none a candidate)"
        parts = [f"{self.stage}: {self._examined} of {c} examined"]
        by_kind = self.skipped_by_kind()
        if by_kind.get(LIMIT):
            parts.append(f"{by_kind[LIMIT]} NOT examined because a limit was reached")
        if by_kind.get(DECLINED):
            parts.append(f"{by_kind[DECLINED]} declined")
        if by_kind.get(NOT_A_CANDIDATE):
            parts.append(f"{by_kind[NOT_A_CANDIDATE]} never candidates")
        if not self.balanced():
            parts.append(f"LEDGER DOES NOT BALANCE (scope {self._scope})")
        return ", ".join(parts)


def compose(*ledgers) -> dict:
    """Run-level roll-up. Reports each stage; never merges them into one rate.

    Merging is what hides the finding: on the corpus that motivated this, one channel had thin
    coverage and carried the highest-value content, and a single blended number would have shown
    a comfortable average.
    """
    stages = [l.to_dict() for l in ledgers]
    return {
        "stages": stages,
        "unbalanced": [s["stage"] for s in stages if not s["balanced"]],
    }


def capped(items, limit, *, key=None, ledger=None, reason=None, name_of=None):
    """Take the best `limit` items in RANK order, recording what the cap dropped.

    Issue #58. A capped stage that consumes its budget in arrival order spends it on whatever came
    first: on the run that motivated this, a parse cap of 25 was exhausted on file-read order while
    higher-ranked items went unparsed, and nothing in the output said so. Sorting costs nothing and
    turns the cap from "the first N found" into "the most important N", which is the anytime
    property: truncation at any budget yields the best result achievable within that budget.

    `key` is the sort key, highest first, as `sorted(..., key=key, reverse=True)` would take it.
    Pass None only when the caller has ALREADY ordered the items, and be sure that is true; the
    defect this exists to prevent is precisely believing an unordered sequence is ordered.

    Returns the kept list. Dropped items are recorded on the ledger as a LIMIT skip, named where
    `name_of` can name them, because a cap that does not say what it dropped is the original bug.
    """
    seq = list(items)
    if key is not None:
        seq.sort(key=key, reverse=True)
    if limit is None or limit < 0 or len(seq) <= limit:
        return seq
    kept, dropped = seq[:limit], seq[limit:]
    if ledger is not None:
        why = reason or f"limit {limit} reached"
        for item in dropped:
            ledger.skipped(LIMIT, why, name=(name_of(item) if name_of else None))
    return kept


def defects(*ledgers) -> list:
    """Skips that are DEFECTS rather than statuses, across one or more stage ledgers.

    A LIMIT skip means work that was eligible, was not done, and would be done by raising a number.
    Both large coverage wins in the week this module was written were silent limits: a parse cap
    that stopped at 25 of 208 eligible documents, and a format decline that was the tool's own
    input format nested inside itself.

    Prior art makes the ranking of this unambiguous. In two-stage retrieval, first-stage recall is a
    hard ceiling: reranking cannot recover what was never retrieved. An item stopped by a limit has
    first-stage recall of exactly zero, so no downstream scoring can compensate. A limit is
    therefore not a tuning knob, it is the ceiling itself.

    DECLINED is reported too, at lower severity: it is an actionable gap but one that needs a
    capability rather than a number. NOT_A_CANDIDATE is never a defect, which is the whole reason
    the three kinds are distinct.
    """
    out = []
    for ledger in ledgers:
        for entry in ledger.to_dict()["skipped_detail"]:
            if entry["kind"] == LIMIT:
                out.append({"severity": "defect", "stage": ledger.stage, **entry,
                            "why": "eligible work not done; raising the limit would do it"})
            elif entry["kind"] == DECLINED:
                out.append({"severity": "gap", "stage": ledger.stage, **entry,
                            "why": "eligible work the engine cannot currently do"})
    return sorted(out, key=lambda e: (e["severity"] != "defect", -e["count"]))


def health_line(*ledgers) -> str:
    """The one line a run should print about its own coverage. Defects first, because they are the
    ceiling on everything else the run reports."""
    d = defects(*ledgers)
    hard = [e for e in d if e["severity"] == "defect"]
    soft = [e for e in d if e["severity"] == "gap"]
    if not d:
        return "coverage: no limits hit, nothing declined"
    parts = []
    if hard:
        parts.append(f"DEFECT: {sum(e['count'] for e in hard)} item(s) stopped by a limit "
                     f"({', '.join(sorted({e['reason'] for e in hard}))})")
    if soft:
        parts.append(f"gap: {sum(e['count'] for e in soft)} declined")
    return "coverage: " + "; ".join(parts)
