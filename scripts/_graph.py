"""The note link graph, and relatedness derived from it.

A linked-note vault is already a hand-built semantic network: every wikilink is a human assertion
that two things belong together, and the display text of a piped link is the surface form a person
actually reached for in context. Nothing here invents that structure, it only reads it.

WHAT THIS IS NOT. It is not an identity authority and must never become one. Measured on the
deployment this was built for: the vault covers 68 percent of a curated entity register and 3.7
percent of the authoritative identifier list. A consumer reading "no node for this identifier" as
"no such identifier" would be wrong 96 percent of the time, so nothing here emits a claim of
NONEXISTENCE. Only presence. The graph proposes candidates; an index confirms them.

THE MEASURE is Milne and Witten 2008, the Wikipedia Link-based Measure, over in-link sets:

    dist(a,b) = (log|larger| - log|A and B|) / (log N - log|smaller|),   sim = 1 - dist

Chosen over embedding similarity (nondeterministic, model-dependent, and the content it would be
run on does not leave local infrastructure), over SimRank and iterative path measures (superlinear,
hub-amplifying, and unverifiable by hand when they disagree), and over raw Jaccard on out-links,
which is the naive measure hub bias destroys.

REFUSAL IS A FIRST-CLASS RESULT, and this is the part that matters most. On the measured vault 47
percent of notes have no resolved link at all, and 32 of 91 scorable hub pairs share no inbound
neighbour. Those are three DIFFERENT states and collapsing them into a low number is precisely the
silent-zero failure this estate keeps being bitten by:

    unlinked       one side has no inbound links. No evidence either way.
    insufficient   both linked, but support below k_min. Not enough to say.
    none           adequate support AND zero overlap. A real "no known relation", which is an
                   ANSWER, and a different one from the two above.

`relatedness()` therefore returns a verdict alongside the score, and a consumer that reads only the
number reintroduces the failure.
"""
import collections
import math
import os
import re

WIKILINK = re.compile(r"\[\[([^\]\[|#^]+)(?:[#^][^\]\[|]*)?(?:\|([^\]\[]*))?\]\]")
MDLINK = re.compile(r"\[[^\]]*\]\(([^)]+\.md)\)")
FRONTMATTER = re.compile(r"^---\r?\n(.*?)\r?\n---", re.S)

# Support floor for a scorable verdict. 3 rather than 2, measured: on the reference vault the
# median in-degree is 5, and a floor of 3 keeps 67 percent of linked notes scorable while 2 would
# buy 17 more percentage points on the evidence of two shared inbound links. It also matches the
# rule of three `_candidates.NilLog` already uses.
K_MIN = 3

# Notes excluded as evidence CONTEXTS in co-citation, while remaining queryable as targets. A map
# of content that links to two hundred things says almost nothing by co-citing two of them, and a
# spine note is a hub by construction. Measured: on the reference vault every structurally
# identified note carried one of these values, and folder was NOT a reliable proxy in either
# direction, so this keys on the field.
STRUCTURAL_TYPES = {"moc", "spine", "index"}

HUMAN, TOOL, MIXED = "human", "tool", "mixed"


def normalise(form: str) -> str:
    """Surface forms compare case-insensitively on collapsed whitespace, nothing more.

    Deliberately not aggressive. Stripping punctuation or stemming here would merge forms that name
    different things, and this feeds a candidate generator whose whole value is that it does not
    invent candidates.
    """
    return re.sub(r"\s+", " ", (form or "").strip()).lower()


def parse_note(text: str):
    """(frontmatter_dict, [(target, display)]) for one note's raw text."""
    fm = {}
    m = FRONTMATTER.match(text or "")
    if m:
        try:
            import yaml
            fm = yaml.safe_load(m.group(1)) or {}
            if not isinstance(fm, dict):
                fm = {}
        except Exception:
            fm = {}
    links = []
    for mm in WIKILINK.finditer(text or ""):
        links.append((mm.group(1).strip(), (mm.group(2) or "").strip()))
    for mm in MDLINK.finditer(text or ""):
        links.append((os.path.splitext(os.path.basename(mm.group(1)))[0], ""))
    return fm, links


def surface_forms(fm: dict, stem: str):
    """[(form, kind)] declared BY the note about itself: its stem, title and aliases."""
    out = [(stem, "stem")]
    title = fm.get("title")
    if title:
        out.append((str(title), "title"))
    aliases = fm.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [aliases]
    for a in aliases:
        if a:
            out.append((str(a), "alias"))
    return out


def edge_provenance(fm: dict, relpath: str, tool_sources=(), tool_dirs=()) -> str:
    """Who authored the links in this note: human, tool, or mixed.

    Exists to break a feedback loop. Tools write notes, those notes carry links, links become edges,
    edges become weights, and weights feed the tools that write notes. Left closed, a tool's guess
    about relatedness becomes tomorrow's evidence for the same guess.

    Deliberately conservative: only POSITIVELY identified tool provenance is excluded, so
    misclassification shrinks the tool set rather than silently discarding human evidence. The
    caller reports the three counts, which is what makes the classifier's error visible.
    """
    src = str(fm.get("source") or "").strip().lower()
    if src and src in {str(s).lower() for s in tool_sources}:
        return MIXED if fm.get("edited_by_operator") else TOOL
    rel = relpath.replace("\\", "/")
    for d in tool_dirs:
        d = str(d).replace("\\", "/").strip("/")
        if d and (rel == d or rel.startswith(d + "/")):
            return TOOL
    return HUMAN


