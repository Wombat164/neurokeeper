"""HARNESS_SCAN replaces the scanned folder list, so a consumer can shim this engine instead of forking it.

A consumer keeping its tools under other folder names used to need a private copy that differed only
in the SCAN list. These tests prove the override both includes what it names and excludes what it
does not, since an override that silently adds to the default would still leak the default folders.
"""
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "registry-generate.py")

HEADER = "# @capability:  {name}\n# @compute: deterministic\n# @effect: read-only\n"


def _plant(root, folder, name):
    d = os.path.join(root, folder)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + ".py"), "w", encoding="utf-8") as f:
        f.write(HEADER.format(name=name))


def _run(root, scan=None):
    env = dict(os.environ, HARNESS_ROOT=str(root))
    env.pop("HARNESS_SCAN", None)
    if scan is not None:
        env["HARNESS_SCAN"] = scan
    r = subprocess.run([sys.executable, ENGINE, "--json"], capture_output=True, text=True,
                       env=env, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_scan_override_includes_named_and_excludes_default(tmp_path):
    _plant(tmp_path, "tools", "cap-in-tools")
    _plant(tmp_path, "scripts", "cap-in-scripts")
    out = _run(tmp_path, scan="tools")
    assert "cap-in-tools" in out
    assert "cap-in-scripts" not in out


def test_unset_or_blank_keeps_default_list(tmp_path):
    _plant(tmp_path, "tools", "cap-in-tools")
    _plant(tmp_path, "scripts", "cap-in-scripts")
    for scan in (None, " , "):
        out = _run(tmp_path, scan=scan)
        assert "cap-in-scripts" in out
        assert "cap-in-tools" not in out
