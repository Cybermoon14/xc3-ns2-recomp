# Detect host build prerequisites and provision pinned official upstream dependencies into -DepsRoot.
[CmdletBinding()]
param(
    [string]$DepsRoot,
    [string]$Media,
    [string]$OutputDescriptor,
    [switch]$CheckOnly,
    [switch]$SkipPythonPackages,
    [switch]$SkipGitClones,
    [switch]$SkipTranslator,
    [switch]$Json
)
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PinnedNxrtRepo = "https://github.com/weile10000/xc2-ns2-recomp.git"
$PinnedNxrtCommit = "8f73e6044b2832d6418ec7a3a1552434c9d80c08"
$PinnedLifterCommit = "80620fe41f735471f03b67b99972a6233fe43557"
$PinnedNsoRepo = "https://github.com/jmars125/xc3-recomp.git"
$PinnedNsoCommit = "3a3253024d68035a188cae7f6b7edd92df08d1c0"

$WinSdkVersion = "10.0.26100.4948"
$WinSdkDirVer = "10.0.26100.0"
$SpirvPkg = @{
    Name = "mingw-w64-ucrt-x86_64-spirv-tools-3~1.4.363.0-1-any.pkg.tar.zst"
    Url  = "https://mirror.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-spirv-tools-3~1.4.363.0-1-any.pkg.tar.zst"
    Sha  = "d31d67fe918aeee21d1e930fd96360856a60146d23094e4ae8baf071a4049aaa"
}
$MsysMediaPkgs = @(
    @{ Id="libvpx";        Name="mingw-w64-ucrt-x86_64-libvpx-1.17.0-1-any.pkg.tar.zst";        Sha="8ff6919dbb88ea26ce28d22fd81d6f0d6e200cf56a4dd81ffc2d33124fe98024" },
    @{ Id="libvorbis";     Name="mingw-w64-ucrt-x86_64-libvorbis-1.3.7-2-any.pkg.tar.zst";     Sha="a585e7dae2dca8b2eb9b3ead04c3f35cce70513da3601865034402d18e5409dc" },
    @{ Id="libogg";        Name="mingw-w64-ucrt-x86_64-libogg-1.3.6-1-any.pkg.tar.zst";        Sha="110a34239e8f122da15e041b2601e2f3c6d4c909d738bdf978700601e0f64449" },
    @{ Id="libwinpthread"; Name="mingw-w64-ucrt-x86_64-libwinpthread-14.0.0.r777.g38da246f8-1-any.pkg.tar.zst"; Sha="742c7fedbc9b519dca35186e19bd657ff5204b2b76f135bdcb9de1387ab0f146" }
)
$FfmpegUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl-shared.zip"

function Find-Exe([string[]]$Candidates) {
    foreach ($item in $Candidates) {
        if (!$item) { continue }
        if (Test-Path -LiteralPath $item -PathType Leaf) {
            return (Resolve-Path -LiteralPath $item).Path
        }
        $cmd = Get-Command $item -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and (Test-Path -LiteralPath $cmd.Source -PathType Leaf)) {
            return (Resolve-Path -LiteralPath $cmd.Source).Path
        }
    }
    return $null
}

