"""bootstrap.ps1 must work on a bare Windows, which CI never sees.

GitHub's windows-latest image has python, git, node and winget preinstalled, so the Windows bootstrap job passed
while a bare machine (Windows Sandbox, 2026-12-20) got nothing: without winget the script stopped with a raw error;
with winget every install failed on the msstore source (no --source) and the script still exited 0; the Store's
python.exe stub counted as Python; the runbook started it with pwsh, which a bare Windows does not have. These checks
read the script, so they run everywhere; bootstrap/test/sandbox/ reruns the real thing on a bare Windows.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = (ROOT / "bootstrap" / "bootstrap.ps1").read_text(encoding="utf-8")
CODE = "\n".join(line for line in PS1.splitlines() if not line.lstrip().startswith("#"))


def test_it_runs_on_windows_powershell_5():
    assert not re.search(r"^#requires\s+-version\s+[67]", PS1, re.IGNORECASE | re.MULTILINE)
    assert "??" not in CODE and "?." not in CODE, "PowerShell 7 operators fail to parse on 5.1"


def test_every_winget_install_names_the_winget_source():
    installs = re.findall(r"winget install[^\n]*", CODE)
    assert installs, "no winget install found"
    assert all("--source winget" in line for line in installs), installs


def test_a_failed_install_is_noticed():
    body = CODE.split("function Install-WingetPackage", 1)[1].split("\nfunction ", 1)[0]
    assert "$LASTEXITCODE" in body
    assert "return $false" in body


def test_it_installs_winget_when_missing_instead_of_failing():
    assert "Repair-WinGetPackageManager" in CODE
    assert "App Installer" in PS1, "the fallback message names what to install by hand"


def test_the_store_python_stub_is_not_python():
    body = CODE.split("function Have", 1)[1].split("\nfunction ", 1)[0]
    assert "WindowsApps" in body


def test_success_means_the_required_tools_work():
    tail = CODE.split("if ($problems.Count -gt 0)", 1)[1]
    assert tail.index("exit 1") < tail.index("== DONE"), "a missing required tool must exit 1 before DONE"
    for tool in ("python", "git", "node"):
        assert re.search(rf"\$required = \[ordered\]@\{{[^}}]*\b{tool}\s*=", CODE), tool


def test_the_docs_do_not_start_it_with_pwsh():
    for doc in ("README.md", "bootstrap/RUNBOOK.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert not re.search(r"pwsh\s+-File\s+\S*bootstrap\.ps1", text), doc
