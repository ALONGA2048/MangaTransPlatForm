$ErrorActionPreference = 'Stop'
$folder = Join-Path $PSScriptRoot 'models'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$name = 'Hy-MT3-1.8B-Q8_0.gguf'
$model = Join-Path $folder $name
$hash = '03e246991a57d31fe01ac203331e032eabd327ffd0098e570411b811f6119af8'
if (Test-Path -LiteralPath $model) {
    if ((Get-FileHash -LiteralPath $model).Hash -ne $hash) { throw 'Existing model failed SHA256 verification.' }
} else {
    curl.exe -fL --retry 3 -o "$model.part" "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main/$name"
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath "$model.part").Hash -ne $hash) { throw 'Download or SHA256 check failed.' }
    Rename-Item -LiteralPath "$model.part" -NewName $name
}
Write-Host 'Hy-MT3 Q8_0 verified. Run Start-Cotrans.ps1 to start both services.'
