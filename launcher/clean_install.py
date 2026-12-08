"""Orchestrate source-only preparation with explicit local, verified tool paths."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import shutil

CPU = "build_inputs.py"
SHADERS = "build_shaders.py"
COMPONENTS = {
    "Lifter": "dir", "Nxrt": "dir", "Media": "dir", "Graphics": "dir", "NsoReader": "dir",
    "VcInclude": "dir", "SdkInclude": "dir", "VcLibrary": "dir", "SdkLibrary": "dir",
    "ClangCl": "file", "PowerShell": "file", "Translator": "file", "Validator": "file",
}
EXECUTABLES = ("ClangCl","PowerShell","Translator","Validator")
OPTIONAL = {"CMake": "file", "Ninja": "file", "Git": "file", "Nasm": "file",
            "Glslang": "file", "Python": "file", "VcBin": "dir", "SdkBin": "dir"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomically_write_json(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="." + path.name, delete=False,
                                     mode="w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        candidate = Path(stream.name)
    try:
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)


@contextmanager
def lock_directory(dest):
    with (dest / ".standalone.lock").open("a+b") as lease:
        lease.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise ValueError("Another preparation is using this directory.") from error
            unlock = lambda: msvcrt.locking(lease.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise ValueError("Another preparation is using this directory.") from error
            unlock = lambda: fcntl.flock(lease, fcntl.LOCK_UN)
        try:
            yield
        finally:
            unlock()



def read_toolchain(path):
    descriptor=json.loads(path.read_text(encoding="utf-8-sig"))
    resolved = {}
    components = dict(COMPONENTS)
    components.update({key: kind for key, kind in OPTIONAL.items() if descriptor["paths"].get(key)})
    for key, kind in components.items():
        location = descriptor["paths"].get(key)
        if not location:
            raise ValueError(f"Specify a local {kind} for {key} in the toolchain descriptor.")
        target = (path.parent / Path(location)).resolve()
        if not (target.is_dir() if kind == "dir" else target.is_file()):
            raise ValueError(f"Missing local {kind} for {key}.")
        if kind == "file" and digest(target) != descriptor["sha256"].get(key):
            raise ValueError(f"Tool SHA-256 mismatch: {key}.")
        resolved[key] = target
    return resolved


def safe_compile_jobs():
    """Clamp parallel C++ compile jobs according to host physical RAM (max 2 on 16 GB hosts)."""
    try:
        if os.name == "nt":
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            stat = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                gib = stat.ullTotalPhys / (1024 ** 3)
                return 1 if gib < 13.0 else 2
    except Exception:
        pass
    return 2


def native_environment(tools, temp_dir=None):
    env = os.environ.copy()
    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)
        env["TMP"] = str(temp_dir)
        env["TEMP"] = str(temp_dir)
    env["INCLUDE"]=os.pathsep.join(str(p) for p in [tools["VcInclude"],*(tools["SdkInclude"]/name
                                                  for name in ("ucrt","um","shared","winrt"))])
    env["LIB"]=os.pathsep.join(str(p) for p in [tools["VcLibrary"],tools["SdkLibrary"]/"ucrt/x64",tools["SdkLibrary"]/"um/x64"])
    search = [tools["ClangCl"].parent, tools["Media"] / "bin", tools["Validator"].parent, Path(sys.executable).parent]
    search.extend(tools[key].parent for key in ("CMake", "Ninja", "Git", "Nasm", "Glslang", "Python") if key in tools)
    search.extend(tools[key] for key in ("VcBin", "SdkBin") if key in tools)
    env["PATH"] = os.pathsep.join((*map(str, search), env.get("PATH", "")))
    needs_git = not ((tools["Nxrt"] / ".ouroboros-pinned-commit.json").is_file() and
                     (tools["Lifter"] / ".ouroboros-pinned-commit.json").is_file())
    required_cli = ("cmake", "ninja", "git") if needs_git else ("cmake", "ninja")
    for name in required_cli:
        if shutil.which(name, path=env["PATH"]) is None:
            raise ValueError(f"{name} is missing. See docs/BUILD.md for the portable toolchain.")
    return env


def stage_media(source, target, names):
    """Stage only the runtime DLLs and notices, outside the development toolchain."""
    target.mkdir(parents=True, exist_ok=True)
    approved = {}
    for name in names:
        library = source / "bin" / name
        expected = digest(library)
        destination = target / name
        if not destination.is_file() or digest(destination) != expected:
            candidate = destination.with_suffix(".tmp")
            try:
                shutil.copyfile(library, candidate)
                if digest(candidate) != expected:
                    raise ValueError(f"Media input changed during staging: {name}.")
                candidate.replace(destination)
            finally:
                candidate.unlink(missing_ok=True)
        approved[name] = expected
    if (source / "licenses").is_dir():
        shutil.copytree(source / "licenses", target.parent / "licenses", dirs_exist_ok=True)
    return approved


def stage_overlay_font(native_directory, nxrt_checkout):
    name = "SourceHanSansSC-Regular.otf"
    source = nxrt_checkout / "third_party/fefw-recomp/runtime/assets/fonts" / name
    expected = "f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256"
    if digest(source) != expected:
        raise ValueError("The pinned Source Han Sans overlay font failed verification.")
    fonts = native_directory / "fonts"
    fonts.mkdir(exist_ok=True)
    target = fonts / name
    if not target.is_file() or digest(target) != expected:
        candidate = target.with_suffix(".tmp")
        shutil.copyfile(source, candidate)
        candidate.replace(target)
    shutil.copyfile(nxrt_checkout / "licenses/OFL-1.1.txt", fonts / "OFL-1.1.txt")


def shader_cache_path(pack):
    return pack.with_suffix("").with_suffix("")


def restore_source_file(root, name, manifest):
    """Restore one missing bootstrap file using verified, local installation data."""
    pack = Path(manifest["shader_pack"])
    if name == "nxrt.ini":
        defaults = Path(__file__).resolve().parents[1] / "docs/runtime-defaults.ini"
        cache = shader_cache_path(pack)
        content = defaults.read_text(encoding="utf-8").rstrip()
        content += f"\n\n[nvn]\nshader_cache = {cache}\n"
        content += "gob_switch1 = 1\ntex_preupload = 1\nmultipool_snap = 1\nmultipool_strict_sync = 0\n"
        content += "tex_prep_mb = 192\nmirror_valid_s = 20\nshader_preload_mb = 256\nshader_preload_threads = 2\n"
        content += "\n[memory]\nvamm_lazy_commit = 1\n"
        payload = content.encode("utf-8")
    elif name == "controls.ini":
        payload = (
            b"[display]\nwindow_mode = windowed\nvsync = 1\nfps_limit = 60\n"
            b"\n[pad]\nlabel_abxy = 0\n"
            b"\n[fps]\nshow = 0\nkey = F10\ncorner = top_right\ndetail = 3\nin_screenshots = 0\nmenu_lang = en\n"
        )
    elif name == "relr.tsv":
        source = root / "audit/relr.tsv"
        if not source.is_file():
            return False
        payload = source.read_bytes()
        if hashlib.sha256(payload).hexdigest() != manifest.get("relr_sha256"):
            return False
    else:
        raise ValueError(f"Unsupported repair target: {name}.")
    # Publish the completed file without replacing an existing setting.
    with tempfile.NamedTemporaryFile(dir=root, prefix="." + name, delete=False) as stream:
        stream.write(payload)
        temporary = Path(stream.name)
    try:
        temporary.rename(root / name)
    except FileExistsError:
        return False
    finally:
        temporary.unlink(missing_ok=True)
    return True


def verify_python_toolchain(tools):
    from build_inputs import LIFTER
    from lift_profile import lifter_command, tool_commit

    lifter = tools["Lifter"]
    try:
        revision = tool_commit(lifter, tools.get("Git", "git"))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"Python dependency preflight: could not verify the pinned nxrecomp source: {exc}") from exc
    if revision != LIFTER:
        raise ValueError("Python dependency preflight: unsupported pinned nxrecomp revision.")
    result = subprocess.run(lifter_command(lifter, "--preflight"), capture_output=True,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Python dependency preflight failed. Check the portable toolchain.")
    print("Verified portable Python dependencies and pinned nxrecomp.", flush=True)


def verify_toolchain(descriptor):
    from backend import MEDIA
    from lift_profile import tool_commit

    tools = read_toolchain(descriptor)
    requirements = {
        "VcInclude": ("vcruntime.h", "yvals_core.h"),
        "VcLibrary": ("libcmt.lib", "msvcprt.lib"),
        "SdkInclude": ("um/Windows.h", "shared/winapifamily.h", "ucrt/corecrt.h"),
        "SdkLibrary": ("um/x64/kernel32.lib", "ucrt/x64/ucrt.lib"),
        "Nxrt": ("third_party/fefw-recomp/runtime/CMakeLists.txt",),
        "NsoReader": ("nso.py",),
        "Graphics": tuple(f"{component}/.verified-archive" for component in
                          ("sdl3", "imgui", "vma", "zstd", "vulkan_headers", "volk")),
        "Media": (*[f"bin/{name}" for name in MEDIA],
                  "lib/avcodec.lib", "lib/avutil.lib", "lib/swresample.lib",
                  "lib/vpx.lib", "lib/vorbis.lib", "lib/ogg.lib",
                  "include/libavcodec/avcodec.h", "include/libavutil/avutil.h",
                  "include/libswresample/swresample.h", "include/vpx/vpx_codec.h",
                  "include/vorbis/codec.h", "include/ogg/ogg.h"),
    }
    for component, names in requirements.items():
        for name in names:
            if not (tools[component] / name).is_file():
                raise ValueError(f"Toolchain validation: {component} is missing {name}.")
    for component, expected in (("Nxrt", "8f73e6044b2832d6418ec7a3a1552434c9d80c08"),
                                ("NsoReader", "3a3253024d68035a188cae7f6b7edd92df08d1c0")):
        try:
            actual = tool_commit(tools[component], tools.get("Git", "git"))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"Toolchain validation: {component}: {exc}") from exc
        if actual != expected:
            raise ValueError(f"Toolchain validation: {component} requires revision {expected}.")
    env = native_environment(tools)
    for name in ("rc.exe", "mt.exe"):
        if "SdkBin" in tools:
            found = (tools["SdkBin"] / name).is_file()
        else:
            found = shutil.which(name, path=env["PATH"])
        if not found:
            raise ValueError(f"Toolchain validation: Windows SDK is missing {name}.")
    for component in ("ClangCl", "CMake", "Ninja", "Nasm", "Validator", "Glslang", "Translator"):
        if component not in tools:
            continue
        translator = component == "Translator"
        command = [tools[component], "--help" if translator else "--version"]
        try:
            result = subprocess.run(command, env=env, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"Toolchain validation: {component} could not execute: {exc}") from exc
        combined = (result.stdout or "") + (result.stderr or "")
        if translator:
            ok = result.returncode in (0, 2) and "usage: spirv_harness" in combined
        else:
            ok = result.returncode == 0 and bool(combined.strip())
        if not ok:
            detail = ((result.stderr or "") or (result.stdout or "")).strip()
            raise ValueError(f"Toolchain validation: {component} could not run (exit {result.returncode}). {detail}")
    verify_python_toolchain(tools)
    return tools


def install_from_source(source, dest, descriptor, backend, stop_after_link=False):
    source, dest, descriptor = source.resolve(), dest.resolve(), descriptor.resolve()
    if source.is_dir() and dest.is_relative_to(source):
        raise ValueError("Use an installation directory outside the original source.")
    tools = verify_toolchain(descriptor)
    dest.mkdir(parents=True, exist_ok=True)
    with lock_directory(dest):
        return prepare_installation(source, dest, descriptor, tools, backend, stop_after_link)


def prepare_installation(source, dest, descriptor, tools, backend, stop_after_link):
    if (dest/backend.MARKER).exists():
        raise ValueError("The destination already contains a playable installation.")
    owner=dest/"source-install.json"
    if dest.exists() and not owner.is_file():
        pre_staged = source.is_file() and (dest / "game-input/prepared/preparation.json").is_file()
        allowed = {".standalone.lock", "_toolchain", "logs", ".tmp"}
        if pre_staged:
            allowed.add("game-input")
        if pre_staged and (dest / "shaders/extracted/extraction_checkpoint.json").is_file():
            allowed.add("shaders")
        if any(path.name not in allowed for path in dest.iterdir()):
            raise ValueError("Choose a new directory or resume a source installation.")
    dest.mkdir(parents=True,exist_ok=True)
    print("[STAGE 1/6] Verify Game Data", flush=True)
    info=backend.validate(source)
    identity={key:str(value) for key,value in tools.items()}
    fingerprint={"source":str(source.resolve()),"kind":info["kind"],"toolchain":identity,
                 "descriptor_sha256":backend.digest(descriptor)}
    if "source_toc_sha256" in info:
        fingerprint["source_toc_sha256"] = info["source_toc_sha256"]
    if owner.is_file():
        previous = json.loads(owner.read_text(encoding="utf-8"))
        if previous != fingerprint:
            same_source = (
                previous.get("source") == fingerprint.get("source")
                and previous.get("kind") == fingerprint.get("kind")
                and previous.get("source_toc_sha256") == fingerprint.get("source_toc_sha256")
            )
            if not same_source:
                raise ValueError("The source or tool manifest changed since this installation was prepared.")
            print("Updating portable toolchain manifest while preserving prepared game data and valid checkpoints.", flush=True)
    atomically_write_json(owner, fingerprint)
    print("[STAGE 2/6] Prepare Game Data", flush=True)
    inputs=dest/"game-input"
    inputs.mkdir(exist_ok=True)
    game=backend.prepare(source,inputs)
    cpu=dest/"cpu"
    linked=dest/"link"
    compiled=linked/"native/xc3.exe"
    encoder=linked/"texture-tools/r8_bc7.dll"
    shaders=dest/"shaders"
    audit=dest/"audit"
    audit.mkdir(exist_ok=True)
    source_root=Path(__file__).resolve().parents[1]
    exe_fs=game["exefs"]
    content=game["content"]
    if info["kind"] == "dump":
        count = backend.verify_content_archives(Path(content), deep=True)
        print(f"Verified SHA-256 for {count} original archives.", flush=True)
    from preflight import generate_manifest
    manifest = audit / "module-map.csv"
    generate_manifest(Path(exe_fs), backend.MODULES, manifest)
    env = native_environment(tools, temp_dir=dest / ".tmp")
    jobs = safe_compile_jobs()
    print(f"Parallel compilation limit: {jobs} job(s) (memory-safe).", flush=True)

    checkpoints = dest / "checkpoints.json"
    records = json.loads(checkpoints.read_text(encoding="utf-8")) if checkpoints.is_file() else {}

    def work(title, args, outputs, cwd=source_root, dependencies=(), tools_source=(), object_outputs=False):
        def identities():
            files = list(outputs)
            if object_outputs:
                objects = sorted((cpu / "objects").glob("*/*.cpp.obj"))
                if len(objects) != 153:
                    return {}
                files.extend(objects)
            if not all(path.is_file() for path in files):
                return {}
            return {str(path.relative_to(dest)): digest(path) for path in files}
        backend.check_cancel()
        backend.check_idle()
        invocation = {"command": list(map(str, args[:-2] if "--cancel" in args else args)),
                      "dependencies": {str(path): digest(path) for path in (*dependencies, *tools_source)}}
        previous = records.get(title)
        if previous and previous.get("invocation") == invocation:
            actual = identities()
            if actual and actual == previous["outputs"]:
                print(f"Verified checkpoint: {title}", flush=True)
                return
        print(title,flush=True)
        with subprocess.Popen([str(x) for x in args],cwd=cwd,env=env) as child:
            while child.poll() is None:
                # Check at safe stage boundaries. Tools own their atomic batch outputs.
                time.sleep(.2)
            if child.returncode:
                raise ValueError(f"{title} failed with exit code {child.returncode}.")
        backend.check_cancel()
        actual = identities()
        if not actual:
            raise ValueError(f"{title} did not produce its required output files.")
        records[title] = {"invocation": invocation, "outputs": actual}
        atomically_write_json(checkpoints, records)

    cpu_receipt = cpu / "objects/build_manifest.json"
    print("[STAGE 3/6] Prepare Native Code", flush=True)
    work("Lift and compile authorized CPU modules", [sys.executable, "-B", "-X", "utf8", source_root/"launcher"/CPU,
         "--exefs",exe_fs,"--backend",tools["Lifter"],"--out",cpu,"--clang-cl",tools["ClangCl"],"--manifest",manifest,
         "--jobs",str(jobs)],
         [cpu_receipt, cpu/"module_table.inc"], dependencies=[manifest],
         tools_source=[source_root/"launcher"/CPU, source_root/"scripts/build_lifted_r3.py",
                       source_root/"tools/lift_profile.py",
                       source_root/"tools/nxrecomp_bootstrap.py"], object_outputs=True)
    print("[STAGE 4/6] Compile Runtime", flush=True)
    native_args = [tools["PowerShell"],"-NoProfile","-ExecutionPolicy","Bypass","-File",
                   source_root/"launcher/build_native.ps1","-NxrtCheckout",tools["Nxrt"],"-Media",tools["Media"],
                   "-GraphicsSources",tools["Graphics"],"-Validator",tools["Validator"],"-ClangCl",tools["ClangCl"],
                   "-ExeFs",exe_fs,"-CpuOutput",cpu,"-Output",linked,"-Python",sys.executable]
    if "Nasm" in tools:
        native_args.extend(["-Nasm", tools["Nasm"]])
    if "Glslang" in tools:
        native_args.extend(["-Glslang", tools["Glslang"]])
    runtime_sources = sorted(path for path in (source_root/"runtime").rglob("*") if path.is_file())
    runtime_sources += sorted((source_root/"localization").glob("*.json"))
    runtime_sources += [source_root/"launcher/build_native.ps1", source_root/"tools/make_ui_catalog.py",
                        source_root/"tools/prepare_m6_deps.ps1", source_root/"tools/r6_bc7_bridge.cpp",
                        source_root/"tools/lift_sdk_extra_entries.py",
                        source_root/"resources/windows/xc3.rc", source_root/"assets/branding/ouroboros.ico"]
    runtime_sources += sorted((source_root/"tools").glob("patch_*.py"))
    work("Compile the generic runtime and link the new executable", native_args, [compiled,encoder],
         dependencies=[cpu_receipt, cpu/"module_table.inc"], tools_source=runtime_sources)
    work("Expand and independently audit packed relocations", [sys.executable,"-B",source_root/"tools/m4_relocations.py",
         "--exefs",exe_fs,"--loader",tools["NsoReader"],"--manifest",manifest,
         "--output",audit/"relr.tsv","--link-map",audit/"link-map.csv"], [audit/"relr.tsv",audit/"link-map.csv"],
         dependencies=[manifest], tools_source=[source_root/"tools/m4_relocations.py"])
    work("Verify the new executable against original archives", [compiled,exe_fs,content,"--link-audit"],[audit/"boot.log"],audit,
         dependencies=[compiled,audit/"relr.tsv"])
    if stop_after_link:
        return {"mode":"link-checkpoint","playable":False,"exe":str(compiled),
                "exe_sha256":digest(compiled),"relr":str(audit/"relr.tsv")}
    print("[STAGE 5/6] Prepare Shaders", flush=True)
    shader_args = [sys.executable,"-B",source_root/"launcher"/SHADERS,
                   "--content",content,"--exefs",exe_fs,"--output",shaders,"--translator",tools["Translator"],
                   "--validator",tools["Validator"]]
    if backend.cancellation is not None:
        shader_args.extend(["--cancel", backend.cancellation])
    work("Generate and validate a fresh offline shader corpus", shader_args,
         [shaders/"SHADER_BUILD.json", shaders/"shaders.preload.pack"], dependencies=[manifest],
         tools_source=[source_root/"launcher"/SHADERS, source_root/"launcher/shader-reference-r4.tsv",
                       source_root/"launcher/shader-reference-exclusions.json",
                       source_root/"tools/shader_parity.py", source_root/"tools/extract_xc3_shader_containers.py",
                       source_root/"tools/translate_r4_incremental.py"])
    print("[STAGE 6/6] Verify Installation", flush=True)
    corpus=json.loads((shaders/"SHADER_BUILD.json").read_text(encoding="utf-8"))
    from shader_parity import EXCLUSIONS_SHA256, REFERENCE_SHA256, reference, required_reference
    from stage_r4_candidate import packed_index
    required = required_reference(reference())
    actual = packed_index(shaders / "shaders.preload.pack")
    missing = required.keys() - actual.keys()
    unexpected = actual.keys() - required.keys()
    if (corpus["scope"] != "offline-corpus" or not corpus["exact_reference_keys"]
            or corpus["reference_sha256"] != REFERENCE_SHA256
            or corpus["reference_exclusions_sha256"] != EXCLUSIONS_SHA256
            or corpus["pack_sha256"] != digest(shaders / "shaders.preload.pack") or missing or unexpected):
        raise ValueError(f"Shader parity failed: {len(missing)} missing, {len(unexpected)} unexpected identities.")
    stage_overlay_font(compiled.parent, tools["Nxrt"])
    media = dest / "media/bin"
    media_hashes = stage_media(tools["Media"], media, backend.MEDIA)
    from stage_r4_candidate import read_rows
    header, rows = read_rows(shaders / "compiled")
    pack = shaders / "shaders.preload.pack"
    cache = shader_cache_path(pack)
    cache.mkdir(exist_ok=True)
    catalog = cache / "results.tsv"
    candidate = catalog.with_suffix(".tmp")
    candidate.write_text(header + "\n" + "\n".join(rows[key] for key in sorted(actual)) + "\n",
                         encoding="utf-8", newline="\n")
    candidate.replace(catalog)
    result={"mode":"source-build","version":backend.VERSION,"program":backend.TITLE,
            "exe":str(compiled),"exe_sha256":backend.digest(compiled),"media":str(media),"media_sha256":media_hashes,
            "shader_pack":str(shaders/"shaders.preload.pack"),"shader_pack_sha256":corpus["pack_sha256"],
            "shader_catalog_sha256":digest(catalog),"relr_sha256":digest(audit/"relr.tsv"),
            "encoder":str(encoder), "encoder_sha256":digest(encoder), "exefs":exe_fs,"content":content}
    for name in ("nxrt.ini", "controls.ini", "relr.tsv"):
        if not (dest / name).exists() and not restore_source_file(dest, name, result):
            raise ValueError(f"Unable to stage {name}.")
    if digest(dest / "relr.tsv") != result["relr_sha256"]:
        raise ValueError("The installation relocation table differs from the audited table.")
    with tempfile.NamedTemporaryFile(dir=dest,prefix=".install-",delete=False,mode="w",encoding="utf-8") as sink:
        json.dump(result,sink,indent=2)
        candidate=Path(sink.name)
    try:
        backend.check_cancel()
        candidate.replace(dest/backend.MARKER)
    finally:
        candidate.unlink(missing_ok=True)
    return result
