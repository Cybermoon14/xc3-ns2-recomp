param([switch]$PrepareOnly)

$ErrorActionPreference = 'Stop'
$p2 = $PSScriptRoot
$project = Split-Path (Split-Path $p2 -Parent) -Parent
$p11 = Join-Path (Split-Path $p2 -Parent) 'graphics-performance-p1-candidate'
$seed = Join-Path $p2 'sandbox'
$receipt = Get-Content -LiteralPath "$seed\ouroboros-install.json" -Raw | ConvertFrom-Json
$storage = (New-Item -ItemType Directory -Force -Path "$project\Temp\graphics-performance-p2").FullName
$output = New-Item -ItemType Directory -Force -Path "$seed\logs\ab-$(Get-Date -Format 'yyyyMMdd-HHmmssfff')"
$envSettings = @{
    NXRT_UPSCALE_INTERNAL_RESOLUTION = 'fixed_1080p'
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
    foreach ($run in @(
        @{Name = 'P1.1'; Exe = "$p11\runtime\xc3.exe"},
        @{Name = 'P2'; Exe = "$p2\runtime\xc3.exe"}
    )) {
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
                Write-Host "$($run.Name) - title, field and heavy combat, same route twice. Check actual input and provider in F10."
                if ($run.Name -eq 'P2') { [void](Read-Host 'Press Enter when ready to start P2') }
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