function Download-Checked([string]$Url, [string]$Dest, [string]$ExpectedSha256 = "") {
    New-Item -ItemType Directory -Path (Split-Path -Parent $Dest) -Force | Out-Null
    if (Test-Path -LiteralPath $Dest -PathType Leaf) {
        if (!$ExpectedSha256 -or ((Get-FileHash -LiteralPath $Dest -Algorithm SHA256).Hash -ieq $ExpectedSha256)) {
            return
        }
        Remove-Item -LiteralPath $Dest -Force
    }
    $part = "$Dest.part"
    Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
    Write-Host "[provision] Downloading $Url ..."
    & curl.exe --fail --silent --show-error --location --retry 3 --connect-timeout 20 -o $part $Url
    if ($LASTEXITCODE -ne 0) { throw "Download failed for $Url (curl exit $LASTEXITCODE)." }
    if ($ExpectedSha256) {
        $got = (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($got -ne $ExpectedSha256.ToLowerInvariant()) {
            Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
            throw "SHA-256 mismatch for $(Split-Path -Leaf $Dest): expected $ExpectedSha256, got $got."
        }
    }
    Move-Item -LiteralPath $part -Destination $Dest -Force
}

function Detect-HostTools([string]$Root) {
    $vsInstall = $null
    $msvcRoot = $null
    $clangCl = $null
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio/Installer/vswhere.exe"
    if (Test-Path -LiteralPath $vswhere -PathType Leaf) {
        $vsInstall = (& $vswhere -latest -products "*" -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | Select-Object -First 1)
        if ($vsInstall) {
            $versionFile = Join-Path $vsInstall "VC/Auxiliary/Build/Microsoft.VCToolsVersion.default.txt"
            if (Test-Path -LiteralPath $versionFile -PathType Leaf) {
                $vcVer = (Get-Content -LiteralPath $versionFile -Raw).Trim()
                $candidateMsvc = Join-Path $vsInstall "VC/Tools/MSVC/$vcVer"
                if (Test-Path -LiteralPath $candidateMsvc -PathType Container) { $msvcRoot = $candidateMsvc }
            }
            $vsClang = Join-Path $vsInstall "VC/Tools/Llvm/x64/bin/clang-cl.exe"
            if (Test-Path -LiteralPath $vsClang -PathType Leaf) { $clangCl = $vsClang }
        }
    }
    if (!$clangCl) {
        $clangCl = Find-Exe @("clang-cl.exe", "C:\Program Files\LLVM\bin\clang-cl.exe")
    }

    $sdkRoot = $null; $sdkVer = $null; $sdkInclude = $null; $sdkLibrary = $null; $sdkBin = $null
    foreach ($regPath in @(
        "HKLM:/SOFTWARE/Microsoft/Windows Kits/Installed Roots",
        "HKLM:/SOFTWARE/WOW6432Node/Microsoft/Windows Kits/Installed Roots"
    )) {
        $kits = Get-ItemProperty $regPath -ErrorAction SilentlyContinue
        if ($kits -and $kits.KitsRoot10 -and (Test-Path -LiteralPath $kits.KitsRoot10 -PathType Container)) {
            $sdkRoot = $kits.KitsRoot10
            break
        }
    }
    if (!$sdkRoot) {
        $fallbackKit = Join-Path ${env:ProgramFiles(x86)} "Windows Kits/10"
        if (Test-Path -LiteralPath $fallbackKit -PathType Container) { $sdkRoot = $fallbackKit }
    }
    if ($sdkRoot -and (Test-Path -LiteralPath (Join-Path $sdkRoot "Include") -PathType Container)) {
        $sdkVer = Get-ChildItem -LiteralPath (Join-Path $sdkRoot "Include") -Directory |
            Where-Object { $_.Name -match "^10\.0\.\d+\.\d+$" } |
            Sort-Object { [version]$_.Name } -Descending |
            Where-Object {
                (Test-Path -LiteralPath (Join-Path $sdkRoot "Include/$($_.Name)/um/Windows.h") -PathType Leaf) -and
                (Test-Path -LiteralPath (Join-Path $sdkRoot "Lib/$($_.Name)/um/x64/kernel32.lib") -PathType Leaf)
            } |
            Select-Object -First 1 -ExpandProperty Name
        if ($sdkVer) {
            $sdkInclude = Join-Path $sdkRoot "Include/$sdkVer"
            $sdkLibrary = Join-Path $sdkRoot "Lib/$sdkVer"
            $sdkBin = Join-Path $sdkRoot "bin/$sdkVer/x64"
        }
    }
    # Check provisioned NuGet Windows SDK inside DepsRoot if system SDK is incomplete
    if (!$sdkInclude -and $Root) {
        $nuInc = Join-Path $Root "winsdk/microsoft.windows.sdk.cpp/c/Include/$WinSdkDirVer"
        $nuLib = Join-Path $Root "winsdk/microsoft.windows.sdk.cpp.x64/c"
        $nuBin = Join-Path $Root "winsdk/microsoft.windows.sdk.cpp/c/bin/$WinSdkDirVer/x64"
        if ((Test-Path -LiteralPath (Join-Path $nuInc "um/Windows.h") -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $nuLib "um/x64/kernel32.lib") -PathType Leaf)) {
            $sdkInclude = (Resolve-Path -LiteralPath $nuInc).Path
            $sdkLibrary = (Resolve-Path -LiteralPath $nuLib).Path
            $sdkBin = (Resolve-Path -LiteralPath $nuBin).Path
            $sdkVer = "$WinSdkDirVer (provisioned)"
        }
    }

    $spirvCandidates = @()
    if ($Root) { $spirvCandidates += (Join-Path $Root "spirv-tools/ucrt64/bin/spirv-val.exe") }
    if ($env:VULKAN_SDK) { $spirvCandidates += (Join-Path $env:VULKAN_SDK "Bin/spirv-val.exe") }
    $spirvCandidates += "spirv-val.exe"

    $dotnetExe = Find-Exe @("dotnet.exe", "C:\Program Files\dotnet\dotnet.exe")
    $dotnetHas10 = $false
    if ($dotnetExe) {
        $sdks = & $dotnetExe --list-sdks 2>$null
        if ($sdks -match "^10\.") { $dotnetHas10 = $true }
    }

    $pythonExe = Find-Exe @(
        "python.exe",
        (Join-Path $env:LOCALAPPDATA "Programs/Python/Python311/python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs/Python/Python312/python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs/Python/Python313/python.exe")
    )

    $provGraphics = ($Root -and (Test-Path -LiteralPath (Join-Path $Root "graphics/sdl3") -PathType Container))
    $provNxrt = ($Root -and (Test-Path -LiteralPath (Join-Path $Root "nxrt/third_party/fefw-recomp/runtime/CMakeLists.txt") -PathType Leaf))
    $provLifter = ($Root -and (Test-Path -LiteralPath (Join-Path $Root "lifter/third_party/fefw-recomp/recomp/nxrecomp/__main__.py") -PathType Leaf))
    $provNso = ($Root -and (Test-Path -LiteralPath (Join-Path $Root "nso-reader/recomp") -PathType Container))
    $provMedia = ($Root -and (Test-Path -LiteralPath (Join-Path $Root "media/bin/avcodec-63.dll") -PathType Leaf) -and (Test-Path -LiteralPath (Join-Path $Root "media/lib/vpx.lib") -PathType Leaf))
    $provTranslator = ($Root -and (Test-Path -LiteralPath (Join-Path $Root "translator/build/bin/Release/net10.0/spirv_harness.exe") -PathType Leaf))
    $toolchainFile = if ($Root -and (Test-Path -LiteralPath (Join-Path $Root "toolchain.local.json") -PathType Leaf)) { (Resolve-Path -LiteralPath (Join-Path $Root "toolchain.local.json")).Path } else { $null }

    return [ordered]@{
        python          = $pythonExe
        dotnet_sdk_10   = if ($dotnetHas10) { $dotnetExe } else { $null }
        git             = Find-Exe @("git.exe", "C:\Program Files\Git\cmd\git.exe")
        cmake           = Find-Exe @("cmake.exe", "C:\Program Files\CMake\bin\cmake.exe")
        ninja           = Find-Exe @("ninja.exe")
        nasm            = Find-Exe @("nasm.exe", "C:\Program Files\NASM\nasm.exe")
        pwsh            = Find-Exe @((Join-Path $PSHOME "pwsh.exe"), "pwsh.exe")
        clang_cl        = $clangCl
        msvc_root       = $msvcRoot
        sdk_ver         = $sdkVer
        sdk_include     = $sdkInclude
        sdk_library     = $sdkLibrary
        sdk_bin         = $sdkBin
        spirv_val       = Find-Exe $spirvCandidates
        graphics_ready  = $provGraphics
        nxrt_ready      = $provNxrt
        lifter_ready    = $provLifter
        nso_ready       = $provNso
        media_ready     = $provMedia
        translator_ready= $provTranslator
        toolchain_json  = $toolchainFile
    }
}

