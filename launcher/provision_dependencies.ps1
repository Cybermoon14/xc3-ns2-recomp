# Detect bundled portable toolchain + host prerequisites and provision missing official dependencies into -DepsRoot.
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
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BundledRoot = Join-Path $RepoRoot "toolchain"

$PinnedNxrtRepo = "https://github.com/weile10000/xc2-ns2-recomp.git"
$PinnedNxrtCommit = "8f73e6044b2832d6418ec7a3a1552434c9d80c08"
$PinnedLifterCommit = "80620fe41f735471f03b67b99972a6233fe43557"
$PinnedNsoRepo = "https://github.com/jmars125/xc3-recomp.git"
$PinnedNsoCommit = "3a3253024d68035a188cae7f6b7edd92df08d1c0"

$WinSdkVersion = "10.0.26100.4948"
$WinSdkDirVer = "10.0.26100.0"

# SHA-512 from the official NuGet Catalog for the exact package versions.
$WinSdkPackages = @(
    @{ Id = "microsoft.windows.sdk.cpp"; Sha512 = "PbnzL68PzX8PGDkRg5/46tGtMwXBA+BKghv2GMxH2wbwSYJZ4SWtV6RfRbvqNoiaX/nB/OUEFTQ67BiU3Vleog==" }
    @{ Id = "microsoft.windows.sdk.cpp.x64"; Sha512 = "tSyzhsszy1LkUnBYGD8P0vITIyE22MDv9dz7YaU61Bhjgr/HjXJqOVfnSJ4gWrWKUOUoLd+v7TFBcvgc8Xv2fw==" }
)

# Official Microsoft VS 2022 channel VSIX payloads for MSVC 14.44 CRT headers, x64 libs, and linker (SHA-256 pinned)
$MsvcVsixPkgs = @(
    @{
        Id   = "crt_headers"
        Name = "Microsoft.VC.14.44.17.14.CRT.Headers.base.vsix"
        Url  = "https://download.visualstudio.microsoft.com/download/pr/c610cd8c-801b-44b8-a80a-82cc382aeb43/852382a9aa73502b7849c1bcadfb603ba7175c4e8b60e6aba03c7de711d4ece5/Microsoft.VC.14.44.17.14.CRT.Headers.base.vsix"
        Sha  = "852382a9aa73502b7849c1bcadfb603ba7175c4e8b60e6aba03c7de711d4ece5"
    },
    @{
        Id   = "crt_x64_desktop"
        Name = "Microsoft.VC.14.44.17.14.CRT.x64.Desktop.base.vsix"
        Url  = "https://download.visualstudio.microsoft.com/download/pr/67cf767c-5e71-47c2-a54a-cd5631e28942/f01f701a7bcd9587a340898c851424f6a52bb913a70c185ff0d5bf0288c5831a/Microsoft.VC.14.44.17.14.CRT.x64.Desktop.base.vsix"
        Sha  = "f01f701a7bcd9587a340898c851424f6a52bb913a70c185ff0d5bf0288c5831a"
    },
    @{
        Id   = "crt_x64_store"
        Name = "Microsoft.VC.14.44.17.14.CRT.x64.Store.base.vsix"
        Url  = "https://download.visualstudio.microsoft.com/download/pr/67cf767c-5e71-47c2-a54a-cd5631e28942/9135b03c0df53c7a0aa9bef7230a1c2ff4263a0ee7baa7e419d034f484f6bb56/Microsoft.VC.14.44.17.14.CRT.x64.Store.base.vsix"
        Sha  = "9135b03c0df53c7a0aa9bef7230a1c2ff4263a0ee7baa7e419d034f484f6bb56"
    },
    @{
        Id   = "tools_x64"
        Name = "Microsoft.VC.14.44.17.14.Tools.HostX64.TargetX64.base.vsix"
        Url  = "https://download.visualstudio.microsoft.com/download/pr/68398668-2749-47a9-a7be-0f777acfa4bf/fb0eb9097fcac86ae264917fa543aecb6ab88c6656f29d912de56bfde802c541/Microsoft.VC.14.44.17.14.Tools.HostX64.TargetX64.base.vsix"
        Sha  = "fb0eb9097fcac86ae264917fa543aecb6ab88c6656f29d912de56bfde802c541"
    }
)

$SpirvPkg = @{
    Name = "mingw-w64-ucrt-x86_64-spirv-tools-3~1.4.363.0-1-any.pkg.tar.zst"
    Url  = "https://mirror.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-spirv-tools-3~1.4.363.0-1-any.pkg.tar.zst"
    Sha  = "d31d67fe918aeee21d1e930fd96360856a60146d23094e4ae8baf071a4049aaa"
}
$GlslangPkg = @{
    Name = "glslang-16.7.0-windows-x86_64-release.zip"
    Sha  = "33ac52645145fe2f31f4d7bd451d9b5b8843a38d43efb8945aab49cc9fe28ae1"
    Url  = "https://github.com/KhronosGroup/glslang/releases/download/16.7.0/glslang-16.7.0-windows-x86_64-release.zip"
}
$MsysMediaPkgs = @(
    @{ Id="libvpx";        Name="mingw-w64-ucrt-x86_64-libvpx-1.17.0-1-any.pkg.tar.zst";        Sha="8ff6919dbb88ea26ce28d22fd81d6f0d6e200cf56a4dd81ffc2d33124fe98024" },
    @{ Id="libvorbis";     Name="mingw-w64-ucrt-x86_64-libvorbis-1.3.7-2-any.pkg.tar.zst";     Sha="a585e7dae2dca8b2eb9b3ead04c3f35cce70513da3601865034402d18e5409dc" },
    @{ Id="libogg";        Name="mingw-w64-ucrt-x86_64-libogg-1.3.6-1-any.pkg.tar.zst";        Sha="110a34239e8f122da15e041b2601e2f3c6d4c909d738bdf978700601e0f64449" },
    @{ Id="libwinpthread"; Name="mingw-w64-ucrt-x86_64-libwinpthread-14.0.0.r777.g38da246f8-1-any.pkg.tar.zst"; Sha="742c7fedbc9b519dca35186e19bd657ff5204b2b76f135bdcb9de1387ab0f146" }
)
$FfmpegUrl = "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-08-12-40/ffmpeg-N-129650-g2b5f17425f-win64-gpl-shared.zip"

$FfmpegSha = "933c1e648b7f8d45774fdee775e1e7bb527003bcd93b2d638160fcee21a92b4c"

function Find-Exe([string[]]$Candidates) {
    foreach ($item in $Candidates) {
        if (!$item) { continue }
        if (Test-Path -LiteralPath $item -PathType Leaf) {
            return (Resolve-Path -LiteralPath $item).Path
        }
        if ($item -notmatch '[\\/]') {
            $cmd = Get-Command $item -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($cmd -and (Test-Path -LiteralPath $cmd.Source -PathType Leaf) -and $cmd.Source -notmatch 'WindowsApps') {
                return (Resolve-Path -LiteralPath $cmd.Source).Path
            }
        }
    }
    return $null
}

