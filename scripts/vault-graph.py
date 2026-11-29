#!/usr/bin/env python3
# @capability:  vault-graph
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/vault-graph.py
# @prompt:      (none)
# @adapters:    cli, ci
# @portability: L1a-generic
# @forbidden:   never writes vault notes; proposes surface forms, never applies them
# @audit:       none
# @status:      active
# @doc:         wiki/content/reference/index.md
"""vault-graph.py -- read the note link graph, and derive relatedness from it.

A linked-note vault is already a hand-built semantic network. Every wikilink is a person asserting
two things belong together, and the display text of a piped link is the surface form they actually
reached for in context. This engine reads that structure. It does not invent it, and it never
writes a note.

LAYER BOUNDARY, which is the load-bearing constraint. Measured on the vault this was built for, the
graph covers 68 percent of a curated entity register and 3.7 percent of the authoritative
identifier list. So the graph is authoritative for RELATEDNESS, useful for SURFACE FORMS, and must
never be consulted about whether an identifier EXISTS. Nothing this engine emits asserts
nonexistence; the artifact schema has no field capable of saying it. A shape may find candidates, a
graph may find candidates, only an index may confirm them.

REFUSAL IS A RESULT. `unlinked`, `insufficient` and `none` are three different answers and the
engine keeps them apart. On the reference vault 47 percent of notes have no resolved link and a
third of scorable hub pairs share no inbound neighbour; a design that returned 0.0 for all three
would be reporting confident ignorance.

UNPROVEN IS NOT PASSING. Declare canary pairs and every build re-checks them. A build where every
canary comes back `insufficient` FAILS, because a measure that cannot fire is indistinguishable
from a measure finding nothing.

EXIT: 0 clean, 1 findings or refused overwrite, 2 NOT CONFIGURED, 3 UNREACHABLE.
"""
import argparse
import collections
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _graph as G                                                           # noqa: E402
import _coverage as COV                                                      # noqa: E402
import _provenance as PROV                                                   # noqa: E402

try:
    import _substrate as SUB
except Exception:                                                            # pragma: no cover
    SUB = None
try:
    import _env
except Exception:                                                            # pragma: no cover
    _env = None

SKIP_DIRS = {".git", ".obsidian", ".trash", "node_modules", "__pycache__", ".claude", ".venv"}
CACHE_VERSION = 2

# Matches the weekday maintenance cadence: past this an artifact is reported stale on
# every query. Chosen so a normal week of vault edits never trips it and a forgotten
# rebuild always does.
MAX_AGE_DAYS = 7   # 1 cached a config-derived provenance verdict; see build_cards


def _load_yaml_or_json(path):
    text = open(path, encoding="utf-8").read()
    try:
        return json.loads(text)
    except Exception:
        import yaml
        return yaml.safe_load(text)


def note_paths(vault, include=(), skip_dirs=SKIP_DIRS):
    roots = [os.path.join(vault, i) for i in include] if include else [vault]
    out = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".")]
            for fn in files:
                if fn.endswith(".md"):
                    out.append(os.path.join(dirpath, fn))
    return sorted(set(out))


def _alias_list(value):
    """Frontmatter `aliases` is a list by convention and a bare string in practice. Accept both.

    Returns [] for anything else rather than guessing: a mapping or a number under this key is a
    frontmatter defect for the linter to report, not something to coerce into a surface form.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(a).strip() for a in value if a is not None and str(a).strip()]
    return []


def signature(path, trust_metadata: bool):
    """Cache key. Metadata where it can be trusted, content hash where it cannot.

    The probe decides, not this file: on a synced mount a size and mtime can both be inventions of
    a placeholder, and a cache keyed on them serves stale cards forever without ever erroring.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    if trust_metadata:
        return f"{int(st.st_mtime)}:{st.st_size}"
    if SUB:
        return SUB.content_signature(path, st)
    return f"{int(st.st_mtime)}:{st.st_size}"