function Ensure-PinnedCheckout([string]$Url, [string]$Commit, [string]$Dest, [bool]$Submodules) {
    if (Test-Path -LiteralPath (Join-Path $Dest ".git")) {
        $head = (& git -C $Dest rev-parse HEAD 2>$null).Trim()
        if ($head -eq $Commit) {
            Write-Host "[provision] Verified existing checkout at $Dest ($Commit)"
            return
        }
        throw "Existing directory $Dest is at '$head', expected pinned commit '$Commit'. Choose a clean -DepsRoot."
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $Dest) -Force | Out-Null
    Write-Host "[provision] Cloning $Url -> $Dest ($Commit)..."
    & git clone --no-checkout $Url $Dest
    if ($LASTEXITCODE -ne 0) { throw "git clone failed for $Url" }
    & git -C $Dest checkout --detach $Commit
    if ($LASTEXITCODE -ne 0) { throw "git checkout failed for $Commit in $Dest" }
    if ($Submodules) {
        & git -C $Dest submodule update --init --recursive
        if ($LASTEXITCODE -ne 0) { throw "git submodule update failed in $Dest" }
    }
}

function Provision-WinSdk([string]$Root) {
    $sdkDir = Join-Path $Root "winsdk"
    $incCheck = Join-Path $sdkDir "microsoft.windows.sdk.cpp/c/Include/$WinSdkDirVer/um/Windows.h"
    $libCheck = Join-Path $sdkDir "microsoft.windows.sdk.cpp.x64/c/um/x64/kernel32.lib"
    if ((Test-Path -LiteralPath $incCheck -PathType Leaf) -and (Test-Path -LiteralPath $libCheck -PathType Leaf)) {
        Write-Host "[provision] Verified provisioned Windows SDK $WinSdkDirVer."
        return
    }
    New-Item -ItemType Directory -Path $sdkDir -Force | Out-Null
    foreach ($pkg in @("microsoft.windows.sdk.cpp", "microsoft.windows.sdk.cpp.x64")) {
        $nupkg = Join-Path $sdkDir "$pkg.$WinSdkVersion.zip"
        $url = "https://api.nuget.org/v3-flatcontainer/$pkg/$WinSdkVersion/$pkg.$WinSdkVersion.nupkg"
        Download-Checked -Url $url -Dest $nupkg
        $target = Join-Path $sdkDir $pkg
        New-Item -ItemType Directory -Path $target -Force | Out-Null
        Write-Host "[provision] Extracting official $pkg ($WinSdkVersion)..."
        & tar.exe -xf $nupkg -C $target
        if ($LASTEXITCODE -ne 0) { throw "Failed extracting $pkg." }
        Remove-Item -LiteralPath $nupkg -Force -ErrorAction SilentlyContinue
    }
    if (!(Test-Path -LiteralPath $incCheck -PathType Leaf) -or !(Test-Path -LiteralPath $libCheck -PathType Leaf)) {
        throw "Provisioned Windows SDK layout incomplete after extraction."
    }
}