function Test-DownloadHash([string]$Path, [string]$Sha256, [string]$Sha512) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $alg = if ($Sha256) { [System.Security.Cryptography.SHA256]::Create() } else { [System.Security.Cryptography.SHA512]::Create() }
    try {
        $stream = [IO.File]::OpenRead($Path)
        try {
            $digestBytes = $alg.ComputeHash($stream)
        } finally {
            $stream.Dispose()
        }
    } finally {
        $alg.Dispose()
    }
    if ($Sha256) {
        return (([BitConverter]::ToString($digestBytes)).Replace("-", "").ToLowerInvariant() -ceq $Sha256.ToLowerInvariant())
    }
    return ([Convert]::ToBase64String($digestBytes) -ceq $Sha512)
}

function Download-Checked(
    [string[]]$Url, [string]$Dest, [string]$ExpectedSha256 = "", [string]$ExpectedSha512Base64 = ""
) {
    $name = Split-Path -Leaf $Dest
    if (($ExpectedSha256 -and $ExpectedSha256 -notmatch '^[0-9a-f]{64}$') -or
        ($ExpectedSha512Base64 -and $ExpectedSha512Base64 -notmatch '^[A-Za-z0-9+/]{86}==$') -or
        ([bool]$ExpectedSha256 -eq [bool]$ExpectedSha512Base64) -or !$Url) {
        throw "Invalid dependency manifest for $name. Extract the complete verified preview and retry."
    }
    if (Test-DownloadHash $Dest $ExpectedSha256 $ExpectedSha512Base64) { return }
    New-Item -ItemType Directory -Path (Split-Path -Parent $Dest) -Force | Out-Null
    $part = "$Dest.$([Guid]::NewGuid().ToString('N')).part"
    $failures = @()
    try {
        foreach ($source in $Url) {
            Write-Host "[provision] Downloading $name from $source"
            $http = & curl.exe --fail --silent --location --retry 2 --connect-timeout 20 --max-time 600 --output $part --write-out "%{http_code}" $source 2>$null
            $exitCode = $LASTEXITCODE
            $status = if ($null -eq $http) { "" } else { ($http | Out-String).Trim() }
            if ($exitCode -ne 0 -or $status -notmatch '^2[0-9][0-9]$') {
                if (!$status -or $status -eq "000") { $status = "unavailable" }
                $failures += "$source (HTTP $status, curl exit $exitCode)"
                continue
            }
            if (!(Test-DownloadHash $part $ExpectedSha256 $ExpectedSha512Base64)) {
                $failures += "$source (HTTP $status, pinned package checksum mismatch)"
                continue
            }
            Move-Item -LiteralPath $part -Destination $Dest -Force
            return
        }
    } finally {
        if (Test-Path -LiteralPath $part -PathType Leaf) { Remove-Item -LiteralPath $part -Force }
    }
    throw "Dependency download failed for $name. $($failures -join ' | '). Check access to the listed official endpoint or install the matching official dependency locally, then retry."
}

function Test-RequiredFiles([string]$Root, [string[]]$Names) {
    if (!$Root) { return $false }
    foreach ($name in $Names) {
        if (!(Test-Path -LiteralPath (Join-Path $Root $name) -PathType Leaf)) { return $false }
    }
    return $true
}

