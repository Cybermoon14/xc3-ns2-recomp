[CmdletBinding()]
param(
    [string]$Output = (Join-Path (Split-Path -Parent $PSScriptRoot) 'local/m6-deps'),
    [string]$LocalCache,
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$target = [IO.Path]::GetFullPath($Output)
if (!$VerifyOnly) { New-Item -ItemType Directory -Force -Path $target | Out-Null }
$existing = Join-Path $env:LOCALAPPDATA 'nxrt/deps'
$packages = @(
    @('sdl3', 'SDL3-3.4.18.tar.gz', 'https://github.com/libsdl-org/SDL/releases/download/release-3.4.18/SDL3-3.4.18.tar.gz', '9c75cf16330322c217dedd2e0609f1124f1b54b8633e763467b4684d0f4334a3'),
    @('imgui', 'v1.92.9b.zip', 'https://codeload.github.com/ocornut/imgui/zip/refs/tags/v1.92.9b', 'e1c46d676c2bcb7ced847ba27f50553e33a19db97b3cadaec7f8be64449139f8'),
    @('vma', 'v3.4.0.zip', 'https://codeload.github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator/zip/refs/tags/v3.4.0', 'ce9a61ea5e72284ac9ccc152c214eef381ab57bfd7383f20232e5a652e3afda6'),
    @('zstd', 'zstd-1.5.7.tar.gz', 'https://github.com/facebook/zstd/releases/download/v1.5.7/zstd-1.5.7.tar.gz', 'eb33e51f49a15e023950cd7825ca74a4a2b43db8354825ac24fc1b7ee09e6fa3'),
    @('vulkan_headers', 'Vulkan-Headers-vulkan-sdk-1.4.363.0.zip', 'https://codeload.github.com/KhronosGroup/Vulkan-Headers/zip/refs/tags/vulkan-sdk-1.4.363.0', 'f4be95220ff0ee0b1c620301ff4fe9ae48592d71f4c30f2d5c571351a153ae81'),
    @('volk', 'volk-vulkan-sdk-1.4.363.0.zip', 'https://codeload.github.com/zeux/volk/zip/refs/tags/vulkan-sdk-1.4.363.0', '889b90fdcbe9cee7b118339d640c6895b7be5c920d309c44b744692063275b3d')
)
function Test-Sha256([string]$Path, [string]$Expected) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $fs = [IO.File]::OpenRead($Path)
        try { $bytes = $sha.ComputeHash($fs) } finally { $fs.Dispose() }
    } finally { $sha.Dispose() }
    return (([BitConverter]::ToString($bytes)).Replace("-", "").ToLowerInvariant() -ceq $Expected.ToLowerInvariant())
}
foreach ($entry in $packages) {
    $key,$filename,$url,$digest = $entry
    $archive = Join-Path $target $filename
    $bundled = if ($LocalCache) { Join-Path $LocalCache $filename } else { $null }
    $old = Join-Path $existing $filename
    if (-not (Test-Path -LiteralPath $archive)) {
        if ($VerifyOnly) { throw "Missing pinned source archive: $filename" }
        if ($bundled -and (Test-Sha256 $bundled $digest)) {
            Copy-Item -LiteralPath $bundled -Destination $archive
        } elseif ((Test-Path -LiteralPath $old -PathType Leaf) -and (Test-Sha256 $old $digest)) {
            Copy-Item -LiteralPath $old -Destination $archive
        } else {
            $partial = "$archive.part"
            & curl.exe -fsSL --retry 2 --max-time 60 --output $partial $url
            if ($LASTEXITCODE -ne 0 -or !(Test-Sha256 $partial $digest)) {
                throw "Download or digest verification failed for $key"
            }
            Move-Item -LiteralPath $partial -Destination $archive
        }
    }
    if (!(Test-Sha256 $archive $digest)) { throw "Mismatched dependency $archive" }
    $source = Join-Path $target $key
    $receipt = Join-Path $source '.verified-archive'
    if (-not (Test-Path -LiteralPath $receipt) -or (Get-Content -Raw -LiteralPath $receipt).Trim() -ine $digest) {
        if ($VerifyOnly) { throw "Missing or mismatched extraction receipt: $key" }
        New-Item -ItemType Directory -Force -Path $source | Out-Null
        # The ignored Zstandard CLI test fixtures contain unsupported Unix symlinks.
        & tar.exe -xmf $archive -C $source --strip-components=1 --exclude '*tests/cli-tests/bin/*'
        if ($LASTEXITCODE -ne 0) { throw "Could not extract pinned package $key" }
        Set-Content -LiteralPath $receipt -Value $digest -Encoding ascii
    }
    Write-Host "$key SHA-256 $digest"
}