function Provision-SpirvTools([string]$Root) {
    $dir = Join-Path $Root "spirv-tools"
    $valExe = Join-Path $dir "ucrt64/bin/spirv-val.exe"
    if (Test-Path -LiteralPath $valExe -PathType Leaf) {
        Write-Host "[provision] Verified provisioned spirv-val.exe."
        return $valExe
    }
    $archive = Join-Path $dir $SpirvPkg.Name
    Download-Checked -Url $SpirvPkg.Url -Dest $archive -ExpectedSha256 $SpirvPkg.Sha
    & tar.exe -xmf $archive -C $dir ucrt64/bin/spirv-val.exe ucrt64/bin/spirv-dis.exe ucrt64/bin/libSPIRV-Tools.dll ucrt64/bin/libSPIRV-Tools-shared.dll
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting SPIRV-Tools archive." }
    Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
    if (!(Test-Path -LiteralPath $valExe -PathType Leaf)) { throw "spirv-val.exe missing after extraction." }
    return (Resolve-Path -LiteralPath $valExe).Path
}

function Provision-MediaKit([string]$Root, [string]$MsvcBin) {
    $mediaDir = Join-Path $Root "media"
    $readyCheck = @(
        "bin/avcodec-63.dll","bin/avutil-61.dll","bin/swresample-7.dll",
        "bin/libvpx-1.dll","bin/libvorbis-0.dll","bin/libogg-0.dll","bin/libwinpthread-1.dll",
        "lib/avcodec.lib","lib/avutil.lib","lib/vpx.lib","lib/vorbis.lib","lib/ogg.lib"
    ) | Where-Object { !(Test-Path -LiteralPath (Join-Path $mediaDir $_) -PathType Leaf) }
    if ($readyCheck.Count -eq 0) {
        Write-Host "[provision] Verified provisioned media development kit at $mediaDir."
        return $mediaDir
    }
    foreach ($sub in @("bin","include","lib","licenses","downloads")) {
        New-Item -ItemType Directory -Path (Join-Path $mediaDir $sub) -Force | Out-Null
    }

    # 1. Official FFmpeg shared GPL build (avcodec-63, avutil-61, swresample-7 + headers + .lib + license)
    $ffZip = Join-Path $mediaDir "downloads/ffmpeg-master-latest-win64-gpl-shared.zip"
    Download-Checked -Url $FfmpegUrl -Dest $ffZip
    $ffUnpack = Join-Path $mediaDir "downloads/ffmpeg-unpack"
    if (Test-Path -LiteralPath $ffUnpack) { Remove-Item -LiteralPath $ffUnpack -Recurse -Force }
    New-Item -ItemType Directory -Path $ffUnpack -Force | Out-Null
    Write-Host "[provision] Extracting official FFmpeg shared development bundle..."
    & tar.exe -xf $ffZip -C $ffUnpack
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting FFmpeg zip." }
    $ffRoot = Get-ChildItem -LiteralPath $ffUnpack -Directory | Select-Object -First 1
    if (!$ffRoot) { throw "Unexpected FFmpeg archive structure." }
    foreach ($dll in @("avcodec-63.dll","avutil-61.dll","swresample-7.dll")) {
        $src = Join-Path $ffRoot.FullName "bin/$dll"
        if (!(Test-Path -LiteralPath $src -PathType Leaf)) { throw "FFmpeg archive does not contain required $dll." }
        Copy-Item -LiteralPath $src -Destination (Join-Path $mediaDir "bin/$dll") -Force
    }
    foreach ($lib in @("avcodec.lib","avutil.lib","swresample.lib")) {
        $src = Join-Path $ffRoot.FullName "lib/$lib"
        if (Test-Path -LiteralPath $src -PathType Leaf) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $mediaDir "lib/$lib") -Force
        }
    }
    foreach ($inc in @("libavcodec","libavutil","libswresample")) {
        $src = Join-Path $ffRoot.FullName "include/$inc"
        if (Test-Path -LiteralPath $src -PathType Container) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $mediaDir "include") -Recurse -Force
        }
    }
    $ffLic = Join-Path $ffRoot.FullName "LICENSE.txt"
    if (Test-Path -LiteralPath $ffLic -PathType Leaf) {
        Copy-Item -LiteralPath $ffLic -Destination (Join-Path $mediaDir "licenses/FFMPEG-LICENSE.txt") -Force
    }
    Remove-Item -LiteralPath $ffUnpack -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $ffZip -Force -ErrorAction SilentlyContinue

    # 2. Official MSYS2 UCRT64 libvpx, libvorbis, libogg, libwinpthread (SHA-256 verified)
    $msysStage = Join-Path $mediaDir "downloads/msys"
    New-Item -ItemType Directory -Path $msysStage -Force | Out-Null
    foreach ($pkg in $MsysMediaPkgs) {
        $arch = Join-Path $msysStage $pkg.Name
        Download-Checked -Url "https://mirror.msys2.org/mingw/ucrt64/$($pkg.Name)" -Dest $arch -ExpectedSha256 $pkg.Sha
        & tar.exe -xmf $arch -C $msysStage ucrt64
        if ($LASTEXITCODE -ne 0) { throw "Failed extracting $($pkg.Name)." }
        Remove-Item -LiteralPath $arch -Force -ErrorAction SilentlyContinue
    }
    $u = Join-Path $msysStage "ucrt64"
    foreach ($dll in @("libvpx-1.dll","libvorbis-0.dll","libogg-0.dll","libwinpthread-1.dll")) {
        Copy-Item -LiteralPath (Join-Path $u "bin/$dll") -Destination (Join-Path $mediaDir "bin/$dll") -Force
    }
    foreach ($inc in @("vpx","vorbis","ogg")) {
        Copy-Item -LiteralPath (Join-Path $u "include/$inc") -Destination (Join-Path $mediaDir "include") -Recurse -Force
    }
    $libMap = @{ "libvpx.dll.a"="vpx.lib"; "libvorbis.dll.a"="vorbis.lib"; "libogg.dll.a"="ogg.lib" }
    foreach ($k in $libMap.Keys) {
        Copy-Item -LiteralPath (Join-Path $u "lib/$k") -Destination (Join-Path $mediaDir "lib/$($libMap[$k])") -Force
    }
    if (Test-Path -LiteralPath (Join-Path $u "share/licenses") -PathType Container) {
        Get-ChildItem -LiteralPath (Join-Path $u "share/licenses") | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $mediaDir "licenses") -Recurse -Force
        }
    }
    Remove-Item -LiteralPath (Join-Path $mediaDir "downloads") -Recurse -Force -ErrorAction SilentlyContinue
    return $mediaDir
}

