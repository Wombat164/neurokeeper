"""Regression tests for memory-consolidate.py -- locks the red-team LOW-bug fixes:
inbound() counting alias/heading/escaped-pipe links, broken-link detection of uppercase/subdir refs,
and base_weight matching emoji-tagged whole words (not "higher"/"highlight" prose). Plus the --check
exit-code contract (it gates real commits) and the read-only invariant.
"""
import hashlib
import json
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "memory-consolidate.py")


def _store(tmp_path, files, name="memory"):
    d = tmp_path / name
    d.mkdir()
    for fn, text in files.items():
        (d / fn).write_text(text, encoding="utf-8")
    return d


def _run(store, *args):
    env = dict(os.environ, CLAUDE_MEMORY_DIR=str(store))
    return subprocess.run([sys.executable, ENGINE, *args], capture_output=True, text=True, env=env)


def _json(store, *args):
    r = _run(store, "--json", *args)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_lint_flags_caveman_separators_but_not_wikilink_dashes(tmp_path):
    # R11: --lint flags ' -- '/' -> ' separators in entries, but strip_protected() must NOT
    # false-positive on a ' -- ' that is part of a real [[wikilink target]].
    store = _store(tmp_path, {
        "MEMORY.md": (
            "# index\n"
            "- [Good](foo.md) - clean hook\n"
            "- [Bad -- sub](foo.md) -- bad sep with arrow -> here\n"
            "- Legit [[Note -- With Dashes]] should not flag\n"
        ),
        "foo.md": "---\n---\nx\n",
        "Note -- With Dashes.md": "---\n---\nx\n",
    })
    r = _run(store, "--lint")
    assert r.returncode == 0                        # advisory: never blocks
    out = r.stdout
    assert "dash-sep" in out and "arrow" in out      # ' -- ' and ' -> ' are flagged
    assert out.count("dash-sep") == 1                # the [[wikilink]] dashes are NOT flagged


def test_inbound_counts_alias_and_heading_links(tmp_path):
    # foo referenced ONLY via alias / heading / escaped-pipe forms -> must count as referenced (not orphan)
    store = _store(tmp_path, {
        "MEMORY.md": "# index\n- [[foo|Foo Alias]] then [[foo#section]] then [[foo\\|tbl]]\n",
        "foo.md": "---\n---\nbody\n",
    })
    d = _json(store)
    assert "foo.md" not in d["orphans"]


def test_broken_link_uppercase_and_subdir(tmp_path):
    store = _store(tmp_path, {
        "MEMORY.md": "- [a](foo.md)\n- [bad](Missing-Upper.md)\n- [sh](_shared/x.md)\n",
        "foo.md": "---\n---\nb\n",
    })
    d = _json(store)
    assert "Missing-Upper.md" in d["broken_links"]    # uppercase-leading now caught
    assert "_shared/x.md" not in d["broken_links"]     # _shared is a valid cross-repo ref


def test_base_weight_word_boundary_no_false_bump(tmp_path):
    # prose "highlight / higher / permanent" with NO emoji tag must keep base_weight 1.0
    store = _store(tmp_path, {
        "MEMORY.md": "- [a](a.md)\n",
        "a.md": "A highlight of higher-level permanent-ish prose, no tag emoji here.\n",
    })
    d = _json(store, "--today", "2026-06-27")
    row = next(r for r in d["lowest_importance"] if r["file"] == "a.md")
    assert row["importance"] <= 1.0 + 1e-9             # fresh file * 1.0; substring-match would give 1.5/2.0


def test_base_weight_emoji_tagged_bumps(tmp_path):
    store = _store(tmp_path, {
        "MEMORY.md": "- [p](p.md)\n",
        "p.md": "⚠️ PERMANENT -- never archive this.\n",   # warning emoji + whole word
    })
    d = _json(store, "--today", "2026-06-27")
    row = next(r for r in d["lowest_importance"] if r["file"] == "p.md")
    assert row["importance"] > 1.5                      # bw 2.0 * (fresh ~1.0)


