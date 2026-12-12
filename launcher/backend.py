"""Local preparation worker for the Ouroboros Windows launcher."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "launcher"), str(SOURCE / "tools")]
from audit_nup import Nup, describe_exefs
from maintenance import managed, manage_saves, redact, remove_artwork
import save_manager
from win_process import ProcessEnumerationError, is_process_running

TITLE = "040074f013262001"
UPGRADE = "010074f013263009"
VERSION = "3.0.0"
RUNTIME_VERSION = "0.2.1-preview"
COMPATIBLE_RUNTIME_PROFILE = "p3-selective-o2-robust"
LEGACY_P3_RUNTIME_PROFILE = "p3-selective-o2"
LEGACY_MISSTAMPED_RUNTIME_VERSIONS = frozenset({"0.2.1-preview", "0.2.2-preview"})


def classify_runtime_version(info, integrity_ok=True):
    """Authoritative runtime upgrade decision model (independent of launcher version, Issue #12)."""
    if not isinstance(info, dict):
        return ("not_installed", "missing", False, False)
    if not integrity_ok:
        return ("repair_required", info.get("runtime_version") or "legacy-v0.1.x", False, False)
    mode = info.get("mode") or ""
    runtime_ver = info.get("runtime_version") or "legacy-v0.1.x"
    profile = info.get("runtime_profile") or ""
    if mode != "source-build":
        return ("compatible", runtime_ver, False, False)
    if runtime_ver == RUNTIME_VERSION and profile == COMPATIBLE_RUNTIME_PROFILE:
        return ("compatible", runtime_ver, False, False)
    # Earlier v0.2.1/v0.2.2 launcher releases mis-stamped v0.2.0-preview P3 runtimes;
    # normalize their reported version so users clearly see the upgrade to v0.2.1-preview.
    if runtime_ver in LEGACY_MISSTAMPED_RUNTIME_VERSIONS and profile == LEGACY_P3_RUNTIME_PROFILE:
        return ("upgrade_required", "0.2.0-preview", True, False)
    return ("upgrade_required", runtime_ver, True, False)
ARH_SHA256 = "cb60bc0cd3e7b273a560646d3c4f9e3db75d2711909949b57fc09ebdcd2d459f"
BASELINE = "1a0e171faa2dc496b771ee2dd2f9c392a130590dae5cc838ea471e4f47d7b1b2"
MODULES = {name: bytes.fromhex(value).hex() for name, value in {
    "main":"06ED1E637C97B182D944BF261D521F9F91FFD0F5A10C45DF45FE92033F59563B",
    "main.npdm":"A124FD58964FF9A5173CEAA1B0AAEB0CFCE9804F0734766854B655B8BD0E8E6E",
    "rtld":"87C39FD59D4D6A763B63EC39E1FAB3662F084E49E0B12AAD235FF85B8A866772",
    "sdk":"F306D21B0507DCE55BD5C8C9A9FA48FFBF11F3CDC246C9FE78079895241546C9",
    "subsdk0":"AB06FD16DA9921D25A2196276AD523B510607625E257C03F7B5A4A7CA2B33C4C",
    "subsdk1":"517E7EB922BBE312740B9E4AF4EAB01AEEEC6D5B230B5FA9EF28FCD897ED18D8",
    "subsdk2":"409ED2912DDA8737A3DD9753C2D34C16544DFF7C863B36E2647B66F5EB337F49",
    "subsdk3":"976E2076159E90775BA6D759F33A4F0DDC38FE887349787C4235BED69E63AB1F",
}.items()}
ARCHIVES = {"bf3":"bf3", **{f"bf3_dlc{i:02}":f"dlc{i:02}/bf3_dlc{i:02}" for i in range(1,5)}}
MEDIA = ("avcodec-63.dll","avutil-61.dll","swresample-7.dll","libvpx-1.dll",
         "libvorbis-0.dll","libogg-0.dll","libwinpthread-1.dll")
MARKER = "ouroboros-install.json"
ARCHIVE_FINGERPRINT_SHA256 = "6ff7957615f02f6b3fe230eb283c45a2e8483609a45800d131cc5050e4e9e952"
cancellation = None


def check_cancel():
    if cancellation is not None and cancellation.is_file():
        raise InterruptedError("Preparation canceled; unpublished files were discarded.")


def check_idle(target="xc3.exe", enumerator=None):
    if os.name == "nt" or enumerator is not None:
        names = enumerator() if enumerator is not None else None
        if is_process_running(target, process_names=names):
            raise ValueError("Close XC3 before changing game files.")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def emit(result):
    print(json.dumps(result,ensure_ascii=True),flush=True)


def verify_content_archives(content, deep=False):
    metadata = SOURCE / "launcher/archive-fingerprints.json"
    require(digest(metadata) == ARCHIVE_FINGERPRINT_SHA256, "Archive identity manifest differs.")
    expected = json.loads(metadata.read_text(encoding="ascii"))
    for name, record in expected.items():
        path = content / name
        require(path.is_file() and path.stat().st_size == record["bytes"],
                f"Missing or truncated original archive: {name}")
        if deep:
            check_cancel()
            require(digest(path) == record["sha256"], f"Original archive SHA-256 differs: {name}")
    return len(expected)


def validate_extracted(root):
    root = root.resolve(strict=True)
    matches = []
    for base in (root, root / "game_dump"):
        for exefs in (base/"exefs", base/"xc3-nup-exefs"/f"00-{TITLE}-update", base):
            for content in (base/"content", base/"m4-content", base):
                if (exefs/"main.npdm").is_file() and (content/"aoc"/UPGRADE/"romfs/bf3.arh").is_file():
                    pair=(exefs,content)
                    if pair not in matches:
                        matches.append(pair)
    require(len(matches)==1,"Select one XC3 dump with an unambiguous ExeFS and content layout.")
    exefs,content=matches[0]
    nacp=content/"control.nacp"
    with nacp.open("rb") as stream:
        stream.seek(0x3060)
        version=stream.read(16).split(b"\0",1)[0].decode("ascii")
    require(version==VERSION,"Unsupported control.nacp display version.")
    require(describe_exefs((exefs/"main.npdm").read_bytes()).get("program_id")==TITLE,"Incorrect NPDM program ID.")
    for name,wanted in MODULES.items():
        path=exefs/name
        require(path.is_file() and path.stat().st_size <= 256 << 20 and digest(path)==wanted,
                f"Unsupported ExeFS identity: {name}")
    romfs=content/"aoc"/UPGRADE/"romfs"
    require((romfs/"bf3.ard").is_file() and (romfs/"bf3.ard").stat().st_size>0,"Main ARD missing.")
    require(digest(romfs/"bf3.arh")==ARH_SHA256,"Unsupported Switch 2 ARH identity.")
    verify_content_archives(content)
    addons=list(range(1,5))
    return {"kind":"dump","version":version,"program":TITLE,"exefs":str(exefs),"nested_dlc":addons,
            "content":str(content),"resident_bytes":0}


def verify_nup(source, output=None):
    with source.open("rb") as stream:
        reader=Nup(stream)
        packages=list(reader.packages())
        update, = [p for p in packages if p["title_id"]==TITLE and p["kind"]=="update"]
        require(update["metadata"].get("display_version")==VERSION,"Unsupported NUP display version.")
        rows={row["name"]:row for row in update["exefs"]}
        require(len(rows)==len(update["exefs"]),"Duplicated NUP ExeFS entry.")
        require(rows.keys()>=MODULES.keys(),"Incomplete NUP ExeFS.")
        for name,wanted in MODULES.items():
            row=rows[name]
            require(row["sha256"]==wanted,f"Unsupported NUP module: {name}")
            body=reader.verified_exefs(row)
            if name=="main.npdm":
                require(describe_exefs(body).get("program_id")==TITLE,"Incorrect NUP program ID.")
            if output is not None:
                (output/name).write_bytes(body)
        addons={f"010074f01326300{i}" for i in (1,2,3,4,9)}
        selected = [p for p in packages if p["kind"]=="addon" and p["title_id"] in addons]
        require({p["title_id"] for p in selected}==addons and len(selected)==len(addons)
                and all(p["romfs"] for p in selected),"Missing or ambiguous supported add-on packs.")
        size=sum(p["romfs"]["uncompressed_bytes"] for p in selected)+sum(rows[n]["size"] for n in MODULES)
    return {"kind":"nup","version":VERSION,"program":TITLE,"resident_bytes":size,"source_toc_sha256":reader.header["toc_sha256"]}


def validate(path):
    if path.is_dir():
        return validate_extracted(path)
    require(path.suffix.lower()==".nup","Choose a plaintext .nup or an extracted game folder.")
    return verify_nup(path)


def prepare(source,dest):
    info=validate(source)
    if info["kind"]=="dump":
        return info
    ready=dest/"prepared"
    receipt=ready/"preparation.json"
    if receipt.is_file():
        status=json.loads(receipt.read_text(encoding="utf-8"))
        require(status["source_toc_sha256"]==info["source_toc_sha256"],"Destination was prepared from a different NUP.")
        result = validate_extracted(ready)
        print("Reusing verified game data checkpoint.", flush=True)
        return result
    require(dest.is_dir() and not any(dest.iterdir()),"Choose an empty preparation directory.")
    require(shutil.disk_usage(dest).free >= info["resident_bytes"]+(64<<20),"Insufficient space for verified content.")
    from stage_m4_content import stage

    with tempfile.TemporaryDirectory(dir=dest,prefix=".prepare-") as work:
        scratch=Path(work)
        exefs=scratch/"exefs"
        exefs.mkdir()
        verify_nup(source,exefs)
        stage(source,scratch/"content",scratch/"content-receipt.csv",check=check_cancel)
        validate_extracted(scratch)
        (scratch/"preparation.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
        check_cancel()
        for attempt in range(6):
            try:
                scratch.rename(ready)
                break
            except PermissionError:
                if ready.exists() or attempt==5:
                    raise
                time.sleep(0.25*(attempt+1))
    return validate_extracted(ready)


def install(source,dest,release,media,shaders):
    require(digest(release/"xc3.exe")==BASELINE,"Use the verified local R6 executable for this development mode.")
    stamp=json.loads((release/"BUILD_INFO.json").read_text(encoding="utf-8"))
    require(stamp["exe_sha256"]==BASELINE,"Invalid R6 package manifest.")
    for name in MEDIA:
        require((media/name).is_file(),f"Missing media dependency: {name}")
    pack=shaders.parent/"shaders.preload.pack"
    require(pack.is_file() and digest(pack)==stamp["shared_pack_sha256"],"Shared shader pack failed verification.")
    dest=dest.resolve()
    protected=[release.resolve(),media.resolve(),shaders.resolve()]
    if source.is_dir():
        protected.append(source.resolve())
    require(not any(dest.is_relative_to(path) for path in protected),"Use a separate R7 directory outside protected inputs.")
    allowed={"prepared","nxrt.ini","controls.ini","relr.tsv"}
    resumable=(dest/"prepared/preparation.json").is_file() and source.is_file() and all(
        path.name in allowed for path in dest.iterdir())
    require(not dest.exists() or dest.is_dir() and (not any(dest.iterdir()) or resumable),
            "Select a new or empty R7 installation folder.")
    dest.mkdir(parents=True,exist_ok=True)
    info=prepare(source,dest)
    for name in ("nxrt.ini","controls.ini","relr.tsv"):
        shutil.copyfile(release/name,dest/name)
    path=dest/"nxrt.ini"
    text=path.read_text(encoding="utf-8")
    import re
    pattern=r"(?m)^(shader_cache\s*=)[^\r\n]*$"
    updated,count=re.subn(pattern,lambda m:m[1]+" "+str(shaders),text)
    require(count==1,"Unsupported R6 shader configuration.")
    path.write_text(updated,encoding="utf-8")
    manifest={"mode":"local-r6","version":VERSION,"program":TITLE,"exe":str(release/"xc3.exe"),
              "exe_sha256":BASELINE,"media":str(media),"shader_pack":str(pack),"exefs":info["exefs"],
              "content":info["content"]}
    temp=dest/(MARKER+".tmp")
    temp.write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    temp.replace(dest/MARKER)
    return manifest


def validate_overlay(path,profile,content):
    from prepare_controller_prompts import BUNDLE, RECORD, ILLUSTRATIONS, CORE
    from audit_xc3_corpus import ArchiveIndex
    permitted=set(CORE)|set(ILLUSTRATIONS)
    for mode in ("pc","nintendo"):
        base=path/profile/mode
        require((base/"bf3.bin").is_file(),"Core overlay missing.")
        for bundle in base.glob("*.bin"):
            require(bundle.stem in ARCHIVES,"Unexpected overlay archive.")
            ard=content/"aoc"/UPGRADE/"romfs"/(ARCHIVES[bundle.stem]+".ard")
            arh=ard.with_suffix(".arh").read_bytes()
            index=ArchiveIndex(arh)
            table,=struct.unpack_from("<I",arh,28)
            raw=bundle.read_bytes()
            require(BUNDLE.size < len(raw) <= 32<<20,"Overlay size out of bounds.")
            magic,ard_size,arh_size,identity,count=BUNDLE.unpack_from(raw)
            require(magic==b"XCPR6A1\0" and ard_size==ard.stat().st_size and arh_size==len(arh)
                    and identity==hashlib.sha256(arh).digest() and 0<count<=len(permitted),"Overlay source mismatch.")
            pos=BUNDLE.size
            used=set()
            with ard.open("rb") as old:
                for _ in range(count):
                    require(pos+RECORD.size<=len(raw),"Truncated overlay record.")
                    row,original,length,replacement_id=RECORD.unpack_from(raw,pos)
                    pos+=RECORD.size
                    ix,remainder=divmod(row-table,24)
                    require(0<=ix<len(index.entries) and remainder==0 and row not in used
                            and original==arh[row:row+24] and 48<=length<=len(raw)-pos,"Invalid ARH substitution.")
                    used.add(row)
                    original_paths=index.paths.get(ix,())
                    require(len(original_paths)==1 and next(iter(original_paths)).startswith("menu/image/")
                            and next(iter(original_paths)).rsplit("/",1)[-1] in permitted,"Unexpected internal resource path.")
                    payload=raw[pos:pos+length]
                    pos+=length
                    old.seek(index.entries[ix].offset)
                    header=old.read(48)
                    codec,decoded,encoded=struct.unpack_from("<III",payload,4)
                    require(payload[:4]==header[:4]==b"xbc1" and codec in (1,3) and
                            payload[4:12]==header[4:12] and payload[20:48]==header[20:48]
                            and decoded==index.entries[ix].decoded and encoded==length-48
                            and hashlib.sha256(payload).digest()==replacement_id,"Invalid XBC1 substitution.")
            require(pos==len(raw),"Unexpected trailing overlay data.")


def import_art(root,archive,encoder):
    from prepare_controller_prompts import ARCHIVES as SUPPORTED, prepare as convert
    from wilay_prompts import BC7Encoder
    info=json.loads((root/MARKER).read_text(encoding="utf-8"))
    require(info["version"]==VERSION and info["program"]==TITLE,"Unknown installation marker.")
    matches = [key for key,(name,identity) in SUPPORTED.items()
               if archive.name.lower()==name.lower() and digest(archive)==identity]
    if len(matches) != 1:
        from mod_formats import scan_source_entries, resolve_romfs_mapping, ModValidationError
        is_game_mod = False
        try:
            romfs_map, _, _ = resolve_romfs_mapping(scan_source_entries(archive))
            is_game_mod = bool(romfs_map)
        except (ModValidationError, OSError, ValueError):
            pass
        if is_game_mod:
            raise ValueError(
                "This archive contains game RomFS files, not controller button prompts. "
                "Open Mods -> Game Mods and use Import Mod instead."
            )
        raise ValueError(
            "Unsupported controller artwork archive. Select one of the supported PS4, PS5, or Xbox button prompt archives, "
            "or use Mods -> Game Mods to install general game mods."
        )
    profile = matches[0]
    content,exefs=Path(info["content"]),Path(info["exefs"])
    require((content/"control.nacp").is_file() and digest(exefs/"main")==MODULES["main"],"Unsupported installation input.")
    with tempfile.TemporaryDirectory(dir=root,prefix=".artwork-") as work:
        folder=Path(work)
        shutil.copyfile(archive,folder/SUPPORTED[profile][0])
        prepared=folder/"prepared"
        convert(content,exefs,folder,prepared,BC7Encoder(encoder),selected=(profile,))
        validate_overlay(prepared,profile,content)
        target_parent=root/"mods/controller-prompts"
        target_parent.mkdir(parents=True,exist_ok=True)
        require(all(not p.is_symlink() and not (p.stat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                    for p in (root,root/"mods",target_parent)),"Artwork path points outside the installation.")
        dest=target_parent/profile
        require(not dest.exists(),"This artwork profile is already installed.")
        shutil.copyfile(prepared/"manifest.json",prepared/profile/"provenance.json")
        check_cancel()
        (prepared/profile).replace(dest)
    return {"profile":profile}


def check_installation(root,release,repair=False):
    root=managed(root,MARKER)
    info=json.loads((root/MARKER).read_text(encoding="utf-8"))
    failures=[]
    repairs=[]
    exefs,content=Path(info["exefs"]),Path(info["content"])
    if info.get("version")!=VERSION or info.get("program")!=TITLE:
        failures.append("Installation version")
    for name,wanted in MODULES.items():
        path=exefs/name
        if not path.is_file() or digest(path)!=wanted:
            failures.append("ExeFS "+name)
    romfs=content/"aoc"/UPGRADE/"romfs"
    for name in ("bf3.ard","bf3.arh"):
        if not (romfs/name).is_file():
            failures.append("Game content "+name)
    exe=Path(info["exe"])
    if not exe.is_file() or digest(exe)!=info.get("exe_sha256"):
        failures.append("Executable SHA-256")
    if (romfs/"bf3.arh").is_file() and digest(romfs/"bf3.arh")!=ARH_SHA256:
        failures.append("Main ARH SHA-256")
    for name in MEDIA:
        library = Path(info["media"]) / name
        approved = info.get("media_sha256", {}).get(name)
        if not library.is_file() or (approved and digest(library) != approved):
            failures.append("Runtime "+name)
    shaders=Path(info["shader_pack"])
    expected=info.get("shader_pack_sha256")
    if expected is None:
        expected=json.loads((release/"BUILD_INFO.json").read_text(encoding="utf-8"))["shared_pack_sha256"]
    if not shaders.is_file() or digest(shaders)!=expected:
        failures.append("Shader pack SHA-256")
    source_build = info.get("mode") == "source-build" and "shader_catalog_sha256" in info
    if source_build:
        from clean_install import shader_cache_path
        asset_digests = {"Shader catalog SHA-256": (shader_cache_path(shaders) / "results.tsv",
                                                   info["shader_catalog_sha256"]),
                         "Artwork encoder SHA-256": (Path(info["encoder"]), info["encoder_sha256"])}
        for label, (asset, approved) in asset_digests.items():
            if not asset.is_file() or digest(asset) != approved:
                failures.append(label)
    for name in ("nxrt.ini","controls.ini","relr.tsv"):
        path=root/name
        if path.is_file():
            if source_build and name == "relr.tsv" and digest(path) != info["relr_sha256"]:
                failures.append("Relocation table SHA-256")
            continue
        if repair and source_build:
            from clean_install import restore_source_file
            if restore_source_file(root, name, info):
                repairs.append(name)
            else:
                failures.append("Missing "+name)
            continue
        if not repair or info.get("mode")!="local-r6":
            failures.append("Missing "+name)
            continue
        temp=root/(name+".repair.tmp")
        shutil.copyfile(release/name,temp)
        if name=="nxrt.ini":
            import re
            text=temp.read_text(encoding="utf-8")
            text=re.sub(r"(?m)^shader_cache\s*=.*$",lambda _: "shader_cache = "+str(shaders.parent/"shaders"),text)
            temp.write_text(text,encoding="utf-8")
        temp.replace(path)
        repairs.append(name)
    runtime_state, runtime_ver, upgrade_available, needs_meta_repair = classify_runtime_version(info, integrity_ok=not failures)
    if needs_meta_repair and not failures:
        from clean_install import atomically_write_json
        repaired_info = dict(info)
        repaired_info["runtime_version"] = RUNTIME_VERSION
        atomically_write_json(root / MARKER, repaired_info)
        repairs.append("runtime_version_metadata")
    return {"health":"repair_required" if failures else "ready","failures":failures,"repaired":repairs,
            "runtime_status":runtime_state,"runtime_version":runtime_ver,"target_runtime_version":RUNTIME_VERSION,
            "runtime_upgrade_available":upgrade_available}


def export_diagnostics(root,path):
    root=managed(root,MARKER)
    source=root/"boot.log"
    content="Project Ouroboros local diagnostic report\n"
    if source.is_file():
        with source.open("rb") as stream:
            stream.seek(max(0,source.stat().st_size-(512<<10)))
            content+=redact(stream.read().decode("utf-8",errors="replace"))
    try:
        import mod_manager
        content += redact(mod_manager.redacted_mod_diagnostics(root))
    except Exception:
        pass
    try:
        content += redact(save_manager.redacted_save_diagnostics(root))
    except Exception:
        pass
    with path.open("x",encoding="utf-8") as stream:
        stream.write(content)
    return {"exported":True}


def installation_diagnostics(installation, release, stage):
    from installation_diagnostics import diagnostics
    return diagnostics(installation, release, stage)



def clean_install(source,destination,toolchain,stop_after_link=False):
    import clean_install
    return clean_install.install_from_source(source,destination,toolchain,sys.modules[__name__],stop_after_link)


def upgrade_runtime(installation,toolchain):
    import clean_install
    return clean_install.upgrade_installation(installation,toolchain,sys.modules[__name__])


def runtime_status(installation):
    root=managed(installation,MARKER)
    info=json.loads((root/MARKER).read_text(encoding="utf-8"))
    runtime_state, runtime_ver, upgrade_available, _ = classify_runtime_version(info, integrity_ok=True)
    return {
        "mode": info.get("mode"),
        "game_version": info.get("version"),
        "runtime_status": runtime_state,
        "runtime_version": runtime_ver,
        "target_runtime_version": RUNTIME_VERSION,
        "runtime_profile": info.get("runtime_profile") or "legacy",
        "host_march": info.get("host_march") or "unknown",
        "upgrade_available": upgrade_available,
        "pending_recovery": (root / ".runtime-upgrade-backup/state.json").is_file(),
    }


def verify_toolchain(descriptor):
    import clean_install
    tools = clean_install.verify_toolchain(descriptor.resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="ouroboros-toolchain-") as directory:
        clean_install.verify_lifted_toolchain(tools, clean_install.native_environment(tools), Path(directory))
    return {"ready": True, "components": sorted(tools)}


def main():
    import mod_manager

    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cancel",type=Path)
    cmd=cli.add_subparsers(dest="action",required=True)
    for key,args in {
        "validate":("source",),"prepare":("source","destination"),
        "install":("source","destination","release","media","shaders"),
        "build-install":("source","destination","toolchain"),
        "upgrade-runtime":("installation","toolchain"),
        "runtime-status":("installation",),
        "verify-toolchain":("toolchain",),
        "artwork":("installation","archive","encoder"),
        "saves":("installation","operation","selection"),
        "remove-artwork":("installation","profile"),
        "verify":("installation","release"),
        "repair":("installation","release"),
        "diagnostics":("installation","output"),
        "install-diagnostics":("installation","release","stage"),
        "mod-inspect":("installation","source"),
        "mod-import":("installation","source"),
        "mod-list":("installation",),
        "mod-toggle":("installation","mod_id","enabled"),
        "mod-reorder":("installation","mod_id","target"),
        "mod-remove":("installation","mod_id"),
        "mod-repair":("installation",),
        "save-inspect":("installation","source"),
        "save-import":("installation","source","root_id","target_uid"),
        "save-list":("installation",),
        "save-restore":("installation","source","target_uid"),
    }.items():
        sub=cmd.add_parser(key)
        for arg in args:
            sub.add_argument(arg,type=str if arg in ('profile','operation','stage','mod_id','enabled','target','root_id','target_uid') else Path)
        if key=="build-install":
            sub.add_argument("--stop-after-link", action="store_true", help="Save the audited native build without publishing an installation.")
    ns=cli.parse_args()
    try:
        values={k:v for k,v in vars(ns).items() if k not in ("action","cancel")}
        run={"validate":validate,"prepare":prepare,"install":install,"build-install":clean_install,
             "upgrade-runtime":upgrade_runtime,"runtime-status":runtime_status,"verify-toolchain":verify_toolchain,"artwork":import_art,
             "saves":lambda root,op,selection:manage_saves(managed(root,MARKER),op,selection),
             "remove-artwork":lambda root,profile:remove_artwork(managed(root,MARKER),profile),
             "verify":check_installation,"repair":lambda root,release:check_installation(root,release,repair=True),
             "diagnostics":export_diagnostics, "install-diagnostics":installation_diagnostics,
             "mod-inspect":lambda root,source:mod_manager.inspect_mod_source(managed(root,MARKER),source),
             "mod-import":lambda root,source:mod_manager.import_mod(managed(root,MARKER),source),
             "mod-list":lambda root:mod_manager.list_mods(managed(root,MARKER)),
             "mod-toggle":lambda root,mod_id,enabled:mod_manager.toggle_mod(managed(root,MARKER),mod_id,enabled.lower() in ("1","true","yes","on")),
             "mod-reorder":lambda root,mod_id,target:mod_manager.reorder_mod(managed(root,MARKER),mod_id,target),
             "mod-remove":lambda root,mod_id:mod_manager.remove_mod(managed(root,MARKER),mod_id),
             "mod-repair":lambda root:mod_manager.repair_mods(managed(root,MARKER)),
             "save-inspect":lambda root,source:save_manager.inspect_save_source(managed(root,MARKER),source),
             "save-import":lambda root,source,root_id,target_uid:save_manager.import_saves(
                 managed(root,MARKER),source,root_id=(None if root_id in ("","-","auto") else root_id),
                 target_uid=(None if target_uid in ("","-","auto") else target_uid)),
             "save-list":lambda root:save_manager.list_live_saves(managed(root,MARKER)),
             "save-restore":lambda root,source,target_uid:save_manager.import_saves(
                 managed(root,MARKER),source,target_uid=(None if target_uid in ("","-","auto") else target_uid),strict=False),
             }[ns.action]
        global cancellation
        cancellation=ns.cancel
        check_cancel()
        if ns.action in ("prepare","install","build-install","upgrade-runtime","artwork","remove-artwork","saves","repair",
                         "mod-import","mod-toggle","mod-reorder","mod-remove","mod-repair",
                         "save-import","save-restore"):
            check_idle()
        emit(run(*values.values()))
    except (ValueError,OSError,RuntimeError,KeyError) as exc:
        print(str(exc),file=sys.stderr,flush=True)
        sys.exit(2)


if __name__=="__main__":
    main()
