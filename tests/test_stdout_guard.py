"""The --json contract must survive native code writing to fd 1 (issue #56).

The real failure: a PDF backend wrote "MuPDF error: ..." straight onto file descriptor 1 ahead of
the machine summary. The engine wrote correct files and exited 0; only the caller broke, on
json.load.

Redirecting sys.stdout is the obvious wrong fix, because native code writes to the DESCRIPTOR. So
the tests that matter write via os.write(1, ...) rather than print().

They also run in a SUBPROCESS, and that is not incidental. Under pytest, sys.stdout is a capture
object whose fileno is not 1, so an in-process assertion about fd 1 measures the test runner rather
than the code under test. Three tests were red for exactly that reason before the point landed,
which is the same sampling-frame error as looking for a defect only where the instrument can see.
"""
import importlib.util
import io
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = HERE / "scripts"
MOD = SCRIPTS / "_stdout_guard.py"


def _load():
    spec = importlib.util.spec_from_file_location("nk_sg", MOD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sg = _load()

PRELUDE = "\n".join([
    "import io, os, sys",
    f"sys.path.insert(0, {str(SCRIPTS)!r})",
    "import importlib.util",
    f"spec = importlib.util.spec_from_file_location('sg', {str(MOD)!r})",
    "sg = importlib.util.module_from_spec(spec); spec.loader.exec_module(sg)",
    "",
])


def _sub(body: str):
    r = subprocess.run([sys.executable, "-c", PRELUDE + body],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r


def test_fd_level_writes_are_captured_not_leaked():
    """The whole point: os.write(1, ...) is what a C library does, and print() is not."""
    r = _sub("sink = io.StringIO()\n"
             "with sg.fd_captured(sink):\n"
             "    os.write(1, b'MuPDF error: syntax error\\n')\n"
             "sys.stderr.write('CAPTURED:' + sink.getvalue())\n")
    assert "CAPTURED:MuPDF error: syntax error" in r.stderr
    assert "MuPDF" not in r.stdout


def test_python_level_prints_are_captured_too():
    r = _sub("sink = io.StringIO()\n"
             "with sg.fd_captured(sink):\n"
             "    print('chatty library')\n"
             "sys.stderr.write('CAPTURED:' + sink.getvalue())\n")
    assert "CAPTURED:chatty library" in r.stderr
    assert "chatty library" not in r.stdout


def test_stdout_works_again_after_the_block():
    r = _sub("with sg.fd_captured(io.StringIO()):\n"
             "    os.write(1, b'noise\\n')\n"
             "os.write(1, b'after the block\\n')\n")
    assert r.stdout.strip() == "after the block"
    assert "noise" not in r.stdout


def test_the_descriptor_is_restored_even_when_the_block_raises():
    r = _sub("sink = io.StringIO()\n"
             "try:\n"
             "    with sg.fd_captured(sink):\n"
             "        os.write(1, b'before the error\\n')\n"
             "        raise ValueError('boom')\n"
             "except ValueError:\n"
             "    pass\n"
             "os.write(1, b'still working\\n')\n"
             "sys.stderr.write('CAPTURED:' + sink.getvalue())\n")
    assert r.stdout.strip() == "still working"
    assert "CAPTURED:before the error" in r.stderr


def test_noise_is_re_emitted_rather_than_discarded():
    """Silently dropping a library's diagnostics trades a loud failure for a quiet one."""
    r = _sub("sink = io.StringIO()\n"
             "with sg.fd_captured(sink):\n"
             "    os.write(1, b'cannot find ExtGState resource\\n')\n"
             "sys.stderr.write('CAPTURED:' + sink.getvalue().strip())\n")
    assert "CAPTURED:cannot find ExtGState resource" in r.stderr


def test_nothing_is_emitted_when_nothing_was_written():
    sink = io.StringIO()
    with sg.fd_captured(sink):
        pass
    assert sink.getvalue() == ""


def test_disabled_is_a_true_no_op():
    """So a caller can wrap unconditionally and decide by flag."""
    sink = io.StringIO()
    with sg.fd_captured(sink, enabled=False):
        pass
    assert sink.getvalue() == ""


def test_captured_so_far_lets_a_caller_inspect_mid_block():
    r = _sub("with sg.fd_captured(io.StringIO()) as so_far:\n"
             "    os.write(1, b'first\\n')\n"
             "    seen = so_far()\n"
             "sys.stderr.write('MID:' + seen.strip())\n")
    assert "MID:first" in r.stderr


def test_end_to_end_stdout_parses_while_the_noise_reaches_stderr():
    """The actual contract: the WHOLE of stdout parses, and the diagnostics are not lost."""
    r = _sub("import json\n"
             "with sg.json_safe(True):\n"
             "    os.write(1, b'MuPDF error: cannot find ExtGState resource\\n')\n"
             "sys.stdout.write(json.dumps({'engine': 'demo', 'counts': {'scanned': 3}}))\n")
    assert json.loads(r.stdout)["counts"]["scanned"] == 3, "stdout must parse in full"
    assert "MuPDF error" in r.stderr, "the library's diagnostics must survive, on stderr"


def test_without_the_guard_the_contract_breaks():
    """Negative control: prove the failure is real, so the fix is not guarding a phantom."""
    code = ("import json, os, sys\n"
            "os.write(1, b'MuPDF error: cannot find ExtGState resource\\n')\n"
            "sys.stdout.write(json.dumps({'ok': True}))\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    try:
        json.loads(r.stdout)
        raise AssertionError("expected unguarded stdout to be unparseable")
    except json.JSONDecodeError:
        pass
