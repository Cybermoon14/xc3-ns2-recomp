# Write the portable installer's local toolchain descriptor from explicit source inputs and Windows build tools.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Lifter,
    [Parameter(Mandatory)][string]$Nxrt,
    [Parameter(Mandatory)][string]$Media,
    [Parameter(Mandatory)][string]$Graphics,
    [Parameter(Mandatory)][string]$NsoReader,
    [Parameter(Mandatory)][string]$Translator,
    [string]$Validator,
    [Parameter(Mandatory)][string]$Output,
    [string]$ClangCl,
    [string]$LldLink,
    [string]$LlvmLib,
    [string]$MsvcRoot,
    [string]$SdkRoot,
    [string]$SdkVersion,
    [string]$SdkInclude,
    [string]$SdkLibrary,
    [string]$SdkBin,
    [string]$PowerShellExe,
    [string]$CMakeExe,
    [string]$NinjaExe,
    [string]$GitExe,
    [string]$NasmExe,
    [string]$GlslangExe,
    [string]$PythonExe,
    [switch]$Force
)
$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}

function DirectoryPath([string]$Path, [string]$Name) {
    if (!$Path -or !(Test-Path -LiteralPath $Path -PathType Container)) { throw "Missing directory for $Name ($Path)." }
    (Resolve-Path -LiteralPath $Path).Path
}

function ExecutablePath([string]$Path, [string]$Name, [bool]$Required = $true) {
    if (!$Path) {
        $command = Get-Command "$Name.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($command) { $Path = $command.Source }
    }
    if (!$Path -or !(Test-Path -LiteralPath $Path -PathType Leaf)) {
        if ($Required) { throw "Missing executable for $Name." }
        return $null
    }
    (Resolve-Path -LiteralPath $Path).Path
}

if (!$MsvcRoot) {
    . (Join-Path $PSScriptRoot "msvc_toolset.ps1")
    $toolset = Get-SupportedMsvcToolsets -Roots @(Get-VisualStudioMsvcRoots) | Where-Object {
        (Test-Path -LiteralPath (Join-Path $_.FullName "include/yvals_core.h") -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $_.FullName "lib/x64/libcmt.lib") -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $_.FullName "bin/Hostx64/x64/link.exe") -PathType Leaf)
    } | Select-Object -First 1
    if (!$toolset) { throw "MSVC 14.44 was not found. Run provision_dependencies.ps1 to select or obtain it." }
    $MsvcRoot = $toolset.FullName
    if (!$ClangCl) {
        $vs = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $toolset.Parent.FullName))
        $llvm = Join-Path $vs "VC/Tools/Llvm/x64/bin/clang-cl.exe"
        if (Test-Path -LiteralPath $llvm -PathType Leaf) { $ClangCl = $llvm }
    }
}

if (!$SdkInclude -or !$SdkLibrary -or !$SdkBin) {
    if (!$SdkRoot) {
        foreach ($regPath in @(
            "HKLM:/SOFTWARE/Microsoft/Windows Kits/Installed Roots",
            "HKLM:/SOFTWARE/WOW6432Node/Microsoft/Windows Kits/Installed Roots"
        )) {
            $kits = Get-ItemProperty $regPath -ErrorAction SilentlyContinue
            if ($kits -and $kits.KitsRoot10 -and (Test-Path -LiteralPath $kits.KitsRoot10 -PathType Container)) {
                $SdkRoot = $kits.KitsRoot10
                break
            }
        }
        if (!$SdkRoot) {
            $fallbackKit = Join-Path ${env:ProgramFiles(x86)} "Windows Kits/10"
            if (Test-Path -LiteralPath $fallbackKit -PathType Container) { $SdkRoot = $fallbackKit }
        }
        if (!$SdkRoot) { throw "Install an official Windows SDK or set -SdkRoot / -SdkInclude." }
    }
    if (!$SdkVersion) {
        $incBase = Join-Path $SdkRoot "Include"
        if (Test-Path -LiteralPath $incBase -PathType Container) {
            $SdkVersion = Get-ChildItem -LiteralPath $incBase -Directory |
                Where-Object { $_.Name -match "^10\.0\.\d+\.\d+$" } |
                Sort-Object { [version]$_.Name } -Descending |
                Where-Object { Test-Path -LiteralPath (Join-Path $SdkRoot "Lib/$($_.Name)/um/x64") -PathType Container } |
                Select-Object -First 1 -ExpandProperty Name
        }
        if (!$SdkVersion) { throw "A complete Windows x64 SDK could not be found under $SdkRoot." }
    }
    if (!$SdkInclude) { $SdkInclude = Join-Path $SdkRoot "Include/$SdkVersion" }
    if (!$SdkLibrary) { $SdkLibrary = Join-Path $SdkRoot "Lib/$SdkVersion" }
    if (!$SdkBin) { $SdkBin = Join-Path $SdkRoot "bin/$SdkVersion/x64" }
}

