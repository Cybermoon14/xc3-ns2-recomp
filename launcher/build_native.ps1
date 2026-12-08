# Configure and build the game-independent runtime, then link with fresh XC3 objects.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$NxrtCheckout,
    [Parameter(Mandatory)][string]$Media,
    [Parameter(Mandatory)][string]$GraphicsSources,
    [Parameter(Mandatory)][string]$Validator,
    [Parameter(Mandatory)][string]$ClangCl,
    [Parameter(Mandatory)][string]$ExeFs,
    [Parameter(Mandatory)][string]$CpuOutput,
    [Parameter(Mandatory)][string]$Output,
    [string]$SdkExtraLifter,
    [string]$Nasm,
    [string]$Python,
    [string]$Glslang,
    [string]$VerifiedGenericRuntime,
    [int]$ParallelJobs = 0,
    [switch]$ProfileInstrumentation,
    [switch]$ConfigureOnly
)
$ErrorActionPreference = 'Stop'
if ($ParallelJobs -le 0) {
    $ParallelJobs = [Math]::Min(6, [Math]::Max(2, [int]([Environment]::ProcessorCount / 2)))
}

function Clear-StaleCMakeCacheIfRelocated {
    param([string]$BuildDir, [string]$SourceDir)
    $cache = Join-Path $BuildDir 'CMakeCache.txt'
    if (!(Test-Path -LiteralPath $cache -PathType Leaf)) { return }
    $expected = (Resolve-Path -LiteralPath $SourceDir).Path.Replace('\', '/').TrimEnd('/')
    $line = Select-String -LiteralPath $cache -Pattern '^CMAKE_HOME_DIRECTORY:INTERNAL=(.+)$' | Select-Object -First 1
    if ($null -eq $line) { return }
    $actual = $line.Matches[0].Groups[1].Value.Trim().Replace('\', '/').TrimEnd('/')
    if (![string]::Equals($actual, $expected, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Host "Resetting stale CMake cache in $BuildDir (source moved from '$actual' to '$expected')."
        Remove-Item -LiteralPath $cache -Force -ErrorAction SilentlyContinue
        $cmakeFiles = Join-Path $BuildDir 'CMakeFiles'
        if (Test-Path -LiteralPath $cmakeFiles) {
            Remove-Item -LiteralPath $cmakeFiles -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}
$repo = Split-Path -Parent $PSScriptRoot
$pin = '8f73e6044b2832d6418ec7a3a1552434c9d80c08'
$stampPath = Join-Path $NxrtCheckout '.ouroboros-pinned-commit.json'
if (Test-Path -LiteralPath $stampPath -PathType Leaf) {
    $stamp = Get-Content -LiteralPath $stampPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($stamp.commit -ne $pin) { throw "Unexpected pinned NXRT manifest commit: $($stamp.commit)" }
    foreach ($prop in $stamp.files.PSObject.Properties) {
        $f = Join-Path $NxrtCheckout $prop.Name
        if (!(Test-Path -LiteralPath $f -PathType Leaf)) { throw "Missing pinned NXRT file: $($prop.Name)" }
        if ((Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant() -ne $prop.Value.ToLowerInvariant()) {
            throw "Modified pinned NXRT file: $($prop.Name)"
        }
    }
} elseif ((git -C $NxrtCheckout rev-parse HEAD) -ne $pin -or
    (git -C $NxrtCheckout status --porcelain --untracked-files=no)) { throw 'Unexpected or modified NXRT source.' }
if (!$env:INCLUDE -or !$env:LIB) { throw 'Load an x64 clang-cl/MSVC and Windows SDK environment first.' }
$nxrt = Join-Path $NxrtCheckout 'third_party/fefw-recomp'
if (!$SdkExtraLifter) { $SdkExtraLifter = Join-Path $nxrt 'recomp' }
$native = Join-Path $Output 'native'
$generic = if ($VerifiedGenericRuntime) { (Resolve-Path -LiteralPath $VerifiedGenericRuntime).Path } else { Join-Path $Output "nxrt" }
$moduleTable = Join-Path $CpuOutput 'module_table.inc'
$objects = Join-Path $CpuOutput 'objects'
$artifactInputs = @($ClangCl,$Validator,$moduleTable,"$objects/build_manifest.json","$ExeFs/sdk","$Media/lib/avcodec.lib","$SdkExtraLifter/nxrecomp")
if ($ConfigureOnly) { $artifactInputs = $artifactInputs | Where-Object { $_ -notlike '*build_manifest.json' } }
foreach($p in $artifactInputs) { if (!(Test-Path -LiteralPath $p)) { throw "Missing verified build input: $p" } }
$common = @('-G','Ninja',"-DCMAKE_C_COMPILER=$ClangCl","-DCMAKE_CXX_COMPILER=$ClangCl",'-DCMAKE_BUILD_TYPE=Release')
& (Join-Path $repo "tools/prepare_m6_deps.ps1") -Output $GraphicsSources -VerifyOnly
$vendorSources = @()
foreach($name in 'SDL3','VULKAN_HEADERS','VMA','VOLK','IMGUI','ZSTD') {
    $path = Join-Path $GraphicsSources $name.ToLowerInvariant()
    $vendorSources += "-DFETCHCONTENT_SOURCE_DIR_$name=$path"
}
$nxrtArgs = @('-S',"$nxrt/runtime",'-B',$generic,
    '-DFETCHCONTENT_FULLY_DISCONNECTED=ON','-DNXRT_BUILD_TESTS=OFF','-DNXRT_BUILD_GAMES=OFF','-DNXRT_BUILD_GFX=ON',
    '-DNXRT_ASTC2BC7=OFF','-DNXRT_DAV1D=ON',"-DNXRT_FFMPEG_DIR=$Media",
    "-DNXRT_LIBVPX_INCLUDE=$Media/include","-DNXRT_LIBVPX_LIB=$Media/lib/vpx.lib",
    "-DNXRT_VORBIS_INCLUDE=$Media/include","-DNXRT_VORBIS_LIB=$Media/lib/vorbis.lib","-DNXRT_OGG_LIB=$Media/lib/ogg.lib")
if ($Nasm) { $nxrtArgs += "-DNXRT_NASM=$Nasm" }
if (!$VerifiedGenericRuntime) {
    Clear-StaleCMakeCacheIfRelocated -BuildDir $generic -SourceDir "$nxrt/runtime"
    & cmake @nxrtArgs @common @vendorSources
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($ConfigureOnly) { exit 0 }
    & cmake --build $generic --target nxrt nxrt_gfx --parallel $ParallelJobs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$settings = @(
    '-S',"$repo/runtime/windows_native",'-B',$native,
    "-DOUROBOROS_XC2_SOURCE_DIR=$NxrtCheckout", "-DOUROBOROS_MEDIA_DIR=$Media",
    "-DOUROBOROS_SPIRV_VALIDATOR=$Validator","-DOUROBOROS_SDK_EXTRA_LIFTER=$SdkExtraLifter",
    "-DOUROBOROS_MODULE_TABLE=$moduleTable","-DOUROBOROS_LIFTED_DIR=$objects",
    "-DOUROBOROS_GFX_DEPS=$GraphicsSources","-DOUROBOROS_NXRT_V036_DIR=$generic",
    "-DOUROBOROS_SDK_NSO=$ExeFs/sdk",'-DOUROBOROS_RUNTIME_V036=ON','-DOUROBOROS_PLAY_UI=ON',
    '-DOUROBOROS_TPOOL_MULTISNAP=ON','-DOUROBOROS_R3_TEMPORAL=ON','-DOUROBOROS_R3_DISPATCH=ON',
    '-DOUROBOROS_R3_SDK_HLE=ON','-DOUROBOROS_R3_NVN=ON','-DOUROBOROS_R3_GFX_RECOVERY=ON',
    '-DOUROBOROS_R5_STABILITY=ON','-DOUROBOROS_R6_PROMPTS=ON','-DOUROBOROS_R7_UI_CATALOG=ON',
    '-DOUROBOROS_SDK_EXTRA_ENTRIES=ON','-DOUROBOROS_SPIRV_XFB_FIX=ON')
if ($Python) { $settings += "-DPython3_EXECUTABLE=$Python" }
if ($Glslang) { $settings += "-DOUROBOROS_GLSLANG=$Glslang" }
if ($ProfileInstrumentation) {
    $resource = (& $ClangCl /clang:-print-resource-dir).Trim()
    $profileRuntime = Join-Path $resource "lib/windows/clang_rt.profile-x86_64.lib"
    if (!(Test-Path -LiteralPath $profileRuntime -PathType Leaf)) { throw "The selected clang-cl has no profiling runtime." }
    $settings += @("-DOUROBOROS_R3_PGO_GEN=ON", "-DLLVM_PROFILE_RT=$profileRuntime")
}
Clear-StaleCMakeCacheIfRelocated -BuildDir $native -SourceDir "$repo/runtime/windows_native"
& cmake @settings @common
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& cmake --build $native --target xc3 --parallel $ParallelJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# This codec helper has no game inputs. Build it locally with the pinned source.
$textureSource = Join-Path $nxrt 'tools/textures/src'
$textureTools = Join-Path $Output 'texture-tools'
New-Item -ItemType Directory -Path $textureTools -Force | Out-Null
$textureTools = (Resolve-Path -LiteralPath $textureTools).Path
Push-Location -LiteralPath $textureTools
try {
    & $ClangCl /nologo /std:c++20 /O2 /EHsc /LD "/I$textureSource" "$repo/tools/r6_bc7_bridge.cpp" "$textureSource/bc7e_cpp.cpp" '/Fe:r8_bc7.dll'
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Copy-Item -LiteralPath "$nxrt/tools/textures/licenses/LICENSE.bc7enc_rdo" -Destination $textureTools
} finally {
    Pop-Location
}
Get-FileHash -LiteralPath "$native/xc3.exe" -Algorithm SHA256