$detected = Detect-HostTools -Root $DepsRoot

# System tools that cannot be silently installed without user installing official installers
$missingSystem = @()
foreach ($req in @("python","dotnet_sdk_10","git","cmake","ninja","nasm","pwsh","clang_cl","msvc_root")) {
    if (!$detected[$req]) { $missingSystem += $req }
}

# Dependencies that provision_dependencies.ps1 can automatically download & verify from official sources
$provisionable = @()
if (!$detected.sdk_include)     { $provisionable += [ordered]@{ id="winsdk";     name="Microsoft Windows SDK C++ 10.0.26100 (NuGet)";     size_mib=65;  source="https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.cpp/" } }
if (!$detected.spirv_val)       { $provisionable += [ordered]@{ id="spirv_val";  name="Khronos SPIRV-Tools spirv-val (MSYS2 UCRT64)";    size_mib=12;  source=$SpirvPkg.Url } }
if (!$detected.media_ready)     { $provisionable += [ordered]@{ id="media";      name="FFmpeg + libvpx + libvorbis + libogg Media Kit";  size_mib=110; source=$FfmpegUrl } }
if (!$detected.graphics_ready)  { $provisionable += [ordered]@{ id="graphics";   name="SDL3, ImGui, VMA, Vulkan-Headers, volk, zstd";    size_mib=28;  source="tools/prepare_m6_deps.ps1 (6 SHA-256 pinned GitHub URLs)" } }
if (!$detected.nxrt_ready)      { $provisionable += [ordered]@{ id="nxrt";       name="Pinned NXRT runtime (xc2-ns2-recomp @ 8f73e604)"; size_mib=95;  source=$PinnedNxrtRepo } }
if (!$detected.lifter_ready)    { $provisionable += [ordered]@{ id="lifter";     name="Pinned nxrecomp lifter (xc2-ns2-recomp @ 80620fe4)"; size_mib=85; source=$PinnedNxrtRepo } }
if (!$detected.nso_ready)       { $provisionable += [ordered]@{ id="nso_reader"; name="Pinned NSO reader (XC3-PC-PORT @ 3a325302)";      size_mib=5;   source=$PinnedNsoRepo } }
if (!$detected.translator_ready){ $provisionable += [ordered]@{ id="translator"; name="SURED Shader Translator (Ryubing @ a82350bb77)";  size_mib=45;  source="https://git.ryujinx.app/projects/Ryubing" } }

