$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (!(Test-Path models/Hy-MT3-1.8B-Q8_0.gguf)) { & ./Install-HyMT.ps1 }
    docker compose -f compose.ip.yaml up -d --build
    if ($LASTEXITCODE) { throw 'Docker startup failed' }
    Write-Host 'Open http://210.240.160.152:5003'
} finally { Pop-Location }
