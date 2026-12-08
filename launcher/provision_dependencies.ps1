# Detect host build prerequisites and optionally provision pinned official upstream dependencies.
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
$PinnedNsoRepo = "https://github.com/leitoga/XC3-PC-PORT.git"
$PinnedNsoCommit = "3a3253024d68035a188cae7f6b7edd92df08d1c0"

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

function Detect-HostTools {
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

    $sdkRoot = $null
    $sdkVersion = $null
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
    if ($sdkRoot) {
        $incDir = Join-Path $sdkRoot "Include"
        if (Test-Path -LiteralPath $incDir -PathType Container) {
            $sdkVersion = Get-ChildItem -LiteralPath $incDir -Directory |
                Where-Object { $_.Name -match "^10\.0\.\d+\.\d+$" } |
                Sort-Object { [version]$_.Name } -Descending |
                Where-Object { Test-Path -LiteralPath (Join-Path $sdkRoot "Lib/$($_.Name)/um/x64") -PathType Container } |
                Select-Object -First 1 -ExpandProperty Name
        }
    }

    $vulkanValidatorCandidates = @("spirv-val.exe")
    if ($env:VULKAN_SDK) {
        $vulkanValidatorCandidates = @((Join-Path $env:VULKAN_SDK "Bin/spirv-val.exe")) + $vulkanValidatorCandidates
    }

    return [ordered]@{
        python     = Find-Exe @("python.exe", "python3.exe")
        dotnet     = Find-Exe @("dotnet.exe")
        git        = Find-Exe @("git.exe")
        cmake      = Find-Exe @("cmake.exe")
        ninja      = Find-Exe @("ninja.exe")
        nasm       = Find-Exe @("nasm.exe", "C:\Program Files\NASM\nasm.exe")
        pwsh       = Find-Exe @((Join-Path $PSHOME "pwsh.exe"), "pwsh.exe")
        clang_cl   = $clangCl
        msvc_root  = $msvcRoot
        sdk_root   = $sdkRoot
        sdk_ver    = $sdkVersion
        spirv_val  = Find-Exe $vulkanValidatorCandidates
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

$detected = Detect-HostTools
$missing = @()
foreach ($req in @("python","git","cmake","ninja","pwsh","clang_cl","msvc_root","sdk_root","sdk_ver","spirv_val")) {
    if (!$detected[$req]) { $missing += $req }
}

if ($CheckOnly) {
    $report = [ordered]@{
        mode = "check-only"
        ready_for_native_build = ($missing.Count -eq 0)
        missing = $missing
        detected = $detected
        official_sources = [ordered]@{
            python = "https://www.python.org/downloads/windows/"
            msvc_and_clang = "https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio-2022"
            vulkan_sdk_spirv_val = "https://vulkan.lunarg.com/sdk/home#windows"
            cmake = "https://cmake.org/download/"
            ninja = "https://github.com/ninja-build/ninja/releases"
            git = "https://git-scm.com/download/win"
            nasm = "https://www.nasm.us/"
            ffmpeg_builds = "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases"
        }
    }
    if ($Json) {
        $report | ConvertTo-Json -Depth 5
    } else {
        Write-Host "=== Project Ouroboros — Host Dependency Detection ==="
        foreach ($k in $detected.Keys) {
            $status = if ($detected[$k]) { "OK   $($detected[$k])" } else { "MISS (not found)" }
            Write-Host ("  {0,-11} : {1}" -f $k, $status)
        }
        if ($missing.Count -gt 0) {
            Write-Host ""
            Write-Host "Missing required host tools: $($missing -join ', ')"
            Write-Host "See docs/BUILD.md for official download links."
        } else {
            Write-Host ""
            Write-Host "All host build prerequisites detected."
        }
    }
    exit 0
}

if (!$DepsRoot) {
    throw "Specify -DepsRoot <directory> to provision official upstream sources, or pass -CheckOnly to inspect installed tools."
}
if ($missing.Count -gt 0) {
    throw "Missing required host prerequisites: $($missing -join ', '). Run with -CheckOnly to inspect details."
}

$DepsRoot = [IO.Path]::GetFullPath($DepsRoot)
New-Item -ItemType Directory -Path $DepsRoot -Force | Out-Null

if (!$SkipPythonPackages) {
    Write-Host "[provision] Installing Python requirements from launcher/requirements.txt..."
    & $detected.python -B -m pip install -r (Join-Path $RepoRoot "launcher/requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install failed." }
}

$graphicsDir = Join-Path $DepsRoot "graphics"
Write-Host "[provision] Acquiring and verifying graphics/compression dependencies -> $graphicsDir..."
& $detected.pwsh -NoProfile -File (Join-Path $RepoRoot "tools/prepare_m6_deps.ps1") -Output $graphicsDir
if ($LASTEXITCODE -ne 0) { throw "prepare_m6_deps.ps1 failed." }

$nxrtDir = Join-Path $DepsRoot "nxrt"
$lifterDir = Join-Path $DepsRoot "lifter"
$nsoDir = Join-Path $DepsRoot "nso-reader"
if (!$SkipGitClones) {
    Ensure-PinnedCheckout -Url $PinnedNxrtRepo -Commit $PinnedNxrtCommit -Dest $nxrtDir -Submodules $true
    Ensure-PinnedCheckout -Url $PinnedNxrtRepo -Commit $PinnedLifterCommit -Dest $lifterDir -Submodules $true
    Ensure-PinnedCheckout -Url $PinnedNsoRepo -Commit $PinnedNsoCommit -Dest $nsoDir -Submodules $false
}

$translatorDir = Join-Path $DepsRoot "translator"
$translatorExe = Join-Path $translatorDir "spirv_harness.exe"
if (!$SkipTranslator -and !(Test-Path -LiteralPath $translatorExe -PathType Leaf)) {
    Write-Host "[provision] Building SURED-capable shader translator -> $translatorDir..."
    & $detected.pwsh -NoProfile -File (Join-Path $RepoRoot "launcher/build_translator.ps1") -NxrtCheckout $nxrtDir -Output $translatorDir
    if ($LASTEXITCODE -ne 0) { throw "build_translator.ps1 failed." }
}

if ($Media -and $OutputDescriptor) {
    $nsoRecomp = Join-Path $nsoDir "recomp"
    $nsoPath = if (Test-Path -LiteralPath $nsoRecomp -PathType Container) { $nsoRecomp } else { $nsoDir }
    Write-Host "[provision] Generating verified toolchain descriptor -> $OutputDescriptor..."
    & $detected.pwsh -NoProfile -File (Join-Path $RepoRoot "launcher/configure_toolchain.ps1") `
        -Lifter (Join-Path $lifterDir "third_party/fefw-recomp/recomp") `
        -Nxrt $nxrtDir `
        -Media $Media `
        -Graphics $graphicsDir `
        -NsoReader $nsoPath `
        -Translator $translatorExe `
        -Validator $detected.spirv_val `
        -ClangCl $detected.clang_cl `
        -MsvcRoot $detected.msvc_root `
        -SdkRoot $detected.sdk_root `
        -SdkVersion $detected.sdk_ver `
        -Output $OutputDescriptor
    if ($LASTEXITCODE -ne 0) { throw "configure_toolchain.ps1 failed." }
} else {
    Write-Host ""
    Write-Host "[provision] Provisioning complete in $DepsRoot."
    Write-Host "Next step: supply your local FFmpeg/libvpx/libvorbis/libogg media bundle and run launcher/configure_toolchain.ps1 to write toolchain.local.json."
}
