#!/usr/bin/env pwsh
# neurokeeper fresh-PC bootstrap (Windows). Idempotent: skips what is already present.
# Installs the headless toolchain, then clones the repos listed in your private repos config.
# Runs on the Windows PowerShell 5.1 every Windows has, so a bare machine needs nothing first:
#   powershell -ExecutionPolicy Bypass -File bootstrap.ps1 [-ReposFile path\to\repos.txt] [-Root C:\Users\<you>\Projects]
# GUI + auth + Obsidian-plugin steps are MANUAL -- see RUNBOOK.md. Does NOT touch private/sensitive content.
# Exit 0 only when every required tool works at the end; otherwise exit 1 with what is missing and what to do.
param(
  [string]$ReposFile = "$PSScriptRoot\repos.txt",
  [string]$Root = "$env:USERPROFILE\Projects",
  # Everything (voidtools) is an optional file-name index for Windows; nothing in the engines needs it.
  [switch]$WithEverything = ($env:NEUROKEEPER_WITH_EVERYTHING -eq "1")
)
$ErrorActionPreference = "Stop"
$problems = New-Object System.Collections.Generic.List[string]

function Update-SessionPath {
  # winget installs change the machine and user PATH; this session keeps its old copy until it is re-read.
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}

function Have($n) {
  # A fresh Windows has python.exe and python3.exe stubs under WindowsApps that only open the Store
  # (exit 9009): for those two, a command that resolves only there does not count as present. (winget itself
  # is a real alias in the same folder, so the filter applies to python alone.)
  $cmds = @(Get-Command $n -All -ErrorAction SilentlyContinue)
  if ($n -like "python*") { $cmds = @($cmds | Where-Object { $_.Source -notlike "*\Microsoft\WindowsApps\*" }) }
  return $cmds.Count -gt 0
}

function Install-WingetPackage($id) {
  # --source winget: on a fresh machine the msstore source fails (terms, region), and winget then installs
  # NOTHING because it will not choose between sources. The result is checked: a failed install is reported.
  & winget install --id $id -e --source winget --accept-source-agreements --accept-package-agreements --disable-interactivity -h
  $rc = $LASTEXITCODE
  # 0x8A15002B: no newer version (already installed); 0x8A150061: already installed.
  if ($rc -eq 0 -or $rc -eq -1978335189 -or $rc -eq -1978335135) { return $true }
  Write-Host ("  winget could not install {0} (exit 0x{1:X8})" -f $id, $rc) -ForegroundColor Yellow
  return $false
}

function Install-Winget {
  # Windows 11 normally has winget (App Installer); a fresh install before the Store updates, Windows Sandbox
  # and some managed machines do not. Microsoft's documented route: the Microsoft.WinGet.Client module.
  Write-Host "  winget is missing: installing it with Microsoft.WinGet.Client (Repair-WinGetPackageManager)..."
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Install-PackageProvider -Name NuGet -MinimumVersion 2.8.5.201 -Force -Scope CurrentUser | Out-Null
    Install-Module Microsoft.WinGet.Client -Force -Scope CurrentUser -Repository PSGallery | Out-Null
    Import-Module Microsoft.WinGet.Client
    Repair-WinGetPackageManager -Latest -Force | Out-Null
  } catch {
    Write-Host ("  could not install winget: {0}" -f $_.Exception.Message) -ForegroundColor Red
  }
  Update-SessionPath
  return (Have winget)
}

Write-Host "== 0. winget ==" -ForegroundColor Cyan
if (Have winget) { Write-Host "  ok  winget" }
elseif (-not (Install-Winget)) {
  Write-Host "winget is not available and could not be installed." -ForegroundColor Red
  Write-Host "Install 'App Installer' from the Microsoft Store (or ask your administrator), open a new window, and run this again."
  exit 1
}

