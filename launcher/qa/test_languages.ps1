param(
    [Parameter(Mandatory)][string]$Launcher,
    [Parameter(Mandatory)][string]$Evidence
)

$ErrorActionPreference = 'Stop'
$Launcher = (Resolve-Path -LiteralPath $Launcher).Path
$Evidence = (New-Item -ItemType Directory -Path $Evidence).FullName
$profile = Join-Path $Evidence 'preferences'

function Run-LanguageCheck([string]$State, [string]$Select, [string]$Name) {
    $output = Join-Path $Evidence "$Name.json"
    $arguments = @('--qa-language', ('"' + $State + '"'), $Select, ('"' + $output + '"'))
    $process = Start-Process -FilePath $Launcher -ArgumentList $arguments -WindowStyle Hidden -PassThru
    if (!$process.WaitForExit(20000) -or $process.ExitCode -ne 0 -or !(Test-Path -LiteralPath $output)) {
        throw "Launcher language check failed for $Name."
    }
    Get-Content -LiteralPath $output -Raw -Encoding utf8 | ConvertFrom-Json
}

$fresh = Run-LanguageCheck $profile '-' 'fresh'
if ($fresh.initial -ne 'en-US' -or $fresh.home -ne 'Home' -or $fresh.fallback -ne 'English fallback') {
    throw 'A fresh profile did not use English.'
}
$fresh

$labels = [ordered]@{ 'zh-CN'='主页'; 'ja-JP'='ホーム'; 'pt-BR'='Início'; 'es-ES'='Inicio'; 'en-US'='Home' }
foreach ($locale in $labels.Keys) {
    $selected = Run-LanguageCheck $profile $locale "$locale-selected"
    $reopened = Run-LanguageCheck $profile '-' "$locale-reopened"
    if ($selected.selected -ne $locale -or $reopened.initial -ne $locale -or $reopened.home -cne $labels[$locale]) {
        throw "$locale did not render and persist."
    }
    $reopened
}

$legacy = (New-Item -ItemType Directory -Path (Join-Path $Evidence 'legacy')).FullName
@{ Folder=(Join-Path $legacy 'Game'); Language=1 } | ConvertTo-Json |
    Set-Content -LiteralPath (Join-Path $legacy 'launcher.user.json') -Encoding utf8
if ((Run-LanguageCheck $legacy '-' 'legacy-index').initial -ne 'pt-BR') {
    throw 'The old locale index did not load.'
}

$unknown = (New-Item -ItemType Directory -Path (Join-Path $Evidence 'unknown')).FullName
@{ Folder=(Join-Path $unknown 'Game'); UiLanguage='fr-FR' } | ConvertTo-Json |
    Set-Content -LiteralPath (Join-Path $unknown 'launcher.user.json') -Encoding utf8
if ((Run-LanguageCheck $unknown '-' 'unsupported-locale').initial -ne 'en-US') {
    throw 'An unsupported locale did not fall back to English.'
}

$screenshots = Join-Path $Evidence 'screenshots'
$process = Start-Process -FilePath $Launcher -ArgumentList '--qa-capture', ('"' + $screenshots + '"') -WindowStyle Hidden -PassThru
if (!$process.WaitForExit(25000) -or $process.ExitCode -ne 0 -or
    (Get-ChildItem -LiteralPath $screenshots -Filter 'controls-*.png').Count -ne $labels.Count) {
    throw 'The launcher did not capture all five locales.'
}
