# Run bootstrap.ps1 on a bare Windows 11 in Windows Sandbox (free, disposable; Windows 11 Pro or Enterprise with the
# "Windows Sandbox" feature on). Runs on the host, in Windows PowerShell 5.1 or 7:
#   powershell -ExecutionPolicy Bypass -File bootstrap\test\sandbox\start-sandbox.ps1 [-MemoryMB 2560]
# The repository is mapped read-only; results land in bootstrap\test\sandbox\out\<time>\ (steps.txt, one RESULT line
# per check, and a 'done' marker). Close the Sandbox window when done: everything inside it is discarded.
# Only one Sandbox runs at a time, and it needs that much free memory: with less, it hangs while starting.
param([int]$MemoryMB = 2560)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $PSCommandPath
$repo = (Resolve-Path (Join-Path $here "..\..\..")).Path
$out = Join-Path $here ("out\" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Force $out | Out-Null
if (Get-Process WindowsSandbox* -ErrorAction SilentlyContinue) {
  Write-Host "A Windows Sandbox is already running; close it first (only one can run at a time)." -ForegroundColor Red
  exit 1
}
$wsb = Join-Path $out "run.wsb"
@"
<Configuration>
  <MemoryInMB>$MemoryMB</MemoryInMB>
  <Networking>Enable</Networking>
  <vGPU>Disable</vGPU>
  <MappedFolders>
    <MappedFolder><HostFolder>$repo</HostFolder><SandboxFolder>C:\nk</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$out</HostFolder><SandboxFolder>C:\nklog</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\nk\bootstrap\test\sandbox\in-sandbox.ps1</Command></LogonCommand>
</Configuration>
"@ | Set-Content -Encoding UTF8 $wsb
Start-Process (Join-Path $env:WINDIR "System32\WindowsSandbox.exe") -ArgumentList $wsb
Write-Host "Started. Results: $out (steps.txt; 'done' appears when finished)."
