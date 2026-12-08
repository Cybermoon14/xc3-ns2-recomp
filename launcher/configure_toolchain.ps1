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
    [string]$MsvcRoot,
    [string]$SdkRoot,
    [string]$SdkVersion,
    [string]$SdkInclude,
    [string]$SdkLibrary,
    [string]$SdkBin,
    [switch]$Force
)
$ErrorActionPreference = "Stop"

function DirectoryPath([string]$Path, [string]$Name) {
    if (!$Path -or !(Test-Path -LiteralPath $Path -PathType Container)) { throw "Missing directory for $Name ($Path)." }
    (Resolve-Path -LiteralPath $Path).Path
}

function ExecutablePath([string]$Path, [string]$Name) {
    if (!$Path) {
        $command = Get-Command "$Name.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        $Path = $command.Source
    }
    if (!$Path -or !(Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Missing executable for $Name." }
    (Resolve-Path -LiteralPath $Path).Path
}

if (!$MsvcRoot) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio/Installer/vswhere.exe"
    if (!(Test-Path -LiteralPath $vswhere -PathType Leaf)) { throw "Install the official Visual Studio C++ Build Tools or set -MsvcRoot." }
    $vs = & $vswhere -latest -products "*" -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$vs) { throw "Visual Studio C++ Build Tools were not found." }
    $vcRoot = Join-Path $vs "VC/Tools/MSVC"
    $versionFile = Join-Path $vs "VC/Auxiliary/Build/Microsoft.VCToolsVersion.default.txt"
    $vcVersion = (Get-Content -LiteralPath $versionFile -Raw).Trim()
    $MsvcRoot = Join-Path $vcRoot $vcVersion
    if (!$ClangCl) {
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
    Translator = ExecutablePath $Translator "spirv_harness"
    Validator = ExecutablePath $Validator "spirv-val"
    ClangCl = ExecutablePath $ClangCl "clang-cl"
    PowerShell = ExecutablePath (Join-Path $PSHOME "pwsh.exe") "pwsh"
    CMake = ExecutablePath "" "cmake"
    Ninja = ExecutablePath "" "ninja"
    Git = ExecutablePath "" "git"
    Nasm = ExecutablePath "" "nasm"
}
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
if ((Test-Path -LiteralPath $outFull) -and !$Force) { throw "Select a new descriptor path (or pass -Force to update)." }
New-Item -ItemType Directory -Path (Split-Path -Parent $outFull) -Force | Out-Null
$json = [ordered]@{ paths = $paths; sha256 = $hashes } | ConvertTo-Json -Depth 4
$tmp = "$outFull.tmp"
[IO.File]::WriteAllText($tmp, $json + "`n", [Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $tmp -Destination $outFull -Force
Get-Item -LiteralPath $outFull