if (!$Validator -and $env:VULKAN_SDK) {
    $sdkValidator = Join-Path $env:VULKAN_SDK "Bin/spirv-val.exe"
    if (Test-Path -LiteralPath $sdkValidator -PathType Leaf) { $Validator = $sdkValidator }
}
if ($ClangCl) {
    $clangDir = Split-Path -Parent $ClangCl
    if (!$LldLink) {
        $cand = Join-Path $clangDir "lld-link.exe"
        if (Test-Path -LiteralPath $cand -PathType Leaf) { $LldLink = $cand }
    }
    if (!$LlvmLib) {
        $cand = Join-Path $clangDir "llvm-lib.exe"
        if (Test-Path -LiteralPath $cand -PathType Leaf) { $LlvmLib = $cand }
    }
}

if (!$PowerShellExe) {
    $pwshCandidate = Join-Path $PSHOME "pwsh.exe"
    $ps5Candidate = Join-Path $env:SystemRoot "System32/WindowsPowerShell/v1.0/powershell.exe"
    if (Test-Path -LiteralPath $pwshCandidate -PathType Leaf) { $PowerShellExe = $pwshCandidate }
    elseif (Test-Path -LiteralPath $ps5Candidate -PathType Leaf) { $PowerShellExe = $ps5Candidate }
}

$needsGit = !((Test-Path -LiteralPath (Join-Path $Nxrt ".ouroboros-pinned-commit.json") -PathType Leaf) -and
              (Test-Path -LiteralPath (Join-Path $Lifter ".ouroboros-pinned-commit.json") -PathType Leaf))

$directories = [ordered]@{
    Lifter = $Lifter; Nxrt = $Nxrt; Media = $Media; Graphics = $Graphics; NsoReader = $NsoReader
    VcInclude = Join-Path $MsvcRoot "include"
    VcLibrary = Join-Path $MsvcRoot "lib/x64"
    VcBin = Join-Path $MsvcRoot "bin/Hostx64/x64"
    SdkInclude = $SdkInclude
    SdkLibrary = $SdkLibrary
    SdkBin = $SdkBin
}
$executables = [ordered]@{
    Translator = ExecutablePath $Translator "spirv_harness" $true
    Validator = ExecutablePath $Validator "spirv-val" $true
    ClangCl = ExecutablePath $ClangCl "clang-cl" $true
    PowerShell = ExecutablePath $PowerShellExe "powershell" $true
    CMake = ExecutablePath $CMakeExe "cmake" $true
    Ninja = ExecutablePath $NinjaExe "ninja" $true
    Nasm = ExecutablePath $NasmExe "nasm" $true
}
$optGit = ExecutablePath $GitExe "git" $needsGit
if ($optGit) { $executables["Git"] = $optGit }
$optGlslang = ExecutablePath $GlslangExe "glslangValidator" $false
if ($optGlslang) { $executables["Glslang"] = $optGlslang }
$optPython = ExecutablePath $PythonExe "python" $false
if ($optPython) { $executables["Python"] = $optPython }
$optLld = ExecutablePath $LldLink "lld-link" $false
if ($optLld) { $executables["LldLink"] = $optLld }
$optLlvmLib = ExecutablePath $LlvmLib "llvm-lib" $false
if ($optLlvmLib) { $executables["LlvmLib"] = $optLlvmLib }

$paths = [ordered]@{}
$hashes = [ordered]@{}
foreach ($name in $directories.Keys) { $paths[$name] = DirectoryPath $directories[$name] $name }
foreach ($name in $executables.Keys) {
    $paths[$name] = $executables[$name]
    $hashes[$name] = (Get-FileHash -LiteralPath $paths[$name] -Algorithm SHA256).Hash.ToLowerInvariant()
}
foreach ($entry in @("lib/avcodec.lib","lib/vpx.lib","lib/vorbis.lib","lib/ogg.lib","bin/avcodec-63.dll")) {
    if (!(Test-Path -LiteralPath (Join-Path $paths.Media $entry) -PathType Leaf)) { throw "Missing media development input: $entry." }
}
$outFull = [IO.Path]::GetFullPath($Output)
$outDir = Split-Path -Parent $outFull
if ($outDir) { New-Item -ItemType Directory -Path $outDir -Force | Out-Null }
if ((Test-Path -LiteralPath $outFull) -and !$Force) { throw "Output descriptor already exists: $outFull (pass -Force to overwrite)." }
$payload = [ordered]@{ paths = $paths; sha256 = $hashes } | ConvertTo-Json -Depth 4
[IO.File]::WriteAllText($outFull, $payload + "`n", [Text.UTF8Encoding]::new($false))
Write-Host "Wrote verified toolchain descriptor: $outFull"
