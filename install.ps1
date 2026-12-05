# Install the unofficial crew CLI on Windows.
# A second run upgrades the tool already on this machine.
$ErrorActionPreference = "Stop"

$Repo = "git+https://github.com/emeffinsteve/crew-cli.git"
$Tool = "crew-cli"

function Fail([string]$Message) {
  Write-Error $Message
  exit 1
}

function Refresh-Path {
  $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;" + $env:Path
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  Write-Host "Installing uv..."
  try {
    irm https://astral.sh/uv/install.ps1 | iex
  } catch {
    Fail "The uv installer failed: $($_.Exception.Message)"
  }
  Refresh-Path
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  Fail "uv is not on PATH after install. Open a new terminal and run this again."
}

$listed = ""
try {
  $listed = uv tool list 2>&1 | Out-String
} catch {
  $listed = ""
}

if ($listed -match [regex]::Escape($Tool)) {
  Write-Host "Upgrading $Tool..."
  uv tool upgrade $Tool
  if ($LASTEXITCODE -ne 0) {
    uv tool install --force $Repo
    if ($LASTEXITCODE -ne 0) { Fail "Could not upgrade $Tool." }
  }
} else {
  Write-Host "Installing $Tool..."
  uv tool install $Repo
  if ($LASTEXITCODE -ne 0) { Fail "Could not install $Tool." }
}

uv tool update-shell
if ($LASTEXITCODE -ne 0) { Fail "Could not add crew to your shell config." }

Write-Host "If this terminal cannot find crew yet, open a new one."
Write-Host "Run: crew --help"
