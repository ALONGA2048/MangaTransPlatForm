# Windows PowerShell 5.1 / PowerShell 7. Run in an interactive terminal.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
$stage = 'ec2'
$created = $false
try {
    $zip = Join-Path $env:ProgramFiles '7-Zip\7z.exe'
    if (!(Test-Path $zip)) { $zip = (Get-Command 7z.exe).Source }
    if (!(Test-Path -LiteralPath .env -PathType Leaf)) { throw 'Missing .env' }
    $lines = [IO.File]::ReadAllLines((Resolve-Path .env).Path)
    if ($lines.Count -ne 1 -or $lines[0] -notmatch '^ANTHROPIC_API_KEY=sk-ant-[!-~]+$') {
        throw 'Expected only ANTHROPIC_API_KEY=sk-ant-... in .env (no quotes).'
    }
    $lines = $null
    $service = 'manga-cotrans-local'
    $image = docker inspect $service --format '{{.Config.Image}}'
    if ($LASTEXITCODE -or !$image) { throw 'Cannot inspect local Cotrans.' }
    $yaml = Get-Content -Raw -Encoding utf8 compose.yaml
    if (!$yaml.Contains("image: $image") -or !$yaml.Contains('      - cache:/app/models/translators/nllb')) {
        throw 'Unexpected Compose configuration.'
    }
    $files = @()
    foreach ($match in [regex]::Matches($yaml,'(?m)^      - \./(local-app/[^:]+):/app/')) {
        $file = $match.Groups[1].Value
        if ($file -eq 'local-app/server/desk' -and (Test-Path "$file/home.html")) {
            # Bundle UI assets only. Local reading material stays on the desktop.
            foreach ($asset in (Get-ChildItem -LiteralPath $file -File)) {
                if ($asset.Extension -in '.html','.js','.css','.png') {
                    $files += "$file/$($asset.Name)"
                }
            }
            continue
        }
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
        $files += $file
    }
    if (!$files.Count) { throw 'Missing application mounts.' }
    New-Item -ItemType Directory -Path $stage -ErrorAction Stop | Out-Null
    $created = $true
    $yaml = $yaml.Replace('cpus: 4','cpus: 2').Replace('THREADS: "3"','THREADS: "2"')
    $yaml = $yaml.Replace('      - ./','      - ../')
    $yaml = $yaml.Substring(0,$yaml.IndexOf('      - cache:/app/models/translators/nllb')) + @'
      - ./models:/app/models/translators/nllb:ro
      - ./models/detection:/app/models/detection:ro
      - ./models/ocr:/app/models/ocr:ro
      - results:/app/result
volumes:
  results:
'@
    [IO.File]::WriteAllText("$PSScriptRoot\ec2\compose.yaml",$yaml,[Text.UTF8Encoding]::new($false))
    $tar = "$PSScriptRoot\ec2\models.tar"
    $proc = New-Object Diagnostics.Process
    $proc.StartInfo.FileName = (Get-Command docker.exe).Source
    $proc.StartInfo.Arguments = "exec $service tar -C /app/models/translators/nllb -cf - detection ocr models--kha-white--manga-ocr-base"
    $proc.StartInfo.UseShellExecute = $false
    $proc.StartInfo.RedirectStandardOutput = $true
    Write-Host 'Exporting CTD and Manga OCR ...'
    $stream = [IO.File]::OpenWrite($tar)
    try {
        [void]$proc.Start()
        $proc.StandardOutput.BaseStream.CopyTo($stream)
        $proc.WaitForExit()
        if ($proc.ExitCode -ne 0) { throw 'Model export failed' }
    } finally {
        $stream.Dispose()
        $proc.Dispose()
    }
    $out = Join-Path $env:USERPROFILE ("Downloads\Cotrans-EC2-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.7z')
    if (Test-Path -LiteralPath $out) { throw 'Archive already exists' }
    Write-Host 'Enter a new archive password twice. Do NOT enter the API key here.'
    & $zip a -t7z -mx=1 -mhe=on -p $out .env @files ec2/compose.yaml ec2/models.tar
    if ($LASTEXITCODE) { throw 'Archive creation failed. Do not upload partial files.' }
    Write-Host 'Enter the archive password again to verify.'
    & $zip t -p $out
    if ($LASTEXITCODE) { throw 'Archive verification failed.' }
    Get-FileHash -Algorithm SHA256 -LiteralPath $out | Format-List Path,Hash
} finally {
    if ($created) {
        foreach ($item in 'ec2/models.tar','ec2/compose.yaml') {
            if (Test-Path -LiteralPath $item) { Remove-Item -LiteralPath $item -Force }
        }
        if (!(Get-ChildItem -Force -LiteralPath ec2)) { Remove-Item -LiteralPath ec2 }
    }
    Pop-Location
}