class Graph:
    """Resolved link graph plus the surface-form index, with relatedness over in-link sets."""

    def __init__(self, nodes: dict, edges: dict, surfaces: dict, nil_targets: dict):
        self.nodes = nodes                    # id -> {title, aliases, note_type, prov, ...}
        self.edges = edges                    # (src, dst) -> {"n": occurrences, "prov": ...}
        self.surfaces = surfaces              # normalised form -> {target, kind}
        self.nil_targets = nil_targets        # unresolved link target -> {count, sources}
        self._in = collections.defaultdict(set)
        self._out = collections.defaultdict(set)
        for (s, d) in edges:
            self._out[s].add(d)
            self._in[d].add(s)

    # -- basic accessors ---------------------------------------------------
    def in_links(self, node, prov=None):
        if prov is None:
            return self._in.get(node, set())
        return {s for s in self._in.get(node, set())
                if self.edges.get((s, node), {}).get("prov") in prov}

    def out_links(self, node):
        return self._out.get(node, set())

    def in_degree(self, node):
        return len(self._in.get(node, ()))

    def structural(self, node) -> bool:
        return str((self.nodes.get(node) or {}).get("note_type") or "").lower() in STRUCTURAL_TYPES

    # -- the measure -------------------------------------------------------
    def relatedness(self, a, b, *, k_min=K_MIN, prov=None, related_at=0.35, weak_at=0.05) -> dict:
        """Milne-Witten similarity with an explicit verdict.

        The verdict is not a presentation detail. `unlinked`, `insufficient` and `none` are three
        different states and a consumer folding them into a low score has reintroduced the exact
        failure this returns a verdict to prevent.
        """
        if a == b:
            return {"a": a, "b": b, "score": 1.0, "verdict": "same",
                    "support": {"in_a": self.in_degree(a), "in_b": self.in_degree(b),
                                "overlap": self.in_degree(a)}}
        A, B = self.in_links(a, prov), self.in_links(b, prov)
        support = {"in_a": len(A), "in_b": len(B), "overlap": len(A & B)}
        base = {"a": a, "b": b, "support": support}

        if not A or not B:
            return dict(base, score=None, verdict="unlinked")
        if min(len(A), len(B)) < k_min:
            return dict(base, score=None, verdict="insufficient")
        common = A & B
        if not common:
            # Adequate support and no shared neighbour. This IS an answer.
            return dict(base, score=0.0, verdict="none")

        N = max(len(self.nodes), 2)
        denom = math.log(N) - math.log(min(len(A), len(B)))
        if denom <= 0:
            # The smaller in-set is the whole vault. Nothing can be said comparatively.
            return dict(base, score=None, verdict="insufficient")
        dist = (math.log(max(len(A), len(B))) - math.log(len(common))) / denom
        score = max(0.0, min(1.0, 1.0 - dist))
        verdict = "related" if score >= related_at else ("weak" if score >= weak_at else "none")
        return dict(base, score=round(score, 4), verdict=verdict)

    def cocitation(self, a, b, *, prov=None) -> float:
        """Context-weighted co-citation, the secondary signal.

        A note citing both contributes log(N / its out-degree) rather than 1. Same inverse-frequency
        move vault-correlate already makes on tokens: a note linking to two hundred things is weak
        evidence that any two of them belong together. Structural notes contribute nothing at all,
        because their curation is honoured through the hierarchy channel instead of smuggled in here.
        """
        N = max(len(self.nodes), 2)
        total = 0.0
        for c in self.in_links(a, prov) & self.in_links(b, prov):
            if self.structural(c):
                continue
            outdeg = max(1, len(self._out.get(c, ())))
            total += math.log(N / outdeg)
        return round(total, 4)

    def neighbors(self, node, *, limit=10, k_min=K_MIN, prov=None) -> list:
        """Best-scoring nodes sharing an inbound neighbour. Candidates only, never confirmations."""
        A = self.in_links(node, prov)
        if not A:
            return []
        cand = collections.Counter()
        for c in A:
            if self.structural(c):
                continue
            for other in self._out.get(c, ()):
                if other != node:
                    cand[other] += 1
        out = []
        for other, _ in cand.most_common(limit * 8):
            r = self.relatedness(node, other, k_min=k_min, prov=prov)
            if r["score"]:
                out.append(dict(r, cocitation=self.cocitation(node, other, prov=prov)))
        out.sort(key=lambda r: (r["score"], r["cocitation"]), reverse=True)
        return out[:limit]

    def stats(self) -> dict:
        deg = sorted(((self.in_degree(n), n) for n in self.nodes), reverse=True)
        linked = [d for d, _ in deg if d]
        return {
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "occurrences": sum(e.get("n", 1) for e in self.edges.values()),
            "nodes_with_inbound": len(linked),
            "median_in_degree": linked[len(linked) // 2] if linked else 0,
            "mean_in_degree": round(sum(linked) / len(linked), 2) if linked else 0,
            # Printed on every build so a reader of any downstream report can see whose gravity
            # could be at work. Hub bias is defended against, not assumed away.
            "top_inbound": [{"node": n, "in": d} for d, n in deg[:20] if d],
            "surfaces": len(self.surfaces),
            "nil_targets": len(self.nil_targets),
            "edge_provenance": dict(collections.Counter(
                e.get("prov", HUMAN) for e in self.edges.values())),
        }