def build_cards(vault, paths, cache_path, *, refresh=False, trust_metadata=True,
                ledger=None):
    cache = {}
    if not refresh and cache_path and os.path.isfile(cache_path):
        try:
            blob = json.load(open(cache_path, encoding="utf-8"))
            if blob.get("version") == CACHE_VERSION:
                cache = blob.get("cards") or {}
        except Exception:
            cache = {}

    cards, fresh, reused = {}, 0, 0
    for p in paths:
        rel = os.path.relpath(p, vault).replace("\\", "/")
        sig = signature(p, trust_metadata)
        if sig is None:
            if ledger:
                ledger.skipped(COV.DECLINED, "unreadable (stat failed)", name=rel)
            continue
        hit = cache.get(rel)
        if hit and hit.get("sig") == sig:
            cards[rel] = hit
            reused += 1
            if ledger:
                ledger.examined()
            continue
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            if ledger:
                ledger.skipped(COV.DECLINED, "unreadable (open failed)", name=rel)
            continue
        fm, links = G.parse_note(text)
        stem = os.path.splitext(os.path.basename(p))[0]
        cards[rel] = {
            "sig": sig, "stem": stem,
            "title": str(fm.get("title") or "") or None,
            "aliases": _alias_list(fm.get("aliases")),
            "note_type": str(fm.get("note_type") or "") or None,
            # The raw frontmatter value, NOT a provenance verdict. Provenance is a function of
            # CONFIG (--tool-source, --tool-dir), and caching a config-derived fact against a
            # content signature makes it impossible to invalidate: changing the config left 1563
            # notes in tool directories still classified human, and the build looked perfect.
            "source": str(fm.get("source") or "") or None,
            "links": links,
        }
        fresh += 1
        if ledger:
            ledger.examined()

    if cache_path:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        tmp = cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": CACHE_VERSION, "cards": cards}, fh)
        os.replace(tmp, cache_path)
    return cards, {"fresh": fresh, "reused": reused}


