"""neurokeeper CLI dispatcher.

The deterministic engines live as single-file scripts under scripts/ (that dir is also the Claude Code
plugin payload, and the pytest suite invokes those files directly). This thin dispatcher exposes them as
ONE installable console command -- `neurokeeper <engine> [args]` -- without moving the engines.

It locates the engines whether the package was installed as a wheel (engines force-included under the
package as _engines/) or run from a repo / plugin checkout (scripts/ at the root), then runs the requested
engine in-process via runpy so the engine parses its own argv exactly as `python scripts/<engine>.py` would.
"""
import os
import runpy
import sys

ENGINES = {
    # First, because it is the answer to "I just installed this, now what".
    "init":               "init.py",
    "name-reconcile":     "vault-name-reconcile.py",
    "tag-reconcile":      "vault-tag-reconcile.py",
    "frontmatter-lint":   "vault-frontmatter-lint.py",
    "frontmatter-fix":    "vault-frontmatter-fix.py",
    "set-note-type":      "vault-set-note-type.py",
    "taxonomy-inventory": "vault-taxonomy-inventory.py",
    "ref-audit":          "vault-ref-audit.py",
    "correlate":          "vault-correlate.py",
    # Reads the note LINK GRAPH, which correlate does not: correlate keeps a truncated
    # links_out per card and uses it as a one-hop distinctness test, with no backlinks and no
    # weights. Relatedness derived here is a CANDIDATE generator, never an identity authority:
    # on the reference vault the graph covers 3.7 percent of the authoritative identifier list,
    # so "no node" can never mean "no such thing".
    "graph":              "vault-graph.py",
    # Advisory and deliberately outside the doctor composition: it produces a candidate list for a
    # person to judge, and a suggestion engine inside a health gate would get the gate switched off.
    "semantic-gaps":      "vault-semantic-gaps.py",
    # Repairs links ref-audit reports as broken when the note still exists under another name. A
    # MUTATOR, so outside doctor; it only rewrites to a unique match the collection itself declared.
    "relink":             "vault-relink.py",
    # Not part of the doctor composition either: doctor reports on vault health, this reports
    # on what a push or a paste would disclose. Different question, different failure mode.
    "egress-gate":        "egress-gate.py",
    # A GATE for callers of the Obsidian CLI, not a health check, so it is outside doctor as well.
    # It exists because the `obsidian` on PATH IS the Electron app: with no instance running a "CLI
    # call" BOOTS it instead of failing fast, which reads as a hang rather than an error. Anything
    # shelling out to that CLI has to ask this first. Exit 1 means "do not call it", not "unhealthy".
    "obsidian-preflight": "obsidian-preflight.py",
    # Skill definitions are instructions an agent executes without being able to check them first,
    # so a dead path in one is a correctness defect, not a typo. Same argument as the wiki-coverage
    # gate, applied to prose instead of flags.
    "skill-refs-lint":    "skill-refs-lint.py",
    # Proves the OTHER gates still fire, by making each catch a planted fault. Outside doctor: a
    # roll-up that graded its own graders would be the shape this engine exists to detect.
    "gate-liveness":      "gate-liveness.py",
    # The same argument one level down, and the reason it is a separate engine: gate-liveness
    # proves a gate can REFUSE, this proves a pattern can MATCH. A detector whose patterns are
    # blind reports zero findings, and zero findings is what a healthy subject looks like.
    # Measured: identifier patterns anchored with a word boundary returned nothing from six
    # document collections, because that boundary counts underscore as a word character and the
    # collections carried their identifiers in underscore-separated filenames.
    "pattern-liveness":   "pattern-liveness.py",
    "doctor":             "vault-doctor.py",
    "memory-consolidate": "memory-consolidate.py",
    "registry-generate":  "registry-generate.py",
    "check-release":      "check-release.py",
    "vendor-audit":       "vendor-audit.py",
    "selftest":           "selftest.py",
    "hooks-audit":        "hooks-audit.py",
    "custody-audit":      "custody-audit.py",
    "register-lint":      "register-lint.py",
    "path-audit":         "path-audit.py",
    "denylist-audit":     "denylist-audit.py",
}


def _engines_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "_engines"),                  # built wheel (force-include)
                 os.path.join(os.path.dirname(here), "scripts")):  # repo / plugin checkout
        if os.path.isdir(cand):
            return cand
    raise SystemExit("neurokeeper: engines directory not found (expected _engines/ or ../scripts/)")


def _external_engines():
    """Engines discovered on NEUROKEEPER_ENGINE_PATH: {name: (path, source_dir)}.

    A third party's engine belongs in the third party's repository. ADR-0004 refuses domain-specific
    content in the portable core, so "add it here" is the wrong answer for most real needs, and
    forking or vendoring is worse.

    Discovery itself lives in scripts/_engine_path.py because doctor composes the same set: two
    copies of a search path is the shape where the dispatcher and the roll-up disagree in silence.
    """
    sys.path.insert(0, _engines_dir())
    from _engine_path import discover
    return discover()


ENGINE_PATH_VAR = "NEUROKEEPER_ENGINE_PATH"