function Test-RunnableTool([string]$Path, [string[]]$ProbeArgs, [int[]]$AllowRc = @(0), [string]$ExpectPattern = "") {
    if (!$Path -or !(Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $prevPref = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $out = @(& $Path @ProbeArgs 2>&1)
        $rc = $LASTEXITCODE
        $txt = ($out | Out-String).Trim()
        if ([int64]$rc -lt -1 -or [int64]$rc -ge 0x80000000L) { return $false }
        if ($AllowRc -and $AllowRc.Count -gt 0 -and ($rc -notin $AllowRc)) { return $false }
        if ($ExpectPattern -and $txt -notmatch $ExpectPattern) { return $false }
        return [bool]$txt
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Test-PinnedRepoCheckout([string]$Dir, [string]$ExpectedCommit, [ref]$RejectReason) {
    if (!$Dir -or !(Test-Path -LiteralPath $Dir -PathType Container)) { return $false }
    $stampPath = Join-Path $Dir ".ouroboros-pinned-commit.json"
    if (Test-Path -LiteralPath $stampPath -PathType Leaf) {
        try {
            $meta = Get-Content -LiteralPath $stampPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($meta.commit -ne $ExpectedCommit) {
                $RejectReason.Value = "pinned commit $($meta.commit) != expected $ExpectedCommit"
                return $false
            }
            foreach ($prop in $meta.files.PSObject.Properties) {
                $f = Join-Path $Dir $prop.Name
                if (!(Test-Path -LiteralPath $f -PathType Leaf)) {
                    $RejectReason.Value = "missing pinned file $($prop.Name)"
                    return $false
                }
                if ((Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant() -ne $prop.Value.ToLowerInvariant()) {
                    $RejectReason.Value = "modified or corrupt pinned file $($prop.Name)"
                    return $false
                }
            }
            return $true
        } catch {
            $RejectReason.Value = "unreadable pinned commit manifest: $($_.Exception.Message)"
            return $false
        }
    }
    $gitExe = Find-Exe @("git.exe", "C:\Program Files\Git\cmd\git.exe")
    if ($gitExe -and (Test-Path -LiteralPath (Join-Path $Dir ".git"))) {
        $rev = (& $gitExe -C $Dir rev-parse HEAD 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $rev -eq $ExpectedCommit) { return $true }
        $RejectReason.Value = "git commit '$rev' != expected '$ExpectedCommit'"
        return $false
    }
    $RejectReason.Value = "missing .ouroboros-pinned-commit.json and .git metadata"
    return $false
}

function Test-SdkLayout([string]$Include, [string]$Library, [string]$Bin) {
    return ((Test-RequiredFiles $Include @("um/Windows.h", "shared/winapifamily.h", "ucrt/corecrt.h")) -and
        (Test-RequiredFiles $Library @("um/x64/kernel32.lib", "ucrt/x64/ucrt.lib")) -and
        (Test-RequiredFiles $Bin @("rc.exe", "mt.exe")))
}

function Test-MsvcLayout([string]$Root) {
    return (Test-RequiredFiles $Root @("include/vcruntime.h", "include/yvals_core.h",
        "lib/x64/libcmt.lib", "lib/x64/msvcprt.lib", "lib/x64/oldnames.lib", "lib/x64/libvcruntime.lib",
        "lib/x64/vcruntime.lib", "bin/Hostx64/x64/link.exe"))
}

. (Join-Path $PSScriptRoot "msvc_toolset.ps1")

function Find-MsvcRoot([string]$Root, [System.Collections.Generic.List[string]]$Rejections = $null) {
    $roots = @(Get-VisualStudioMsvcRoots)
    if ($Root) {
        $roots += Join-Path $Root "msvc/Contents/VC/Tools/MSVC"
        $sets = Join-Path $Root "msvc/sets"
        if (Test-Path -LiteralPath $sets -PathType Container) {
            foreach ($set in (Get-ChildItem -LiteralPath $sets -Directory)) {
                $roots += Join-Path $set.FullName "Contents/VC/Tools/MSVC"
            }
        }
    }
    foreach ($dir in (Get-SupportedMsvcToolsets -Roots $roots)) {
        if ((Test-MsvcLayout $dir.FullName) -and
            (Test-RunnableTool (Join-Path $dir.FullName "bin/Hostx64/x64/link.exe") @("/?") @() "Incremental Linker|Linker|usage")) {
            return $dir.FullName
        }
        if ($null -ne $Rejections) { $Rejections.Add("MSVC 14.44 at '$($dir.FullName)' failed layout or execution validation") }
    }
    return $null
}

function Detect-HostTools([string]$Root) {
    $hasBundled = Test-Path -LiteralPath $BundledRoot -PathType Container
    $rejections = [System.Collections.Generic.List[string]]::new()

    $msvcRoot = Find-MsvcRoot -Root $Root -Rejections $rejections

    # Prefer bundled portable LLVM clang-cl (and sibling lld-link / llvm-lib), validating execution
    $clangCandidates = @()
    if ($hasBundled) { $clangCandidates += (Join-Path $BundledRoot "llvm/bin/clang-cl.exe") }
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio/Installer/vswhere.exe"
    if (Test-Path -LiteralPath $vswhere -PathType Leaf) {
        $vsInstall = (& $vswhere -latest -products "*" -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | Select-Object -First 1)
        if ($vsInstall) { $clangCandidates += (Join-Path $vsInstall "VC/Tools/Llvm/x64/bin/clang-cl.exe") }
    }
    $clangCandidates += @("clang-cl.exe", "C:\Program Files\LLVM\bin\clang-cl.exe")
    $clangCl = $null; $lldLink = $null; $llvmLib = $null
    foreach ($cand in $clangCandidates) {
        $resolvedCc = Find-Exe @($cand)
        if (!$resolvedCc) { continue }
        $ccDir = Split-Path -Parent $resolvedCc
        $candLld = Join-Path $ccDir "lld-link.exe"
        $candLib = Join-Path $ccDir "llvm-lib.exe"
        if (!(Test-RunnableTool $resolvedCc @("--version") @(0))) {
            $rejections.Add("clang-cl at '$resolvedCc' failed --version check")
            continue
        }
        if (!(Test-RunnableTool $candLld @("--version") @(0))) {
            $rejections.Add("lld-link missing or nonfunctional next to '$resolvedCc'")
            continue
        }
        if (!(Test-RunnableTool $candLib @("/?") @() "LLVM Lib|Lib|usage")) {
            $rejections.Add("llvm-lib missing or nonfunctional next to '$resolvedCc'")
            continue
        }
        $clangCl = $resolvedCc; $lldLink = $candLld; $llvmLib = $candLib
        break
    }

    # Windows SDK: host Windows Kits (>= 10.0.19041.0, functional rc.exe/mt.exe) -> provisioned DepsRoot/winsdk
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
        foreach ($candVer in (Get-ChildItem -LiteralPath (Join-Path $sdkRoot "Include") -Directory |
            Where-Object { $_.Name -match "^10\.0\.\d+\.\d+$" -and ([version]$_.Name) -ge ([version]"10.0.19041.0") } |
            Sort-Object { [version]$_.Name } -Descending)) {
            $cInc = Join-Path $sdkRoot "Include/$($candVer.Name)"
            $cLib = Join-Path $sdkRoot "Lib/$($candVer.Name)"
            $cBin = Join-Path $sdkRoot "bin/$($candVer.Name)/x64"
            if (!(Test-SdkLayout $cInc $cLib $cBin)) { continue }
            if (!(Test-RunnableTool (Join-Path $cBin "rc.exe") @("/?") @() "Resource Compiler|Microsoft|usage") -or
                !(Test-RunnableTool (Join-Path $cBin "mt.exe") @("/?") @() "Manifest Tool|Microsoft|usage")) {
                $rejections.Add("host Windows SDK $($candVer.Name) rc.exe/mt.exe failed execution check")
                continue
            }
            $sdkVer = $candVer.Name; $sdkInclude = $cInc; $sdkLibrary = $cLib; $sdkBin = $cBin
            break
        }
    }
    if (!$sdkInclude -and $Root) {
        $nuInc = Join-Path $Root "winsdk/microsoft.windows.sdk.cpp/c/Include/$WinSdkDirVer"
        $nuLib = Join-Path $Root "winsdk/microsoft.windows.sdk.cpp.x64/c"
        $nuBin = Join-Path $Root "winsdk/microsoft.windows.sdk.cpp/c/bin/$WinSdkDirVer/x64"
        if (Test-SdkLayout $nuInc $nuLib $nuBin) {
            if ((Test-RunnableTool (Join-Path $nuBin "rc.exe") @("/?") @() "Resource Compiler|Microsoft|usage") -and
                (Test-RunnableTool (Join-Path $nuBin "mt.exe") @("/?") @() "Manifest Tool|Microsoft|usage")) {
                $sdkInclude = (Resolve-Path -LiteralPath $nuInc).Path
                $sdkLibrary = (Resolve-Path -LiteralPath $nuLib).Path
                $sdkBin = (Resolve-Path -LiteralPath $nuBin).Path
                $sdkVer = "$WinSdkDirVer (provisioned)"
            } else {
                $rejections.Add("cached DepsRoot winsdk rc.exe/mt.exe failed execution check")
            }
        } elseif (Test-Path -LiteralPath (Join-Path $Root "winsdk") -PathType Container) {
            $rejections.Add("cached DepsRoot winsdk layout is incomplete ($WinSdkDirVer)")
        }
    }

    # Portable-first tool discovery with functionality checks
    $pythonCandidates = @()
    if ($hasBundled) { $pythonCandidates += (Join-Path $BundledRoot "python/python.exe") }
    $pythonCandidates += @(
        "python.exe",
        (Join-Path $env:LOCALAPPDATA "Programs/Python/Python311/python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs/Python/Python312/python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs/Python/Python313/python.exe")
    )
    $pythonExe = $null
    foreach ($cand in $pythonCandidates) {
        $rp = Find-Exe @($cand)
        if ($rp -and (Test-RunnableTool $rp @("--version") @(0))) { $pythonExe = $rp; break }
    }

    $cmakeExe = Find-Exe @($(if ($hasBundled) { Join-Path $BundledRoot "cmake/bin/cmake.exe" }), "cmake.exe", "C:\Program Files\CMake\bin\cmake.exe")
    if ($cmakeExe -and !(Test-RunnableTool $cmakeExe @("--version") @(0))) { $rejections.Add("cmake failed --version check at '$cmakeExe'"); $cmakeExe = $null }
    $ninjaExe = Find-Exe @($(if ($hasBundled) { Join-Path $BundledRoot "ninja/ninja.exe" }), "ninja.exe")
    if ($ninjaExe -and !(Test-RunnableTool $ninjaExe @("--version") @(0))) { $rejections.Add("ninja failed --version check at '$ninjaExe'"); $ninjaExe = $null }
    $nasmExe  = Find-Exe @($(if ($hasBundled) { Join-Path $BundledRoot "nasm/nasm.exe" }), "nasm.exe", "C:\Program Files\NASM\nasm.exe")
    if ($nasmExe -and !(Test-RunnableTool $nasmExe @("-v") @(0))) { $rejections.Add("nasm failed -v check at '$nasmExe'"); $nasmExe = $null }
    $gitExe   = Find-Exe @("git.exe", "C:\Program Files\Git\cmd\git.exe")

    # PowerShell: prefer pwsh.exe if present, fallback seamlessly to built-in Windows PowerShell 5.1
    $pwshExe = Find-Exe @(
        (Join-Path $PSHOME "pwsh.exe"),
        "pwsh.exe",
        "C:\Program Files\PowerShell\7\pwsh.exe",
        (Join-Path $env:SystemRoot "System32/WindowsPowerShell/v1.0/powershell.exe")
    )

    # Prefer verified bundled tools before falling back to DepsRoot caches or host PATH
    $spirvExe = $null
    foreach ($cand in @(
        $(if ($hasBundled) { Join-Path $BundledRoot "spirv-tools/bin/spirv-val.exe" }),
        $(if ($Root) { Join-Path $Root "spirv-tools/ucrt64/bin/spirv-val.exe" }),
        $(if ($env:VULKAN_SDK) { Join-Path $env:VULKAN_SDK "Bin/spirv-val.exe" }),
        "spirv-val.exe"
    )) {
        $rp = Find-Exe @($cand)
        if (!$rp) { continue }
        if (Test-RunnableTool $rp @("--version") @(0)) { $spirvExe = $rp; break }
        $rejections.Add("spirv-val at '$rp' failed --version check")
    }

    $glslangExe = $null
    foreach ($cand in @(
        $(if ($hasBundled) { Join-Path $BundledRoot "spirv-tools/bin/glslangValidator.exe" }),
        $(if ($Root) { Join-Path $Root "spirv-tools/bin/glslangValidator.exe" }),
        $(if ($env:VULKAN_SDK) { Join-Path $env:VULKAN_SDK "Bin/glslangValidator.exe" }),
        "glslangValidator.exe"
    )) {
        $rp = Find-Exe @($cand)
        if (!$rp) { continue }
        if (Test-RunnableTool $rp @("--version") @(0)) { $glslangExe = $rp; break }
        $rejections.Add("glslangValidator at '$rp' failed --version check")
    }

    # Prefer verified bundled pinned checkouts first, then validate DepsRoot checkouts if needed
    $nxrtPath = $null
    $nxrtWhy = ""
    if ($hasBundled -and (Test-PinnedRepoCheckout (Join-Path $BundledRoot "recomp/nxrt") $PinnedNxrtCommit ([ref]$nxrtWhy)) -and
        (Test-Path -LiteralPath (Join-Path $BundledRoot "recomp/nxrt/third_party/fefw-recomp/runtime/CMakeLists.txt") -PathType Leaf)) {
        $nxrtPath = (Resolve-Path -LiteralPath (Join-Path $BundledRoot "recomp/nxrt")).Path
    } elseif ($Root -and (Test-Path -LiteralPath (Join-Path $Root "nxrt/third_party/fefw-recomp/runtime/CMakeLists.txt") -PathType Leaf)) {
        $candNxrt = Join-Path $Root "nxrt"
        if (Test-PinnedRepoCheckout $candNxrt $PinnedNxrtCommit ([ref]$nxrtWhy)) {
            $nxrtPath = (Resolve-Path -LiteralPath $candNxrt).Path
        } else {
            $rejections.Add("cached nxrt rejected: $nxrtWhy")
        }
    } elseif ($hasBundled -and (Test-Path -LiteralPath (Join-Path $BundledRoot "recomp/nxrt"))) {
        $rejections.Add("bundled nxrt rejected: $nxrtWhy")
    }

    $lifterPath = $null
    $lifterWhy = ""
    if ($hasBundled -and (Test-PinnedRepoCheckout (Join-Path $BundledRoot "recomp/lifter") $PinnedLifterCommit ([ref]$lifterWhy)) -and
        (Test-Path -LiteralPath (Join-Path $BundledRoot "recomp/lifter/nxrecomp/__main__.py") -PathType Leaf)) {
        $lifterPath = (Resolve-Path -LiteralPath (Join-Path $BundledRoot "recomp/lifter")).Path
    } elseif ($Root -and (Test-Path -LiteralPath (Join-Path $Root "lifter/third_party/fefw-recomp/recomp/nxrecomp/__main__.py") -PathType Leaf)) {
        $candLifter = Join-Path $Root "lifter"
        if (Test-PinnedRepoCheckout $candLifter $PinnedLifterCommit ([ref]$lifterWhy)) {
            $lifterPath = (Resolve-Path -LiteralPath (Join-Path $candLifter "third_party/fefw-recomp/recomp")).Path
        } else {
            $rejections.Add("cached lifter rejected: $lifterWhy")
        }
    } elseif ($hasBundled -and (Test-Path -LiteralPath (Join-Path $BundledRoot "recomp/lifter"))) {
        $rejections.Add("bundled lifter rejected: $lifterWhy")
    }

    $nsoPath = $null
    $nsoWhy = ""
    if ($hasBundled -and (Test-PinnedRepoCheckout (Join-Path $BundledRoot "recomp/nso-reader") $PinnedNsoCommit ([ref]$nsoWhy)) -and
        (Test-Path -LiteralPath (Join-Path $BundledRoot "recomp/nso-reader/nso.py") -PathType Leaf)) {
        $nsoPath = (Resolve-Path -LiteralPath (Join-Path $BundledRoot "recomp/nso-reader")).Path
    } elseif ($Root -and (Test-Path -LiteralPath (Join-Path $Root "nso-reader/recomp/nso.py") -PathType Leaf)) {
        $candNso = Join-Path $Root "nso-reader"
        if (Test-PinnedRepoCheckout $candNso $PinnedNsoCommit ([ref]$nsoWhy)) {
            $nsoPath = (Resolve-Path -LiteralPath (Join-Path $candNso "recomp")).Path
        } else {
            $rejections.Add("cached nso-reader rejected: $nsoWhy")
        }
    } elseif ($hasBundled -and (Test-Path -LiteralPath (Join-Path $BundledRoot "recomp/nso-reader"))) {
        $rejections.Add("bundled nso-reader rejected: $nsoWhy")
    }

    $mediaReq = @("bin/avcodec-63.dll", "bin/avutil-61.dll", "bin/swresample-7.dll",
                  "bin/libvpx-1.dll", "bin/libvorbis-0.dll", "bin/libogg-0.dll", "bin/libwinpthread-1.dll",
                  "lib/avcodec.lib", "lib/avutil.lib", "lib/swresample.lib", "lib/vpx.lib", "lib/vorbis.lib", "lib/ogg.lib",
                  "include/libavcodec/avcodec.h", "include/vpx/vpx_codec.h", "include/vorbis/codec.h")
    $bundledMedia  = ($hasBundled -and (Test-RequiredFiles (Join-Path $BundledRoot "media") $mediaReq))
    $existingMedia = ($Root -and (Test-RequiredFiles (Join-Path $Root "media") $mediaReq))
    $mediaPath     = if ($bundledMedia) { (Resolve-Path -LiteralPath (Join-Path $BundledRoot "media")).Path } elseif ($existingMedia) { (Resolve-Path -LiteralPath (Join-Path $Root "media")).Path } else { $null }
    if (!$mediaPath -and $Root -and (Test-Path -LiteralPath (Join-Path $Root "media") -PathType Container)) {
        $rejections.Add("cached media kit at '$Root\media' is incomplete")
    }

    $translatorPath = $null
    foreach ($candTr in @(
        $(if ($hasBundled) { Join-Path $BundledRoot "translator/spirv_harness.exe" }),
        $(if ($Root) { Join-Path $Root "translator/build/bin/Release/net10.0/spirv_harness.exe" })
    )) {
        if (!$candTr -or !(Test-Path -LiteralPath $candTr -PathType Leaf)) { continue }
        if (Test-RunnableTool $candTr @("--help") @(0,2) "usage:\s*spirv_harness") {
            $translatorPath = (Resolve-Path -LiteralPath $candTr).Path
            break
        }
        $rejections.Add("spirv_harness at '$candTr' failed functional --help check")
    }

    $existingGfx    = ($Root -and (Test-RequiredFiles (Join-Path $Root "graphics") @(
        "sdl3/.verified-archive", "imgui/.verified-archive", "vma/.verified-archive",
        "zstd/.verified-archive", "vulkan_headers/.verified-archive", "volk/.verified-archive")))
    $bundledGfx     = ($hasBundled -and (Test-Path -LiteralPath (Join-Path $BundledRoot "graphics/SDL3-3.4.18.tar.gz") -PathType Leaf))
    if (!$existingGfx -and $Root -and (Test-Path -LiteralPath (Join-Path $Root "graphics") -PathType Container)) {
        $rejections.Add("cached graphics sources at '$Root\graphics' failed .verified-archive completeness check")
    }

    $dotnetExe = Find-Exe @("dotnet.exe", "C:\Program Files\dotnet\dotnet.exe")
    $dotnetHas10 = $false
    if ($dotnetExe) {
        $sdks = & $dotnetExe --list-sdks 2>$null
        if ($sdks -match "^10\.") { $dotnetHas10 = $true }
    }

    $toolchainFile = if ($Root -and (Test-Path -LiteralPath (Join-Path $Root "toolchain.local.json") -PathType Leaf)) {
        (Resolve-Path -LiteralPath (Join-Path $Root "toolchain.local.json")).Path
    } else { $null }

    return [ordered]@{
        bundled_toolchain = $hasBundled
        python            = $pythonExe
        python_bundled    = ($hasBundled -and $pythonExe -and $pythonExe.StartsWith($BundledRoot, [StringComparison]::OrdinalIgnoreCase))
        dotnet_sdk_10     = if ($dotnetHas10) { $dotnetExe } else { $null }
        git               = $gitExe
        cmake             = $cmakeExe
        ninja             = $ninjaExe
        nasm              = $nasmExe
        pwsh              = $pwshExe
        clang_cl          = $clangCl
        lld_link          = $lldLink
        llvm_lib          = $llvmLib
        msvc_root         = $msvcRoot
        sdk_ver           = $sdkVer
        sdk_include       = $sdkInclude
        sdk_library       = $sdkLibrary
        sdk_bin           = $sdkBin
        spirv_val         = $spirvExe
        glslang           = $glslangExe
        graphics_ready    = $existingGfx
        graphics_bundled  = $bundledGfx
        nxrt_ready        = [bool]$nxrtPath
        nxrt_path         = $nxrtPath
        lifter_ready      = [bool]$lifterPath
        lifter_path       = $lifterPath
        nso_ready         = [bool]$nsoPath
        nso_path          = $nsoPath
        media_ready       = [bool]$mediaPath
        media_path        = $mediaPath
        translator_ready  = [bool]$translatorPath
        translator_path   = $translatorPath
        toolchain_json    = $toolchainFile
        rejections        = @($rejections)
    }
}

function Ensure-PinnedCheckout([string]$Url, [string]$Commit, [string]$Dest, [bool]$Submodules) {
    if (Test-Path -LiteralPath (Join-Path $Dest ".git")) {
        $rawHead = & git -C $Dest rev-parse HEAD 2>$null
        $head = if ($null -eq $rawHead) { "" } else { ($rawHead | Out-String).Trim() }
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
    $required = @{
        "microsoft.windows.sdk.cpp" = @("c/Include/$WinSdkDirVer/um/Windows.h",
            "c/Include/$WinSdkDirVer/shared/winapifamily.h", "c/Include/$WinSdkDirVer/ucrt/corecrt.h",
            "c/bin/$WinSdkDirVer/x64/rc.exe", "c/bin/$WinSdkDirVer/x64/mt.exe")
        "microsoft.windows.sdk.cpp.x64" = @("c/um/x64/kernel32.lib", "c/ucrt/x64/ucrt.lib")
    }
    foreach ($package in $WinSdkPackages) {
        $id = $package.Id
        $target = Join-Path $sdkDir $id
        if (Test-RequiredFiles $target $required[$id]) {
            Write-Host "[provision] Reusing verified $id ($WinSdkVersion)."
            continue
        }
        $name = "$id.$WinSdkVersion.nupkg"
        $archive = Join-Path $sdkDir $name
        $urls = @("https://api.nuget.org/v3-flatcontainer/$id/$WinSdkVersion/$name",
                  "https://globalcdn.nuget.org/packages/$name")
        Download-Checked -Url $urls -Dest $archive -ExpectedSha512Base64 $package.Sha512
        $scratch = Join-Path $sdkDir ".$id-extract-$([Guid]::NewGuid().ToString('N'))"
        try {
            New-Item -ItemType Directory -Path $scratch -Force | Out-Null
            Write-Host "[provision] Extracting verified $id ($WinSdkVersion)."
            & tar.exe -xf $archive -C $scratch
            if ($LASTEXITCODE -ne 0 -or !(Test-RequiredFiles $scratch $required[$id])) {
                throw "Invalid $id package layout. Check the official SDK package and retry. The previous dependency is still in place."
            }
            if (Test-Path -LiteralPath $target) {
                Move-Item -LiteralPath $target -Destination "$target.incomplete-$([Guid]::NewGuid().ToString('N'))"
            }
            Move-Item -LiteralPath $scratch -Destination $target
            Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
        } finally {
            if (Test-Path -LiteralPath $scratch) { Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue }
        }
    }
}

function Provision-MsvcCrt([string]$Root) {
    $existing = Find-MsvcRoot -Root $Root
    if ($existing) {
        Write-Host "[provision] Verified Microsoft Visual C++ CRT & Linker at $existing."
        return $existing
    }
    $msvcDir = [IO.Path]::GetFullPath((Join-Path $Root "msvc"))
    $dlDir = Join-Path $msvcDir "downloads"
    $sets = Join-Path $msvcDir "sets"
    New-Item -ItemType Directory -Path $dlDir, $sets -Force | Out-Null
    $identity = [guid]::NewGuid().ToString("N")
    $stage = [IO.Path]::GetFullPath((Join-Path $msvcDir ".staging-$identity"))
    $published = [IO.Path]::GetFullPath((Join-Path $sets $identity))
    $prefix = $msvcDir.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if (!$stage.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -or
        !$published.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unexpected MSVC staging location."
    }
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        foreach ($pkg in $MsvcVsixPkgs) {
            $vsix = Join-Path $dlDir $pkg.Name
            Download-Checked -Url $pkg.Url -Dest $vsix -ExpectedSha256 $pkg.Sha
            Write-Host "[provision] Extracting official $($pkg.Name)..."
            & tar.exe -xf $vsix -C $stage "Contents/VC"
            if ($LASTEXITCODE -ne 0) { throw "Failed extracting $($pkg.Name)." }
        }
        $verified = Get-SupportedMsvcToolsets -Roots @((Join-Path $stage "Contents/VC/Tools/MSVC")) |
            Where-Object { (Test-MsvcLayout $_.FullName) -and
                (Test-RunnableTool (Join-Path $_.FullName "bin/Hostx64/x64/link.exe") @("/?") @() "Incremental Linker|Linker|usage") } |
            Select-Object -First 1
        if (!$verified) { throw "Provisioned MSVC 14.44 did not pass layout and linker checks." }
        $version = $verified.Name
        [IO.Directory]::Move($stage, $published)
        foreach ($pkg in $MsvcVsixPkgs) {
            Remove-Item -LiteralPath (Join-Path $dlDir $pkg.Name) -Force -ErrorAction SilentlyContinue
        }
        return (Join-Path $published "Contents/VC/Tools/MSVC/$version")
    } finally {
        if (Test-Path -LiteralPath $stage -PathType Container) {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
        }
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
    Download-Checked -Url @($SpirvPkg.Url, "https://repo.msys2.org/mingw/ucrt64/$($SpirvPkg.Name)") -Dest $archive -ExpectedSha256 $SpirvPkg.Sha
    & tar.exe -xmf $archive -C $dir ucrt64/bin/spirv-val.exe ucrt64/bin/spirv-dis.exe ucrt64/bin/libSPIRV-Tools.dll ucrt64/bin/libSPIRV-Tools-shared.dll
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting SPIRV-Tools archive." }
    Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
    if (!(Test-Path -LiteralPath $valExe -PathType Leaf)) { throw "spirv-val.exe missing after extraction." }
    return (Resolve-Path -LiteralPath $valExe).Path
}

function Provision-Glslang([string]$Root) {
    $dir = Join-Path $Root "spirv-tools"
    $exe = Join-Path $dir "bin/glslangValidator.exe"
    if (Test-Path -LiteralPath $exe -PathType Leaf) { return (Resolve-Path -LiteralPath $exe).Path }
    $archive = Join-Path $dir $GlslangPkg.Name
    Download-Checked -Url $GlslangPkg.Url -Dest $archive -ExpectedSha256 $GlslangPkg.Sha
    New-Item -ItemType Directory -Path (Join-Path $dir "bin") -Force | Out-Null
    & tar.exe -xf $archive -C $dir "bin/glslang.exe"
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting glslang.exe." }
    Move-Item -LiteralPath (Join-Path $dir "bin/glslang.exe") -Destination $exe -Force
    Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
    return (Resolve-Path -LiteralPath $exe).Path
}

function Provision-MediaKit([string]$Root) {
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
    $ffZip = Join-Path $mediaDir "downloads/ffmpeg-win64-gpl-shared.zip"
    Download-Checked -Url $FfmpegUrl -Dest $ffZip -ExpectedSha256 $FfmpegSha
    $ffUnpack = Join-Path $mediaDir "downloads/ffmpeg-unpack"
    if (Test-Path -LiteralPath $ffUnpack) { Remove-Item -LiteralPath $ffUnpack -Recurse -Force }
    New-Item -ItemType Directory -Path $ffUnpack -Force | Out-Null
    & tar.exe -xf $ffZip -C $ffUnpack
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting FFmpeg zip." }
    $ffRoot = Get-ChildItem -LiteralPath $ffUnpack -Directory | Select-Object -First 1
    foreach ($dll in @("avcodec-63.dll","avutil-61.dll","swresample-7.dll")) {
        Copy-Item -LiteralPath (Join-Path $ffRoot.FullName "bin/$dll") -Destination (Join-Path $mediaDir "bin/$dll") -Force
    }
    foreach ($lib in @("avcodec.lib","avutil.lib","swresample.lib")) {
        Copy-Item -LiteralPath (Join-Path $ffRoot.FullName "lib/$lib") -Destination (Join-Path $mediaDir "lib/$lib") -Force
    }
    foreach ($inc in @("libavcodec","libavutil","libswresample")) {
        Copy-Item -LiteralPath (Join-Path $ffRoot.FullName "include/$inc") -Destination (Join-Path $mediaDir "include") -Recurse -Force
    }
    $ffLic = Join-Path $ffRoot.FullName "LICENSE.txt"
    if (Test-Path -LiteralPath $ffLic -PathType Leaf) { Copy-Item -LiteralPath $ffLic -Destination (Join-Path $mediaDir "licenses/FFMPEG-LICENSE.txt") -Force }
    Remove-Item -LiteralPath $ffUnpack -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $ffZip -Force -ErrorAction SilentlyContinue

    $msysStage = Join-Path $mediaDir "downloads/msys"
    New-Item -ItemType Directory -Path $msysStage -Force | Out-Null
    foreach ($pkg in $MsysMediaPkgs) {
        $arch = Join-Path $msysStage $pkg.Name
        Download-Checked -Url @("https://mirror.msys2.org/mingw/ucrt64/$($pkg.Name)",
            "https://repo.msys2.org/mingw/ucrt64/$($pkg.Name)") -Dest $arch -ExpectedSha256 $pkg.Sha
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

function Confirm-ToolchainDescriptor([string]$Python, [string]$Descriptor) {
    $worker = Join-Path $PSScriptRoot "backend.py"
    $result = @(& $Python -I -B -X utf8 $worker verify-toolchain $Descriptor 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Toolchain validation failed: $($result -join ' ')" }
    $last = $result | Select-Object -Last 1
    if (!$last -or !(ConvertFrom-Json -InputObject ([string]$last)).ready) {
        throw "Toolchain validation did not return a readiness receipt."
    }
}

$detected = Detect-HostTools -Root $DepsRoot

# Only list genuinely missing system tools (when bundled portable toolchain is present, this list is EMPTY!)
$missingSystem = @()
foreach ($req in @("python","cmake","ninja","nasm","pwsh","clang_cl")) {
    if (!$detected[$req]) { $missingSystem += $req }
}
if (!$detected.translator_ready -and !$detected.dotnet_sdk_10) { $missingSystem += "dotnet_sdk_10" }
if ((!$detected.nxrt_ready -or !$detected.lifter_ready -or !$detected.nso_ready) -and !$detected.git) { $missingSystem += "git" }

# Dependencies that provision_dependencies.ps1 can automatically provision (from bundled offline cache or official servers)
$provisionable = @()
if (!$detected.msvc_root) {
    $provisionable += [ordered]@{
        id="msvc_crt"; name="Microsoft Visual C++ 14.44 CRT Headers, x64 Libs & Linker (Official VSIX)"
        size_mib=104; source="https://download.visualstudio.microsoft.com/ (Microsoft License Terms — downloaded on consent)"
        requires_network=$true
    }
}
if (!$detected.sdk_include) {
    $provisionable += [ordered]@{
        id="winsdk"; name="Microsoft Windows SDK C++ 10.0.26100 (Official NuGet)"
        size_mib=200; source="https://www.nuget.org/packages/Microsoft.Windows.SDK.CPP/10.0.26100.4948 (Microsoft License Terms — downloaded on consent)"
        requires_network=$true
    }
}
if (!$detected.spirv_val)        { $provisionable += [ordered]@{ id="spirv_val";  name="Khronos SPIRV-Tools spirv-val (MSYS2 UCRT64)";    size_mib=12;  source=$SpirvPkg.Url; requires_network=$true } }
if (!$detected.glslang)          { $provisionable += [ordered]@{ id="glslang";    name="Khronos glslangValidator 16.7.0";                 size_mib=12;  source=$GlslangPkg.Url; requires_network=$true } }
if (!$detected.media_ready)      { $provisionable += [ordered]@{ id="media";      name="FFmpeg + libvpx + libvorbis + libogg Media Kit";  size_mib=110; source=$FfmpegUrl; requires_network=$true } }
if (!$detected.graphics_ready -and !$detected.graphics_bundled) {
    $provisionable += [ordered]@{ id="graphics"; name="SDL3, ImGui, VMA, Vulkan-Headers, volk, zstd"; size_mib=28; source="tools/prepare_m6_deps.ps1"; requires_network=$true }
}
if (!$detected.nxrt_ready)       { $provisionable += [ordered]@{ id="nxrt";       name="Pinned NXRT runtime (xc2-ns2-recomp @ 8f73e604)"; size_mib=95;  source=$PinnedNxrtRepo; requires_network=$true } }
if (!$detected.lifter_ready)     { $provisionable += [ordered]@{ id="lifter";     name="Pinned nxrecomp lifter (xc2-ns2-recomp @ 80620fe4)"; size_mib=85; source=$PinnedNxrtRepo; requires_network=$true } }
if (!$detected.nso_ready)        { $provisionable += [ordered]@{ id="nso_reader"; name="Pinned NSO reader (jmars125/xc3-recomp @ 3a325302)"; size_mib=5; source=$PinnedNsoRepo; requires_network=$true } }
if (!$detected.translator_ready) { $provisionable += [ordered]@{ id="translator"; name="SURED Shader Translator (Ryubing @ a82350bb77)";  size_mib=45;  source="https://git.ryujinx.app/projects/Ryubing"; requires_network=$true } }

$totalDownloadMiB = 0
foreach ($p in $provisionable) { $totalDownloadMiB += [int]$p["size_mib"] }

# The same validator gates discovery, reuse, and the final provisioning receipt.
$existingToolchainValid = $false
$descriptorError = $null
if ($detected.toolchain_json -and $detected.python) {
    try {
        Confirm-ToolchainDescriptor $detected.python $detected.toolchain_json
        $existingToolchainValid = $true
    } catch {
        $descriptorError = $_.Exception.Message
    }
}
if ($existingToolchainValid) {
    $missingSystem = @()
    $provisionable = @()
    $totalDownloadMiB = 0
}

if ($CheckOnly) {
    $report = [ordered]@{
        mode = "check-only"
        bundled_toolchain = $detected.bundled_toolchain
        ready_for_native_build = ($missingSystem.Count -eq 0 -and $provisionable.Count -eq 0 -and $existingToolchainValid)
        ready_to_provision = ($missingSystem.Count -eq 0)
        needs_offline_local_setup = ($missingSystem.Count -eq 0 -and $provisionable.Count -eq 0 -and !$existingToolchainValid)
        missing_system = $missingSystem
        missing_provisionable = $provisionable
        estimated_download_mib = $totalDownloadMiB
        missing = @($missingSystem + ($provisionable | ForEach-Object { $_.id }))
        detected = $detected
        descriptor_error = $descriptorError
        official_sources = [ordered]@{
            msvc_crt = "https://download.visualstudio.microsoft.com/"
            winsdk = "https://www.nuget.org/packages/Microsoft.Windows.SDK.CPP/10.0.26100.4948"
        }
    }
    if ($Json) {
        $report | ConvertTo-Json -Depth 6
    } else {
        Write-Host "=== Project Ouroboros — Portable Dependency Detection ==="
        foreach ($k in $detected.Keys) {
            $v = $detected[$k]
            $status = if ($v -is [bool]) { if ($v) { "OK" } else { "MISSING" } } elseif ($v) { "OK   $v" } else { "MISSING" }
            Write-Host ("  {0,-20} : {1}" -f $k, $status)
        }
        if ($missingSystem.Count -gt 0) { Write-Host "`nMissing host system tools: $($missingSystem -join ', ')" }
        if ($provisionable.Count -gt 0) {
            Write-Host "`nExternal official downloads required ($totalDownloadMiB MiB est.):"
            foreach ($p in $provisionable) { Write-Host "  - $($p.name) (~$($p.size_mib) MiB)" }
        }
    }
    exit 0
}

if (!$DepsRoot) {
    throw "Specify -DepsRoot <directory> to provision dependencies, or pass -CheckOnly to inspect installed tools."
}
$descOut = [IO.Path]::GetFullPath($(if ($OutputDescriptor) { $OutputDescriptor } else { Join-Path $DepsRoot "toolchain.local.json" }))
if ($existingToolchainValid -and $descOut -ieq $detected.toolchain_json) {
    Write-Host "[provision] Preserving existing verified toolchain descriptor: $descOut"
    exit 0
}
if ($missingSystem.Count -gt 0) {
    throw "Missing required host system prerequisites: $($missingSystem -join ', ')."
}

foreach ($rej in $detected.rejections) {
    if (!$Json) { Write-Host "[provision] Validation notice: $rej" }
}
if ($descriptorError -and !$Json) {
    Write-Host "[provision] Existing toolchain descriptor rejected ($descriptorError); repairing affected entries only."
}

$DepsRoot = [IO.Path]::GetFullPath($DepsRoot)
New-Item -ItemType Directory -Path $DepsRoot -Force | Out-Null
$tmpDir = Join-Path $DepsRoot ".tmp"
New-Item -ItemType Directory -Path $tmpDir -Force | Out-Null
$env:TMP = $tmpDir
$env:TEMP = $tmpDir

Write-Host "[PROV 1/8] Verifying Python environment and packages..."
if (!$SkipPythonPackages) {
    if ($detected.python_bundled) {
        & $detected.python -B -c "import PIL, zstandard, capstone, lz4.block"
        if ($LASTEXITCODE -ne 0) { throw "Bundled portable Python package check failed." }
        Write-Host "[provision] Verified bundled portable Python 3.11 + Pillow/zstandard/capstone/lz4 (offline)."
    } else {
        & $detected.python -B -m pip install --disable-pip-version-check -q -r (Join-Path $RepoRoot "launcher/requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)." }
    }
}

Write-Host "[PROV 2/8] Verifying Microsoft Visual C++ CRT & Windows SDK..."
$msvcRoot = if ($detected.msvc_root) { $detected.msvc_root } else { Provision-MsvcCrt -Root $DepsRoot }
if (!$detected.sdk_include) {
    Provision-WinSdk -Root $DepsRoot
}

Write-Host "[PROV 3/8] Verifying SPIRV-Tools and glslangValidator..."
$spirvExe = if ($detected.spirv_val) { $detected.spirv_val } else { Provision-SpirvTools -Root $DepsRoot }
$glslangExe = if ($detected.glslang) { $detected.glslang } else { Provision-Glslang -Root $DepsRoot }

Write-Host "[PROV 4/8] Verifying Media Development Kit (FFmpeg + libvpx + libvorbis + libogg)..."
if ($Media) {
    $mediaPath = (Resolve-Path -LiteralPath $Media).Path
} elseif ($detected.media_path) {
    $mediaPath = $detected.media_path
    Write-Host "[provision] Reusing verified media kit at $mediaPath (0 MiB downloaded)."
} else {
    $mediaPath = Provision-MediaKit -Root $DepsRoot
}

Write-Host "[PROV 5/8] Preparing pinned graphics sources (SDL3, ImGui, VMA, Vulkan-Headers, volk, zstd)..."
$gfxDir = Join-Path $DepsRoot "graphics"
if ($detected.graphics_ready) {
    Write-Host "[provision] Reusing verified graphics sources at $gfxDir (0 MiB downloaded)."
} else {
    $m6Args = @{ Output = $gfxDir }
    if ($detected.graphics_bundled) {
        $m6Args["LocalCache"] = (Join-Path $BundledRoot "graphics")
        Write-Host "[provision] Extracting bundled SHA-256 verified graphics archives offline..."
    }
    & (Join-Path $RepoRoot "tools/prepare_m6_deps.ps1") @m6Args
    if ($LASTEXITCODE -ne 0) { throw "prepare_m6_deps.ps1 failed (exit $LASTEXITCODE)." }
}

Write-Host "[PROV 6/8] Verifying pinned NXRT, nxrecomp lifter, and NSO reader sources..."
if ($detected.nxrt_path) {
    $nxrtDir = $detected.nxrt_path
    Write-Host "[provision] Using verified NXRT at $nxrtDir."
} else {
    $nxrtDir = Join-Path $DepsRoot "nxrt"
    if (!$SkipGitClones) { Ensure-PinnedCheckout -Url $PinnedNxrtRepo -Commit $PinnedNxrtCommit -Dest $nxrtDir -Submodules $true }
}
if ($detected.lifter_path) {
    $lifterDir = $detected.lifter_path
    Write-Host "[provision] Using verified lifter at $lifterDir."
} else {
    $lifterRoot = Join-Path $DepsRoot "lifter"
    if (!$SkipGitClones) { Ensure-PinnedCheckout -Url $PinnedNxrtRepo -Commit $PinnedLifterCommit -Dest $lifterRoot -Submodules $true }
    $lifterDir = Join-Path $lifterRoot "third_party/fefw-recomp/recomp"
}
if ($detected.nso_path) {
    $nsoDir = $detected.nso_path
    Write-Host "[provision] Using verified NSO reader at $nsoDir."
} else {
    $nsoRoot = Join-Path $DepsRoot "nso-reader"
    if (!$SkipGitClones) { Ensure-PinnedCheckout -Url $PinnedNsoRepo -Commit $PinnedNsoCommit -Dest $nsoRoot -Submodules $false }
    $nsoDir = Join-Path $nsoRoot "recomp"
}

Write-Host "[PROV 7/8] Verifying SURED shader translator (spirv_harness.exe)..."
if ($detected.translator_path) {
    $translatorExe = $detected.translator_path
    Write-Host "[provision] Using verified precompiled spirv_harness.exe at $translatorExe."
} else {
    $translatorDir = Join-Path $DepsRoot "translator"
    $translatorExe = Join-Path $translatorDir "build/bin/Release/net10.0/spirv_harness.exe"
    if (!$SkipTranslator -and !(Test-Path -LiteralPath $translatorExe -PathType Leaf)) {
        & (Join-Path $RepoRoot "launcher/build_translator.ps1") -NxrtCheckout $nxrtDir -Output $translatorDir
        if ($LASTEXITCODE -ne 0) { throw "build_translator.ps1 failed (exit $LASTEXITCODE)." }
    }
}

Write-Host "[PROV 8/8] Writing verified toolchain descriptor..."
$detectedAfter = Detect-HostTools -Root $DepsRoot
$candidate = "$descOut.$([Guid]::NewGuid().ToString('N')).tmp"
try {
    $cfgArgs = @{
        Lifter        = $lifterDir
        Nxrt          = $nxrtDir
        Media         = $mediaPath
        Graphics      = $gfxDir
        NsoReader     = $nsoDir
        Translator    = $translatorExe
        Validator     = $spirvExe
        ClangCl       = $detectedAfter.clang_cl
        MsvcRoot      = $msvcRoot
        PowerShellExe = $detectedAfter.pwsh
        CMakeExe      = $detectedAfter.cmake
        NinjaExe      = $detectedAfter.ninja
        NasmExe       = $detectedAfter.nasm
        Output        = $candidate
    }
    if ($detectedAfter.git)      { $cfgArgs["GitExe"]     = $detectedAfter.git }
    if ($glslangExe)             { $cfgArgs["GlslangExe"] = $glslangExe }
    if ($detectedAfter.python)   { $cfgArgs["PythonExe"]  = $detectedAfter.python }
    if ($detectedAfter.lld_link) { $cfgArgs["LldLink"]    = $detectedAfter.lld_link }
    if ($detectedAfter.llvm_lib) { $cfgArgs["LlvmLib"]    = $detectedAfter.llvm_lib }
    if ($detectedAfter.sdk_include -and $detectedAfter.sdk_library -and $detectedAfter.sdk_bin) {
        $cfgArgs["SdkInclude"] = $detectedAfter.sdk_include
        $cfgArgs["SdkLibrary"] = $detectedAfter.sdk_library
        $cfgArgs["SdkBin"]     = $detectedAfter.sdk_bin
    }
    & (Join-Path $RepoRoot "launcher/configure_toolchain.ps1") @cfgArgs
    if ($LASTEXITCODE -ne 0) { throw "configure_toolchain.ps1 failed (exit $LASTEXITCODE)." }
    Confirm-ToolchainDescriptor $detectedAfter.python $candidate
    if (Test-Path -LiteralPath $descOut -PathType Leaf) {
        [IO.File]::Replace($candidate, $descOut, "$descOut.previous-$([Guid]::NewGuid().ToString('N'))")
    } else {
        Move-Item -LiteralPath $candidate -Destination $descOut
    }
} finally {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { Remove-Item -LiteralPath $candidate -Force }
}

Write-Host "`n[provision] COMPLETE! Toolchain descriptor ready: $descOut"
