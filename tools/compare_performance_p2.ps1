param(
    [switch]$PrepareOnly,
    [ValidateSet('P11', 'Production')][string]$Baseline = 'P11'
)

$ErrorActionPreference = 'Stop'
$p2 = $PSScriptRoot
$project = Split-Path (Split-Path $p2 -Parent) -Parent
$p11 = Join-Path (Split-Path $p2 -Parent) 'graphics-performance-p1-candidate'
$seed = Join-Path $p2 'sandbox'
$receipt = Get-Content -LiteralPath "$seed\ouroboros-install.json" -Raw | ConvertFrom-Json
$candidateName = if ((Split-Path $p2 -Leaf) -eq 'graphics-performance-p21-candidate') { 'P2.1' } else { 'P2' }
$tempStage = if ($candidateName -eq 'P2.1') { 'graphics-performance-p21' } else { 'graphics-performance-p2' }
$policy = 'fixed_1080p'
$baselineRun = @{Name = 'P1.1'; Exe = "$p11\runtime\xc3.exe"}
if ($Baseline -eq 'Production') {
    $production = Join-Path (Split-Path $project -Parent) 'Nova pasta'
    $productionReceipt = Get-Content -LiteralPath "$production\ouroboros-install.json" -Raw | ConvertFrom-Json
    if ($productionReceipt.shader_pack_sha256 -ne $receipt.shader_pack_sha256) {
        throw 'The production shader pack differs from the candidate seed.'
    }
    $baselineRun = @{Name = 'Production'; Exe = $productionReceipt.exe}
    $policy = 'dynamic'
    Write-Host 'Dynamic on both runs. Compare windows only when the measured inputs match.'
}
$storage = (New-Item -ItemType Directory -Force -Path "$project\Temp\$tempStage").FullName
$output = New-Item -ItemType Directory -Force -Path "$seed\logs\ab-$(Get-Date -Format 'yyyyMMdd-HHmmssfff')"
$envSettings = @{
    NXRT_UPSCALE_INTERNAL_RESOLUTION = $policy
    NXRT_UPSCALE_RENDER_QUALITY = 'native'
    NXRT_AM_RESOLUTION = '1920x1080'
    NXRT_UPSCALE_AUTO_MIP_BIAS = '0'
    NXRT_DLSS_UPSCALER = 'taau'
    NXRT_DLSS_FRAME_GEN = 'off'
    NXRT_NVN_SHADER_CACHE = (Join-Path $seed 'shaders\shaders')
    NXRT_NVN_SHADER_PACK_WRITE = '0'
    NXRT_DIAG_HITCH_LOG = '1'
    NXRT_DIAG_SOAK_CSV = 'logs\soak.jsonl'
    NXRT_DIAG_SOAK_INTERVAL_S = '5'
    XC3_WINDOWED = '1'
    PATH = "$($receipt.media);$env:PATH"
}
$originalEnv = @{}
try {
    foreach ($entry in $envSettings.GetEnumerator()) {
        $originalEnv[$entry.Key] = [Environment]::GetEnvironmentVariable($entry.Key)
        [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value)
    }
    foreach ($run in @($baselineRun, @{Name = $candidateName; Exe = $receipt.exe})) {
        $scratch = New-Item -ItemType Directory -Path (Join-Path $storage ('ab-' + [guid]::NewGuid()))
        $runOutput = New-Item -ItemType Directory -Path (Join-Path $output.FullName $run.Name)
        try {
            foreach ($file in 'nxrt.ini','controls.ini','relr.tsv','pipeline_cache.bin','pipeline_keys.bin','shader_order.txt','save') {
                Copy-Item -LiteralPath "$seed\$file" -Destination $scratch.FullName -Recurse
            }
            New-Item -ItemType Directory -Path "$scratch\logs","$scratch\mods" | Out-Null
            Copy-Item -LiteralPath "$seed\mods\controller-prompts" -Destination "$scratch\mods" -Recurse
            $controls = Get-Content -LiteralPath "$scratch\controls.ini" -Raw
            if ($controls -notmatch '(?m)^fps_limit\s*=\s*60\s*$' -or $controls -notmatch '(?m)^vsync\s*=\s*1\s*$') {
                throw 'The P2 seed must use a 60 FPS limit and VSync.'
            }
            $seedFiles = Get-ChildItem -LiteralPath $scratch.FullName -File -Recurse | Sort-Object FullName
            $seedFiles | ForEach-Object {
                $sha = (Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant()
                "$sha  $($_.FullName.Substring($scratch.FullName.Length + 1))"
            } | Set-Content -LiteralPath "$runOutput\seed.sha256" -Encoding UTF8
            (Get-FileHash -LiteralPath $run.Exe).Hash.ToLowerInvariant() |
                Set-Content -LiteralPath "$runOutput\runtime.sha256" -Encoding UTF8
            if (!$PrepareOnly) {
                Write-Host "$($run.Name) - steady title, Eagus exploration, then heavy combat. Repeat the same route. Check actual input and provider in F10."
                if ($run.Name -eq $candidateName) { [void](Read-Host "Press Enter when ready to start $candidateName") }
                $arguments = '"{0}" "{1}"' -f $receipt.exefs, $receipt.content
                $game = Start-Process -FilePath $run.Exe -WorkingDirectory $scratch.FullName -ArgumentList $arguments -PassThru
                $game.WaitForExit()
                if ($game.ExitCode -ne 0) { throw "$($run.Name) exited with $($game.ExitCode)" }
            }
        }
        finally {
            foreach ($file in 'boot.log','logs\soak.jsonl') {
                $path = Join-Path $scratch.FullName $file
                if (Test-Path -LiteralPath $path) { Copy-Item -LiteralPath $path -Destination $runOutput.FullName }
            }
            $resolved = (Resolve-Path -LiteralPath $scratch.FullName).ProviderPath
            if ((Split-Path $resolved -Parent) -ne (Resolve-Path -LiteralPath $storage).ProviderPath -or
                (Split-Path $resolved -Leaf) -notmatch '^ab-[0-9a-f-]{36}$') {
                throw "Unexpected scratch path: $resolved"
            }
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
finally {
    foreach ($name in $originalEnv.Keys) {
        [Environment]::SetEnvironmentVariable($name, $originalEnv[$name])
    }
}
Write-Host "A/B logs and starting hashes: $($output.FullName)"