def test_per_type_decay_halflife(tmp_path):
    # same age + same (zero) refs: a reference-type note decays slower than a project-type -> higher importance
    store = _store(tmp_path, {
        "MEMORY.md": "# idx\n",
        "ref-note.md": "---\nmetadata:\n  type: reference\n---\nbody\n",
        "proj-note.md": "---\nmetadata:\n  type: project\n---\nbody\n",
    })
    # PIN the age, as in the snooze test below: with the real mtime the verdict drifts with the calendar
    # (both notes count as fresh once the run date nears 2027-03-01, and their importance ties).
    import datetime
    old = datetime.datetime(2026, 7, 1).timestamp()
    for name in ("ref-note.md", "proj-note.md"):
        os.utime(store / name, (old, old))
    d = _json(store, "--today", "2027-03-01")   # both ~243d old, so recency < 1 for both
    imp = {r["file"]: r["importance"] for r in d["lowest_importance"]}
    assert imp["ref-note.md"] > imp["proj-note.md"]   # reference base half-life 270 > project 90


def test_reviewed_ttl_snooze_excludes_from_stale(tmp_path):
    # an old, unreferenced note is stale; a recent `reviewed:` stamp within `ttl:` snoozes it out of stale
    store = _store(tmp_path, {
        "MEMORY.md": "# idx\n",
        "stale-one.md": "---\nmetadata:\n  type: project\n---\nold unreferenced body\n",
        "snoozed-one.md": "---\nreviewed: 2027-02-20\nttl: 90\nmetadata:\n  type: project\n---\nold body\n",
    })
    # PIN the age. It was the files' real mtime ("now"), so "~245d old at 2027-03-01" held only on
    # the day the test was written; by 2026-09-30 they were ~150d old and the test failed. A test
    # whose verdict depends on the calendar day it runs is not deterministic.
    import datetime
    old = datetime.datetime(2026, 7, 1).timestamp()
    for name in ("stale-one.md", "snoozed-one.md"):
        os.utime(store / name, (old, old))
    d = _json(store, "--today", "2027-03-01")   # both ~243d old; snoozed reviewed 9d ago (< ttl 90)
    stale_files = [r["file"] for r in d["stale"]]
    assert "stale-one.md" in stale_files            # old + unreferenced + project half-life -> stale
    assert "snoozed-one.md" not in stale_files       # recent reviewed:/ttl: suppresses staleness
    assert "snoozed-one.md" in d["snoozed"]


def test_check_exit_codes(tmp_path):
    clean = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"}, name="clean")
    assert _run(clean, "--check").returncode == 0
    broken = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n- [b](Nope.md)\n", "a.md": "x\n"}, name="broken")
    assert _run(broken, "--check").returncode == 1     # broken link blocks the commit


def test_read_only_invariant(tmp_path):
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"})
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in store.iterdir()}
    _json(store)
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in store.iterdir()}
    assert before == after                              # the analyzer proposes, never writes


def test_candidates_detects_merge_and_contradiction(tmp_path):
    store = _store(tmp_path, {
        "MEMORY.md": "# index\n",
        "feedback-cloud-taxonomy-v1.md": "---\nmetadata:\n  type: feedback\n---\nrule\n",
        "feedback-cloud-taxonomy-v2.md": "---\nmetadata:\n  type: feedback\n---\nrule2\n",
        "reference-alpha.md": "---\nmetadata:\n  originSessionId: sess-XYZ\n---\na\n",
        "reference-beta.md": "---\nmetadata:\n  originSessionId: sess-XYZ\n---\nb\n",
        "feedback-indent-tabs.md": "---\nmetadata:\n  type: feedback\n---\nalways use tabs for indent\n",
        "feedback-indent-spaces.md": "---\nmetadata:\n  type: feedback\n---\nnever use tabs for indent\n",
    })
    r = _run(store, "--candidates")
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    merges = {frozenset((c["a"], c["b"])) for c in d["merge_candidates"]}
    assert frozenset(("feedback-cloud-taxonomy-v1.md", "feedback-cloud-taxonomy-v2.md")) in merges  # stem overlap
    # issue #31: co-session ALONE no longer qualifies. These two share a session id and nothing
    # else, which means they share a clock, not a subject.
    assert frozenset(("reference-alpha.md", "reference-beta.md")) not in merges
    assert d["suppressed"]["cosession_only"] >= 1
    assert any({c["a"], c["b"]} == {"feedback-indent-tabs.md", "feedback-indent-spaces.md"}
               and "always/never" in c["opposite_stances"] for c in d["contradiction_candidates"])


# --- issue #30: an unreachable store must not report like an empty one -------------------------

