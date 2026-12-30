param([switch]$Clear)
$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot '.env'
if ($Clear) {
    'ANTHROPIC_API_KEY=' | Set-Content -LiteralPath $file -Encoding ascii
} else {
    Start-Process notepad.exe -ArgumentList ('"' + $file + '"')
}
