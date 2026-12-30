$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (!(Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
    if (Test-Path -LiteralPath 'models/Hy-MT3-1.8B-Q8_0.gguf' -PathType Leaf) {
        docker compose --env-file .env.example up -d --force-recreate
    } else {
        Write-Warning 'Missing Hy-MT3 weights. Starting Claude only. Run Install-HyMT.ps1 to restore local inference.'
        docker compose --env-file .env.example up -d --force-recreate cotrans
    }
    if ($LASTEXITCODE) { throw 'Cotrans failed to start.' }
} finally {
    Pop-Location
}
