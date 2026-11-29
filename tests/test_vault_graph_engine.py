"""Engine-level behaviour for vault-graph: the card cache, and what must never live inside it.

The regression this exists for. Edge provenance was computed while building a note card and stored
in it. Provenance is a function of CONFIG (which sources and directories are tool-written), not of
file content, and the card cache is keyed on a content signature. So changing the config could not
invalidate the cached verdict: 1563 notes in configured tool directories stayed classified `human`
across a rebuild, the classifier was dead, and the build printed a clean, confident, wrong number.

Nothing detected it except asking whether the count the change was supposed to move had moved.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_vg", HERE / "scripts" / "vault-graph.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


VG = _load()


def _vault(tmp_path):
    (tmp_path / "gen").mkdir()
    (tmp_path / "a.md").write_text("---\ntitle: A\n---\nsee [[b]]\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("---\ntitle: B\n---\nplain\n", encoding="utf-8")
    (tmp_path / "gen" / "g.md").write_text("---\nsource: claude-chat\n---\nsee [[b]]\n",
                                           encoding="utf-8")
    return tmp_path


def _build(vault, cache, **kw):
    paths = VG.note_paths(str(vault))
    cards, stats = VG.build_cards(str(vault), paths, str(cache))
    graph, _anchors = VG.build_graph(cards, **kw)
    return cards, stats, graph


def test_provenance_is_NOT_stored_in_the_cached_card():
    """The direct assertion of the regression: a config-derived verdict in a content-keyed cache
    cannot be invalidated by changing the config."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = _vault(pathlib.Path(td))
        cards, _, _ = _build(v, v / "cache.json")
        for card in cards.values():
            assert "prov" not in card, "provenance must not be cached with the card"
        assert any("source" in c for c in cards.values()), "the raw source value IS cached"


