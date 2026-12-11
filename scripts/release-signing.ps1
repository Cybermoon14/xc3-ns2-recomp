# Interactive owner custody and local packaging. This script never publishes.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('NewKey','ExportPublic','EmbedPublic','Build','Sign','Seal','Verify')][string]$Action,
    [string]$Vault = 'M:\Ouroboros-Signing-Vault',
    [string]$PublicKey,
    [string]$Fingerprint,
    [string]$Version = '0.2.1-preview',
    [ValidateSet('Launcher','Runtime')][string]$Scope = 'Launcher',
    [string]$Baseline,
    [string]$BaselineSha = '67957eb56b0de7af5f03499ce019670b8d98dc4d4c54178dba317d5b3bcbf3a3',
    [string]$ReleaseDirectory
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$project = Split-Path -Parent $repo
. (Join-Path $project 'Enter-Development.ps1')
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$portable = Join-Path $project 'Toolchain/Portable'
$python = Join-Path $portable 'python/python.exe'
$assetTool = Join-Path $PSScriptRoot 'signing/release_assets.py'
$ownerProject = Join-Path $PSScriptRoot 'signing/Ouroboros.Signing.csproj'
$ownerTool = Join-Path $PSScriptRoot 'signing/bin/Release/net10.0-windows/Ouroboros.Signing.dll'
if (!$PublicKey) { $PublicKey = Join-Path $project 'Signing/publisher-key.public.json' }
if (!$Baseline) { $Baseline = Join-Path $project 'Releases/v0.2.0-preview-final/xc3-ns2-recomp-v0.2.0-preview-windows-x64.zip' }
if (!$ReleaseDirectory) { $ReleaseDirectory = Join-Path $project "Releases/v$Version-signed" }
$releaseRoot = [IO.Path]::GetFullPath((Join-Path $project 'Releases'))
$ReleaseDirectory = [IO.Path]::GetFullPath($ReleaseDirectory)
if ((Split-Path -Parent $ReleaseDirectory) -ine $releaseRoot) { throw 'Use a direct child of the project Releases directory.' }

function Invoke-Assets {
    & $python -I -B -X utf8 $assetTool @args
    if ($LASTEXITCODE -ne 0) { throw "Public release verification failed (exit $LASTEXITCODE)." }
}

function Build-OwnerTool {
    dotnet build $ownerProject --nologo -c Release
    if ($LASTEXITCODE -ne 0) { throw 'Could not build the local owner signing utility.' }
}

function Invoke-Owner {
    # Arguments contain paths and public hashes only. The console reads the passphrase.
    & dotnet $ownerTool @args
    if ($LASTEXITCODE -ne 0) { throw "Owner signing step did not complete (exit $LASTEXITCODE)." }
}

if ($Action -in 'NewKey','ExportPublic') {
    if (Test-Path -LiteralPath $PublicKey) { throw 'Choose a new public output path.' }
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($PublicKey)))
    Build-OwnerTool
    $mode = if ($Action -eq 'NewKey') { 'new-key' } else { 'export-public' }
    Invoke-Owner $mode $Vault $PublicKey $project
    return
}

if ($Fingerprint -cnotmatch '^[a-f0-9]{64}$') {
    throw 'Pass the full lowercase SHA-256 fingerprint shown by the owner terminal.'
}
if ($Action -eq 'EmbedPublic') {
    Invoke-Assets embed-public $PublicKey $Fingerprint
    Write-Output 'Review and commit the public-only trust change before building.'
    return
}
if ($Version -cnotmatch '^\d+\.\d+\.\d+-preview(?:\.[0-9]+)?$' -or $BaselineSha -cnotmatch '^[a-f0-9]{64}$') {
    throw 'Supply a preview version and the verified published baseline SHA-256.'
}
$common = @($ReleaseDirectory, $Baseline, $BaselineSha, $Fingerprint)

switch ($Action) {
    'Build' {
        Invoke-Assets key-check $Fingerprint
        $status = @(git --no-optional-locks status --porcelain)
        if ($LASTEXITCODE -ne 0 -or $status.Count) { throw 'Commit the reviewed source and public trust map before packaging.' }
        if (Test-Path -LiteralPath $ReleaseDirectory) { throw 'Select a new release directory.' }
        $tempRoot = (Resolve-Path -LiteralPath (Join-Path $project 'Temp')).ProviderPath
        if ((Get-Item -LiteralPath $tempRoot).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected temporary directory reparse point.' }
        $stage = [IO.Path]::GetFullPath((Join-Path $tempRoot "release-signing-$([guid]::NewGuid().ToString('N'))"))
        if ((Split-Path -Parent $stage) -ne $tempRoot) { throw 'Unexpected packaging location.' }
        [void][IO.Directory]::CreateDirectory($stage)
        [void][IO.Directory]::CreateDirectory($ReleaseDirectory)
        try {
            $launcher = Join-Path $stage 'launcher'
            dotnet publish launcher/Ouroboros.csproj --nologo -c Release -r win-x64 --self-contained true -o $launcher
            if ($LASTEXITCODE -ne 0) { throw 'Launcher publish failed.' }
            $full = Join-Path $ReleaseDirectory "xc3-ns2-recomp-v$Version-windows-x64.zip"
            $delta = Join-Path $ReleaseDirectory "xc3-ns2-recomp-v$Version-launcher-update.zip"
            $manifest = Join-Path $ReleaseDirectory 'ouroboros-update-v1.json'
            & $python -I -B launcher/package_public.py $launcher (Join-Path $stage 'export') $full --portable-toolchain $portable --version $Version
            if ($LASTEXITCODE -ne 0) { throw 'Full portable package verification failed.' }
            & $python -I -B launcher/package_qol.py $Baseline $full $delta $manifest --baseline-sha $BaselineSha --scope ($Scope.ToLowerInvariant())
            if ($LASTEXITCODE -ne 0) { throw 'Update manifest verification failed.' }
            Invoke-Assets preflight @common
            Write-Output 'Unsigned production-trust candidate prepared locally. The owner must authorize signing.'
        } finally {
            if (Test-Path -LiteralPath $stage -PathType Container) {
                $resolved = (Resolve-Path -LiteralPath $stage).ProviderPath
                if ($resolved -eq $stage -and (Split-Path -Parent $resolved) -eq $tempRoot) {
                    if (!(Get-ChildItem -LiteralPath $stage -Force -Recurse -Attributes ReparsePoint | Select-Object -First 1)) {
                        Remove-Item -LiteralPath $stage -Recurse -Force
                    }
                }
            }
        }
    }
    'Sign' {
        $signature = Join-Path $ReleaseDirectory 'ouroboros-update-v1.sig'
        $pending = "$signature.pending"
        if ((Test-Path -LiteralPath $signature) -or (Test-Path -LiteralPath $pending)) {
            throw 'A signature already exists. Use Seal or Verify to finish an interrupted verification.'
        }
        $validated = (Invoke-Assets preflight @common | Out-String) | ConvertFrom-Json
        Build-OwnerTool
        Invoke-Owner sign $Vault $project (Join-Path $ReleaseDirectory 'ouroboros-update-v1.json') $pending $validated.manifest_sha256 $Fingerprint
        Invoke-Assets seal @common
        Invoke-Assets verify @common
    }
    'Seal' { Invoke-Assets seal @common; Invoke-Assets verify @common }
    'Verify' { Invoke-Assets verify @common }
}
