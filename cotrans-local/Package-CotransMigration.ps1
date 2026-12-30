param(
    [string]$Container = 'manga-cotrans-local',
    [string]$OutputRoot = (Join-Path $env:LOCALAPPDATA 'CotransMigration')
)
$ErrorActionPreference = 'Stop'
$kit = Join-Path $PSScriptRoot 'migration'
$tag = 'cotrans-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
$working = Join-Path $OutputRoot "$tag.working"
$release = Join-Path $OutputRoot $tag
$remote = "/tmp/$tag"
$python = (Get-Command python.exe -ErrorAction Stop).Source
$docker = (Get-Command docker.exe -ErrorAction Stop).Source
$tar = (Get-Command tar.exe -ErrorAction Stop).Source

function Check-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step exited with $LASTEXITCODE." }
}

$wasRunning = & $docker inspect --format '{{.State.Running}}' $Container
Check-Exit 'Docker inspect'
if ($wasRunning -ne 'true') { throw "Start $Container before exporting." }
$image = & $docker inspect --format '{{.Config.Image}}' $Container
Check-Exit 'Read pinned worker image'
if ($image -notmatch '@sha256:[a-f0-9]{64}$') { throw 'Expected a pinned Cotrans base image.' }

[void](New-Item -ItemType Directory -Path $OutputRoot -Force)
[void](New-Item -ItemType Directory -Path $working)
$owner = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $working /inheritance:r /grant:r ("${owner}:(OI)(CI)F") | Out-Null
Check-Exit 'Protect staging directory'
try {
    Write-Host 'Creating a consistent snapshot of the live library...'
    Get-Content -LiteralPath (Join-Path $kit 'export-library.py') -Raw -Encoding utf8 |
        & $docker exec -i -w /app $Container python - $remote
    Check-Exit 'Snapshot library'
    & $docker cp ("${Container}:$remote") (Join-Path $working 'library-data')
    Check-Exit 'Copy snapshot to Windows'

    Write-Host 'Preparing workbench and worker files...'
    $web = Join-Path $working 'workbench'
    $worker = Join-Path $working 'cotrans-update'
    & $python -X utf8 (Join-Path $kit 'assemble.py') (Join-Path $PSScriptRoot 'local-app') $kit $web $worker $image
    Check-Exit 'Prepare independent services'
    foreach ($bundle in 'workbench','library-data','cotrans-update') {
        $archive = Join-Path $working "$bundle.tar.gz"
        & $tar -czf $archive -C $working $bundle
        Check-Exit "Build $bundle archive"
    }

    Write-Host 'Verifying archive contents, SQLite and media hashes...'
    & $python -X utf8 (Join-Path $kit 'verify-bundles.py') $working
    Check-Exit 'Verify three archives'
    $hashes = Get-ChildItem -LiteralPath $working -Filter '*.tar.gz' | Sort-Object Name | ForEach-Object {
        $sha = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$sha  $($_.Name)"
    }
    [IO.File]::WriteAllText((Join-Path $working 'SHA256SUMS'), (($hashes -join "`n") + "`n"), [Text.Encoding]::ASCII)

    # Remove only staging artifacts created above, after validating their absolute paths.
    $parent = [IO.Path]::GetFullPath($working)
    foreach ($bundle in 'workbench','library-data','cotrans-update') {
        $path = (Resolve-Path -LiteralPath (Join-Path $working $bundle)).Path
        if ([IO.Path]::GetDirectoryName($path) -ne $parent) { throw "Unexpected staging path: $path" }
        Remove-Item -LiteralPath $path -Recurse -Force
    }
    Move-Item -LiteralPath $working -Destination $release
    Write-Host "Verified release: $release"
} finally {
    & $docker exec $Container python -c 'import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)' $remote
    if (Test-Path -LiteralPath $working) { Write-Host "Staging retained for troubleshooting: $working" }
}
