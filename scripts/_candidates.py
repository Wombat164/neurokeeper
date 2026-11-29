"""Redundant candidate generation, and NIL mentions, for identifier correlation.

Record linkage calls the first stage BLOCKING and the lesson it learned early is the one this
module encodes: **run several blocking rules in parallel, because no single rule covers all true
pairs, and anything blocking excludes is invisible to every later stage.** A confirmation step,
however good, can only rank what generation produced.

Measured on a real collection: a shape covering 927 of 936 known codes still missed a real code that
carried a suffix, and the instinct was to loosen the shape. That is the wrong repair. Loosening a
shape trades a miss for a flood of false candidates, all of which the confirmation step then has to
reject, and it does nothing for the next unanticipated form. The right repair is a SECOND generator
with a different failure mode: expand the known register into literal patterns, so a registered code
is found by identity rather than by resembling a shape.

The other half is the NIL mention. A surface form that looks like an identifier and confirms against
nothing is not merely noise: in entity linking a recurring NIL is how a new entity announces itself.
Discarding them silently means the collection can never tell you it has grown. They are counted and
named here instead.
"""
import collections
import re


def bounded(pattern: str) -> "re.Pattern":
    """Wrap a caller's own pattern in the boundary that identifier text actually needs.

    Exported because the defect it fixes is NOT specific to the literal generator: it belongs to
    `\b`, and so it reaches every regex generator anyone writes. `\b` counts underscore as a word
    character, which makes a code inside `PREFIX_CODE_Annex.docx` boundary-less and therefore
    unfindable. Measured: on five document collections a shape generator written the obvious way,
    with `\b` at both ends, returned zero hits from text where the codes were plainly present.

    A caller writing a shape generator should reach for this rather than re-deriving the edges,
    because the failure is silent. Zero hits reads exactly like a clean corpus.
    """
    return re.compile(rf"(?<![A-Za-z0-9])(?:{pattern})(?![A-Za-z0-9])")


def literal_generator(known, *, boundary: bool = True):
    """A generator built from the register's OWN entries, plus their common suffixed forms.

    Complements a shape generator rather than replacing it. Its failure mode is the opposite one:
    it can only find what is already registered, so it never invents a candidate, and it finds
    registered codes whatever surrounding form they take.
    """
    forms = set()
    for code in known:
        c = str(code).strip()
        if not c:
            continue
        forms.add(re.escape(c))
    if not forms:
        return None
    body = "|".join(sorted(forms, key=len, reverse=True))
    # A registered code may appear suffixed (`CODE-SUFFIX`). The suffix is allowed but not required,
    # which is precisely the case a pure shape missed. It is restricted to upper case and digits:
    # `CODE-Annex` is a code followed by a prose word, and reporting that whole span as the surface
    # form misleads a reader even though confirmation resolves it on the head correctly.
    pattern = rf"(?:{body})(?:-[A-Z0-9]{{1,8}})?"
    # Deliberately NOT `\b`. `\b` counts underscore as a word character, so a registered code sitting
    # inside a snake_case filename (`PREFIX_CODE_Annex_v3.docx`) has no boundary beside it and is
    # invisible to this generator entirely. Measured on a real collection: a document export whose
    # every member filename carried its code in underscore-separated form scored ZERO confirmed
    # identifiers, and filenames are the channel such exports carry codes on most reliably. The
    # boundary that actually matters is alphanumeric, which makes `_`, `-` and `.` all separators.
    edge = rf"(?<![A-Za-z0-9])(?:{pattern})(?![A-Za-z0-9])"
    return re.compile(edge if boundary else pattern)


def find(text: str, generators: dict) -> dict:
    """{generator_name: [surface forms]} over one text. Order-independent and duplicate-free."""
    out = {}
    for name, rx in (generators or {}).items():
        if rx is None:
            continue
        hits = []
        seen = set()
        for m in rx.finditer(text or ""):
            s = m.group(0)
            if s not in seen:
                seen.add(s)
                hits.append(s)
        if hits:
            out[name] = hits
    return out


def split_confirmed(candidates: dict, known) -> tuple:
    """(confirmed, nil) over the union of candidates from every generator.

    `known` is the index. A candidate matching it is CONFIRMED; one that does not is a NIL mention,
    which is reported rather than dropped.
    """
    index = {str(k).strip().upper() for k in known}
    confirmed, nil = {}, {}
    for gen, forms in (candidates or {}).items():
        for form in forms:
            base = form.upper()
            head = base.split("-")[0]
            # A suffixed form confirms on its registered head: CODE-SUFFIX confirms against CODE.
            hit = base if base in index else (head if head in index else None)
            target = confirmed if hit else nil
            target.setdefault(form, {"generators": [], "confirmed_as": hit})
            target[form]["generators"].append(gen)
    return confirmed, nil


class NilLog:
    """Counts NIL mentions across a run, so a recurring one can be seen.

    The threshold is deliberately a caller decision. A NIL seen once is a typo or a foreign
    reference; a NIL seen repeatedly across unrelated documents is a candidate the register does not
    have yet, and that is a finding, not noise.
    """

    def __init__(self):
        self._seen = collections.Counter()
        self._where = collections.defaultdict(set)

    def add(self, form: str, where: str = None):
        self._seen[form] += 1
        if where:
            self._where[form].add(where)

    def recurring(self, min_count: int = 3, min_sources: int = 2) -> list:
        """NILs frequent enough, and spread widely enough, to be worth a human decision.

        Both conditions matter: forty hits inside one document is one author's habit, while three
        hits across three documents is a shared referent nobody registered.
        """
        out = []
        for form, n in self._seen.most_common():
            sources = len(self._where.get(form, ()))
            if n >= min_count and sources >= min_sources:
                out.append({"form": form, "count": n, "sources": sources,
                            "where": sorted(self._where[form])[:5]})
        return out

    def to_dict(self, min_count: int = 3, min_sources: int = 2) -> dict:
        return {"distinct_nil_forms": len(self._seen),
                "total_nil_mentions": sum(self._seen.values()),
                "recurring": self.recurring(min_count, min_sources)}
