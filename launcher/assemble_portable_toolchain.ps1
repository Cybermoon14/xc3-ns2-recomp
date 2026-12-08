# Assemble the audited, legally redistributable portable toolchain for Project Ouroboros Windows releases.
# Strictly excludes proprietary Microsoft SDK/MSVC headers & libs and excludes all game-derived artifacts.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutputDir,
    [Parameter(Mandatory)][string]$ExistingToolchainRef,
    [string]$CacheDir
)
$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch {}

$Out = [IO.Path]::GetFullPath($OutputDir)
$Ref = [IO.Path]::GetFullPath($ExistingToolchainRef)
if (!$CacheDir) { $CacheDir = Join-Path (Split-Path -Parent $Out) "portable-downloads-cache" }
$Cache = [IO.Path]::GetFullPath($CacheDir)
New-Item -ItemType Directory -Path $Out, $Cache -Force | Out-Null

function Get-Sha([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Fetch-File([string]$Url, [string]$FileName) {
    $dest = Join-Path $Cache $FileName
    if (!(Test-Path -LiteralPath $dest -PathType Leaf)) {
        Write-Host "[assemble] Downloading $FileName ..."
        $part = "$dest.part"
        Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        & curl.exe --fail --silent --show-error --location --retry 3 --connect-timeout 25 -o $part $Url
        if ($LASTEXITCODE -ne 0) { throw "Download failed for $Url (exit $LASTEXITCODE)" }
        Move-Item -LiteralPath $part -Destination $dest -Force
    }
    return @{ Path = $dest; Sha256 = (Get-Sha $dest); Bytes = (Get-Item -LiteralPath $dest).Length; Url = $Url }
}

function Write-TreeManifest([string]$Dir, [string]$Commit, [string]$RepoUrl) {
    $files = [ordered]@{}
    Get-ChildItem -LiteralPath $Dir -Recurse -File | Where-Object { $_.Name -ne ".ouroboros-pinned-commit.json" } | Sort-Object FullName | ForEach-Object {
        $rel = $_.FullName.Substring($Dir.Length + 1).Replace('\', '/')
        $files[$rel] = Get-Sha $_.FullName
    }
    $obj = [ordered]@{ commit = $Commit; repo = $RepoUrl; file_count = $files.Count; files = $files }
    $json = $obj | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText((Join-Path $Dir ".ouroboros-pinned-commit.json"), $json + "`n", [Text.UTF8Encoding]::new($false))
}

function Dir-Bytes([string]$Dir) {
    ((Get-ChildItem -LiteralPath $Dir -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum)
}

$manifestItems = @()

# 1. Portable Python 3.11.9 embeddable + pinned binary wheels
$pyUrl = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
$pyDl = Fetch-File $pyUrl "python-3.11.9-embed-amd64.zip"
$pyDir = Join-Path $Out "python"
if (!(Test-Path -LiteralPath (Join-Path $pyDir "python.exe") -PathType Leaf)) {
    New-Item -ItemType Directory -Path $pyDir -Force | Out-Null
    & tar.exe -xf $pyDl.Path -C $pyDir
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting portable Python." }
    # Include only the bundled Python runtime and its local package directory.
    $pthFile = Join-Path $pyDir "python311._pth"
    $pthBody = "python311.zip`n.`nLib/site-packages`nimport site`n"
    [IO.File]::WriteAllText($pthFile, $pthBody, [Text.UTF8Encoding]::new($false))
    # Download & extract pinned pure/win_amd64 wheels into Lib/site-packages
    $wheelsDir = Join-Path $Cache "py311-wheels"
    New-Item -ItemType Directory -Path $wheelsDir -Force | Out-Null
    $reqPath = Join-Path (Split-Path -Parent $PSScriptRoot) "launcher/requirements.txt"
    & python -B -m pip download --only-binary=:all: --python-version 3.11 --platform win_amd64 --implementation cp --abi cp311 -d $wheelsDir -r $reqPath
    if ($LASTEXITCODE -ne 0) { throw "Failed downloading cp311 wheels." }
    $sitePkgs = Join-Path $pyDir "Lib/site-packages"
    New-Item -ItemType Directory -Path $sitePkgs -Force | Out-Null
    Get-ChildItem -LiteralPath $wheelsDir -Filter "*.whl" | ForEach-Object {
        & tar.exe -xf $_.FullName -C $sitePkgs
        if ($LASTEXITCODE -ne 0) { throw "Failed extracting wheel $($_.Name)" }
    }
    # Verify portable python can import all 4 packages cleanly with stripped env
    & (Join-Path $pyDir "python.exe") -B -c "import PIL, zstandard, capstone, lz4.block, ctypes; print('PORTABLE_PYTHON_OK')"
    if ($LASTEXITCODE -ne 0) { throw "Portable Python package import check failed." }
}
$manifestItems += [ordered]@{
    name = "Python Embeddable + Packages (Pillow 12.1.1, zstandard 0.23.0, capstone 5.0.9, lz4 4.4.4)"
    id = "python"
    version = "3.11.9"
    source_url = $pyUrl
    archive_sha256 = $pyDl.Sha256
    binary_path = "toolchain/python/python.exe"
    binary_sha256 = (Get-Sha (Join-Path $pyDir "python.exe"))
    license = "PSF-2.0 (Python), MIT-CMU (Pillow), BSD-3-Clause (zstandard, capstone, lz4)"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $pyDir)
}

# 2. Portable CMake 3.31.6
$cmUrl = "https://github.com/Kitware/CMake/releases/download/v3.31.6/cmake-3.31.6-windows-x86_64.zip"
$cmDl = Fetch-File $cmUrl "cmake-3.31.6-windows-x86_64.zip"
$cmDir = Join-Path $Out "cmake"
if (!(Test-Path -LiteralPath (Join-Path $cmDir "bin/cmake.exe") -PathType Leaf)) {
    $tmp = Join-Path $Cache "cmake-unpack"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    New-Item -ItemType Directory -Path $tmp, $cmDir -Force | Out-Null
    & tar.exe -xf $cmDl.Path -C $tmp
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting CMake." }
    $src = Join-Path $tmp "cmake-3.31.6-windows-x86_64"
    Copy-Item -LiteralPath (Join-Path $src "bin") -Destination $cmDir -Recurse -Force
    # Keep only CLI cmake/ctest/cpack (drop cmake-gui.exe Qt bloat if present, ~25 MiB savings)
    Get-ChildItem -LiteralPath (Join-Path $cmDir "bin") -File | Where-Object { $_.Name -match '^(cmake-gui|Qt\d|qwindows)' } | Remove-Item -Force -ErrorAction SilentlyContinue
    Copy-Item -LiteralPath (Join-Path $src "share") -Destination $cmDir -Recurse -Force
    New-Item -ItemType Directory -Path (Join-Path $cmDir "licenses") -Force | Out-Null
    $cmLic = Join-Path $src "doc/cmake/Copyright.txt"
    if (Test-Path -LiteralPath $cmLic) { Copy-Item -LiteralPath $cmLic -Destination (Join-Path $cmDir "licenses/CMAKE-Copyright.txt") -Force }
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
$manifestItems += [ordered]@{
    name = "CMake"
    id = "cmake"
    version = "3.31.6"
    source_url = $cmUrl
    archive_sha256 = $cmDl.Sha256
    binary_path = "toolchain/cmake/bin/cmake.exe"
    binary_sha256 = (Get-Sha (Join-Path $cmDir "bin/cmake.exe"))
    license = "BSD-3-Clause"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $cmDir)
}

# 3. Portable Ninja 1.12.1
$njUrl = "https://github.com/ninja-build/ninja/releases/download/v1.12.1/ninja-win.zip"
$njDl = Fetch-File $njUrl "ninja-1.12.1-win.zip"
$njDir = Join-Path $Out "ninja"
if (!(Test-Path -LiteralPath (Join-Path $njDir "ninja.exe") -PathType Leaf)) {
    New-Item -ItemType Directory -Path $njDir -Force | Out-Null
    & tar.exe -xf $njDl.Path -C $njDir
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting Ninja." }
}
$manifestItems += [ordered]@{
    name = "Ninja"
    id = "ninja"
    version = "1.12.1"
    source_url = $njUrl
    archive_sha256 = $njDl.Sha256
    binary_path = "toolchain/ninja/ninja.exe"
    binary_sha256 = (Get-Sha (Join-Path $njDir "ninja.exe"))
    license = "Apache-2.0"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $njDir)
}

# 4. Portable NASM 2.16.03
$naUrl = "https://www.nasm.us/pub/nasm/releasebuilds/2.16.03/win64/nasm-2.16.03-win64.zip"
$naDl = Fetch-File $naUrl "nasm-2.16.03-win64.zip"
$naDir = Join-Path $Out "nasm"
if (!(Test-Path -LiteralPath (Join-Path $naDir "nasm.exe") -PathType Leaf)) {
    $tmp = Join-Path $Cache "nasm-unpack"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    New-Item -ItemType Directory -Path $tmp, $naDir -Force | Out-Null
    & tar.exe -xf $naDl.Path -C $tmp
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting NASM." }
    Copy-Item -LiteralPath (Join-Path $tmp "nasm-2.16.03/nasm.exe") -Destination $naDir -Force
    $naLic = Join-Path $tmp "nasm-2.16.03/LICENSE"
    if (Test-Path -LiteralPath $naLic) { Copy-Item -LiteralPath $naLic -Destination $naDir -Force }
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
$manifestItems += [ordered]@{
    name = "NASM"
    id = "nasm"
    version = "2.16.03"
    source_url = $naUrl
    archive_sha256 = $naDl.Sha256
    binary_path = "toolchain/nasm/nasm.exe"
    binary_sha256 = (Get-Sha (Join-Path $naDir "nasm.exe"))
    license = "BSD-2-Clause"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $naDir)
}

# 5. Portable LLVM 19.1.7 (clang-cl + lld-link + llvm-lib/ar/rc/mt/cvtres + clang builtin headers)
$llvmUrl = "https://github.com/llvm/llvm-project/releases/download/llvmorg-19.1.7/LLVM-19.1.7-win64.exe"
$llvmDl = Fetch-File $llvmUrl "LLVM-19.1.7-win64.exe"
$llvmDir = Join-Path $Out "llvm"
if (!(Test-Path -LiteralPath (Join-Path $llvmDir "bin/clang-cl.exe") -PathType Leaf)) {
    $sz = "C:\Program Files\7-Zip\7z.exe"
    if (!(Test-Path -LiteralPath $sz)) { throw "7z.exe required to extract official LLVM-19.1.7-win64.exe" }
    New-Item -ItemType Directory -Path $llvmDir -Force | Out-Null
    Write-Host "[assemble] Extracting minimal compiler subset from official LLVM-19.1.7-win64.exe ..."
    & $sz x $llvmDl.Path "-o$llvmDir" -y `
        "bin\clang-cl.exe" "bin\lld-link.exe" "bin\llvm-lib.exe" "bin\llvm-ar.exe" `
        "bin\llvm-rc.exe" "bin\llvm-mt.exe" "bin\llvm-cvtres.exe" "bin\llvm-profdata.exe" `
        "lib\clang\19\include\*" "lib\clang\19\lib\windows\clang_rt.builtins-x86_64.lib" "LICENSE.TXT" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "7z extraction of LLVM failed ($LASTEXITCODE)." }
    if (!(Test-Path -LiteralPath (Join-Path $llvmDir "bin/clang-cl.exe") -PathType Leaf)) { throw "clang-cl.exe missing after LLVM extraction." }
}
$manifestItems += [ordered]@{
    name = "LLVM Clang-CL & LLD Toolset"
    id = "llvm"
    version = "19.1.7"
    source_url = $llvmUrl
    archive_sha256 = $llvmDl.Sha256
    binary_path = "toolchain/llvm/bin/clang-cl.exe"
    binary_sha256 = (Get-Sha (Join-Path $llvmDir "bin/clang-cl.exe"))
    license = "Apache-2.0 WITH LLVM-exception"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $llvmDir)
}

# 6. SPIRV-Tools (1.4.363.0) + Khronos glslangValidator (16.7.0)
$glslUrl = "https://github.com/KhronosGroup/glslang/releases/download/16.7.0/glslang-16.7.0-windows-x86_64-release.zip"
$glslDl = Fetch-File $glslUrl "glslang-16.7.0-windows-x86_64-release.zip"
$spvDir = Join-Path $Out "spirv-tools"
if (!(Test-Path -LiteralPath (Join-Path $spvDir "bin/glslangValidator.exe") -PathType Leaf)) {
    New-Item -ItemType Directory -Path (Join-Path $spvDir "bin"), (Join-Path $spvDir "licenses") -Force | Out-Null
    # Copy verified SPIRV-Tools from existing read-only reference
    Get-ChildItem -LiteralPath (Join-Path $Ref "spirv-tools/ucrt64/bin") -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $spvDir "bin") -Force
    }
    $tmp = Join-Path $Cache "glslang-unpack"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    & tar.exe -xf $glslDl.Path -C $tmp
    if ($LASTEXITCODE -ne 0) { throw "Failed extracting glslang." }
    $glslBin = if (Test-Path -LiteralPath (Join-Path $tmp "bin/glslangValidator.exe") -PathType Leaf) {
        Join-Path $tmp "bin/glslangValidator.exe"
    } else {
        Join-Path $tmp "bin/glslang.exe"
    }
    Copy-Item -LiteralPath $glslBin -Destination (Join-Path $spvDir "bin/glslangValidator.exe") -Force
    # Copy MSYS2/MinGW UCRT64 runtime DLLs required by spirv-val.exe under clean PATH
    $libstd = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Microsoft/WinGet/Packages") -Filter "libstdc++-6.dll" -Recurse -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'mingw64\\bin\\libstdc\+\+-6\.dll$' } | Select-Object -First 1
    if ($libstd) {
        Copy-Item -LiteralPath $libstd.FullName -Destination (Join-Path $spvDir "bin") -Force
        Copy-Item -LiteralPath (Join-Path $libstd.Directory.FullName "libgcc_s_seh-1.dll") -Destination (Join-Path $spvDir "bin") -Force
    }
    Copy-Item -LiteralPath (Join-Path $Ref "media/bin/libwinpthread-1.dll") -Destination (Join-Path $spvDir "bin") -Force
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
$manifestItems += [ordered]@{
    name = "Khronos SPIRV-Tools"
    id = "spirv_tools"
    version = "1.4.363.0"
    source_url = "https://mirror.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-spirv-tools-3~1.4.363.0-1-any.pkg.tar.zst"
    archive_sha256 = "d31d67fe918aeee21d1e930fd96360856a60146d23094e4ae8baf071a4049aaa"
    binary_path = "toolchain/spirv-tools/bin/spirv-val.exe"
    binary_sha256 = (Get-Sha (Join-Path $spvDir "bin/spirv-val.exe"))
    license = "Apache-2.0"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $spvDir)
}
$manifestItems += [ordered]@{
    name = "Khronos glslangValidator"
    id = "glslang"
    version = "16.7.0"
    source_url = $glslUrl
    archive_sha256 = $glslDl.Sha256
    binary_path = "toolchain/spirv-tools/bin/glslangValidator.exe"
    binary_sha256 = (Get-Sha (Join-Path $spvDir "bin/glslangValidator.exe"))
    license = "BSD-3-Clause / Apache-2.0"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Get-Item -LiteralPath (Join-Path $spvDir "bin/glslangValidator.exe")).Length
}

# 7. Precompiled Game-Independent Self-Contained Shader Translator (spirv_harness.exe + licenses)
$trDir = Join-Path $Out "translator"
if (!(Test-Path -LiteralPath (Join-Path $trDir "spirv_harness.exe") -PathType Leaf)) {
    throw "Expected precompiled standalone spirv_harness.exe at $trDir\spirv_harness.exe"
}
New-Item -ItemType Directory -Path (Join-Path $trDir "licenses") -Force | Out-Null
Get-ChildItem -LiteralPath (Join-Path $Ref "translator/licenses") -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $trDir "licenses") -Force
}
Copy-Item -LiteralPath (Join-Path $Ref "translator/ryubing/LICENSE.txt") -Destination (Join-Path $trDir "licenses/LICENSE.Ryubing-full.txt") -Force
$manifestItems += [ordered]@{
    name = "SURED Generic Shader Translator (spirv_harness.exe, self-contained)"
    id = "translator"
    version = "ryubing-a82350bb77 + xc2-8f73e604 + patch_r4_sured"
    source_url = "https://git.ryujinx.app/projects/Ryubing/archive/a82350bb774f70fcbd41c9987bf67a3775409963.tar.gz"
    archive_sha256 = "0092586e9fcff0f6029b44d89061c5e8959243df9e9ca4fade2202168749ecf8"
    binary_path = "toolchain/translator/spirv_harness.exe"
    binary_sha256 = (Get-Sha (Join-Path $trDir "spirv_harness.exe"))
    license = "MIT (Ryubing, mesa-nak, SaschaWillems) + GPL-3.0 (harness)"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $trDir)
}

# 8. Media Development & Runtime Kit (FFmpeg GPL + libvpx + libvorbis + libogg + libwinpthread)
$medDir = Join-Path $Out "media"
if (!(Test-Path -LiteralPath (Join-Path $medDir "bin/avcodec-63.dll") -PathType Leaf)) {
    Copy-Item -LiteralPath (Join-Path $Ref "media") -Destination $Out -Recurse -Force
    Remove-Item -LiteralPath (Join-Path $medDir "downloads") -Recurse -Force -ErrorAction SilentlyContinue
}
$manifestItems += [ordered]@{
    name = "FFmpeg + libvpx 1.17.0 + libvorbis 1.3.7 + libogg 1.3.6 + libwinpthread"
    id = "media"
    version = "avcodec-63 / avutil-61 / swresample-7 / libvpx-1.17.0 / libvorbis-1.3.7 / libogg-1.3.6"
    source_url = "https://github.com/BtbN/FFmpeg-Builds/releases & https://mirror.msys2.org/mingw/ucrt64/"
    binary_path = "toolchain/media/bin/avcodec-63.dll"
    binary_sha256 = (Get-Sha (Join-Path $medDir "bin/avcodec-63.dll"))
    license = "GPL-3.0 (FFmpeg), BSD-3-Clause (libvpx, libvorbis, libogg), MIT (libwinpthread)"
    redistribution = "bundled"
    stage = "installation_and_gameplay"
    installed_bytes = [long](Dir-Bytes $medDir)
}

# 9. Graphics 6 SHA-256 pinned source archives (extracted locally on demand with zero network!)
$gfxDir = Join-Path $Out "graphics"
New-Item -ItemType Directory -Path $gfxDir -Force | Out-Null
$gfxArchives = @(
    "SDL3-3.4.18.tar.gz","v1.92.9b.zip","v3.4.0.zip","zstd-1.5.7.tar.gz",
    "Vulkan-Headers-vulkan-sdk-1.4.363.0.zip","volk-vulkan-sdk-1.4.363.0.zip"
)
foreach ($a in $gfxArchives) {
    $dst = Join-Path $gfxDir $a
    if (!(Test-Path -LiteralPath $dst -PathType Leaf)) {
        Copy-Item -LiteralPath (Join-Path $Ref "graphics/$a") -Destination $dst -Force
    }
}
$manifestItems += [ordered]@{
    name = "Graphics Source Archives (SDL3 3.4.18, ImGui 1.92.9b, VMA 3.4.0, zstd 1.5.7, Vulkan-Headers 1.4.363.0, volk 1.4.363.0)"
    id = "graphics"
    version = "pinned-6-archives"
    source_url = "tools/prepare_m6_deps.ps1"
    binary_path = "toolchain/graphics/SDL3-3.4.18.tar.gz"
    binary_sha256 = (Get-Sha (Join-Path $gfxDir "SDL3-3.4.18.tar.gz"))
    license = "Zlib (SDL3), MIT (ImGui, VMA, volk), BSD-3-Clause (zstd), Apache-2.0 (Vulkan-Headers)"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $gfxDir)
}

# 10. Pinned Generic Recomp & NXRT Sources (no .git bloat, verified via deterministic SHA-256 manifests)
$recDir = Join-Path $Out "recomp"
New-Item -ItemType Directory -Path $recDir -Force | Out-Null

# 10a. nxrt @ 8f73e604
$nxrtDst = Join-Path $recDir "nxrt"
if (!(Test-Path -LiteralPath (Join-Path $nxrtDst ".ouroboros-pinned-commit.json") -PathType Leaf)) {
    New-Item -ItemType Directory -Path $nxrtDst -Force | Out-Null
    & robocopy (Join-Path $Ref "nxrt") $nxrtDst /E /XD ".git" ".github" "docs" /NFL /NDL /NJH /NJS /NC /NS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy nxrt failed ($LASTEXITCODE)" }
    Write-TreeManifest -Dir $nxrtDst -Commit "8f73e6044b2832d6418ec7a3a1552434c9d80c08" -RepoUrl "https://github.com/weile10000/xc2-ns2-recomp.git"
}
$manifestItems += [ordered]@{
    name = "NXRT Generic Runtime Source (xc2-ns2-recomp)"
    id = "nxrt"
    version = "8f73e6044b2832d6418ec7a3a1552434c9d80c08"
    source_url = "https://github.com/weile10000/xc2-ns2-recomp.git"
    binary_path = "toolchain/recomp/nxrt/.ouroboros-pinned-commit.json"
    binary_sha256 = (Get-Sha (Join-Path $nxrtDst ".ouroboros-pinned-commit.json"))
    license = "GPL-3.0 / MIT / OFL-1.1 (Source Han Sans)"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $nxrtDst)
}

# 10b. lifter @ 80620fe4 (recomp/ subdir + licenses only = ~2.1 MiB)
$liftDst = Join-Path $recDir "lifter"
if (!(Test-Path -LiteralPath (Join-Path $liftDst ".ouroboros-pinned-commit.json") -PathType Leaf)) {
    New-Item -ItemType Directory -Path $liftDst -Force | Out-Null
    & robocopy (Join-Path $Ref "lifter/third_party/fefw-recomp/recomp") $liftDst /E /XD "__pycache__" ".git" /NFL /NDL /NJH /NJS /NC /NS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy lifter failed ($LASTEXITCODE)" }
    Copy-Item -LiteralPath (Join-Path $Ref "lifter/LICENSE") -Destination (Join-Path $liftDst "LICENSE.xc2-ns2-recomp") -Force
    Write-TreeManifest -Dir $liftDst -Commit "80620fe41f735471f03b67b99972a6233fe43557" -RepoUrl "https://github.com/weile10000/xc2-ns2-recomp.git"
}
$manifestItems += [ordered]@{
    name = "nxrecomp Static ARM64 Lifter (xc2-ns2-recomp)"
    id = "lifter"
    version = "80620fe41f735471f03b67b99972a6233fe43557"
    source_url = "https://github.com/weile10000/xc2-ns2-recomp.git"
    binary_path = "toolchain/recomp/lifter/.ouroboros-pinned-commit.json"
    binary_sha256 = (Get-Sha (Join-Path $liftDst ".ouroboros-pinned-commit.json"))
    license = "GPL-3.0 / MIT"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $liftDst)
}

# 10c. nso-reader @ 3a325302 (recomp/ subdir + LICENSE only = ~0.2 MiB)
$nsoDst = Join-Path $recDir "nso-reader"
if (!(Test-Path -LiteralPath (Join-Path $nsoDst ".ouroboros-pinned-commit.json") -PathType Leaf)) {
    New-Item -ItemType Directory -Path $nsoDst -Force | Out-Null
    & robocopy (Join-Path $Ref "nso-reader/recomp") $nsoDst /E /XD "__pycache__" ".git" /NFL /NDL /NJH /NJS /NC /NS | Out-Null
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ge 8) { throw "robocopy nso-reader failed ($LASTEXITCODE)" }
    Copy-Item -LiteralPath (Join-Path $Ref "nso-reader/LICENSE") -Destination (Join-Path $nsoDst "LICENSE.xc3-recomp") -Force
    Write-TreeManifest -Dir $nsoDst -Commit "3a3253024d68035a188cae7f6b7edd92df08d1c0" -RepoUrl "https://github.com/jmars125/xc3-recomp.git"
}
$manifestItems += [ordered]@{
    name = "NSO Loader Helper (jmars125/xc3-recomp)"
    id = "nso_reader"
    version = "3a3253024d68035a188cae7f6b7edd92df08d1c0"
    source_url = "https://github.com/jmars125/xc3-recomp.git"
    binary_path = "toolchain/recomp/nso-reader/.ouroboros-pinned-commit.json"
    binary_sha256 = (Get-Sha (Join-Path $nsoDst ".ouroboros-pinned-commit.json"))
    license = "GPL-3.0 / MIT"
    redistribution = "bundled"
    stage = "installation"
    installed_bytes = [long](Dir-Bytes $nsoDst)
}

# 11. External Microsoft Components (NOT bundled — auto-provisioned on consent from official Microsoft URLs)
$manifestItems += [ordered]@{
    name = "Microsoft Windows SDK C++ (Headers, x64 Libs, rc.exe)"
    id = "winsdk"
    version = "10.0.26100.4948"
    source_url = "https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.cpp/10.0.26100.4948/microsoft.windows.sdk.cpp.10.0.26100.4948.nupkg"
    license = "Microsoft Software License Terms (proprietary)"
    redistribution = "external_official_download_with_consent"
    reason_not_bundled = "Microsoft Windows SDK headers and import libraries are not open-source redistributables."
    estimated_download_mib = 200
    stage = "installation"
}
$manifestItems += [ordered]@{
    name = "Microsoft Visual C++ 14.44 CRT Headers, x64 Libs & Linker"
    id = "msvc_crt"
    version = "14.44.17.14"
    source_url = "https://download.visualstudio.microsoft.com/ (official VS 2022 channel VSIX packages)"
    license = "Microsoft Visual Studio Build Tools License Terms (proprietary)"
    redistribution = "external_official_download_with_consent"
    reason_not_bundled = "Microsoft Visual C++ compiler/CRT headers and libraries cannot be redistributed inside third-party packages."
    estimated_download_mib = 77
    stage = "installation"
}

$depsDoc = [ordered]@{
    schema = "ouroboros-dependencies-v1"
    generated_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    contains_game_artifacts = $false
    contains_microsoft_proprietary_sdk = $false
    components = $manifestItems
}
$depsJson = $depsDoc | ConvertTo-Json -Depth 6
[IO.File]::WriteAllText((Join-Path $Out "DEPENDENCIES.json"), $depsJson + "`n", [Text.UTF8Encoding]::new($false))

Write-Host "`n=== PORTABLE TOOLCHAIN ASSEMBLED ==="
Get-ChildItem -LiteralPath $Out -Directory | ForEach-Object {
    "{0,-16} {1,8:N2} MiB" -f $_.Name, ((Dir-Bytes $_.FullName) / 1MB)
}
Write-Host ("TOTAL UNPACKED:  {0:N2} MiB" -f ((Dir-Bytes $Out) / 1MB))
