"""Stage the generic launcher and an allowlisted, history-free source snapshot."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT=Path(__file__).resolve().parents[1]
TOP=set(".gitattributes README.md LICENSE CHANGELOG.md CONTRIBUTING.md SECURITY.md CREDITS.md CODE_PROVENANCE.md THIRD_PARTY_NOTICES.md CMakeLists.txt".split())
PRIVATE_HANDOFF = "contexto_transferencia_atual.md"
DOCS=set("QUICKSTART BUILD ARCHITECTURE SETTINGS COMPATIBILITY TROUBLESHOOTING MODS LANGUAGES runtime-defaults".split())
TOOLS=set("audit_nup audit_m4_resources audit_xc3_corpus audit_xc3_media compare_nso extract_xc3_shader_containers extract_xc3_shaders generate_branding_icon preflight lift_profile lift_sdk_extra_entries m4_relocations stage_m4_content stage_r4_candidate translate_r4_incremental prepare_controller_prompts prepare_m6_deps wilay_prompts r6_bc7_bridge make_ui_catalog shader_parity patch_r3_dispatch patch_r3_graphics_recovery patch_r3_nvn patch_r3_temporal patch_r4_sured patch_r5_stability patch_r6_romfs patch_temporal_probe".split())
EXTENSIONS={".py",".cs",".csproj",".cpp",".h",".inc",".md",".txt",".png",".ico",".rc",".json",".xaml",".ps1",".yml",".yaml",".cmake",".csv",".ini",".tsv"}
REQUIRED = (
    "assets/branding/ouroboros-logo.png", "assets/branding/ouroboros.ico", "resources/windows/xc3.rc",
    "launcher/Themes/Colors.xaml", "launcher/Themes/Controls.xaml", "launcher/Themes/Typography.xaml",
    "launcher/backend.py", "launcher/build_inputs.py", "launcher/build_native.ps1",
    "launcher/build_shaders.py", "launcher/build_translator.ps1", "launcher/clean_install.py",
    "launcher/configure_toolchain.ps1", "launcher/build_profile_variant.py", "launcher/shader-reference-r4.tsv",
    "launcher/shader-reference-exclusions.json", "launcher/archive-fingerprints.json",
    "runtime/windows_native/CMakeLists.txt", "runtime/first_boot/boot.cpp",
    "runtime/first_boot/controller_prompts.cpp", "runtime/first_boot/xc3_play_ui.cpp",
    "scripts/build_lifted_r3.py", "scripts/train_r3_pgo.py",
    "tools/audit_nup.py", "tools/prepare_controller_prompts.py", "tools/preflight.py", "tools/r6_bc7_bridge.cpp",
    "tools/m4_relocations.py", "tools/shader_parity.py", "tools/translate_r4_incremental.py",
    "docs/runtime-defaults.ini", "LICENSE", "README.md", "localization/ja-JP.json",
)


def source_file(path):
    if path.name.casefold() == PRIVATE_HANDOFF:
        return False
    if path.name in TOP and len(path.parts)==1:
        return True
    if path.as_posix() in (
        "tests/test_launcher_r7.py","tests/test_standalone_r8.py","tests/test_premium_launcher.py",
        "tests/test_controller_prompts.py","tests/test_tools.py",
        "launcher/qa/test_languages.ps1","launcher/qa/compare_shader_keys.py",
        "scripts/build_lifted_r3.py","scripts/train_r3_pgo.py",
        "docs/images/launcher-home.png","docs/images/launcher-graphics.png",
        "docs/images/launcher-controls.png","docs/images/launcher-installation.png",
    ):
        return True
    if path.suffix not in EXTENSIONS and path.name!="CMakeLists.txt":
        return False
    prefix=path.parts[0]
    if prefix in ("runtime","localization","licenses",".github","assets","resources"):
        return True
    if prefix=="launcher":
        if len(path.parts)==2 and path.name not in ("package_public.py",):
            return True
        return len(path.parts)==3 and path.parts[1]=="Themes"
    if prefix=="docs":
        return len(path.parts)==2 and path.stem in DOCS
    return prefix=="tools" and path.stem in TOOLS


def package(release,export,archive):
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
    for path in release.rglob("*"):
        if path.name.casefold() in {PRIVATE_HANDOFF,"xc3.exe","launcher.paths.json","launcher.user.json","boot.log","relr.tsv"} or path.suffix.lower() in {
            ".nup",".xci",".nsp",".nca",".ard",".arh",".spv",".sav",".obj",".profdata",".bin",".pdb"
        }:
            raise ValueError(f"Unexpected public package entry: {path.name}")
    head=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
    summary={"launcher_version":"0.1.0-r8-preview","source_commit":head,"scope":"launcher preview",
             "includes_game_runtime":False,"clean_installation_approved":False}
    (release/"BUILD_INFO.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    files=[p for p in sorted(release.rglob("*")) if p.is_file() and p.name!="SHA256SUMS"]
    with (release/"SHA256SUMS").open("w",encoding="utf-8",newline="\n") as out:
        for p in files:
            with p.open("rb") as stream:
                identity=hashlib.file_digest(stream,"sha256").hexdigest()
            out.write(f"{identity}  {p.relative_to(release).as_posix()}\n")
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=4) as bundle:
        for p in [*files,release/"SHA256SUMS"]:
            bundle.write(p,p.relative_to(release).as_posix())
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() is not None or len(bundle.namelist())!=len(files)+1:
            raise ValueError("Archive integrity validation failed.")
    print(json.dumps({"source_commit":head,"packaged_entries":len(files)+1,"archive_bytes":archive.stat().st_size}))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("release",type=Path)
    cli.add_argument("export",type=Path)
    cli.add_argument("archive",type=Path)
    args=cli.parse_args()
    package(args.release,args.export,args.archive)