def build_graph(cards, *, link_ledger=None, scoped=False,
                tool_sources=(), tool_dirs=()):
    """Resolve links to notes and assemble the graph.

    Resolution order is stem then alias, matching how the vault itself behaves. A target resolving
    to nothing is NOT an edge and is recorded as a NIL target instead: a link to a note nobody has
    written yet is a legitimate authoring state, and inventing an edge for it would put a fiction
    into the weights.
    """
    stem2, alias2 = {}, {}
    for nid, c in cards.items():
        stem2.setdefault(G.normalise(c["stem"]), nid)
    for nid, c in cards.items():
        for form, kind in G.surface_forms(
                {"title": c.get("title"), "aliases": c.get("aliases")}, c["stem"]):
            if kind != "stem":
                alias2.setdefault(G.normalise(form), nid)

    nodes, surfaces = {}, {}
    prov_of = {}
    for nid, c in cards.items():
        # Applied HERE, from config, on every run. Never cached: see the note in build_cards.
        prov_of[nid] = G.edge_provenance({"source": c.get("source")}, nid,
                                         tool_sources, tool_dirs)
        nodes[nid] = {"title": c.get("title"), "aliases": c.get("aliases") or [],
                      "note_type": c.get("note_type"), "prov": prov_of[nid]}
        for form, kind in G.surface_forms(
                {"title": c.get("title"), "aliases": c.get("aliases")}, c["stem"]):
            surfaces.setdefault(G.normalise(form), {"target": nid, "kind": kind})

    edges = {}
    nil = {}
    anchors = collections.defaultdict(collections.Counter)
    for nid, c in cards.items():
        prov = prov_of[nid]
        for target, display in c["links"]:
            if link_ledger:
                link_ledger.add_scope(1)
            key = G.normalise(target)
            dst = stem2.get(key) or alias2.get(key)
            if dst is None:
                rec = nil.setdefault(target, {"count": 0, "sources": [], "forms": []})
                rec["count"] += 1
                # Kept because it is evidence of a name for something nobody has written yet. On
                # the reference vault 187 display forms sit on links that resolve to no note, and
                # dropping them silently is how a collection stops being able to tell you it grew.
                if display and display not in rec["forms"] and len(rec["forms"]) < 5:
                    rec["forms"].append(display)
                if len(rec["sources"]) < 5 and nid not in rec["sources"]:
                    rec["sources"].append(nid)
                if link_ledger:
                    # The typing is load-bearing and the two cases are not the same finding. On a
                    # FULL build an unresolvable target is a genuine gap: the note does not exist,
                    # which is DECLINED and actionable by writing it or fixing the link. On a
                    # SCOPED build (`--include`) the overwhelming majority simply point outside the
                    # folder chosen, which is a LIMIT: raise the scope and the work happens. Typing
                    # those as DECLINED reported 786 out-of-scope links as if they were broken.
                    if scoped:
                        link_ledger.skipped(COV.LIMIT,
                                            "target outside the --include scope of this build",
                                            name=target)
                    else:
                        link_ledger.skipped(COV.DECLINED, "link target resolves to no note",
                                            name=target)
                continue
            if dst == nid:
                if link_ledger:
                    # A note linking to itself was never a candidate for an EDGE. Counting it as a
                    # gap would inflate the very denominator this ledger exists to keep honest.
                    link_ledger.skipped(COV.NOT_A_CANDIDATE, "self-link", name=nid)
                continue
            e = edges.setdefault((nid, dst), {"n": 0, "prov": prov})
            e["n"] += 1
            if e["prov"] != prov:
                e["prov"] = G.MIXED
            if display:
                anchors[dst][display] += 1
            if link_ledger:
                link_ledger.examined()

    # Anchor text: the surface form a person reached for in context. Recorded as a CANDIDATE only,
    # never merged into `surfaces` as though the note had declared it.
    anchor_out = {}
    for dst, forms in anchors.items():
        for form, n in forms.items():
            key = G.normalise(form)
            if key in surfaces:
                continue
            rec = anchor_out.setdefault(key, {"form": form, "kind": "anchor", "targets": {},
                                              "n": 0, "ambiguous": False, "accepted": False})
            # Counts are kept PER TARGET. Collapsing them onto whichever target happened to be seen
            # first attributed the form to one note and summed the other notes' counts into it, so
            # an ambiguous form read as a strong unambiguous one. Measured on the reference vault:
            # one document-part name points at three different notes, and two navigation forms
            # ("next" and "prev" chrome in dated notes) point at ten and nine.
            rec["targets"][dst] = rec["targets"].get(dst, 0) + n
            rec["n"] += n
            rec["ambiguous"] = len(rec["targets"]) > 1
    return G.Graph(nodes, edges, surfaces, nil), anchor_out


