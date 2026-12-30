param(
    [string]$Image = (Join-Path $env:USERPROFILE 'Downloads\Test_01.jpg'),
    [string]$OutputImage,
    [string]$ResultPath,
    [ValidateSet('claude','hymt')][string]$Translator = 'claude'
)

$ErrorActionPreference = 'Stop'
$imageFile = Get-Item -LiteralPath $Image
if ($imageFile.PSIsContainer) { throw 'Please choose a JPG or PNG file.' }


$configuration = @{
    detector = @{ detector = 'ctd' }
    ocr = @{ ocr = 'mocr'; use_mocr_merge = $true }
    force_simple_sort = $true
    translator = @{
        translator = $translator
        target_lang = 'CHT'
        no_text_lang_skip = $true
        enable_post_translation_check = $false
    }
    inpainter = @{ inpainter = 'none' }
    render = @{ renderer = 'none' }
}

if ($OutputImage) {
    $configuration.inpainter = @{inpainter='lama_large'; inpainting_size=1024}
    $configuration.render = @{font_color='000000:FFFFFF'}
    $destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputImage)
    if ($destination -eq $imageFile.FullName) { throw 'Choose a different output file.' }
}
Add-Type -AssemblyName System.Net.Http
$client = [System.Net.Http.HttpClient]::new()
$client.Timeout = [TimeSpan]::FromSeconds(1200)
$form = [System.Net.Http.MultipartFormDataContent]::new()
$endpoint = if ($OutputImage) { 'image' } else { 'json' }
$timer = [Diagnostics.Stopwatch]::StartNew()
try {
    $part = [System.Net.Http.ByteArrayContent]::new([IO.File]::ReadAllBytes($imageFile.FullName))
    $mime = if ($imageFile.Extension -eq '.png') { 'image/png' } else { 'image/jpeg' }
    $part.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::new($mime)
    $form.Add($part, 'image', $imageFile.Name)
    $form.Add([System.Net.Http.StringContent]::new(($configuration | ConvertTo-Json -Depth 6 -Compress)), 'config')
    $reply = $client.PostAsync("http://127.0.0.1:5003/translate/with-form/$endpoint", $form).GetAwaiter().GetResult()
    if (!$reply.IsSuccessStatusCode) {
        throw "Cotrans HTTP $([int]$reply.StatusCode): $($reply.Content.ReadAsStringAsync().GetAwaiter().GetResult())"
    }
    if ($OutputImage) {
        $bytes = $reply.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult()
        if ([BitConverter]::ToString($bytes,0,8) -ne '89-50-4E-47-0D-0A-1A-0A') { throw 'Expected a PNG image.' }
        [IO.File]::WriteAllBytes($destination,$bytes)
        return Get-Item -LiteralPath $destination
    }
    $response = $reply.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json
} finally {
    if ($reply) { $reply.Dispose() }
    $form.Dispose()
    $client.Dispose()
}
$timer.Stop()

$regions = @($response.translations | Where-Object { $_ })
if ($regions.Count -eq 0) { throw 'Cotrans returned no text regions.' }
$boxes = @($regions | ForEach-Object {
    [ordered]@{
        box = @($_.minX, $_.minY, $_.maxX, $_.maxY)
        text = $_.text
    }
})
$hasJapanese = @($boxes | Where-Object { $_.text.ja -or $_.text.JPN }).Count
$hasTraditional = @($boxes | Where-Object { $_.text.CHT }).Count
if ($hasJapanese -eq 0) { throw 'Cotrans returned no Japanese text.' }
if ($hasTraditional -eq 0) { throw 'Cotrans returned no Traditional Chinese translation.' }

$output = [ordered]@{
    image = $imageFile.Name
    translator = $translator
    seconds = [math]::Round($timer.Elapsed.TotalSeconds, 2)
    regions = $regions.Count
    japanese = $hasJapanese
    traditionalChinese = $hasTraditional
    boxes = $boxes
}
if ($ResultPath) {
    $output | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ResultPath -Encoding utf8
}
[pscustomobject]$output
