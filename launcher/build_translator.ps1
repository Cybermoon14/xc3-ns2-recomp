# Build a game-independent shader translator from the pinned upstream sources.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$NxrtCheckout,
    [Parameter(Mandatory)][string]$Output,
    [string]$RyubingCheckout,
    [string]$RyubingArchive
)
$ErrorActionPreference = "Stop"
$env:DOTNET_CLI_UI_LANGUAGE = "en-US"
if ($RyubingCheckout -and $RyubingArchive) { throw "Specify a checkout or an archive." }
$nxrtPin = "8f73e6044b2832d6418ec7a3a1552434c9d80c08"
$ryubingPin = "a82350bb774f70fcbd41c9987bf67a3775409963"
$ryubingSha = "0092586e9fcff0f6029b44d89061c5e8959243df9e9ca4fade2202168749ecf8"
if ((git -C $NxrtCheckout rev-parse HEAD) -ne $nxrtPin -or
    (git -C $NxrtCheckout status --porcelain --untracked-files=no)) {
    throw "Select the verified, unmodified NXRT checkout."
}
if ($RyubingCheckout -and ((git -C $RyubingCheckout rev-parse HEAD) -ne $ryubingPin -or
    (git -C $RyubingCheckout status --porcelain --untracked-files=no))) {
    throw "Select the verified, unmodified Ryubing checkout."
}
if (Test-Path -LiteralPath $Output) { throw "Select a new translator output directory." }
$outputFolder = (New-Item -ItemType Directory -Path $Output).FullName
$source = "third_party/fefw-recomp/tools/shaders"
$archive = Join-Path $outputFolder "translator-source.tar"
& git -C $NxrtCheckout archive --format=tar "--output=$archive" $nxrtPin "$source/ampere" "$source/harness" "$source/scripts" "$source/licenses"
if ($LASTEXITCODE -ne 0) { throw "Could not export the pinned shader translator sources." }
& tar.exe -xf $archive -C $outputFolder --strip-components 4
if ($LASTEXITCODE -ne 0) { throw "Could not unpack the pinned shader translator sources." }
Remove-Item -LiteralPath $archive
New-Item -ItemType File -Path (Join-Path $outputFolder ".ouroboros-r4-staging") | Out-Null
& python -B (Join-Path (Split-Path -Parent $PSScriptRoot) "tools/patch_r4_sured.py") $outputFolder
if ($LASTEXITCODE -ne 0) { throw "The XC3 SURED patch failed." }
$setup = Join-Path $outputFolder "scripts/setup_ryujinx.ps1"
if (!$RyubingCheckout) {
    if (!$RyubingArchive) {
        $RyubingArchive = Join-Path $outputFolder "ryubing-source.tar.gz"
        & curl.exe --silent --show-error --fail --location --retry 3 "https://git.ryujinx.app/projects/Ryubing/archive/$ryubingPin.tar.gz" --output $RyubingArchive
        if ($LASTEXITCODE -ne 0) { throw "Could not retrieve the official pinned Ryubing sources." }
    }
    if ((Get-FileHash -LiteralPath $RyubingArchive -Algorithm SHA256).Hash -ne $ryubingSha) {
        throw "The Ryubing archive SHA-256 does not match the pinned revision."
    }
    & tar.exe -xzf $RyubingArchive -C $outputFolder
    if ($LASTEXITCODE -ne 0) { throw "Could not unpack the pinned Ryubing sources." }
    $RyubingCheckout = Join-Path $outputFolder "ryubing"
}
if (!(Test-Path -LiteralPath (Join-Path $RyubingCheckout "src/Ryujinx.Common") -PathType Container)) {
    throw "The pinned Ryubing source tree is incomplete."
}
& $setup -Ryubing $RyubingCheckout
& dotnet build (Join-Path $outputFolder "harness/SpirvHarness.csproj") -c Release
if ($LASTEXITCODE -ne 0) { throw "The shader translator build failed." }
Get-FileHash -LiteralPath (Join-Path $outputFolder "build/bin/Release/net10.0/spirv_harness.exe") -Algorithm SHA256
