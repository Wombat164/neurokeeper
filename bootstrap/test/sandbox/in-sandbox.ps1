# Runs INSIDE Windows Sandbox at logon (start-sandbox.ps1 sets that up). A bare Windows 11: nothing installed first.
# Follows the runbook as a newcomer would: bootstrap twice (the second must change nothing), then a NEW process
# (PATH re-read, as the bootstrap tells the user) checks the tools, installs neurokeeper and runs its selftest.
param([switch]$After)
$log = "C:\nklog"
function Step($n) { Add-Content "$log\steps.txt" ("{0:HH:mm:ss} {1}" -f (Get-Date), $n) }
function Result($k, $v) { Add-Content "$log\steps.txt" ("RESULT {0} {1}" -f $k, $v) }
$projects = "$env:USERPROFILE\Projects"
$nk = "$projects\neurokeeper"

if (-not $After) {
  Start-Transcript -Path "$log\transcript.txt" -Force | Out-Null
  New-Item -ItemType Directory -Force $projects | Out-Null
  # A copy as a ZIP download would give it: no git metadata, no local virtualenv, no earlier results.
  & robocopy C:\nk $nk /E /NFL /NDL /NJH /NJS /NP /XD .git .venv venv node_modules out __pycache__ | Out-Null
  # One tiny public repo, so the clone step is exercised too.
  Set-Content "$projects\repos.txt" "https://github.com/octocat/Hello-World.git"
  foreach ($run in 1, 2) {
    Step "bootstrap run $run"
    $t = Measure-Command {
      & powershell -NoProfile -ExecutionPolicy Bypass -File "$nk\bootstrap\bootstrap.ps1" -ReposFile "$projects\repos.txt" -Root $projects *>&1 |
        Out-File "$log\bootstrap-$run.txt"
    }
    Result "bootstrap${run}_exit" $LASTEXITCODE
    Result "bootstrap${run}_seconds" ([int]$t.TotalSeconds)
  }
  Step "new process: tools, neurokeeper, selftest"
  & powershell -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath -After
  Step "done"
  Stop-Transcript | Out-Null
  Set-Content "$log\done" "done"
  exit 0
}

$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
foreach ($t in "python", "git", "node", "npm", "claude", "pwsh", "gh", "glab", "gitleaks", "uv", "pandoc", "rg") {
  $c = @(Get-Command $t -All -ErrorAction SilentlyContinue | Where-Object { $t -notlike "python*" -or $_.Source -notlike "*\Microsoft\WindowsApps\*" })
  Result $t ($c.Count -gt 0)
}
Result "repo_cloned" (Test-Path "$projects\Hello-World\.git")
Set-Location $nk
python -m pip install --quiet -e . *>&1 | Out-File "$log\pip.txt"; Result "pip_exit" $LASTEXITCODE
neurokeeper --list *>&1 | Out-File "$log\list.txt"; Result "neurokeeper_list_exit" $LASTEXITCODE
neurokeeper selftest *>&1 | Out-File "$log\selftest.txt"; Result "selftest_exit" $LASTEXITCODE
claude --version *>&1 | Out-File "$log\claude.txt"; Result "claude_version_exit" $LASTEXITCODE
