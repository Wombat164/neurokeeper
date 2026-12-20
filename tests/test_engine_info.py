"""#82: every engine answers --info without running, and --search finds an engine from the task in plain words."""
import os
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS)
from neurokeeper.cli import ENGINES  # noqa: E402


def _nk(*args, **env):
    full = dict(os.environ)
    full.pop("NEUROKEEPER_ENGINE_PATH", None)
    full.update(env)
    return subprocess.run([sys.executable, "-m", "neurokeeper", *args], capture_output=True, text=True,
                          timeout=60, cwd=HARNESS, env=full)


def test_every_built_in_engine_answers_info_with_a_summary():
    sys.path.insert(0, os.path.join(HARNESS, "scripts"))
    from _engine_info import info
    empty = []
    for name, fn in ENGINES.items():
        d = info(os.path.join(HARNESS, "scripts", fn), name)
        if d.get("error") or not d["summary"] or not d.get("capability"):
            empty.append(name)
    assert empty == [], f"engines without a capability header or a docstring summary: {empty}"


def test_info_prints_and_never_runs_the_engine(tmp_path):
    engines = tmp_path / "engines"
    engines.mkdir()
    marker = tmp_path / "ran.txt"
    (engines / "acme-probe.py").write_text(
        "# @capability: acme-probe\n# @effect: writes a marker\n"
        '"""acme-probe.py -- write a marker file when run.\n\nUsage:\n    acme-probe.py\n"""\n'
        f"open({str(marker)!r}, 'w').write('ran')\n", encoding="utf-8")
    r = _nk("acme-probe", "--info", NEUROKEEPER_ENGINE_PATH=str(engines))
    assert r.returncode == 0, r.stderr
    assert "write a marker file when run." in r.stdout and "acme-probe" in r.stdout
    assert not marker.exists()


def test_search_ranks_the_engine_for_the_task_first():
    r = _nk("--search", "repair wikilinks after a note was renamed")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0].split()[0] == "relink"
    assert "--info" in r.stdout


def test_search_with_no_match_says_so_and_exits_1():
    r = _nk("--search", "zzqx")
    assert r.returncode == 1 and "no engine matches" in r.stdout
