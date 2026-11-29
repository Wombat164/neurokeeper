#!/usr/bin/env python3
# @capability:  skill-refs-lint
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/skill-refs-lint.py
# @prompt:      (none)
# @adapters:    cli, ci
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         wiki/content/reference/index.md
"""skill-refs-lint.py -- every path a skill tells an agent to use must exist.

Skill definitions are INSTRUCTIONS, executed by an agent that cannot check them first. When one
names a script, a template directory or a playbook that is not there, the agent does not fail
loudly. It improvises, and the operator gets confidently degraded behaviour that looks like a
reasoning failure rather than a missing file.

Measured on a real suite before this existed: one skill referenced seven paths and FOUR were absent
(a playbook copy, a directory of fillable templates, and two batch scripts). Separately, a skill's
fallback instruction pointed at a directory renamed months earlier, and another told sessions to run
a preflight script that was not installed in that deployment.

This is the flag-coverage gate applied one layer out: code has tests, prose has nothing, and prose
that an agent executes is code.

WHAT COUNTS AS A REFERENCE. Backticked tokens that look like repo paths: containing "/" or ending in
a known extension. Prose that merely resembles a path is the false-positive risk, so the matcher is
deliberately narrow and an inline marker exempts a deliberately illustrative path:

    `path/that/does/not/exist.py` <!-- skill-refs: example -->

Exit: 0 every reference resolves (or is exempt)
      1 at least one reference is missing
      2 NOT CONFIGURED (no skills directory found)
"""
import argparse
import json
import os
import re
import sys

# A token is path-shaped if it has a separator, or a known extension. Bare words never qualify.
EXTS = (".py", ".sh", ".md", ".yaml", ".yml", ".json", ".toml", ".js", ".ts", ".ps1", ".base",
        ".canvas", ".txt", ".cfg", ".ini", ".mmd", ".d2", ".drawio", ".svg")
BACKTICKED = re.compile(r"`([^`\n]+)`")
# `example`: an illustrative path. `external`: a path inside ANOTHER checkout the skill names
# (e.g. "`docs/graph-format.md` in the clone"), which this repo cannot resolve.
EXEMPT = re.compile(r"<!--\s*skill-refs:\s*(example|external)\s*-->")
# A token the prose says is ABSENT is the opposite of an instruction to use it:
# "not `x`", "there is no `x` copy", "instead of `x`", "`x` was deleted".
NEGATED_BEFORE = re.compile(r"(?i)\b(not|no|never|nor|without|instead of|rather than|"
                            r"replaces?|replaced|retired|removed|deleted)\s+(?:a |an |the |any )?\(?$")
# "`x` was deleted", "`x` pattern is superseded": up to two words may sit between token and verb.
GONE_AFTER = re.compile(r"(?i)^[`),]*\s*(?:,\s*)?(?:\w+\s+){0,2}?(?:which\s+)?"
                        r"(?:was|were|is|are|has been|have been)\s+(?:\w+\s+)?"
                        r"(?:deleted|removed|retired|gone|superseded|obsolete)\b")
# A command line in backticks names ONE path: its program. `x.py --flag arg` checks x.py only.
INTERPRETERS = {"python", "python3", "py", "pwsh", "powershell", "bash", "sh", "node", "uv", "uvx"}

# Things that look like paths and are not repo paths. Every entry here was added because it fired
# on a real skill suite: the first version flagged 80 of 107 references, and a gate that is 75%
# noise is one an operator switches off, which is worse than not having it.
SKIP = re.compile(
    r"^(https?://|mailto:|~|\$|\{|<|/dev/|[A-Za-z]:[\\/])"    # urls, vars, placeholders, absolute
    r"|^\w+\s"                                                 # a sentence, not a token
    r"|^(and|or|the|a|an)/"                                    # "and/or"
    r"|[*<>]"                                                  # globs and <placeholders> anywhere
    r"|^-"                                                     # `-graph.ps1`: a prose fragment, not
                                                               # a path; no path component starts "-"
    r"|\.\.\."                                                 # `...-roadmap.md`: an elided name
)
# `/ingest`, `/safe-read`: a SLASH COMMAND, not a path. One leading slash, one segment, no dot.
SLASH_COMMAND = re.compile(r"^/[a-z][\w-]*$", re.I)
# `.json`, `.example.yaml`: an extension being discussed, with no stem in front of it.
BARE_EXT = re.compile(r"^\.[A-Za-z0-9.]+$")


def looks_like_path(tok: str) -> bool:
    tok = tok.strip()
    if not tok or SKIP.search(tok) or SLASH_COMMAND.match(tok) or BARE_EXT.match(tok):
        return False
    if any(c in tok for c in ("|", "  ")):        # table cells, prose runs
        return False
    if "/" in tok:
        # A slash alone is not enough: "notebook/section/title" and "Group/Subgroup/Section.one"
        # are conceptual hierarchies in prose. Require a real extension somewhere, or a path that
        # starts at a known repo-ish root.
        return tok.endswith(EXTS) or tok.split("/", 1)[0] in ("scripts", "lint", "hooks", "config",
                                                              "prompts", "skills", "tests", "docs",
                                                              "wiki", "bootstrap", "examples",
                                                              ".claude", "reference", "archetypes")
    return tok.endswith(EXTS)


def program_of(tok: str) -> str:
    """The one path a backticked COMMAND names: its program. A token without whitespace is itself.

    `x.py --draft y.md` -> `x.py`; `python x.py --flag` -> `x.py`; `python -m pkg` -> `pkg`
    (not path-shaped, so not checked). Checking the whole command line as one path reported real,
    present scripts as missing because their arguments came along.
    """
    parts = tok.split()
    if len(parts) < 2:
        return tok
    if parts[0].lower() in INTERPRETERS:
        rest = [p for p in parts[1:] if not p.startswith("-")]
        return rest[0] if rest and "-m" not in parts[1:2] else ""
    return parts[0]