$totalDownloadMiB = ($provisionable | Measure-Object -Property size_mib -Sum).Sum
if ($null -eq $totalDownloadMiB) { $totalDownloadMiB = 0 }

if ($CheckOnly) {
    $report = [ordered]@{
        mode = "check-only"
        ready_for_native_build = ($missingSystem.Count -eq 0 -and $provisionable.Count -eq 0 -and [bool]$detected.toolchain_json)
        ready_to_provision = ($missingSystem.Count -eq 0)
        missing_system = $missingSystem
        missing_provisionable = $provisionable
        estimated_download_mib = $totalDownloadMiB
        missing = @($missingSystem + ($provisionable | ForEach-Object { $_.id }))
        detected = $detected
        official_sources = [ordered]@{
            python = "https://www.python.org/downloads/windows/"
            dotnet_sdk_10 = "https://dotnet.microsoft.com/en-us/download/dotnet/10.0"
            msvc_and_clang = "https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio-2022"
            vulkan_sdk_spirv_val = "https://vulkan.lunarg.com/sdk/home#windows"
            cmake = "https://cmake.org/download/"
            ninja = "https://github.com/ninja-build/ninja/releases"
            git = "https://git-scm.com/download/win"
            nasm = "https://www.nasm.us/"
            ffmpeg_builds = "https://github.com/BtbN/FFmpeg-Builds/releases"
        }
    }
    if ($Json) {
        $report | ConvertTo-Json -Depth 6
    } else {
        Write-Host "=== Project Ouroboros — Dependency Detection ==="
        foreach ($k in $detected.Keys) {
            $v = $detected[$k]
            $status = if ($v -is [bool]) { if ($v) { "OK" } else { "MISSING (auto-provisionable)" } } elseif ($v) { "OK   $v" } else { "MISSING" }
            Write-Host ("  {0,-17} : {1}" -f $k, $status)
        }
        if ($missingSystem.Count -gt 0) {
            Write-Host "`nMissing host system tools: $($missingSystem -join ', ')"
        }
        if ($provisionable.Count -gt 0) {
            Write-Host "`nAuto-provisionable official packages ($totalDownloadMiB MiB est.):"
            foreach ($p in $provisionable) { Write-Host "  - $($p.name) (~$($p.size_mib) MiB)" }
        }
    }
    exit 0
}

