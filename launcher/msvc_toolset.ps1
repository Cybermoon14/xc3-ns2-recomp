# Resolve the MSVC series supported by the pinned portable Clang release.
function Get-VisualStudioMsvcRoots {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio/Installer/vswhere.exe"
    if (!(Test-Path -LiteralPath $vswhere -PathType Leaf)) { return }
    $installations = & $vswhere -all -products "*" -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    foreach ($installation in $installations) {
        Join-Path $installation "VC/Tools/MSVC"
    }
}

function Get-SupportedMsvcToolsets([string[]]$Roots) {
    foreach ($root in $Roots) {
        if (!$root -or !(Test-Path -LiteralPath $root -PathType Container)) { continue }
        Get-ChildItem -LiteralPath $root -Directory |
            Where-Object { $_.Name -match '^14\.44\.\d+$' } | Sort-Object { [version]$_.Name } -Descending
    }
}