def test_changing_the_tool_config_changes_provenance_WITHOUT_refreshing_the_cache():
    """The behaviour the regression removed. Second build reuses every card and must still
    reclassify, because provenance is applied when the graph is assembled."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = _vault(pathlib.Path(td))
        cache = v / "cache.json"

        _, first, g_none = _build(v, cache)
        assert first["fresh"] and not first["reused"]
        assert set(n["prov"] for n in g_none.nodes.values()) == {"human"}

        _, second, g_tool = _build(v, cache, tool_dirs=("gen",))
        assert second["reused"] and not second["fresh"], "cards must come from cache here"
        assert g_tool.nodes["gen/g.md"]["prov"] == "tool", \
            "a cached card must not freeze a config-derived verdict"
        assert g_tool.nodes["a.md"]["prov"] == "human"


def test_a_tool_source_value_is_honoured_from_the_cached_card_too():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = _vault(pathlib.Path(td))
        cache = v / "cache.json"
        _build(v, cache)
        _, stats, g = _build(v, cache, tool_sources=("claude-chat",))
        assert stats["reused"]
        assert g.nodes["gen/g.md"]["prov"] == "tool"


def test_human_only_weighting_sees_fewer_inbound_links():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = _vault(pathlib.Path(td))
        _, _, g = _build(v, v / "cache.json", tool_dirs=("gen",))
        assert g.in_links("b.md") == {"a.md", "gen/g.md"}
        assert g.in_links("b.md", prov=["human"]) == {"a.md"}


def test_a_self_link_is_not_a_candidate_and_an_unresolved_target_is_a_gap():
    """The two skips are different kinds and collapsing them inflates the gap. A note linking to
    itself was never a candidate for an EDGE; a link to a note that does not exist is a real gap."""
    import tempfile
    import _coverage as COV
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "a.md").write_text("[[a]] and [[ghost]] and [[b]]\n", encoding="utf-8")
        (v / "b.md").write_text("plain\n", encoding="utf-8")
        led = COV.Ledger("links")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        VG.build_graph(cards, link_ledger=led)
        led.assert_balanced()
        kinds = led.skipped_by_kind()
        assert kinds.get(COV.NOT_A_CANDIDATE) == 1, "the self-link"
        assert kinds.get(COV.DECLINED) == 1, "the link to a note that does not exist"


def test_a_scoped_build_types_out_of_scope_targets_as_a_LIMIT_not_a_gap():
    """Raising --include resolves them, which is the definition of a limit. Typing them DECLINED
    reported 786 out-of-scope links as broken ones."""
    import tempfile
    import _coverage as COV
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "a.md").write_text("[[elsewhere]]\n", encoding="utf-8")
        led = COV.Ledger("links")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        VG.build_graph(cards, link_ledger=led, scoped=True)
        led.assert_balanced()
        assert led.skipped_by_kind().get(COV.LIMIT) == 1
        assert not led.skipped_by_kind().get(COV.DECLINED)


def test_anchor_text_is_a_candidate_and_never_merged_into_declared_surfaces():
    """The engine proposes surface forms. It must not present one as though the note declared it."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "a.md").write_text("see [[b|the other name]]\n", encoding="utf-8")
        (v / "b.md").write_text("---\ntitle: B\n---\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        graph, anchors = VG.build_graph(cards)
        assert "the other name" not in graph.surfaces
        assert list(anchors["the other name"]["targets"]) == ["b.md"]
        assert anchors["the other name"]["accepted"] is False


def test_the_canary_fails_loudly_when_every_declared_pair_is_unscorable():
    """A measure that cannot fire looks exactly like a measure finding nothing, so this is the one
    case a green run would otherwise hide."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "a.md").write_text("plain\n", encoding="utf-8")
        (v / "b.md").write_text("plain\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        graph, _ = VG.build_graph(cards)
        res = VG.run_canaries(graph, {"related_pairs": [{"a": "a.md", "b": "b.md"}]},
                              k_min=3, related_at=0.35)
        assert res["failures"]
        assert any("not known to fire" in f for f in res["failures"])


def test_a_healthy_canary_pair_passes():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        for i in range(4):
            (v / f"h{i}.md").write_text("[[a]] and [[b]]\n", encoding="utf-8")
        (v / "a.md").write_text("x\n", encoding="utf-8")
        (v / "b.md").write_text("x\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        graph, _ = VG.build_graph(cards)
        res = VG.run_canaries(graph, {"related_pairs": [{"a": "a.md", "b": "b.md",
                                                         "at_least": 0.5}]},
                              k_min=3, related_at=0.35)
        assert not res["failures"], res


def test_one_form_used_for_several_targets_is_flagged_AMBIGUOUS_not_attributed_to_one():
    """The harvest collapsed counts onto whichever target was seen first, so a form used for three
    notes read as a strong unambiguous name for one of them. An alias claims a name identifies ONE
    note, so this distinction decides whether a form is proposable at all."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "src1.md").write_text("[[a|shared name]]\n", encoding="utf-8")
        (v / "src2.md").write_text("[[b|shared name]]\n", encoding="utf-8")
        (v / "src3.md").write_text("[[b|shared name]]\n", encoding="utf-8")
        (v / "a.md").write_text("x\n", encoding="utf-8")
        (v / "b.md").write_text("x\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        _graph, anchors = VG.build_graph(cards)
        rec = anchors["shared name"]
        assert rec["ambiguous"] is True
        assert rec["targets"] == {"a.md": 1, "b.md": 2}, "counts stay per target"
        assert rec["n"] == 3


def test_an_unambiguous_form_is_not_flagged():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "src1.md").write_text("[[a|the name]]\n", encoding="utf-8")
        (v / "src2.md").write_text("[[a|the name]]\n", encoding="utf-8")
        (v / "a.md").write_text("x\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        _g, anchors = VG.build_graph(cards)
        assert anchors["the name"]["ambiguous"] is False
        assert anchors["the name"]["targets"] == {"a.md": 2}


def test_display_text_on_an_unresolved_link_is_kept_as_evidence_of_a_name():
    """It names something nobody has written yet. Dropping it silently is how a collection stops
    being able to tell you it grew."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "a.md").write_text("[[ghost-note|the ghost concept]]\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        graph, anchors = VG.build_graph(cards)
        assert "the ghost concept" not in anchors, "no target, so it is not an alias proposal"
        assert graph.nil_targets["ghost-note"]["forms"] == ["the ghost concept"]


# --------------------------------------------------------------------------- staleness

def test_artifact_age_is_computed_from_the_built_stamp():
    import time
    then = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 3 * 86400))
    assert VG.artifact_age_days({"built": then}) == 3


def test_an_unparseable_or_missing_stamp_yields_UNKNOWN_not_zero():
    """Zero would read as 'freshly built', which is the opposite of what is known."""
    assert VG.artifact_age_days({}) is None
    assert VG.artifact_age_days({"built": "not-a-date"}) is None


def test_the_stale_warning_FIRES_on_an_old_artifact():
    """A rule never seen to fire is indistinguishable from one that cannot. Checked with a real
    old stamp rather than by setting the limit to zero, which does not trip a `>` comparison."""
    import time
    old = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 30 * 86400))
    blob = {"built": old, "provenance": {"fingerprint": "abc123"},
            "_age_days": VG.artifact_age_days({"built": old})}
    out = " ".join(VG.staleness_line(blob, 7))
    assert "STALE" in out and "30 days old" in out and "rebuild" in out.lower()


def test_a_fresh_artifact_reports_its_age_without_warning():
    import time
    now = time.strftime("%Y-%m-%dT%H:%M")
    blob = {"built": now, "provenance": {"fingerprint": "abc123"},
            "_age_days": VG.artifact_age_days({"built": now})}
    out = " ".join(VG.staleness_line(blob, 7))
    assert "STALE" not in out and "0d old" in out


def test_an_unknown_age_is_SAID_rather_than_passed_over():
    blob = {"provenance": {"fingerprint": "abc123"}, "_age_days": None}
    assert "UNKNOWN" in " ".join(VG.staleness_line(blob, 7))


def test_a_canary_naming_a_renamed_note_says_DANGLING_not_unlinked():
    """As a vault renames notes, a canary silently degrading to `unlinked` reads as the measure
    having broken. The two need different repairs: update the canary, versus investigate."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        v = pathlib.Path(td)
        (v / "a.md").write_text("x\n", encoding="utf-8")
        cards, _ = VG.build_cards(str(v), VG.note_paths(str(v)), str(v / "c.json"))
        graph, _ = VG.build_graph(cards)
        res = VG.run_canaries(graph, {"related_pairs": [{"a": "a.md", "b": "renamed-away.md"}]},
                              k_min=3, related_at=0.35)
        assert any("renamed-away.md" in f and "not in the graph" in f for f in res["failures"])
        assert res["related"][0]["verdict"] == "dangling"
        assert not any("not known to fire" in f for f in res["failures"]), \
            "a dangling reference is not evidence that the measure cannot fire"