if (!$DepsRoot) {
    throw "Specify -DepsRoot <directory> to provision official upstream sources, or pass -CheckOnly to inspect installed tools."
}
if ($missingSystem.Count -gt 0) {
    throw "Missing required host system prerequisites: $($missingSystem -join ', '). Install them from official sources before provisioning."
}

$DepsRoot = [IO.Path]::GetFullPath($DepsRoot)
New-Item -ItemType Directory -Path $DepsRoot -Force | Out-Null
$tmpDir = Join-Path $DepsRoot ".tmp"
New-Item -ItemType Directory -Path $tmpDir -Force | Out-Null
$env:TMP = $tmpDir
$env:TEMP = $tmpDir

Write-Host "[PROV 1/8] Checking Python packages (launcher/requirements.txt)..."
if (!$SkipPythonPackages) {
    & $detected.python -B -m pip install --disable-pip-version-check -q -r (Join-Path $RepoRoot "launcher/requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)." }
}

Write-Host "[PROV 2/8] Provisioning Windows SDK C++ headers and libraries..."
if (!$detected.sdk_include) {
    Provision-WinSdk -Root $DepsRoot
    $detected = Detect-HostTools -Root $DepsRoot
}

Write-Host "[PROV 3/8] Provisioning Khronos SPIRV-Tools (spirv-val.exe)..."
$validatorExe = $detected.spirv_val
if (!$validatorExe) {
    $validatorExe = Provision-SpirvTools -Root $DepsRoot
}

