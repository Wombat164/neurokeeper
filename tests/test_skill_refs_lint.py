"""A skill is an instruction. A path it names must exist, or an agent improvises instead of failing.

Measured before this gate existed: one skill referenced seven paths and four were absent. An agent
following a dead reference does not error, it works around it, and the operator reads the result as
a reasoning failure rather than a missing file.

The hard part is not detection, it is PRECISION. The first version of this lint flagged 80 of 107
references on a real suite, and a gate that is 75 percent noise gets switched off, which is worse
than no gate. So most of these tests pin the things that must NOT be reported.
"""
import importlib.util
import os

import pytest

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "skill-refs-lint.py")


def _load():
    spec = importlib.util.spec_from_file_location("srl", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _vault(tmp_path, skill_text, extra_files=()):
    root = tmp_path / "v"
    (root / ".claude" / "skills" / "demo").mkdir(parents=True)
    (root / ".claude" / "skills" / "demo" / "SKILL.md").write_text(skill_text, encoding="utf-8")
    for rel in extra_files:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    return root


def _run(root, *args):
    return _load().main(["--root", str(root), *args])


def test_a_missing_reference_is_reported_and_gates(tmp_path, capsys):
    root = _vault(tmp_path, "Run `scripts/nope.sh` to do the thing.\n")
    assert _run(root, "--check") == 1
    assert "scripts/nope.sh" in capsys.readouterr().out


def test_a_present_reference_passes(tmp_path):
    root = _vault(tmp_path, "Run `scripts/real.sh` to do the thing.\n",
                  extra_files=["scripts/real.sh"])
    assert _run(root, "--check") == 0


def test_the_exempt_marker_suppresses_a_deliberate_example(tmp_path):
    """A skill documenting what USED to be there must not fail its own gate."""
    root = _vault(tmp_path,
                  "This once advertised `scripts/gone.sh`. <!-- skill-refs: example -->\n")
    assert _run(root, "--check") == 0


@pytest.mark.parametrize("token", [
    "/ingest",                       # a slash command, not a path
    "/safe-read",
    ".json",                         # an extension being discussed
    ".example.yaml",
    "notebook/section/title",        # a conceptual hierarchy in prose
    "Group/Subgroup/Section.one",
    "-graph.ps1",                    # a prose fragment; no path component starts with "-"
    "https://example.invalid/x.py",  # a URL
    "<placeholder>/x.py",            # a placeholder
    "src/*.mmd",                     # a glob: cannot be stat'ed
])
def test_things_that_are_not_paths_are_not_reported(tmp_path, token):
    """Every one of these fired on a real suite and had to be suppressed by name."""
    root = _vault(tmp_path, f"See `{token}` for details.\n")
    assert _run(root, "--check") == 0, f"{token!r} was wrongly reported as a missing path"


def test_a_bare_filename_resolves_anywhere_in_the_repo(tmp_path):
    """`doc_extractors.py` names a real file by name rather than by path."""
    root = _vault(tmp_path, "The parser lives in `helper_module.py`.\n",
                  extra_files=["deep/nested/helper_module.py"])
    assert _run(root, "--check") == 0


@pytest.mark.parametrize("line", [
    "The files are named `*.model.yaml` (not `connections.yaml`).",
    "There is no `reference/playbook.md` copy, and there should not be.",
    "Use the new route instead of `scripts/old-route.sh`.",
    "A second generator, `scripts/view.py`, was deleted unused.",
    "The monolithic `connections.yaml` pattern is superseded by the split.",
])
def test_a_path_the_prose_says_is_absent_is_not_reported(tmp_path, line):
    """Negation is the opposite of an instruction: 'not `x`' tells the agent NOT to look for x."""
    root = _vault(tmp_path, line + "\n")
    assert _run(root, "--check") == 0, f"negated mention reported: {line!r}"


def test_a_path_that_is_not_negated_is_still_reported(tmp_path, capsys):
    """The negation rule must not swallow a plain instruction on the same kind of line."""
    root = _vault(tmp_path, "The files are named `*.model.yaml`; read `connections.yaml` first, "
                            "since the old layout is superseded.\n")
    assert _run(root, "--check") == 1
    assert "connections.yaml" in capsys.readouterr().out


@pytest.mark.parametrize("line,present", [
    ("Run `scripts/lint.py --draft kissed.md` after the pass.", "scripts/lint.py"),
    ("Run `python scripts/lint.py --check` first.", "scripts/lint.py"),
])
def test_a_command_line_checks_only_its_program(tmp_path, line, present):
    """A backticked command names one path, its program; its arguments are not paths to resolve."""
    root = _vault(tmp_path, line + "\n", extra_files=[present])
    assert _run(root, "--check") == 0


def test_a_command_whose_program_is_missing_is_still_reported(tmp_path, capsys):
    root = _vault(tmp_path, "Run `python scripts/gone.py --check` first.\n")
    assert _run(root, "--check") == 1
    assert "scripts/gone.py" in capsys.readouterr().out


def test_the_external_marker_exempts_a_path_in_another_checkout(tmp_path):
    root = _vault(tmp_path, "Format: `docs/graph-format.md` in the tool's clone. "
                            "<!-- skill-refs: external -->\n")
    assert _run(root, "--check") == 0


def test_an_elided_name_is_not_a_path(tmp_path):
    root = _vault(tmp_path, "See `...-roadmap-2026-09.md` in the docs folder.\n")
    assert _run(root, "--check") == 0


def _git(root, *args):
    import subprocess
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_gitignored_runtime_outputs_are_excused_but_counted(tmp_path, capsys):
    """Absent on a fresh clone BY DESIGN. Several at once: a text-mode stdin once broke all but one."""
    root = _vault(tmp_path, "Logs go to `reports/a.md`, `reports/b.md` and `cache/c.json`.\n")
    (root / ".gitignore").write_text("reports/\ncache/\n", encoding="utf-8")
    _git(root, "init", "-q")
    assert _run(root, "--check") == 0
    assert "3 absent reference(s) excused" in capsys.readouterr().out


def test_an_absent_path_git_does_not_ignore_still_fails(tmp_path, capsys):
    root = _vault(tmp_path, "Logs go to `reports/a.md`; run `scripts/gone.py`.\n")
    (root / ".gitignore").write_text("reports/\n", encoding="utf-8")
    _git(root, "init", "-q")
    assert _run(root, "--check") == 1
    out = capsys.readouterr().out
    assert "scripts/gone.py" in out and "reports/a.md" not in out.split("excused")[0]


def test_no_skills_directory_is_not_configured_not_clean(tmp_path):
    """2, not 0. 'I found nothing to check' must never read as 'everything is fine'."""
    root = tmp_path / "empty"
    root.mkdir()
    assert _run(root, "--check") == 2


def test_without_check_it_reports_but_does_not_gate(tmp_path):
    root = _vault(tmp_path, "Run `scripts/nope.sh`.\n")
    assert _run(root) == 0