def refs_in(path: str):
    """(reference, lineno) for each path-shaped backticked token not marked as an example."""
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh, 1):
            if EXEMPT.search(line):
                continue
            for m in BACKTICKED.finditer(line):
                if NEGATED_BEFORE.search(line[max(0, m.start() - 40):m.start()]) or \
                   GONE_AFTER.search(line[m.end():m.end() + 60]):
                    continue
                tok = program_of(m.group(1).strip()).rstrip(".,;:)")
                # Strip a leading ./ and any trailing slash so a directory reference resolves.
                cand = tok[2:] if tok.startswith("./") else tok
                if looks_like_path(cand):
                    out.append((cand.rstrip("/"), i))
    return out


def git_ignored(root: str, refs) -> set:
    """Which refs git ignores under root. Empty when root is not a git work tree or git is absent.

    NUL-separated bytes on purpose: text-mode stdin on Windows turns "\\n" into "\\r\\n", git then
    reads every path but the last as "<path>\\r", and nothing but the last one ever matches.
    """
    refs = sorted({r for r in refs if r})
    if not refs:
        return set()
    import subprocess
    try:
        p = subprocess.run(["git", "check-ignore", "-z", "--stdin"], cwd=root, capture_output=True,
                           input=b"\0".join(r.encode("utf-8") for r in refs), timeout=60)
    except (OSError, subprocess.SubprocessError):
        return set()
    if p.returncode not in (0, 1):          # 128: not a repository. Excuse nothing.
        return set()
    return {x.decode("utf-8", "replace").replace("\\", "/") for x in p.stdout.split(b"\0") if x}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skills-dir", action="append", default=None,
                    help="Directory of skill definitions (repeatable). "
                         "Default: $SKILL_REFS_DIRS, else <root>/skills and <root>/.claude/skills")
    ap.add_argument("--root", default=os.environ.get("VAULT_ROOT") or os.getcwd(),
                    help="Repo root that references resolve against.")
    ap.add_argument("--check", action="store_true", help="Exit 1 if any reference is missing.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    dirs = args.skills_dir
    if not dirs:
        env = os.environ.get("SKILL_REFS_DIRS")
        dirs = ([d.strip() for d in env.split(",") if d.strip()] if env
                else [os.path.join(root, "skills"), os.path.join(root, ".claude", "skills")])
    dirs = [d if os.path.isabs(d) else os.path.join(root, d) for d in dirs]
    present = [d for d in dirs if os.path.isdir(d)]
    if not present:
        # 2, not 0. "I found no skills to check" must never read as "every skill is fine".
        print(f"skill-refs-lint: NOT CONFIGURED (no skills directory at: {', '.join(dirs)})",
              file=sys.stderr)
        return 2

    # Basename index of the repo, built once. A skill that says `doc_extractors.py` is naming a real
    # file by its name rather than giving a path, and reporting that as missing is the noise that
    # gets a gate switched off. Resolving by basename accepts the reference wherever it lives.
    basenames = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [x for x in dirnames
                       if x not in {".git", ".venv", "node_modules", "__pycache__", ".obsidian"}]
        basenames.update(filenames)
        basenames.update(dirnames)

    findings, checked, files = [], 0, 0
    for d in present:
        for dirpath, _dirnames, filenames in os.walk(d):
            for fn in filenames:
                if not fn.endswith(".md"):
                    continue
                fpath = os.path.join(dirpath, fn)
                files += 1
                for ref, lineno in refs_in(fpath):
                    checked += 1
                    # Resolve against the repo root first, then relative to the skill's own folder,
                    # because skills legitimately write both "scripts/x.sh" and ".claude/scripts/x.sh".
                    if os.path.exists(os.path.join(root, ref)) or \
                       os.path.exists(os.path.join(dirpath, ref)) or \
                       os.path.basename(ref) in basenames:
                        continue
                    findings.append({"skill": os.path.relpath(fpath, root).replace(os.sep, "/"),
                                     "line": lineno, "ref": ref})

    # A path git IGNORES is runtime output (a log, a cache, a regenerable register): absent on a
    # fresh clone by design, present wherever the thing that writes it has run. Reporting it made the
    # verdict depend on which machine ran the lint. Excused, but COUNTED, never silently.
    ignored = git_ignored(root, [f["ref"] for f in findings])
    excused = [f for f in findings if f["ref"] in ignored]
    findings = [f for f in findings if f["ref"] not in ignored]

    if args.json:
        json.dump({"engine": "skill-refs-lint", "root": root,
                   "counts": {"skill_files": files, "refs_checked": checked,
                              "missing": len(findings), "excused_gitignored": len(excused)},
                   "findings": findings}, sys.stdout, indent=1)
        print()
    else:
        for f in findings:
            print(f"  MISSING  {f['skill']}:{f['line']}  ->  {f['ref']}")
        if findings:
            print(f"skill-refs-lint: {len(findings)} missing reference(s) across {files} skill "
                  f"file(s); {checked} reference(s) checked.")
            print("  A skill is an INSTRUCTION. An agent following a dead path improvises rather "
                  "than failing, so this is a correctness gate, not tidiness.")
        else:
            print(f"skill-refs-lint OK: {checked} reference(s) across {files} skill file(s), "
                  f"every one resolves")
        if excused:
            print(f"  {len(excused)} absent reference(s) excused because git ignores them "
                  f"(runtime output, absent on a fresh clone by design).")
    return 1 if (findings and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())