Write-Host "[PROV 4/8] Provisioning FFmpeg / libvpx / libvorbis / libogg media kit..."
$mediaDir = if ($Media) { (Resolve-Path -LiteralPath $Media).Path } else { Provision-MediaKit -Root $DepsRoot -MsvcBin (Join-Path $detected.msvc_root "bin/Hostx64/x64") }

Write-Host "[PROV 5/8] Provisioning pinned graphics & compression sources (SDL3, ImGui, VMA, Vulkan, zstd)..."
$graphicsDir = Join-Path $DepsRoot "graphics"
& $detected.pwsh -NoProfile -File (Join-Path $RepoRoot "tools/prepare_m6_deps.ps1") -Output $graphicsDir
if ($LASTEXITCODE -ne 0) { throw "prepare_m6_deps.ps1 failed (exit $LASTEXITCODE)." }

Write-Host "[PROV 6/8] Cloning pinned upstream recompilation sources (NXRT, lifter, NSO reader)..."
$nxrtDir = Join-Path $DepsRoot "nxrt"
$lifterDir = Join-Path $DepsRoot "lifter"
$nsoDir = Join-Path $DepsRoot "nso-reader"
if (!$SkipGitClones) {
    Ensure-PinnedCheckout -Url $PinnedNxrtRepo -Commit $PinnedNxrtCommit -Dest $nxrtDir -Submodules $true
    Ensure-PinnedCheckout -Url $PinnedNxrtRepo -Commit $PinnedLifterCommit -Dest $lifterDir -Submodules $true
    Ensure-PinnedCheckout -Url $PinnedNsoRepo -Commit $PinnedNsoCommit -Dest $nsoDir -Submodules $false
}

Write-Host "[PROV 7/8] Building SURED-capable shader translator (spirv_harness.exe)..."
$translatorDir = Join-Path $DepsRoot "translator"
$translatorExe = Join-Path $translatorDir "build/bin/Release/net10.0/spirv_harness.exe"
if (!$SkipTranslator -and !(Test-Path -LiteralPath $translatorExe -PathType Leaf)) {
    if (Test-Path -LiteralPath $translatorDir) { Remove-Item -LiteralPath $translatorDir -Recurse -Force }
    & $detected.pwsh -NoProfile -File (Join-Path $RepoRoot "launcher/build_translator.ps1") -NxrtCheckout $nxrtDir -Output $translatorDir
    if ($LASTEXITCODE -ne 0) { throw "build_translator.ps1 failed (exit $LASTEXITCODE)." }
}
if (!(Test-Path -LiteralPath $translatorExe -PathType Leaf)) {
    throw "Shader translator executable not found at $translatorExe."
}

Write-Host "[PROV 8/8] Writing verified local toolchain descriptor..."
$outDesc = if ($OutputDescriptor) { $OutputDescriptor } else { Join-Path $DepsRoot "toolchain.local.json" }
$nsoRecomp = Join-Path $nsoDir "recomp"
$nsoPath = if (Test-Path -LiteralPath $nsoRecomp -PathType Container) { $nsoRecomp } else { $nsoDir }
& $detected.pwsh -NoProfile -File (Join-Path $RepoRoot "launcher/configure_toolchain.ps1") `
    -Lifter (Join-Path $lifterDir "third_party/fefw-recomp/recomp") `
    -Nxrt $nxrtDir `
    -Media $mediaDir `
    -Graphics $graphicsDir `
    -NsoReader $nsoPath `
    -Translator $translatorExe `
    -Validator $validatorExe `
    -ClangCl $detected.clang_cl `
    -MsvcRoot $detected.msvc_root `
    -SdkInclude $detected.sdk_include `
    -SdkLibrary $detected.sdk_library `
    -SdkBin $detected.sdk_bin `
    -Output $outDesc `
    -Force
if ($LASTEXITCODE -ne 0) { throw "configure_toolchain.ps1 failed (exit $LASTEXITCODE)." }

Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
Write-Host ("[PROV DONE] " + (@{ descriptor = (Resolve-Path -LiteralPath $outDesc).Path; status = "ready" } | ConvertTo-Json -Compress))
