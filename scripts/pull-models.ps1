# F.R.I.D.A.Y. — pull a local chat model for Ollama (optional, one-time online)
#
#   powershell -ExecutionPolicy Bypass -File scripts\pull-models.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\pull-models.ps1 -Model "qwen2.5:1.5b-instruct"
#   powershell -ExecutionPolicy Bypass -File scripts\pull-models.ps1 -Tiny     # 0.5B, fast on any CPU
#
# F.R.I.D.A.Y. auto-picks whichever installed model matches its [llm].fallbacks
# list, so any of the names below works with no config change.
#
param(
    [string]$Model = "",
    [switch]$Tiny
)

$ErrorActionPreference = "Stop"
if ($Tiny -and -not $Model) { $Model = "qwen2.5:0.5b-instruct" }
if (-not $Model) { $Model = "qwen2.5:3b-instruct" }

$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    Write-Host "  Ollama is not installed or not on PATH." -ForegroundColor Yellow
    Write-Host "  Install it from https://ollama.com/download/windows, reopen PowerShell, then run this again."
    exit 1
}

Write-Host ""
Write-Host "  Pulling Ollama model: $Model" -ForegroundColor Cyan
Write-Host "  (one-time download; afterwards the brain runs fully offline)"
Write-Host ""
& ollama pull $Model
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Pull failed. Is the Ollama service reachable? Try: ollama list" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "  Installed models:" -ForegroundColor Green
& ollama list

Write-Host ""
Write-Host "  F.R.I.D.A.Y. will detect it automatically on the next /api/status check." -ForegroundColor Green
Write-Host "  Good picks for CPU-only machines:" -ForegroundColor DarkGray
Write-Host "      qwen2.5:3b-instruct   balanced quality/speed (~1.9 GB)"
Write-Host "      qwen2.5:1.5b-instruct faster, lighter (~1.0 GB)"
Write-Host "      qwen2.5:0.5b-instruct fastest, for low-end PCs (~0.4 GB)"
Write-Host ""
