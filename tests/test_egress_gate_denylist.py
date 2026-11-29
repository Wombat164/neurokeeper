"""egress-gate must honour every entry of a denylist written in the documented format.

denylist-audit requires a trailing `# example:` comment on each regex entry, so a list that passes
the audit carries one on every line. egress-gate kept that comment as part of the pattern, so a
pattern could only match text that also contained the comment itself: no regex entry ever fired, and
a list the audit certified as fully live let everything it described through. Each test here has
both shapes: the entry blocks what it names, and the gate still passes text it does not name.
"""
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "egress-gate.py")
BS = chr(92)


def _run(tmp_path, lines, text):
    d = tmp_path / "denylist.txt"
    d.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "EGRESS_GATE_CONFIG"}
    env["EGRESS_DENYLIST"] = str(d)
    return subprocess.run([sys.executable, ENGINE, "--text", text],
                          capture_output=True, text=True, timeout=90, env=env, cwd=tmp_path)


def test_a_regex_entry_with_an_example_comment_blocks_what_it_names(tmp_path):
    r = _run(tmp_path, [f"regex:{BS}bACME-{BS}d{{4}}{BS}b    # example: ACME-1234"], "ref ACME-9876")
    assert r.returncode != 0, r.stdout + r.stderr


def test_the_same_entry_passes_text_it_does_not_name(tmp_path):
    r = _run(tmp_path, [f"regex:{BS}bACME-{BS}d{{4}}{BS}b    # example: ACME-1234"], "ref ACME-12")
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_literal_entry_with_an_example_comment_blocks(tmp_path):
    r = _run(tmp_path, ["Examplecorp    # example: Examplecorp"], "built for examplecorp")
    assert r.returncode != 0, r.stdout + r.stderr


def test_a_bare_hash_inside_a_literal_is_kept(tmp_path):
    """Only `# example:` is a comment; a literal may contain '#'."""
    r = _run(tmp_path, ["C#7"], "the C#7 build")
    assert r.returncode != 0, r.stdout + r.stderr
