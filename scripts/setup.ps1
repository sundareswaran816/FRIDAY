# F.R.I.D.A.Y. — one-time setup (Windows, PowerShell)
# Installs Python dependencies with uv, then downloads the local speech models.
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
#
param(
    [switch]$SkipModels,
    [switch]$WithEdge
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host ""
Write-Host "  F.R.I.D.A.Y. setup" -ForegroundColor Cyan
Write-Host "  ------------------" -ForegroundColor Cyan

# 1. uv -----------------------------------------------------------------------
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    Write-Host "  uv was not found on PATH." -ForegroundColor Yellow
    Write-Host "  Install it (official installer), reopen PowerShell, and run this script again:"
    Write-Host "      powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`"" -ForegroundColor White
    Write-Host "  Or:  winget install --id=astral-sh.uv -e"
    exit 1
}
Write-Host "  [1/4] uv found: $($uv.Source)" -ForegroundColor Green

# 2. Python environment ---------------------------------------------------------
Write-Host "  [2/4] Installing Python 3.13 + dependencies (uv sync --extra dev) ..." -ForegroundColor Green
$syncArgs = @("sync", "--extra", "dev")
if ($WithEdge) { $syncArgs += @("--extra", "edge") }
& uv @syncArgs
if ($LASTEXITCODE -ne 0) { Write-Host "  uv sync failed." -ForegroundColor Red; exit $LASTEXITCODE }

# 3. Speech models (one-time online download) ------------------------------------
if ($SkipModels) {
    Write-Host "  [3/4] Skipping model download (-SkipModels)." -ForegroundColor Yellow
} else {
    Write-Host "  [3/4] Downloading Piper voice + faster-whisper model (one-time, needs internet) ..." -ForegroundColor Green
    & uv run python scripts\download_voices.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  Model download had errors - run 'uv run python scripts\download_voices.py' again when online." -ForegroundColor Yellow
        Write-Host "  Text skills still work; the browser voice is used until Piper is present." -ForegroundColor Yellow
    }
}

# 4. Optional local brain --------------------------------------------------------
Write-Host "  [4/4] Checking for Ollama (optional local LLM) ..." -ForegroundColor Green
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if ($ollama) {
    Write-Host "  Ollama found. Model list:" -ForegroundColor Green
    try {
        $models = & ollama list 2>$null
        $models | ForEach-Object { Write-Host "      $_" }
    } catch { }
    Write-Host "  If you don't have a chat model yet, run:  powershell -ExecutionPolicy Bypass -File scripts\pull-models.ps1"
} else {
    Write-Host "  Ollama not found - that's fine. Instant skills work without it." -ForegroundColor Yellow
    Write-Host "  For open-ended chat, install Ollama from https://ollama.com then run scripts\pull-models.ps1"
}

Write-Host ""
Write-Host "  Setup finished. Start F.R.I.D.A.Y.:" -ForegroundColor Cyan
Write-Host "      uv run friday" -ForegroundColor White
Write-Host "  or  powershell -ExecutionPolicy Bypass -File scripts\start.ps1" -ForegroundColor White
Write-Host "  HUD: http://127.0.0.1:8765  (loopback only)" -ForegroundColor DarkGray
Write-Host ""
