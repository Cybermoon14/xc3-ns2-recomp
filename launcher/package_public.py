"""Stage the generic launcher and an allowlisted, history-free source snapshot."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backend as backend_meta
import qol_update as updates
from package_qol import CMAKE_STORE_TEMPLATE, deterministic_zip_time, write_deterministic_zip_entry

ROOT=Path(__file__).resolve().parents[1]
TOP=set(".gitattributes README.md LICENSE CHANGELOG.md CONTRIBUTING.md SECURITY.md CREDITS.md CODE_PROVENANCE.md THIRD_PARTY_NOTICES.md CMakeLists.txt".split())
PRIVATE_HANDOFF = "contexto_transferencia_atual.md"
DOCS=set("QUICKSTART BUILD ARCHITECTURE SETTINGS COMPATIBILITY TROUBLESHOOTING MODS LANGUAGES UPDATING STEAM RELEASE_SIGNING STEAM_MANUAL_VALIDATION RELEASE_NOTES_v0.2.0-preview RELEASE_NOTES_v0.2.1-preview RELEASE_NOTES_v0.2.2-preview RELEASE_NOTES_v0.2.3-preview RELEASE_NOTES_v0.2.4-preview RELEASE_NOTES_v0.2.5-preview runtime-defaults".split())
TOOLS=set("audit_nup audit_m4_resources audit_xc3_corpus audit_xc3_media compare_nso extract_xc3_shader_containers extract_xc3_shaders generate_branding_icon preflight lift_profile nxrecomp_bootstrap lift_sdk_extra_entries m4_relocations stage_m4_content stage_r4_candidate translate_r4_incremental prepare_controller_prompts prepare_m6_deps wilay_prompts r6_bc7_bridge make_ui_catalog shader_parity patch_nvn_shaders patch_p1_performance patch_p2_pipeline patch_p3_performance patch_r3_dispatch patch_r3_graphics_recovery patch_r3_nvn patch_r3_temporal patch_r4_sured patch_r5_stability patch_r6_romfs patch_temporal_probe patch_xc3_scene_resolution patch_vulkan_device_loss".split())
EXTENSIONS={".py",".cs",".csproj",".cpp",".h",".inc",".md",".txt",".png",".ico",".rc",".json",".xaml",".ps1",".yml",".yaml",".cmake",".csv",".ini",".tsv"}
REQUIRED = (
    "assets/branding/ouroboros-logo.png", "assets/branding/ouroboros.ico", "resources/windows/xc3.rc",
    "launcher/Themes/Colors.xaml", "launcher/Themes/Controls.xaml", "launcher/Themes/Typography.xaml",
    "launcher/backend.py", "launcher/installation_diagnostics.py", "launcher/win_process.py",
    "launcher/mod_manager.py", "launcher/mod_converter.py", "launcher/mod_formats.py", "launcher/save_manager.py",
    "launcher/NvidiaReconstruction.cs",
    "launcher/qol_cli.py", "launcher/qol_update.py", "launcher/qol_transaction.py", "launcher/qol_steam.py", "launcher/build_inputs.py", "launcher/build_native.ps1",
    "launcher/build_shaders.py", "launcher/build_translator.ps1", "launcher/clean_install.py", "launcher/nasm_compat.py",
    "launcher/configure_toolchain.ps1", "launcher/provision_dependencies.ps1", "launcher/msvc_toolset.ps1",
    "launcher/assemble_portable_toolchain.ps1",
    "launcher/build_profile_variant.py", "launcher/shader-reference-r4.tsv",
    "launcher/shader-reference-exclusions.json", "launcher/archive-fingerprints.json",
    "launcher/toolchain.example.json", "launcher/launcher.paths.example.json",
    "runtime/windows_native/CMakeLists.txt", "runtime/first_boot/boot.cpp",
    "runtime/first_boot/controller_prompts.cpp", "runtime/first_boot/xc3_play_ui.cpp",
    "runtime/first_boot/xc3_scene_resolution.cpp", "runtime/first_boot/xc3_scene_resolution.h",
    "runtime/first_boot/xc3_fault_trace.h",
    "scripts/build_lifted_r3.py", "scripts/train_r3_pgo.py",
    "tools/audit_nup.py", "tools/prepare_controller_prompts.py", "tools/preflight.py", "tools/r6_bc7_bridge.cpp",
    "tools/lift_profile.py", "tools/nxrecomp_bootstrap.py",
    "tools/m4_relocations.py", "tools/shader_parity.py", "tools/translate_r4_incremental.py",
    "tools/patch_nvn_shaders.py", "tools/patch_xc3_scene_resolution.py",
    "tools/patch_p1_performance.py", "tools/patch_p2_pipeline.py", "tools/patch_p3_performance.py",
    "tools/patch_vulkan_device_loss.py",
    "docs/QUICKSTART.md", "docs/BUILD.md", "docs/runtime-defaults.ini",
    "LICENSE", "THIRD_PARTY_NOTICES.md", "CREDITS.md", "CODE_PROVENANCE.md", "README.md",
    "localization/en-US.json", "localization/ja-JP.json", "localization/pt-BR.json",
    "localization/es-ES.json", "localization/zh-CN.json",
)


def source_file(path):
    if path.name.casefold() == PRIVATE_HANDOFF:
        return False
    if path.name in TOP and len(path.parts)==1:
        return True
    if path.as_posix() in (
        "tests/test_launcher_r7.py","tests/test_standalone_r8.py","tests/test_premium_launcher.py",
        "tests/test_controller_prompts.py","tests/test_tools.py","tests/test_locale_and_portable.py",
        "tests/test_object_cache_and_pipeline.py", "tests/test_community_installation.py", "tests/test_launcher_qol.py",
        "tests/test_bug003_bug004_regressions.py", "tests/test_release_signing.py",
        "tests/test_universal_mod_support.py", "tests/test_universal_save_support.py",
        "tests/test_issue9_nasm_unicode.py", "tests/test_issue11_issue12_hotfix.py",
        "tests/test_issue13_issue14_updater.py",
        "launcher/qa/test_languages.ps1","launcher/qa/compare_shader_keys.py",
        "scripts/build_lifted_r3.py","scripts/train_r3_pgo.py",
        "docs/images/launcher-home.png","docs/images/launcher-graphics.png",
        "docs/images/launcher-controls.png","docs/images/launcher-installation.png",
        "docs/images/launcher-mods.png","docs/images/launcher-updates.png",
    ):
        return True
    if path.suffix not in EXTENSIONS and path.name!="CMakeLists.txt":
        return False
    prefix=path.parts[0]
    if prefix in ("runtime","localization","licenses",".github","assets","resources"):
        return True
    if prefix=="launcher":
        if len(path.parts)==2 and path.name not in ("package_public.py", "package_qol.py"):
            return True
        return len(path.parts)==3 and path.parts[1]=="Themes"
    if prefix=="docs":
        return len(path.parts)==2 and path.stem in DOCS
    return prefix=="tools" and path.stem in TOOLS


def package(release,export,archive,portable_toolchain=None,version="0.2.5-preview"):
    updates.version_key(version)
    if export.exists() or archive.exists():
        raise ValueError("Select a new source export and archive path.")
    tracked=subprocess.check_output(["git","-C",str(ROOT),"ls-files","-z"]).decode("utf-8").split("\0")
    export.mkdir(parents=True)
    for name in filter(None,tracked):
        path=Path(name)
        if source_file(path):
            target=export/path
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/path,target)
    for name in REQUIRED:
        if not (export/name).is_file():
            raise FileNotFoundError(name)
    for folder in ("assets","resources","launcher","tools","runtime","scripts","localization","docs","licenses"):
        shutil.copytree(export/folder,release/folder,dirs_exist_ok=True)
    for name in TOP-{"CMakeLists.txt",".gitattributes"}:
        shutil.copyfile(export/name,release/name)
    for name in REQUIRED:
        if not (release / name).is_file():
            raise FileNotFoundError(f"Package is missing a standalone source input: {name}")
    bundled_portable = False
    if portable_toolchain is not None:
        tc_src = portable_toolchain.resolve(strict=True)
        tc_dst = release / "toolchain"
        template_path, template_size, template_sha256 = CMAKE_STORE_TEMPLATE
        template = tc_src / Path(template_path).relative_to("toolchain")

        def exclude_store_test_certificate(directory, names):
            if Path(directory) != template.parent or template.name not in names:
                return ()
            with template.open("rb") as stream:
                if template.stat().st_size != template_size or hashlib.file_digest(stream, "sha256").hexdigest() != template_sha256:
                    raise ValueError("Unexpected CMake Windows Store test certificate identity.")
            return (template.name,)

        shutil.copytree(tc_src, tc_dst, dirs_exist_ok=True, ignore=exclude_store_test_certificate)
        deps_src = tc_dst / "DEPENDENCIES.json"
        if deps_src.is_file():
            shutil.move(str(deps_src), str(release / "DEPENDENCIES.json"))
        elif (tc_src.parent / "DEPENDENCIES.json").is_file():
            shutil.copyfile(tc_src.parent / "DEPENDENCIES.json", release / "DEPENDENCIES.json")
        subprocess.run([
            str((tc_dst / "python/python.exe").resolve()), "-I", "-B", "-X", "utf8",
            str((release / "tools/nxrecomp_bootstrap.py").resolve()), str((tc_dst / "recomp/lifter").resolve()),
            "--preflight",
        ], check=True)
        bundled_portable = True
    for pdb in list(release.rglob("*.pdb")):
        pdb.unlink()
    for path in release.rglob("*"):
        if path.name.casefold() in {PRIVATE_HANDOFF,"xc3.exe","launcher.paths.json","launcher.user.json","boot.log","relr.tsv","toolchain.local.json","vcruntime.h","windows.h","kernel32.lib","libcmt.lib"} or path.suffix.lower() in {
            ".nup",".xci",".nsp",".nca",".ard",".arh",".spv",".pack",".sav",".obj",".profdata",".pdb",".keys",".pk8",".pfx",".p12",".pvk",".7z"
        }:
            raise ValueError(f"Unexpected public package entry: {path.name}")
    head=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"]).decode("utf-8",errors="replace").strip()
    summary={
        "launcher_version":version,
        "runtime_version":backend_meta.RUNTIME_VERSION,
        "runtime_profile":backend_meta.COMPATIBLE_RUNTIME_PROFILE,
        "game_version":backend_meta.VERSION,
        "source_commit":head,
        "scope":"self-contained Windows preview with portable toolchain",
        "default_language":"en-US",
        "supported_languages":["en-US","zh-CN","ja-JP","pt-BR","es-ES"],
        "bundled_portable_toolchain":bundled_portable,
        "includes_game_runtime":False,
        "includes_proprietary_microsoft_sdk":False,
        "auto_updater_enabled":False,
        "integrated_updater":True,
        "production_signing_configured":bool(updates.TRUSTED_KEYS),
        "clean_installation_approved":False,
    }
    (release/"BUILD_INFO.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    quickstart_txt = (
        f"Project Ouroboros — XC3 NS2 Recomp (v{version} Windows x64)\n"
        "Beyond the limits of Aionios.\n\n"
        "IMPORTANT — BRING YOUR OWN GAME\n"
        "This package does NOT include Xenoblade Chronicles 3, game dumps, ROMs, keys, or shaders.\n"
        "Target version: Xenoblade Chronicles 3 — Nintendo Switch 2 Edition 3.0.0 (Program ID 040074F013262001).\n\n"
        "SELF-CONTAINED PORTABLE TOOLCHAIN\n"
        "This archive bundles portable Python 3.11 + packages, LLVM clang-cl/lld, CMake, Ninja, NASM,\n"
        "SPIRV-Tools, glslangValidator, precompiled generic SURED shader translator, FFmpeg/codec kit,\n"
        "and pinned upstream runtime/recomp sources under toolchain\\.\n"
        "Only proprietary Microsoft Windows SDK & MSVC CRT headers/libraries (if not already present on\n"
        "your PC) are downloaded automatically from official Microsoft servers after your explicit consent.\n\n"
        "QUICK START (NEW INSTALLATION)\n"
        "1. Extract this entire ZIP to a clean folder (for example, C:\\Games\\ProjectOuroboros).\n"
        "2. Double-click xc3-launcher.exe (English default; 5 languages available under Language).\n"
        "3. Open Installation, select your authorized plaintext NUP or extracted dump (exefs + content),\n"
        "   and choose an empty or resumable destination folder (~40 GiB free for NUP, ~8 GiB for dump).\n"
        "4. Click Install Game. No manual developer tools, PATH edits, or PowerShell commands are required.\n\n"
        "UPGRADING EXISTING INSTALLATIONS (v0.1.x OR v0.2.0-preview–v0.2.4-preview)\n"
        f"v{version} includes native runtime v{backend_meta.RUNTIME_VERSION} stability fixes (Vulkan buffer-access\n"
        "robustness, GPU resource lifetime and mirror invalidation fixes, non-deferring graphics pipeline\n"
        "fallback, and a launcher save-manager fix).\n"
        "1. Close the game and old launcher. Keep your existing game folder, saves, mods, and shaders.\n"
        "2. Extract this full ZIP into a separate launcher folder and open xc3-launcher.exe.\n"
        f"3. Select your existing game folder and click Upgrade Runtime to v{backend_meta.RUNTIME_VERSION}.\n"
        "   Prepared game data, saves, mods, controller prompts, verified shaders, and compatible CPU\n"
        "   objects are reused automatically; only the native runtime is rebuilt and relinked.\n\n"
        "Documentation: docs\\QUICKSTART.md, docs\\UPDATING.md, docs\\MODS.md, docs\\STEAM.md, docs\\TROUBLESHOOTING.md\n"
        "Manifest:      DEPENDENCIES.json, BUILD_INFO.json, SHA256SUMS.txt\n"
        "Repository:    https://github.com/Cybermoon14/xc3-ns2-recomp\n"
        "License:       GPL-3.0 (see LICENSE, THIRD_PARTY_NOTICES.md, and licenses\\)\n"
    )
    (release/"QUICKSTART.txt").write_text(quickstart_txt,encoding="utf-8",newline="\n")
    root_checksums = {release / "SHA256SUMS", release / "SHA256SUMS.txt"}
    files = [path for path in sorted(release.rglob("*")) if path.is_file() and path not in root_checksums]
    package_hashes = {}
    with (release/"SHA256SUMS.txt").open("w",encoding="utf-8",newline="\n") as out:
        for p in files:
            with p.open("rb") as stream:
                identity=hashlib.file_digest(stream,"sha256").hexdigest()
            relative = p.relative_to(release).as_posix()
            package_hashes[relative] = identity
            out.write(f"{identity}  {relative}\n")
    if bundled_portable:
        pinned_root = release / "toolchain/recomp"
        for component in ("lifter", "nso-reader", "nxrt"):
            pinned = pinned_root / component
            stamp = json.loads((pinned / ".ouroboros-pinned-commit.json").read_text(encoding="utf-8"))
            for name, expected in stamp["files"].items():
                packaged = (pinned / name).relative_to(release).as_posix()
                if package_hashes.get(packaged) != expected:
                    raise ValueError(f"Pinned {component} file omitted or changed in the package: {name}.")
    zip_time = deterministic_zip_time()
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as bundle:
        for p in [*files,release/"SHA256SUMS.txt"]:
            write_deterministic_zip_entry(bundle, p.relative_to(release).as_posix(), p.read_bytes(), zip_time, p.stat().st_mode)
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() is not None or len(bundle.namelist())!=len(files)+1:
            raise ValueError("Archive integrity validation failed.")
    with archive.open("rb") as stream:
        archive_sha256=hashlib.file_digest(stream,"sha256").hexdigest()
    print(json.dumps({"source_commit":head,"packaged_entries":len(files)+1,"archive_bytes":archive.stat().st_size,"archive_sha256":archive_sha256}))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("release",type=Path)
    cli.add_argument("export",type=Path)
    cli.add_argument("archive",type=Path)
    cli.add_argument("--portable-toolchain",type=Path,default=None)
    cli.add_argument("--version", default="0.2.5-preview")
    args=cli.parse_args()
    package(args.release,args.export,args.archive,args.portable_toolchain,args.version)