Write-Host "== 1. headless toolchain (winget) ==" -ForegroundColor Cyan
# Required: the engines and the rest of this script need them. Optional: warned about, never fatal.
$required = [ordered]@{ python = "Python.Python.3.14"; git = "Git.Git"; node = "OpenJS.NodeJS" }
$optional = [ordered]@{
  gh = "GitHub.cli"; pandoc = "JohnMacFarlane.Pandoc"; pwsh = "Microsoft.PowerShell"; uv = "astral-sh.uv"
  rg = "BurntSushi.ripgrep.MSVC"; glab = "GLab.GLab"; gitleaks = "Gitleaks.Gitleaks"
}
if ($WithEverything) {
  $optional["es"] = "voidtools.Everything.Cli"
  if (Get-Service Everything -ErrorAction SilentlyContinue) { Write-Host "  ok  Everything" }
  else { Write-Host "  installing Everything..."; [void](Install-WingetPackage "voidtools.Everything") }
} else { Write-Host "  skip Everything (opt-in: -WithEverything)" }

foreach ($set in @($required, $optional)) {
  foreach ($k in @($set.Keys)) {
    if (Have $k) { Write-Host "  ok  $k"; continue }
    Write-Host "  installing $k..."
    [void](Install-WingetPackage $set[$k])
  }
}
Update-SessionPath
foreach ($k in @($required.Keys)) {
  if (-not (Have $k)) { $problems.Add("$k is missing: winget install --id $($required[$k]) -e --source winget") }
}
foreach ($k in @($optional.Keys)) {
  if (-not (Have $k)) { Write-Host "  optional $k is missing: winget install --id $($optional[$k]) -e --source winget" -ForegroundColor Yellow }
}

Write-Host "== 2. Claude Code + python deps ==" -ForegroundColor Cyan
if (Have claude) { Write-Host "  ok  claude" }
elseif (Have npm) {
  & npm install -g "@anthropic-ai/claude-code"
  Update-SessionPath
  if (-not (Have claude)) { $problems.Add("Claude Code did not install: npm install -g @anthropic-ai/claude-code") }
} else { $problems.Add("npm is missing, so Claude Code was not installed (Node.js above)") }
if (Have python) {
  & python -m pip install --quiet --upgrade pyyaml
  if ($LASTEXITCODE -ne 0) { $problems.Add("pip could not install pyyaml: python -m pip install pyyaml") }
}

Write-Host "== 3. clone repos ==" -ForegroundColor Cyan
if (-not (Test-Path $Root)) { New-Item -ItemType Directory -Force $Root | Out-Null }
if (Test-Path $ReposFile) {
  if (-not (Have git)) { $problems.Add("repos not cloned: git is missing") }
  else {
    Get-Content $ReposFile | Where-Object { $_ -and -not $_.StartsWith("#") } | ForEach-Object {
      $url = $_.Trim(); $name = [IO.Path]::GetFileNameWithoutExtension($url)
      $dest = Join-Path $Root $name
      if (Test-Path $dest) { Write-Host "  ok  $name" }
      else {
        Write-Host "  cloning $name..."
        & git clone -- $url $dest
        if ($LASTEXITCODE -ne 0) { $problems.Add("could not clone $url") }
      }
    }
  }
} else {
  Write-Host "  no repos file ($ReposFile) -- copy repos.example.txt -> repos.txt and fill your repo URLs" -ForegroundColor Yellow
}

if ($problems.Count -gt 0) {
  Write-Host "`n== NOT DONE: fix these, open a new window, and run this again (it skips what is done): ==" -ForegroundColor Red
  foreach ($p in $problems) { Write-Host "  - $p" }
  exit 1
}

Write-Host "`n== DONE (automated part). Open a NEW window (PATH changed), then the MANUAL steps -- see RUNBOOK.md: ==" -ForegroundColor Green
Write-Host "  - auth:  gh auth login ; glab auth login ; claude (login)"
Write-Host "  - install Obsidian (winget install Obsidian.Obsidian --source winget) + community plugins (Tag Wrangler, Linter[configure!], Frontmatter Smith, Git)"
Write-Host "  - restore Claude memory: clone the memory repo into ~/.claude/projects/<env>/memory ; pull _shared/"
Write-Host "  - install this harness as a plugin: /plugin marketplace add https://github.com/Wombat164/neurokeeper ; /plugin install neurokeeper"
exit 0