def _resolve(engine):
    """(script_path, origin) for an engine name, or exit 2 saying where it looked.

    A built-in name always wins and an external engine may NOT shadow one: silently replacing a core
    engine would make every report about this tool untrustworthy. Prefix your engine's name.
    """
    external = _external_engines()
    clash = sorted(set(external) & set(ENGINES))
    if clash:
        raise SystemExit(
            f"neurokeeper: external engine(s) {', '.join(clash)} shadow a built-in name.\n"
            f"  Refusing rather than choosing: a core engine quietly replaced makes every report "
            f"from this tool untrustworthy. Rename yours with an owner prefix, e.g. acme-{clash[0]}.")
    if engine in ENGINES:
        return os.path.join(_engines_dir(), ENGINES[engine]), "built-in"
    if engine in external:
        return external[engine][0], external[engine][1]

    searched = [_engines_dir()] + [d for _, d in external.values()]
    print(f"neurokeeper: unknown engine '{engine}'", file=sys.stderr)
    print(f"  looked in: {', '.join(dict.fromkeys(searched))}", file=sys.stderr)

    # The likeliest reason a just-written engine is 'unknown': the file is there, the header is not.
    # Said here rather than as a permanent line in --list, where every helper module beside every
    # engine would be listed as ignored and the one that matters would be lost in it.
    for d in dict.fromkeys(os.environ.get(ENGINE_PATH_VAR, "").split(os.pathsep)):
        cand = os.path.join(d.strip(), engine + ".py")
        if d.strip() and os.path.isfile(cand):
            print(f"  {cand} exists but carries no '# @capability:' header, so it is not "
                  f"registered as an engine.", file=sys.stderr)
            break
    if not os.environ.get(ENGINE_PATH_VAR):
        print(f"  {ENGINE_PATH_VAR} is not set, so no external engines were searched.",
              file=sys.stderr)
    # #81: a checkout left on an old branch lacks every engine added since; say so instead of 'never built'.
    try:
        sys.path.insert(0, _engines_dir())
        from _checkout import checkout_state, describe
        state = checkout_state(_engines_dir())
    except ImportError:
        state = None
    if state and state["behind"]:
        print(f"  {describe(state)}", file=sys.stderr)
        print(f"  ({'; '.join(state['advisory'])}): the engine may exist there.", file=sys.stderr)
    print("", file=sys.stderr)
    _usage(2)


def _invocation():
    """How THIS process was started, so the banner teaches a form that actually runs here.

    Printing the bare `neurokeeper ...` form unconditionally is wrong on any machine where the
    generated console-script shim is refused (see `__main__.py`): the one place a user looks for
    the working invocation would then advertise the one that does not work.
    """
    argv0 = os.path.basename(sys.argv[0] or "")
    return "neurokeeper" if argv0.startswith("neurokeeper") and not argv0.endswith(".py") \
        else "python -m neurokeeper"


def _usage(rc=0):
    out = sys.stderr if rc else sys.stdout
    inv = _invocation()
    print(f"usage: {inv} <engine> [args]\n\nengines:", file=out)
    for name in ENGINES:
        print(f"  {name}", file=out)
    # Deliberately NOT wrapped in a try. An earlier version caught SystemExit here so that --list
    # would keep working with a broken path, which silently swallowed the one error this discovery
    # mechanism most needs to report: the listing then showed the built-ins and said nothing about
    # the external engines that had just gone missing.
    external = _external_engines()
    if external:
        print("\nexternal engines (via " + ENGINE_PATH_VAR + "):", file=out)
        for name, (_, src) in sorted(external.items()):
            print(f"  {name:<22} {src}", file=out)
    print(f"\nexample: {inv} name-reconcile --json", file=out)
    sys.exit(rc)


def _all_engines():
    """{name: script path} for the built-ins and every external engine on the search path."""
    found = {name: os.path.join(_engines_dir(), fn) for name, fn in ENGINES.items()}
    found.update({name: path for name, (path, _src) in _external_engines().items()})
    return found


def _search(query):
    if not query.strip():
        raise SystemExit('neurokeeper: --search needs the task in plain words, e.g. --search "find broken links"')
    sys.path.insert(0, _engines_dir())
    from _engine_info import search
    hits = search(query, _all_engines())
    inv = _invocation()
    if not hits:
        print(f"no engine matches '{query}'. List them all: {inv} --list")
        return 1
    for score, name, summary in hits:
        print(f"{name:<22} {summary[:90]}")
        print(f"{'':<22} {inv} {name} --info")
    return 0


def main():
    for _s in (sys.stdout, sys.stderr):            # cross-platform UTF-8 (Windows defaults cp1252)
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help", "help", "-l", "--list"):
        _usage(0)
    if argv[0] == "--search":                 # #82: which engine fits this task? Ranked, deterministic.
        sys.exit(_search(" ".join(argv[1:])))
    engine = argv[0]
    script, _origin = _resolve(engine)
    if not os.path.exists(script):
        raise SystemExit(f"neurokeeper: engine file missing: {script}")
    if argv[1:] == ["--info"]:                # #82: what it is, read from its header; the engine never runs
        sys.path.insert(0, _engines_dir())
        from _engine_info import info, render
        print(render(info(script, engine)))
        sys.exit(0)
    sys.argv = [script] + argv[1:]            # the engine parses its own argv
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
