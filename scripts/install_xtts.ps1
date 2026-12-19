# F.R.I.D.A.Y. — OPTIONAL: install XTTS v2 for an offline IRISH-accent voice
#
# Piper (the default local voice) has no Irish voice.  The only offline route
# to an Irish female accent here is zero-shot cloning with coqui-tts XTTS v2
# from a 10-20 second reference clip that YOU supply.  See docs/VOICE.md first.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_xtts.ps1
#
# This is a large download (PyTorch + coqui-tts, then ~1.8 GB XTTS weights) and
# XTTS is slow on CPU.  It is not needed for the rest of F.R.I.D.A.Y.
#
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host ""
Write-Host "  F.R.I.D.A.Y. — optional XTTS v2 install (offline Irish voice cloning)" -ForegroundColor Cyan
Write-Host "  ---------------------------------------------------------------------" -ForegroundColor Cyan

$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) { Write-Host "  uv not found on PATH. Run scripts\setup.ps1 first." -ForegroundColor Red; exit 1 }

Write-Host "  [1/3] Installing coqui-tts + torch extras (this can take a while) ..." -ForegroundColor Green
& uv sync --extra dev --extra xtts
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Installing the xtts extra failed. coqui-tts wheels can lag behind new Python/torch releases;" -ForegroundColor Yellow
    Write-Host "  see docs/VOICE.md troubleshooting, or use the Piper/browser/edge options instead." -ForegroundColor Yellow
    exit $LASTEXITCODE
}

Write-Host "  [2/3] Checking the reference clip ..." -ForegroundColor Green
$ref = Join-Path $Root "models\voices\friday_irish_reference.wav"
$warm = $true
if (-not (Test-Path $ref)) {
    $warm = $false
    Write-Host ""
    Write-Host "  No reference clip yet at:" -ForegroundColor Yellow
    Write-Host "      $ref" -ForegroundColor White
    Write-Host ""
    Write-Host "  Record 10-20 seconds of one Irish female speaker: natural, unhurried speech,"
    Write-Host "  quiet room, no music, 24 kHz+ mono WAV.  Use your own voice, or a clip you"
    Write-Host "  have explicit permission to use.  Do not use copyrighted film/TV audio or"
    Write-Host "  clone someone without their consent."
    Write-Host ""
    Write-Host "  Tip: Windows Voice Recorder records .m4a; convert to WAV (e.g. Audacity)."
    Write-Host "  Then re-run this script to test and download the XTTS weights."
}

if ($warm) {
    Write-Host "  [3/3] Downloading XTTS v2 weights into models\tts and testing a line ..." -ForegroundColor Green
    & uv run python scripts\warmup_xtts.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  XTTS warm-up didn't finish. Check the messages above and docs/VOICE.md." -ForegroundColor Yellow
        exit $LASTEXITCODE
    }
    Write-Host ""
    Write-Host "  XTTS is ready. In config\friday.toml set:" -ForegroundColor Green
    Write-Host "      [voice]"
    Write-Host "      engine = `"xtts`"        # or keep `"auto`" — it prefers XTTS when ready"
    Write-Host "  Then restart F.R.I.D.A.Y. Expect several seconds per sentence on CPU."
} else {
    Write-Host ""
    Write-Host "  [3/3] Skipped XTTS weight download until the reference clip exists." -ForegroundColor Yellow
}
Write-Host ""