def run_canaries(graph, spec, *, k_min, related_at):
    """Re-check declared pairs every build. A measure never seen to fire is not known to work."""
    results = {"related": [], "unrelated": [], "failures": [], "declared": 0}
    if not spec:
        return results
    for pair in spec.get("related_pairs") or []:
        a, b = pair.get("a"), pair.get("b")
        results["declared"] += 1
        # A canary naming a note that no longer exists is a DANGLING REFERENCE, not a measure
        # failure, and the two need different repairs: update the canary versus investigate the
        # graph. Without this the vault's own rename traffic silently turns every canary into an
        # `unlinked` verdict, which reads as the measure having broken.
        missing = [n for n in (a, b) if n not in graph.nodes]
        if missing:
            results["failures"].append(
                "canary names a note that is not in the graph, so it proves nothing: "
                + ", ".join(missing) + " (renamed or deleted? update the canary)")
            results["related"].append({"a": a, "b": b, "score": None, "verdict": "dangling",
                                       "expect_at_least": pair.get("at_least")})
            continue
        r = graph.relatedness(a, b, k_min=k_min, related_at=related_at)
        row = {"a": a, "b": b, "score": r["score"], "verdict": r["verdict"],
               "expect_at_least": pair.get("at_least")}
        results["related"].append(row)
        if r["verdict"] in ("unlinked", "insufficient"):
            results["failures"].append(
                f"declared-related pair returned {r['verdict']}: {a} <-> {b}")
        elif pair.get("at_least") is not None and (r["score"] or 0) < float(pair["at_least"]):
            results["failures"].append(
                f"declared-related pair scored {r['score']} below {pair['at_least']}: {a} <-> {b}")
    for pair in spec.get("unrelated_pairs") or []:
        a, b = pair.get("a"), pair.get("b")
        results["declared"] += 1
        missing = [n for n in (a, b) if n not in graph.nodes]
        if missing:
            results["failures"].append(
                "canary names a note that is not in the graph, so it proves nothing: "
                + ", ".join(missing) + " (renamed or deleted? update the canary)")
            continue
        r = graph.relatedness(a, b, k_min=k_min, related_at=related_at)
        results["unrelated"].append({"a": a, "b": b, "score": r["score"],
                                     "verdict": r["verdict"]})
        if r["verdict"] == "related":
            results["failures"].append(f"declared-unrelated pair scored related: {a} <-> {b}")
    # The detector-that-cannot-fire case, stated separately because it is the one a green run hides.
    scored = [r for r in results["related"]
              if r["verdict"] not in ("unlinked", "insufficient", "dangling")]
    # Only pairs that actually name existing notes are evidence about the MEASURE. A canary whose
    # notes have been renamed away says nothing about whether relatedness works, and concluding
    # "the measure is dead" from it would send the reader to investigate the wrong thing.
    usable = results["declared"] - sum(1 for r in results["related"]
                                       if r["verdict"] == "dangling")
    if usable and not scored:
        results["failures"].append(
            "every declared canary came back unlinked or insufficient: the measure is not known "
            "to fire at all, which a clean run would otherwise look exactly like")
    return results


