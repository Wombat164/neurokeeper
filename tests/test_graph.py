"""The note link graph and link-based relatedness.

Note names here are SYNTHETIC. A fixture headed for a shared repository is content headed for
publication, and an earlier fixture in this suite was refused by the egress gate for using a real
deployment's identifiers because they were what was in front of me.

The property most of these defend is that REFUSAL IS NOT A LOW SCORE. On the vault this was built
for, 47 percent of notes have no resolved link and a third of scorable hub pairs share no inbound
neighbour. Returning 0.0 for all three states would report confident ignorance, which is the
silent-zero class this whole estate keeps being bitten by.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_graph", HERE / "scripts" / "_graph.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


G = _load()


def graph(edges, nodes=None, n_pad=0):
    """Build a Graph from (src, dst) pairs. `n_pad` inflates N, which the measure normalises by."""
    ids = {x for e in edges for x in e} | set(nodes or {})
    node_map = {i: dict((nodes or {}).get(i, {})) for i in ids}
    for k in range(n_pad):
        node_map[f"pad{k}.md"] = {}
    return G.Graph(node_map, {e: {"n": 1, "prov": G.HUMAN} for e in edges}, {}, {})


# --------------------------------------------------------------------------- parsing

def test_parse_note_reads_frontmatter_and_both_link_forms():
    text = "---\ntitle: Alpha\naliases: [A1, A2]\n---\nsee [[Beta]] and [[Gamma|the third]]\n"
    fm, links = G.parse_note(text)
    assert fm["title"] == "Alpha"
    assert ("Beta", "") in links
    assert ("Gamma", "the third") in links


def test_a_heading_or_block_ref_does_not_become_part_of_the_target():
    _, links = G.parse_note("[[Beta#Section]] and [[Delta#Sec|shown]]")
    assert ("Beta", "") in links and ("Delta", "shown") in links


def test_surface_forms_include_stem_title_and_aliases():
    kinds = dict((f, k) for f, k in G.surface_forms({"title": "T", "aliases": ["X"]}, "stem-name"))
    assert kinds == {"stem-name": "stem", "T": "title", "X": "alias"}


def test_normalise_is_case_and_whitespace_only():
    assert G.normalise("  Alpha   Beta ") == "alpha beta"
    # Deliberately NOT stripping punctuation: this feeds a candidate generator whose value is that
    # it does not invent candidates, and merging "A-1" with "A1" would invent one.
    assert G.normalise("A-1") != G.normalise("A1")


# --------------------------------------------------------------------------- refusal states

def test_an_unlinked_pair_returns_unlinked_and_NOT_a_score():
    g = graph([("a.md", "b.md")], nodes={"z.md": {}})
    r = g.relatedness("b.md", "z.md")
    assert r["verdict"] == "unlinked"
    assert r["score"] is None, "a refusal must never be expressible as a low number"


def test_thin_support_returns_insufficient_and_NOT_a_score():
    g = graph([("c1.md", "a.md"), ("c1.md", "b.md")])
    r = g.relatedness("a.md", "b.md", k_min=3)
    assert r["verdict"] == "insufficient"
    assert r["score"] is None
    assert r["support"]["overlap"] == 1, "the support numbers travel with the refusal"


def test_adequate_support_and_zero_overlap_is_none_which_IS_an_answer():
    edges = [(f"x{i}.md", "a.md") for i in range(4)] + [(f"y{i}.md", "b.md") for i in range(4)]
    r = graph(edges).relatedness("a.md", "b.md", k_min=3)
    assert r["verdict"] == "none"
    assert r["score"] == 0.0, "a real no-known-relation is a score, unlike the two refusals"


def test_the_three_negative_states_are_distinguishable_from_each_other():
    """The whole point. A consumer must be able to tell them apart from the verdict alone."""
    thin = graph([("c.md", "a.md"), ("c.md", "b.md")]).relatedness("a.md", "b.md", k_min=3)
    unlinked = graph([("a.md", "b.md")], nodes={"z.md": {}}).relatedness("b.md", "z.md")
    edges = [(f"x{i}.md", "a.md") for i in range(4)] + [(f"y{i}.md", "b.md") for i in range(4)]
    none = graph(edges).relatedness("a.md", "b.md", k_min=3)
    assert len({thin["verdict"], unlinked["verdict"], none["verdict"]}) == 3


# --------------------------------------------------------------------------- the measure

def test_a_fully_shared_neighbourhood_scores_high():
    edges = [(f"c{i}.md", "a.md") for i in range(5)] + [(f"c{i}.md", "b.md") for i in range(5)]
    r = graph(edges, n_pad=200).relatedness("a.md", "b.md", k_min=3)
    assert r["verdict"] == "related" and r["score"] > 0.8


def test_partial_overlap_scores_between_the_extremes():
    shared = [(f"c{i}.md", "a.md") for i in range(6)] + [(f"c{i}.md", "b.md") for i in range(3)]
    only_b = [(f"d{i}.md", "b.md") for i in range(3)]
    r = graph(shared + only_b, n_pad=200).relatedness("a.md", "b.md", k_min=3)
    assert 0.0 < r["score"] < 1.0


def test_a_node_is_identical_to_itself_without_computing_anything():
    assert graph([("c.md", "a.md")]).relatedness("a.md", "a.md")["verdict"] == "same"


def test_the_score_is_symmetric():
    edges = [(f"c{i}.md", "a.md") for i in range(5)] + [(f"c{i}.md", "b.md") for i in range(4)]
    g = graph(edges, n_pad=100)
    assert (g.relatedness("a.md", "b.md")["score"]
            == g.relatedness("b.md", "a.md")["score"])


# --------------------------------------------------------------------------- hub bias

def test_a_structural_note_contributes_nothing_to_cocitation():
    """A map of content linking to two hundred things says almost nothing by co-citing two of them.
    Its curation is honoured through the hierarchy channel, not smuggled in as evidence here."""
    edges = [("moc.md", "a.md"), ("moc.md", "b.md")]
    plain = graph(edges, nodes={"moc.md": {}}, n_pad=100)
    structural = graph(edges, nodes={"moc.md": {"note_type": "moc"}}, n_pad=100)
    assert plain.cocitation("a.md", "b.md") > 0
    assert structural.cocitation("a.md", "b.md") == 0.0


def test_spine_notes_are_structural_too():
    """Measured on the reference vault: the values present are moc and spine, not index. A spine
    note is cross-domain by definition and therefore a hub by construction."""
    g = graph([("s.md", "a.md"), ("s.md", "b.md")], nodes={"s.md": {"note_type": "spine"}})
    assert g.cocitation("a.md", "b.md") == 0.0


def test_cocitation_discounts_a_high_out_degree_citer():
    few = graph([("c.md", "a.md"), ("c.md", "b.md")], n_pad=300)
    many_edges = [("c.md", "a.md"), ("c.md", "b.md")] + [("c.md", f"o{i}.md") for i in range(50)]
    many = graph(many_edges, n_pad=300)
    assert few.cocitation("a.md", "b.md") > many.cocitation("a.md", "b.md")


# --------------------------------------------------------------------------- provenance

def test_a_tool_written_note_is_classified_by_its_source_field():
    assert G.edge_provenance({"source": "claude-chat"}, "x.md", ("claude-chat",), ()) == G.TOOL


def test_a_tool_directory_classifies_by_path():
    assert G.edge_provenance({}, "digests/2026/x.md", (), ("digests",)) == G.TOOL
    assert G.edge_provenance({}, "digests-other/x.md", (), ("digests",)) == G.HUMAN


def test_an_unmarked_note_is_human_because_misclassification_must_shrink_the_tool_set():
    """Conservative on purpose: only positively identified tool provenance is excluded, so a
    classifier error loses tool edges rather than silently discarding human evidence."""
    assert G.edge_provenance({"source": "something-else"}, "x.md", ("claude-chat",), ()) == G.HUMAN


def test_weights_can_be_computed_from_human_edges_only():
    edges = {("h1.md", "a.md"): {"n": 1, "prov": G.HUMAN},
             ("h1.md", "b.md"): {"n": 1, "prov": G.HUMAN},
             ("t1.md", "a.md"): {"n": 1, "prov": G.TOOL},
             ("t1.md", "b.md"): {"n": 1, "prov": G.TOOL}}
    g = G.Graph({n: {} for n in ("a.md", "b.md", "h1.md", "t1.md")}, edges, {}, {})
    assert g.in_links("a.md") == {"h1.md", "t1.md"}
    assert g.in_links("a.md", prov=[G.HUMAN]) == {"h1.md"}


# --------------------------------------------------------------------------- neighbours and stats

def test_neighbors_returns_scorable_nodes_only():
    edges = [(f"c{i}.md", "a.md") for i in range(5)] + [(f"c{i}.md", "b.md") for i in range(5)]
    edges += [("lonely.md", "d.md")]
    rows = graph(edges, n_pad=100).neighbors("a.md", k_min=3)
    assert [r["b"] for r in rows] == ["b.md"]


def test_stats_reports_the_top_inbound_nodes_so_hub_gravity_is_visible():
    edges = [(f"c{i}.md", "hub.md") for i in range(9)] + [("c0.md", "small.md")]
    st = graph(edges).stats()
    assert st["top_inbound"][0]["node"] == "hub.md" and st["top_inbound"][0]["in"] == 9
    assert st["nodes"] and st["edges"] == len(edges)