def _run_at(path, *args):
    """Invoke the engine pointed at `path`, which may not exist."""
    env = dict(os.environ, CLAUDE_MEMORY_DIR=str(path))
    return subprocess.run([sys.executable, ENGINE, *args], capture_output=True, text=True, env=env)


def test_missing_store_exits_nonzero_in_every_mode(tmp_path):
    # The point of the issue: a path that does not resolve is an ERROR, not a clean empty result.
    # It used to exit 0, and --terse feeds a SessionStart hook that stays silent on a zero exit, so
    # a moved or mistyped store produced a permanently healthy-looking session.
    missing = tmp_path / "nope" / "not-here"
    for mode in ("--check", "--terse", "--json", "--lint", "--candidates"):
        r = _run_at(missing, mode)
        assert r.returncode != 0, f"{mode} exited 0 for a store that does not exist"
        assert "not found" in r.stderr.lower(), f"{mode} said nothing on stderr: {r.stderr!r}"


def test_missing_store_names_the_source_of_the_path(tmp_path):
    # The operator's next action differs depending on whether they set the variable or inherited
    # the default, so the message has to say which one supplied the path.
    r = _run_at(tmp_path / "nope", "--check")
    assert "CLAUDE_MEMORY_DIR" in r.stderr


def test_empty_but_existing_store_still_exits_zero(tmp_path):
    # The NEGATIVE case, and the one that decides whether the change is safe: a real store with
    # nothing in it is a legitimate new collection. Widening the error must not swallow it.
    empty = tmp_path / "memory"
    empty.mkdir()
    for mode in ("--check", "--terse"):
        r = _run_at(empty, mode)
        assert r.returncode == 0, f"{mode} treated an existing EMPTY store as an error: {r.stderr!r}"


def test_populated_store_is_unaffected(tmp_path):
    # Guards against the new check firing on the ordinary path.
    store = _store(tmp_path, {"MEMORY.md": "# index\n- [a](a.md) - x\n", "a.md": "body\n"})
    r = _run(store, "--check")
    assert r.returncode == 0, r.stderr


# --- issue #31: co-session is a tiebreaker, not evidence ---------------------------------------

def _sess(name, sid, body="text\n"):
    return {name: f"---\nmetadata:\n  originSessionId: {sid}\n---\n{body}"}


def test_cosession_alone_is_suppressed_and_counted(tmp_path):
    # A busy session writes many unrelated memories. Admitting co-session alone made the candidate
    # count quadratic in the size of that session: on a real store, 1806 of 1846 pairs (98%) had no
    # topical relationship whatsoever.
    files = {}
    for n in ("alpha", "bravo", "charlie", "delta"):
        files.update(_sess(f"reference-{n}.md", "sess-SAME"))
    files["MEMORY.md"] = "# index\n"
    d = _json(_store(tmp_path, files), "--candidates")
    assert d["merge_candidates"] == [], d["merge_candidates"]
    # 4 notes pairwise = 6 pairs, all co-session-only
    assert d["suppressed"]["cosession_only"] == 6, d["suppressed"]


def test_cosession_still_rides_along_when_content_agrees(tmp_path):
    # It is a tiebreaker, not banned: when a pair ALREADY overlaps on content, the shared session
    # is real corroboration and must survive on the finding.
    files = {"MEMORY.md": "# index\n"}
    files.update(_sess("feedback-cloud-taxonomy-v1.md", "sess-SAME"))
    files.update(_sess("feedback-cloud-taxonomy-v2.md", "sess-SAME"))
    d = _json(_store(tmp_path, files), "--candidates")
    assert len(d["merge_candidates"]) == 1, d["merge_candidates"]
    sig = d["merge_candidates"][0]["signals"]
    assert "stem_overlap" in sig and "same_session" in sig, sig


def test_suppression_is_reported_not_silent(tmp_path):
    # A silent cap reads as "nothing more to find", which is what makes a narrowing filter
    # dangerous rather than merely noisy. The rule has to travel with the count.
    files = {"MEMORY.md": "# index\n"}
    files.update(_sess("reference-alpha.md", "sess-X"))
    files.update(_sess("reference-beta.md", "sess-X"))
    d = _json(_store(tmp_path, files), "--candidates")
    assert d["suppressed"]["cosession_only"] == 1
    assert "tiebreaker" in d["suppressed"]["rule"]