def cmd_build(args) -> int:
    vault = args.vault
    if not vault or not os.path.isdir(vault):
        print("vault-graph: NOT CONFIGURED -- no vault root (pass --vault or set VAULT_ROOT)",
              file=sys.stderr)
        return 2

    probe = SUB.probe(vault) if SUB else {"metadata_reliable": True, "note": "probe unavailable"}
    trust = bool(probe.get("metadata_reliable", True))

    canary = None
    if args.canary:
        if not os.path.isfile(args.canary):
            print(f"vault-graph: UNREACHABLE -- canary file not found: {args.canary}",
                  file=sys.stderr)
            return 3
        canary = _load_yaml_or_json(args.canary)

    prov = PROV.build(
        "vault-graph", engine_file=os.path.abspath(__file__),
        config_file=args.canary if args.canary else None,
        inputs=[vault],
        flags={"include": sorted(args.include or []), "k_min": args.k_min,
               "related_at": args.related_at, "human_only": bool(args.human_only)})

    out_path = args.out or os.path.join(vault, ".claude", "cache", "vault-graph", "graph.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    PROV.guard(out_path, prov, force=args.force, force_flag="--force", alt_hint="--out")

    t0 = time.time()
    card_ledger = COV.Ledger("cards")
    link_ledger = COV.Ledger("links")

    paths = note_paths(vault, args.include or ())
    card_ledger.set_scope(len(paths))
    cache_path = args.cache or os.path.join(os.path.dirname(out_path), "cards.json")
    cards, cache_stats = build_cards(
        vault, paths, cache_path, refresh=args.refresh, trust_metadata=trust,
        ledger=card_ledger)

    graph, anchors = build_graph(cards, link_ledger=link_ledger,
                                 scoped=bool(args.include),
                                 tool_sources=args.tool_source or (),
                                 tool_dirs=args.tool_dir or ())
    card_ledger.assert_balanced()
    link_ledger.assert_balanced()

    can = run_canaries(graph, canary, k_min=args.k_min, related_at=args.related_at)
    stats = graph.stats()

    artifact = {
        "provenance": prov,
        "built": time.strftime("%Y-%m-%dT%H:%M"),
        "substrate": {"metadata_reliable": trust, "note": probe.get("note")},
        "stats": stats,
        "nodes": graph.nodes,
        "edges": [[s, d, e] for (s, d), e in sorted(graph.edges.items())],
        "surfaces": graph.surfaces,
        "anchor_candidates": anchors,
        "nil_targets": graph.nil_targets,
        "coverage": COV.compose(card_ledger, link_ledger),
        "canary": can,
    }
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(artifact, fh, indent=1, sort_keys=True)
    os.replace(tmp, out_path)

    # Both numbers name their population. `occurrences` counts only the links that RESOLVED, so
    # printing it as "from N occurrences" understated the denominator by the very links the ledger
    # exists to account for. A count whose population is ambiguous is the defect this line had.
    print(f"vault-graph build: {stats['nodes']} nodes, {stats['edges']} unique edges from "
          f"{stats['occurrences']} resolved link occurrences "
          f"(of {link_ledger.scope} found)")
    print(f"  cards: {cache_stats['fresh']} parsed, {cache_stats['reused']} from cache; "
          f"metadata_reliable={trust}")
    print(f"  {card_ledger.render_line()}")
    print(f"  {link_ledger.render_line()}")
    print(f"  in-degree: median {stats['median_in_degree']}, mean {stats['mean_in_degree']}; "
          f"{stats['nodes_with_inbound']} nodes have inbound links")
    print(f"  surfaces declared: {stats['surfaces']}; anchor-text candidates not yet declared: "
          f"{len(anchors)}")
    if args.include:
        print(f"  unresolved targets: {stats['nil_targets']} distinct, counted as a LIMIT of this")
        print("     scoped build, not as broken links: most simply point outside --include.")
    else:
        print(f"  unresolved link targets: {stats['nil_targets']} distinct "
              f"(these are NOT edges and never enter the weights)")
    print(f"  edge provenance: {stats['edge_provenance']}")
    print(f"  artifact: {out_path}  [{prov['fingerprint']}]  {time.time() - t0:.1f}s")

    if not canary:
        print("  CANARY: none declared, so the measure is UNPROVEN. A build that computes nothing")
        print("          and a build whose measure is broken look identical from here.")
    else:
        print(f"  canary: {can['declared']} declared, {len(can['failures'])} failing")
        for f in can["failures"]:
            print(f"    FAIL {f}")
    return 1 if can["failures"] else 0


def _load_artifact(args):
    path = args.artifact or os.path.join(args.vault or "", ".claude", "cache", "vault-graph",
                                         "graph.json")
    if not os.path.isfile(path):
        print(f"vault-graph: NOT CONFIGURED -- no artifact at {path}; run `build` first",
              file=sys.stderr)
        return None, None
    blob = json.load(open(path, encoding="utf-8"))
    edges = {(s, d): e for s, d, e in blob["edges"]}
    graph = G.Graph(blob["nodes"], edges, blob.get("surfaces") or {},
                    blob.get("nil_targets") or {})
    blob["_age_days"] = artifact_age_days(blob)
    blob["_stale"] = (blob["_age_days"] is not None
                      and blob["_age_days"] > getattr(args, "max_age", MAX_AGE_DAYS))
    return graph, blob


def artifact_age_days(blob):
    """Whole days since the artifact was built, or None when it cannot be established."""
    built = blob.get("built")
    if not built:
        return None
    try:
        then = time.mktime(time.strptime(built[:16], "%Y-%m-%dT%H:%M"))
    except (ValueError, OverflowError):
        return None
    return max(0, int((time.time() - then) / 86400))


def staleness_line(blob, max_age):
    """Lines describing the artifact's age. Emitted on EVERY query.

    A derived artifact rots silently while its source moves on, and the failure is quiet: the
    numbers keep looking exactly as authoritative as they did on the day they were true.

    Deliberately a warning rather than a refusal. A week-old relatedness score is degraded evidence,
    not wrong evidence, and an engine that refused to answer would simply be routed around. What
    must not happen is a number being quoted with no indication of how old it is.
    """
    age = blob.get("_age_days")
    fp = blob["provenance"]["fingerprint"]
    if age is None:
        return [f"  artifact [{fp}] built {blob.get('built', 'unknown')}, age UNKNOWN"]
    if age > max_age:
        return [f"  STALE: artifact [{fp}] is {age} days old, limit {max_age}. The vault has moved",
                "  on since it was built. Rebuild with `build` before trusting any number here."]
    return [f"  artifact [{fp}] built {blob['built']}, {age}d old"]


def cmd_related(args) -> int:
    graph, blob = _load_artifact(args)
    if graph is None:
        return 2
    prov = [G.HUMAN, G.MIXED] if args.human_only else None
    r = graph.relatedness(args.a, args.b, k_min=args.k_min, prov=prov,
                          related_at=args.related_at)
    if args.json:
        print(json.dumps(dict(r, fingerprint=blob["provenance"]["fingerprint"]), indent=2))
    else:
        s = "n/a" if r["score"] is None else f"{r['score']:.2f}"
        print(f"  {r['verdict']:<13} score={s}  support={r['support']}")
        if r["verdict"] == "unlinked":
            print("  One side has no inbound links. This is NO EVIDENCE EITHER WAY, not a low "
                  "score.")
        elif r["verdict"] == "insufficient":
            print(f"  Support below k_min={args.k_min}. Not enough to say, which is different "
                  f"from unrelated.")
        elif r["verdict"] == "none":
            print("  Adequate support and no shared inbound neighbour: a real 'no known relation'.")
        for line in staleness_line(blob, args.max_age):
            print(line)
    return 0


def cmd_neighbors(args) -> int:
    graph, blob = _load_artifact(args)
    if graph is None:
        return 2
    prov = [G.HUMAN, G.MIXED] if args.human_only else None
    rows = graph.neighbors(args.node, limit=args.limit, k_min=args.k_min, prov=prov)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print(f"  no scorable neighbours for {args.node}")
        print("  This is a refusal, not an assertion that the note is unrelated to everything.")
        return 0
    for r in rows:
        print(f"  {r['score']:.2f}  {r['verdict']:<8} cocit={r['cocitation']:>6}  {r['b']}")
    return 0


def cmd_stats(args) -> int:
    graph, blob = _load_artifact(args)
    if graph is None:
        return 2
    print(json.dumps({"stats": blob["stats"], "coverage": blob.get("coverage"),
                      "canary": blob.get("canary"), "built": blob["built"],
                      "fingerprint": blob["provenance"]["fingerprint"]}, indent=2))
    return 0


def cmd_surfaces(args) -> int:
    """Anchor-text candidates. PROPOSAL only: this engine never writes a note.

    Split three ways, because they need different human decisions:

      proposable   one form, one target, seen enough times to be a name rather than a one-off
      ambiguous    one form used for SEVERAL targets. Never propose these as aliases: an alias is a
                   claim that a name identifies ONE note, and the measured examples include
                   navigation chrome pointing at ten different notes.
      thin         seen once. A single use is as likely to be a turn of phrase as a name.
    """
    graph, blob = _load_artifact(args)
    if graph is None:
        return 2
    cands = blob.get("anchor_candidates") or {}
    amb = [r for r in cands.values() if r.get("ambiguous")]
    rest = [r for r in cands.values() if not r.get("ambiguous")]
    thin = [r for r in rest if r["n"] < args.min_count]
    good = sorted([r for r in rest if r["n"] >= args.min_count],
                  key=lambda r: (-r["n"], r["form"]))

    if args.json:
        print(json.dumps({"proposable": good[:args.limit], "ambiguous": amb,
                          "thin_count": len(thin), "min_count": args.min_count,
                          "fingerprint": blob["provenance"]["fingerprint"]}, indent=2))
        return 0

    print(f"  {len(cands)} surface forms appear as link display text and are declared nowhere.")
    print("  These are PROPOSALS. This engine writes no note and no frontmatter.")
    print(f"  {len(good)} proposable (seen >= {args.min_count}x, one target), "
          f"{len(amb)} ambiguous, {len(thin)} seen once.")
    print()
    for r in good[:args.limit]:
        tgt = next(iter(r["targets"]))
        print(f"    {r['n']:>3}x  {r['form'][:42]:<44} -> {tgt[:58]}")
    if amb:
        print()
        print("  AMBIGUOUS, not proposable: one form, several targets. An alias claims a name")
        print("  identifies ONE note, so these need a human decision or a rename, not acceptance.")
        for r in sorted(amb, key=lambda r: -len(r["targets"]))[:args.limit]:
            print(f"    {len(r['targets'])} targets  {r['form'][:38]:<40} "
                  f"e.g. {next(iter(r['targets']))[:44]}")
    nil_with_forms = {k: v for k, v in (blob.get("nil_targets") or {}).items() if v.get("forms")}
    if nil_with_forms:
        print()
        print(f"  {len(nil_with_forms)} link targets resolve to NO note but carry display text.")
        print("  These name something nobody has written yet, which is a finding rather than a gap")
        print("  in this engine: they belong to whoever fixes links, not to the alias list.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Read the note link graph and derive relatedness.")
    ap.add_argument("--vault", default=(os.environ.get("VAULT_ROOT") or os.getcwd()))
    ap.add_argument("--artifact", help="Path to a built graph.json (default: under the vault).")
    ap.add_argument("--k_min", type=int, default=G.K_MIN,
                    help="Support floor for a scorable verdict.")
    ap.add_argument("--related-at", dest="related_at", type=float, default=0.35)
    ap.add_argument("--human-only", action="store_true",
                    help="Weight from human-authored edges only (breaks the tool feedback loop).")
    ap.add_argument("--max-age", dest="max_age", type=int, default=MAX_AGE_DAYS,
                    help="Days before a built artifact is reported stale on every query.")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd")

    b = sub.add_parser("build", help="Build the artifact.")
    b.add_argument("--include", action="append", help="Limit to a folder. Repeatable.")
    b.add_argument("--out", help="Artifact path.")
    b.add_argument("--cache", help="Card cache path.")
    b.add_argument("--canary", help="YAML/JSON of declared related/unrelated pairs.")
    b.add_argument("--refresh", action="store_true", help="Ignore the card cache.")
    b.add_argument("--force", action="store_true", help="Replace an artifact from another run.")
    b.add_argument("--tool-source", action="append",
                   help="A frontmatter `source:` value marking tool-written notes. Repeatable.")
    b.add_argument("--tool-dir", action="append",
                   help="A vault-relative dir holding tool-written notes. Repeatable.")

    r = sub.add_parser("related", help="Score one pair.")
    r.add_argument("a")
    r.add_argument("b")

    n = sub.add_parser("neighbors", help="Best-scoring related notes.")
    n.add_argument("node")
    n.add_argument("--limit", type=int, default=10)

    sub.add_parser("stats", help="Artifact stats, coverage and canary results.")

    s = sub.add_parser("surfaces", help="Anchor-text surface-form proposals.")
    s.add_argument("--limit", type=int, default=40)
    s.add_argument("--min-count", dest="min_count", type=int, default=2,
                   help="Occurrences before a form is proposable (default 2).")

    args = ap.parse_args()
    if not args.cmd:
        ap.print_help()
        return 2
    return {"build": cmd_build, "related": cmd_related, "neighbors": cmd_neighbors,
            "stats": cmd_stats, "surfaces": cmd_surfaces}[args.cmd](args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(3)