# --------------------------------------------------------------------------------------------
# CLI honesty: --help, unknown-option refusal, and the --check/--lint agreement.
# --------------------------------------------------------------------------------------------

def _bare(*args):
    """Run with NO store configured, to prove a mode does not need one."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_MEMORY_DIR"}
    return subprocess.run([sys.executable, ENGINE, *args], capture_output=True, text=True, env=env)


def test_help_prints_usage_and_does_not_run_the_report(tmp_path):
    # --help used to fall through the argv loop and print a full analysis. A help flag that
    # answers with a health report is indistinguishable from a help flag that does not exist.
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"})
    for flag in ("--help", "-h"):
        r = _run(store, flag)
        assert r.returncode == 0, r.stderr
        assert "usage: memory-consolidate" in r.stdout
        assert "--verify-links" in r.stdout          # every mode is listed, not just the old ones
        assert "5-metric health score" not in r.stdout   # the default report did NOT run


def test_help_works_without_a_store():
    # Help must not depend on reaching the subject: the moment you most need it is when the
    # engine is refusing to run.
    r = _bare("--help")
    assert r.returncode == 0
    assert "usage: memory-consolidate" in r.stdout


def test_unknown_option_is_refused_not_silently_ignored(tmp_path):
    # The real failure: `--lnt` printed a full, healthy-looking analysis. Exit 2, say the word
    # back, and run nothing.
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"})
    r = _run(store, "--lnt")
    assert r.returncode == 2
    assert "--lnt" in r.stderr
    assert r.stdout == ""                            # no report was produced


def test_positional_argument_is_refused(tmp_path):
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"})
    r = _run(store, "somefile.md")
    assert r.returncode == 2
    assert "options only" in r.stderr


def test_today_still_takes_its_value_and_is_not_read_as_an_unknown_arg(tmp_path):
    # The value after --today is a value. Rejecting unknown args must not start rejecting it.
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"})
    r = _run(store, "--json", "--today", "2026-01-01")
    assert r.returncode == 0, r.stderr
    json.loads(r.stdout)


def test_today_without_a_value_is_refused(tmp_path):
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md)\n", "a.md": "x\n"})
    r = _run(store, "--today")
    assert r.returncode == 2
    assert "YYYY-MM-DD" in r.stderr


def _long_entry(n):
    """An index entry over CAVEMAN_MAX_ENTRY_CHARS, so --lint has something to find."""
    return "- [x](x.md) " + ("padding " * 40) + str(n) + "\n"


def test_check_reports_the_lint_findings_instead_of_claiming_clean(tmp_path):
    # The defect: --check said "0 defects" on a file for which --lint reported findings. Both
    # were right about their own scope; the pair was useless, and --check is the one that is
    # wired into automated reporting.
    store = _store(tmp_path, {"MEMORY.md": "# i\n" + _long_entry(1) + _long_entry(2),
                              "x.md": "x\n"})
    lint = _run(store, "--lint")
    assert "long" in lint.stdout                     # the sibling does see findings
    chk = _run(store, "--check")
    assert chk.returncode == 0                       # advisory: shape still does not gate
    assert "0 defects" in chk.stdout
    assert "2 lint findings" in chk.stdout, chk.stdout


def test_check_stays_silent_about_lint_when_there_is_nothing_to_say(tmp_path):
    # No findings, no noise: the note must not become permanent furniture.
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md) - short hook\n", "a.md": "x\n"})
    r = _run(store, "--check")
    assert r.returncode == 0
    assert "0 defects" in r.stdout
    assert "lint findings" not in r.stdout


def test_terse_carries_the_same_count(tmp_path):
    # --terse feeds a session-start hook and had the identical blind spot.
    store = _store(tmp_path, {"MEMORY.md": "# i\n" + _long_entry(1), "x.md": "x\n"})
    r = _run(store, "--terse")
    assert r.returncode == 0
    assert "1 lint findings" in r.stdout, r.stdout


def test_check_exit_code_is_unchanged_by_lint_findings(tmp_path):
    # Carrying the count must not start gating on shape. Shape is an editorial call.
    store = _store(tmp_path, {"MEMORY.md": "# i\n" + "".join(_long_entry(i) for i in range(5)),
                              "x.md": "x\n"})
    assert _run(store, "--check").returncode == 0


# --------------------------------------------------------------------------------------------
# --verify-links: the deterministic rail around an editorial compaction.
# --------------------------------------------------------------------------------------------

def _pair(tmp_path, before, after):
    b = tmp_path / "before.md"
    a = tmp_path / "after.md"
    b.write_text(before, encoding="utf-8")
    a.write_text(after, encoding="utf-8")
    return str(b), str(a)


def test_verify_links_passes_when_only_hooks_were_shortened(tmp_path):
    b, a = _pair(
        tmp_path,
        "- [Alpha](alpha.md) - a long explanatory hook that goes on for a while\n"
        "- [Beta](beta.md) - another long hook with plenty of detail in it\n",
        "- [Alpha](alpha.md) - short\n- [Beta](beta.md) - short\n",
    )
    r = _bare("--verify-links", b, a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "all 2 link targets preserved" in r.stdout


def test_verify_links_fails_and_names_the_lost_target(tmp_path):
    b, a = _pair(tmp_path,
                 "- [Alpha](alpha.md) - hook\n- [Beta](beta.md) - hook\n",
                 "- [Alpha](alpha.md) - hook\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 1
    assert "beta.md" in r.stdout
    assert "1 link target(s) lost" in r.stdout


def test_verify_links_does_not_mistake_parenthetical_prose_for_a_link(tmp_path):
    # The exact bug in the hand-rolled version this flag replaces: matching bare `(...)` groups
    # read "(no self-referential apparatus)" as a link target, so shortening a hook that happened
    # to contain a parenthetical looked like a lost pointer and six correct rewrites were refused.
    b, a = _pair(tmp_path,
                 "- [Alpha](alpha.md) - a hook (with an aside) and `code(1)` in it\n",
                 "- [Alpha](alpha.md) - short\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "all 1 link targets preserved" in r.stdout


def test_verify_links_counts_duplicates_so_a_lost_repeat_is_caught(tmp_path):
    # A target listed twice and kept once has lost a pointer. Set comparison would call it clean.
    b, a = _pair(tmp_path,
                 "- [A](x.md) - one\n- [A again](x.md) - two\n",
                 "- [A](x.md) - one\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 1
    assert "x.md" in r.stdout


def test_verify_links_reports_additions_without_failing(tmp_path):
    b, a = _pair(tmp_path,
                 "- [Alpha](alpha.md)\n",
                 "- [Alpha](alpha.md)\n- [New](new.md)\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 0
    assert "1 added" in r.stdout


def test_verify_links_json_contract(tmp_path):
    b, a = _pair(tmp_path,
                 "- [Alpha](alpha.md)\n- [Beta](beta.md)\n",
                 "- [Alpha](alpha.md)\n")
    r = _bare("--verify-links", b, a, "--json")
    assert r.returncode == 1
    d = json.loads(r.stdout)
    assert d["ok"] is False
    assert d["lost"] == ["beta.md"]
    assert d["before"]["links"] == 2 and d["after"]["links"] == 1


def test_verify_links_needs_no_store_but_reports_an_unreadable_file(tmp_path):
    r = _bare("--verify-links", str(tmp_path / "missing.md"), str(tmp_path / "also-missing.md"))
    assert r.returncode == 3                          # UNREACHABLE, same class as an unreadable store
    assert "cannot read" in r.stderr


def test_verify_links_requires_two_paths(tmp_path):
    r = _bare("--verify-links", str(tmp_path / "one.md"))
    assert r.returncode == 2
    assert "two paths" in r.stderr


# --------------------------------------------------------------------------------------------
# The irreducible floor: telling "compress harder" apart from "this cannot be compressed".
# --------------------------------------------------------------------------------------------

def test_lint_reports_an_unreachable_target_as_unreachable(tmp_path):
    # An index whose LINK MARKUP alone exceeds the byte target cannot be compressed to it. Saying
    # "compress" every run then means "delete knowledge", which is how a linter gets ignored.
    entry = "- [{n}](a-rather-long-memory-note-filename-{n}.md)\n"
    huge = "# index\n" + "".join(entry.format(n=i) for i in range(600))
    store = _store(tmp_path, {"MEMORY.md": huge, "x.md": "x\n"})
    out = _run(store, "--lint").stdout
    assert "UNREACHABLE by compression" in out, out
    assert "Demote entries" in out


def test_lint_reports_remaining_hook_room_when_the_target_is_reachable(tmp_path):
    # Over target, but the links are a small part of it: compression IS the answer here, and the
    # message must say so rather than telling the reader to delete entries.
    padded = "# index\n" + "".join("- [a](a.md) " + "x" * 400 + "\n" for _ in range(50))
    store = _store(tmp_path, {"MEMORY.md": padded, "a.md": "x\n"})
    out = _run(store, "--lint").stdout
    assert "floor" in out and "for hooks" in out, out
    assert "UNREACHABLE" not in out


def test_lint_says_nothing_about_the_floor_when_under_target(tmp_path):
    store = _store(tmp_path, {"MEMORY.md": "- [a](a.md) - hook\n", "a.md": "x\n"})
    out = _run(store, "--lint").stdout
    assert "floor" not in out


def test_lint_floor_line_suppressed_when_the_index_has_no_links(tmp_path):
    # A link-free index over the byte target is pure prose: the floor is 0 and "leaving 17500
    # bytes per entry" over zero entries is arithmetic wearing a straight face. The plain
    # byte-target breach still reports; only the floor line is withheld.
    prose = "# index\n" + "".join("- plain prose entry " + "x" * 180 + "\n" for _ in range(100))
    store = _store(tmp_path, {"MEMORY.md": prose, "a.md": "x\n"})
    r = _run(store, "--lint")
    assert r.returncode == 0
    assert "headroom target" in r.stdout          # the byte breach itself is still reported
    assert "floor" not in r.stdout


def test_check_counts_a_size_target_breach_as_a_lint_finding(tmp_path):
    # The narrower form of the original disagreement: an over-target but caveman-clean index used
    # to print "memory OK: 18KB, 0 defects" with no note while --lint reported a target breach on
    # the same file. The carried count covers everything --lint reports as a finding.
    entry = "- [a](a.md) " + "x" * 180 + "\n"     # < 260 chars: caveman-clean
    big = "# index\n" + entry * 100                # > 17500 bytes, < 25000; < 140 lines
    store = _store(tmp_path, {"MEMORY.md": big, "a.md": "x\n"})
    r = _run(store, "--check")
    assert r.returncode == 0                       # exit codes stay untouched: advisory
    assert "0 defects" in r.stdout
    assert "1 lint findings" in r.stdout, r.stdout


def test_verify_links_refuses_when_it_recognised_nothing(tmp_path):
    # THE SCOPE CHANGE THIS TEST ASKED FOR. It previously pinned the blind spot as an exit-0
    # "all 0 link targets preserved", with a comment saying a change here must be deliberate.
    # This is that change: STATING the count was not enough, because the STATUS still said
    # success. A hook, a CI job or an agent reads the exit code, not the prose, and got the same
    # 0 whether 197 targets were verified or none.
    b, a = _pair(tmp_path,
                 "- [[alpha]] - hook\n- [[beta]] - hook\n",
                 "- [[alpha]] - hook\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 4, (r.returncode, r.stdout, r.stderr)
    assert "INSUFFICIENT" in r.stdout
    assert "NOT a pass" in r.stdout


def test_verify_links_refuses_when_an_unread_shape_is_present(tmp_path):
    # THE GRADUATED CASE, which refusing only at zero left wide open. One inline link plus a
    # hundred wikilinks: delete all hundred and the inline-only reader reported
    # "all 1 link targets preserved", exit 0. Coverage is not a threshold on how many were read -
    # it is whether anything was present that this reader was not asked to read.
    b, a = _pair(tmp_path,
                 "- [keep](keep.md)\n" + "".join(f"- [[note-{i}]]\n" for i in range(100)),
                 "- [keep](keep.md)\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 4, (r.returncode, r.stdout)
    assert "INSUFFICIENT" in r.stdout
    assert "wikilink" in r.stdout          # names what it could not read


def test_verify_links_a_real_loss_outranks_a_coverage_complaint(tmp_path):
    # 1 and 4 need opposite responses, and when both apply the LOSS is the more urgent fact:
    # a caller must not be told "widen your reader" when a pointer has actually gone.
    b, a = _pair(tmp_path, "- [a](a.md)\n- [b](b.md)\n- [[w]]\n", "- [a](a.md)\n- [[w]]\n")
    r = _bare("--verify-links", b, a)
    assert r.returncode == 1, (r.returncode, r.stdout)
    assert "b.md" in r.stdout


def test_verify_links_reads_wikilinks_when_asked(tmp_path):
    # The same pair the old test used, now actually verifiable rather than merely counted.
    b, a = _pair(tmp_path,
                 "- [[alpha]] - hook\n- [[beta]] - hook\n",
                 "- [[alpha]] - hook\n")
    r = _bare("--verify-links", b, a, "--ref-shape", "wikilink")
    assert r.returncode == 1, (r.returncode, r.stdout)
    assert "beta" in r.stdout


def test_verify_links_shapes_are_deduplicated(tmp_path):
    # Repeating or overlapping shapes inflated every count: each target came back twice, so one
    # lost target was reported as two and the JSON `links` figure doubled.
    b, a = _pair(tmp_path, "- [[alpha]]\n- [[beta]]\n", "- [[alpha]]\n")
    r = _bare("--verify-links", b, a, "--ref-shape", "wikilink,wikilink", "--json")
    assert r.returncode == 1
    payload = json.loads(r.stdout)
    assert payload["before"]["links"] == 2, payload
    assert payload["lost"] == ["beta"], payload
    assert payload["shapes"] == ["wikilink"], payload


def test_verify_links_refuses_a_repeated_ref_shape(tmp_path):
    # Last-wins would SILENTLY NARROW coverage, which is precisely what this change exists to
    # stop. Refuse instead of quietly reading less than the caller asked for.
    b, a = _pair(tmp_path, "- [[alpha]]\n", "- [[alpha]]\n")
    r = _bare("--verify-links", b, a, "--ref-shape", "wikilink", "--ref-shape", "inline")
    assert r.returncode == 2
    assert "more than once" in r.stderr


def test_verify_links_options_are_refused_outside_verify_links(tmp_path):
    # A flag silently ignored in four other modes is the same defect as `--lnt` printing a
    # healthy report: the output looks like an answer to the question you asked.
    for extra in (["--ref-shape", "wikilink"], ["--allow-insufficient"]):
        r = _bare("--lint", *extra)
        assert r.returncode == 2, (extra, r.returncode, r.stdout, r.stderr)
        assert "applies only to --verify-links" in r.stderr


def test_verify_links_allow_insufficient_waives_the_gate_not_the_fact(tmp_path):
    # The opt-out silences the GATE. It must not rewrite the OBSERVATION: the field whose whole
    # purpose is "a consumer that cares about coverage reads this" reported false on a file where
    # nothing had been recognised.
    b, a = _pair(tmp_path, "- [[alpha]] - hook\n", "- [[alpha]] - short\n")
    r = _bare("--verify-links", b, a, "--allow-insufficient", "--json")
    assert r.returncode == 0
    payload = json.loads(r.stdout)
    assert payload["insufficient"] is True, payload
    assert payload["allow_insufficient"] is True, payload


def test_verify_links_refuses_an_unknown_ref_shape(tmp_path):
    # A typo'd shape must not fall back to the default: that is the vacuous pass in a new costume,
    # with the caller believing it asked for more coverage than it got.
    b, a = _pair(tmp_path, "- [a](a.md)\n", "- [a](a.md)\n")
    r = _bare("--verify-links", b, a, "--ref-shape", "inlien")
    assert r.returncode == 2
    assert "unknown reference shape" in r.stderr


def test_verify_links_json_reports_insufficient_without_moving_ok(tmp_path):
    # `ok` keeps meaning "nothing was lost", so an existing consumer is not silently re-pointed at
    # a different question; coverage is a new, separate field.
    b, a = _pair(tmp_path, "- [[alpha]]\n", "- [[alpha]]\n")
    r = _bare("--verify-links", b, a, "--json")
    assert r.returncode == 4
    payload = json.loads(r.stdout)
    assert payload["insufficient"] is True
    assert payload["ok"] is True
    assert payload["shapes"] == ["inline"]


def test_verify_links_non_utf8_file_is_unreachable_not_a_verdict(tmp_path):
    # A non-UTF-8 file used to traceback, and the interpreter's exit 1 read as "a link target was
    # lost". Unreadable-for-any-reason is exit 3: no answer is available, so none is given.
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"- [a](\xff\xfe.md)\n")
    ok = tmp_path / "ok.md"
    ok.write_text("- [a](a.md)\n", encoding="utf-8")
    r = _bare("--verify-links", str(bad), str(ok))
    assert r.returncode == 3, (r.returncode, r.stderr)
    assert "cannot read" in r.stderr
    assert "Traceback" not in r.stderr
