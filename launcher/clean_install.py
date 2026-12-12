"""Orchestrate source-only preparation with explicit local, verified tool paths."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import re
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
            "Glslang": "file", "Python": "file", "LldLink": "file", "LlvmLib": "file",
            "VcBin": "dir", "SdkBin": "dir"}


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


def host_memory_gib():
    """Return (total_gib, avail_gib) on Windows, or (None, None) on unsupported platforms."""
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
                scale = 1024 ** 3
                return stat.ullTotalPhys / scale, stat.ullAvailPhys / scale
    except Exception:
        pass
    return None, None


def host_ram_gib():
    """Return physical RAM in GiB when available, or None on unsupported platforms."""
    return host_memory_gib()[0]


def safe_compile_jobs():
    """Clamp parallel heavy C++ shard compile jobs by total and available physical RAM (max 2 on 16 GB hosts)."""
    gib, avail = host_memory_gib()
    if avail is not None and avail < 2.2:
        return 1
    if gib is not None:
        if gib < 13.0:
            return 1
        if gib < 22.0:
            return 2
        return min(4, max(2, (os.cpu_count() or 2) // 2), max(2, int(gib // 7)))
    return 2


def safe_native_jobs():
    """Parallel jobs for lightweight C/C++ runtime targets (nxrt, SDL3, dav1d, xc3 glue)."""
    gib = host_ram_gib()
    if gib is not None and gib < 12.0:
        return 2
    return min(6, max(4, (os.cpu_count() or 4) // 2))


def normalize_future_build_timestamps(roots, build_dirs=(), skew_seconds=5.0):
    """Normalize future-dated managed build inputs so CMake/Ninja cannot loop forever (Issue #11).

    Touches ONLY files whose mtime is strictly in the future relative to the local clock.
    Never follows symlinks/reparse points and never touches saves, mods, or game-input archives.
    """
    import stat as stat_mod

    now = time.time()
    threshold = now + skew_seconds
    safe_ts = now - 2.0
    fixed = 0
    reparse_attr = getattr(stat_mod, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

    for raw_root in roots:
        root = Path(raw_root)
        if not root.exists():
            continue
        try:
            st_root = os.lstat(root)
            if stat_mod.S_ISLNK(st_root.st_mode) or (getattr(st_root, "st_file_attributes", 0) & reparse_attr):
                continue
        except OSError:
            continue
        if root.is_file():
            try:
                if os.lstat(root).st_mtime > threshold:
                    try:
                        os.utime(root, (safe_ts, safe_ts))
                    except PermissionError:
                        os.chmod(root, stat_mod.S_IWRITE | stat_mod.S_IREAD)
                        os.utime(root, (safe_ts, safe_ts))
                    fixed += 1
            except OSError:
                pass
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            kept_dirs = []
            for d in dirnames:
                dp = os.path.join(dirpath, d)
                try:
                    dst = os.lstat(dp)
                    if not stat_mod.S_ISLNK(dst.st_mode) and not (getattr(dst, "st_file_attributes", 0) & reparse_attr):
                        kept_dirs.append(d)
                except OSError:
                    pass
            dirnames[:] = kept_dirs
            for fname in filenames:
                fp = os.path.join(dirpath, fname)
                try:
                    fst = os.lstat(fp)
                    if stat_mod.S_ISLNK(fst.st_mode) or (getattr(fst, "st_file_attributes", 0) & reparse_attr):
                        continue
                    if fst.st_mtime > threshold:
                        try:
                            os.utime(fp, (safe_ts, safe_ts))
                        except PermissionError:
                            os.chmod(fp, stat_mod.S_IWRITE | stat_mod.S_IREAD)
                            os.utime(fp, (safe_ts, safe_ts))
                        fixed += 1
                except OSError:
                    pass

    if fixed > 0:
        print(f"Normalized {fixed} future-dated managed build input timestamp(s) to prevent CMake/Ninja regeneration loops.", flush=True)
        for bdir in build_dirs:
            bp = Path(bdir)
            if not bp.is_dir():
                continue
            for stale in ("build.ninja", ".ninja_deps", ".ninja_log"):
                sp = bp / stale
                if sp.is_file():
                    try:
                        sp.unlink()
                    except OSError:
                        pass
    return fixed


def native_environment(tools, temp_dir=None):
    # Drop compiler flags and SDK/VS hints from inherited developer prompts.
    contaminated = {"CL", "_CL_", "LINK", "_LINK_", "CC", "CXX", "CPPFLAGS", "CFLAGS", "CXXFLAGS",
                    "LDFLAGS", "RC", "RCFLAGS", "AR", "CMAKE_PREFIX_PATH", "CMAKE_TOOLCHAIN_FILE",
                    "CMAKE_GENERATOR", "CMAKE_GENERATOR_PLATFORM", "CMAKE_GENERATOR_TOOLSET",
                    "CMAKE_C_COMPILER_LAUNCHER", "CMAKE_CXX_COMPILER_LAUNCHER",
                    "VCINSTALLDIR", "VCTOOLSINSTALLDIR", "VCTOOLSVERSION", "VSINSTALLDIR",
                    "WINDOWSSDKDIR", "WINDOWSSDKVERSION", "WINDOWSSDKLIBVERSION", "WINDOWSLIBPATH",
                    "UNIVERSALCRTSDKDIR", "UCRTVERSION", "LIBPATH"}
    env = {key: value for key, value in os.environ.items() if key.upper() not in contaminated}
    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)
        env["TMP"] = str(temp_dir)
        env["TEMP"] = str(temp_dir)
    env["INCLUDE"]=os.pathsep.join(str(p) for p in [tools["VcInclude"],*(tools["SdkInclude"]/name
                                                  for name in ("ucrt","um","shared","winrt"))])
    env["LIB"]=os.pathsep.join(str(p) for p in [tools["VcLibrary"],tools["SdkLibrary"]/"ucrt/x64",tools["SdkLibrary"]/"um/x64"])
    env["LIBPATH"] = env["LIB"]
    search = [tools["ClangCl"].parent, tools["Media"] / "bin", tools["Validator"].parent, Path(sys.executable).parent]
    search.extend(tools[key].parent for key in ("CMake", "Ninja", "Git", "Nasm", "Glslang", "Python", "PowerShell", "LldLink", "LlvmLib") if key in tools)
    search.extend(tools[key] for key in ("VcBin", "SdkBin") if key in tools)
    # Isolate PATH to resolved toolchain dirs + minimal OS system directories so host dev tools never leak in.
    system_dirs = []
    if os.name == "nt":
        win_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        system_dirs = [win_root / "System32", win_root, win_root / "System32/Wbem", win_root / "System32/WindowsPowerShell/v1.0"]
    else:
        system_dirs = [Path("/usr/bin"), Path("/bin")]
    seen = []
    for entry in (*search, *system_dirs):
        s = str(entry)
        if s and s not in seen:
            seen.append(s)
    env["PATH"] = os.pathsep.join(seen)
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
        content += "tex_prep_mb = 192\nmirror_valid_s = 20\ngpl_cold = 0\ngpl_async = 0\n"
        content += "mirror_granule_mb = 128\nmirror_max_bind_mb = 256\np3_rec_dedup = 1\n"
        content += "mirror_capture = auto\nfront_face_mode = 0\nmirror_gfx_storage_writeback = 0\n"
        content += "shader_preload_mb = 256\nshader_preload_threads = 2\n"
        content += "mod_shader_cache = mods/game/shaders/spirv\nshader_pack_write = 0\nmod_vs_zprepass_align = 1\n"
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
    msvc_version = tools["VcInclude"].parent.name
    if re.fullmatch(r"14\.\d+\.\d+", msvc_version) and not msvc_version.startswith("14.44."):
        raise ValueError(f"MSVC {msvc_version} does not match the supported MSVC 14.44 toolset "
                         "for the bundled Clang 19.1.7. Re-provision the official 14.44 components.")
    requirements = {
        "VcInclude": ("vcruntime.h", "yvals_core.h"),
        "VcLibrary": ("libcmt.lib", "libvcruntime.lib", "msvcprt.lib", "vcruntime.lib", "oldnames.lib"),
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

    def _run_probe(label, exe_path, probe_args, allow_rc=(0,), expect_text=True, expect_tokens=None):
        try:
            res = subprocess.run([str(exe_path), *probe_args], env=env, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"Toolchain validation: {label} could not execute: {exc}") from exc
        combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        if res.returncode < -1 or res.returncode >= 0xC0000000:
            raise ValueError(f"Toolchain validation: {label} crashed (exit {res.returncode}). {combined}")
        if allow_rc is not None and res.returncode not in allow_rc:
            raise ValueError(
                f"Toolchain validation: {label} could not run (exit {res.returncode}). {combined}"
            )
        if expect_text and not combined:
            raise ValueError(f"Toolchain validation: {label} produced no output.")
        if expect_tokens and not any(tok.lower() in combined.lower() for tok in expect_tokens):
            raise ValueError(f"Toolchain validation: {label} returned unexpected output: {combined}")
        return combined

    for name, tokens in (("rc.exe", ("resource compiler", "microsoft", "usage")),
                         ("mt.exe", ("manifest tool", "microsoft", "usage"))):
        if "SdkBin" in tools:
            found = tools["SdkBin"] / name
            if not found.is_file():
                raise ValueError(f"Toolchain validation: Windows SDK is missing {name}.")
        else:
            resolved = shutil.which(name, path=env["PATH"])
            if not resolved:
                raise ValueError(f"Toolchain validation: Windows SDK is missing {name}.")
            found = Path(resolved)
        _run_probe(f"Windows SDK {name}", found, ["/?"], allow_rc=None, expect_tokens=tokens)

    if "VcBin" in tools:
        link_exe = tools["VcBin"] / "link.exe"
        if not link_exe.is_file():
            raise ValueError("Toolchain validation: MSVC CRT toolchain is missing link.exe.")

    llvm_bin = tools["ClangCl"].parent
    for key, fname, probe_args, ok_rc, tokens in (
        ("LldLink", "lld-link.exe", ["--version"], (0,), ("lld",)),
        ("LlvmLib", "llvm-lib.exe", ["/?"], None, ("llvm", "lib", "usage")),
    ):
        cand = tools.get(key) or (llvm_bin / fname)
        if not Path(cand).is_file():
            raise ValueError(f"Toolchain validation: missing portable LLVM tool {fname} ({cand}).")
        _run_probe(fname, cand, probe_args, allow_rc=ok_rc, expect_tokens=tokens)

    for component in ("ClangCl", "CMake", "Ninja", "Nasm", "Validator", "Glslang", "Translator"):
        if component not in tools:
            continue
        if component == "Translator":
            combined = _run_probe(component, tools[component], ["--help"], allow_rc=(0, 2))
            if "usage: spirv_harness" not in combined:
                raise ValueError(f"Toolchain validation: Translator returned unexpected help output: {combined}")
        elif component == "Nasm":
            _run_probe(component, tools[component], ["-v"], allow_rc=(0,))
        else:
            _run_probe(component, tools[component], ["--version"], allow_rc=(0,))
    verify_python_toolchain(tools)
    return tools


def verify_lifted_toolchain(tools, env, logs):
    from build_inputs import PUBLIC_SHARD_FLAGS

    source_root = Path(__file__).resolve().parents[1]
    linker = tools.get("LldLink", tools["ClangCl"].with_name("lld-link.exe"))
    preflight_flags = []
    skip_next = False
    for flag in PUBLIC_SHARD_FLAGS:
        if skip_next:
            skip_next = False
            continue
        if flag == "--hot-opt":
            skip_next = True
            continue
        preflight_flags.append(flag)
    result = subprocess.run([sys.executable, "-B", source_root / "scripts/build_lifted_r3.py",
                             "--preflight-only", "--clang-cl", tools["ClangCl"], "--lld-link", linker,
                             "--recomp-include", tools["Lifter"] / "include", "--out", logs,
                             *preflight_flags], cwd=source_root, env=env)
    preflight_record = {}
    try:
        preflight_record = json.loads((logs / "compiler-preflight.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        preflight_record = {}
    if result.returncode:
        failure = preflight_record.get("error")
        raise ValueError(f"Lifted compiler preflight error: {failure or f'worker exit {result.returncode}'}.")
    selected = preflight_record.get("selected_target") or "x86-64-v3"
    return selected if selected in ("x86-64-v3", "x86-64") else "x86-64-v3"


def link_toolchain_identity(tools, env):
    names = ("ClangCl", "LldLink", "LlvmLib")
    executables = {key: digest(tools[key]) for key in names if key in tools}
    files = {}
    for key, sentinels in (("INCLUDE", ("vcruntime.h", "yvals_core.h", "Windows.h", "corecrt.h")),
                           ("LIB", ("libcmt.lib", "libcpmt.lib", "libvcruntime.lib", "oldnames.lib", "kernel32.lib", "ucrt.lib", "libucrt.lib"))):
        for path in map(Path, env[key].split(os.pathsep)):
            for name in sentinels:
                sentinel = path / name
                if sentinel.is_file():
                    files[str(sentinel)] = digest(sentinel)
    if "SdkBin" in tools:
        for name in ("rc.exe", "mt.exe"):
            path = tools["SdkBin"] / name
            executables[name] = digest(path)
    record = {"executables": executables, "files": files,
              "paths": {key: env[key] for key in ("INCLUDE", "LIB", "LIBPATH")}}
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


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
    source_root = Path(__file__).resolve().parents[1]
    env = native_environment(tools, temp_dir=dest / ".tmp")
    print("Checking the portable compiler and linker with the lifted-code headers.", flush=True)
    backend.check_cancel()
    host_march = verify_lifted_toolchain(tools, env, dest / "logs")
    print(f"Selected host CPU target: {host_march}", flush=True)
    effective_nasm = None
    if "Nasm" in tools:
        from nasm_compat import prepare_effective_nasm
        backend.check_cancel()
        effective_nasm = prepare_effective_nasm(tools, env, dest, dest / "logs", source_root)
    toolchain_id = link_toolchain_identity(tools, env)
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
    exe_fs=game["exefs"]
    content=game["content"]
    if info["kind"] == "dump":
        count = backend.verify_content_archives(Path(content), deep=True)
        print(f"Verified SHA-256 for {count} original archives.", flush=True)
    from preflight import generate_manifest
    manifest = audit / "module-map.csv"
    generate_manifest(Path(exe_fs), backend.MODULES, manifest)
    jobs = safe_compile_jobs()
    native_jobs = safe_native_jobs()
    print(f"Parallel compilation limits: {jobs} CPU-shard job(s), {native_jobs} runtime job(s).", flush=True)

    checkpoints = dest / "checkpoints.json"
    records = json.loads(checkpoints.read_text(encoding="utf-8")) if checkpoints.is_file() else {}

    def work(title, args, outputs, cwd=source_root, dependencies=(), tools_source=(), object_outputs=False, native_toolchain=False):
        def identities():
            files = list(outputs)
            if object_outputs:
                objects = sorted((cpu / "objects").glob("*/*.cpp.obj"))
                if len(objects) != 153:
                    return {}
                sys.path.insert(0, str(source_root / "scripts"))
                from build_lifted_r3 import receipt_path_for, validate_coff_x64
                manifest_path = cpu / "objects/build_manifest.json"
                try:
                    bm = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return {}
                if bm.get("verified_objects") != 153 or bm.get("failed_shards") != 0:
                    return {}
                receipts = []
                for obj_path in objects:
                    ok_coff, _ = validate_coff_x64(obj_path)
                    rpath = receipt_path_for(obj_path)
                    if not ok_coff or not rpath.is_file():
                        return {}
                    try:
                        rec = json.loads(rpath.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        return {}
                    if rec.get("exit_code") != 0 or rec.get("output_sha256") != digest(obj_path):
                        return {}
                    receipts.append(rpath)
                files.extend(objects)
                files.extend(receipts)
            if not all(path.is_file() for path in files):
                return {}
            return {str(path.relative_to(dest)): digest(path) for path in files}
        backend.check_cancel()
        backend.check_idle()
        invocation = {"command": list(map(str, args[:-2] if "--cancel" in args else args)),
                      "dependencies": {str(path): digest(path) for path in (*dependencies, *tools_source)}}
        if native_toolchain:
            invocation["toolchain"] = toolchain_id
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
         "--march",host_march,"--jobs",str(jobs)],
         [cpu_receipt, cpu/"module_table.inc"], dependencies=[manifest],
         tools_source=[source_root/"launcher"/CPU, source_root/"scripts/build_lifted_r3.py",
                       source_root/"tools/lift_profile.py",
                       source_root/"tools/nxrecomp_bootstrap.py"], object_outputs=True, native_toolchain=True)
    print("[STAGE 4/6] Compile Runtime", flush=True)
    normalize_future_build_timestamps(
        [
            source_root / "runtime", source_root / "tools", source_root / "localization",
            source_root / "launcher", source_root / "resources", source_root / "assets",
            tools["Nxrt"] / "third_party/fefw-recomp/runtime", tools["Graphics"],
            cpu / "module_table.inc", cpu / "objects/build_manifest.json",
        ],
        build_dirs=[linked / "nxrt", linked / "native"],
    )
    native_args = [tools["PowerShell"],"-NoProfile","-ExecutionPolicy","Bypass","-File",
                   source_root/"launcher/build_native.ps1","-NxrtCheckout",tools["Nxrt"],"-Media",tools["Media"],
                   "-GraphicsSources",tools["Graphics"],"-Validator",tools["Validator"],"-ClangCl",tools["ClangCl"],
                   "-ExeFs",exe_fs,"-CpuOutput",cpu,"-Output",linked,"-Python",sys.executable,
                   "-HostMarch", host_march,
                   "-ParallelJobs",str(native_jobs), "-ToolchainIdentity", toolchain_id,
                   "-LldLink", tools.get("LldLink", tools["ClangCl"].with_name("lld-link.exe")),
                   "-LlvmLib", tools.get("LlvmLib", tools["ClangCl"].with_name("llvm-lib.exe"))]
    if "SdkBin" in tools:
        native_args.extend(["-SdkBin", tools["SdkBin"]])
    if effective_nasm is not None:
        native_args.extend(["-Nasm", effective_nasm])
    elif "Nasm" in tools:
        native_args.extend(["-Nasm", tools["Nasm"]])
    if "Glslang" in tools:
        native_args.extend(["-Glslang", tools["Glslang"]])
    runtime_sources = sorted(path for path in (source_root/"runtime").rglob("*") if path.is_file())
    runtime_sources += sorted((source_root/"localization").glob("*.json"))
    runtime_sources += [source_root/"launcher/build_native.ps1", source_root/"launcher/nasm_compat.py",
                        source_root/"tools/make_ui_catalog.py",
                        source_root/"tools/prepare_m6_deps.ps1", source_root/"tools/r6_bc7_bridge.cpp",
                        source_root/"tools/lift_sdk_extra_entries.py",
                        source_root/"resources/windows/xc3.rc", source_root/"assets/branding/ouroboros.ico"]
    runtime_sources += sorted((source_root/"tools").glob("patch_*.py"))
    work("Compile the generic runtime and link the new executable", native_args, [compiled,encoder],
         dependencies=[cpu_receipt, cpu/"module_table.inc"], tools_source=runtime_sources, native_toolchain=True)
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
    cpu_manifest = json.loads((cpu / "objects/build_manifest.json").read_text(encoding="utf-8"))
    if cpu_manifest.get("verified_objects") != 153 or cpu_manifest.get("failed_shards") != 0:
        raise ValueError("Installation aborted: CPU objects have not passed full build_manifest verification.")
    if not compiled.is_file() or not encoder.is_file() or not (audit / "boot.log").is_file():
        raise ValueError("Installation aborted: native executable or audit artifacts are incomplete.")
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
    result={"mode":"source-build","version":backend.VERSION,"runtime_version":backend.RUNTIME_VERSION,
            "runtime_profile":backend.COMPATIBLE_RUNTIME_PROFILE,"host_march":host_march,"program":backend.TITLE,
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


# ==================== v0.1.x -> v0.2.0-preview RUNTIME MIGRATION ====================

_INI_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$")
_INI_ASSIGN = re.compile(r"^(\s*([^=;#]+?)\s*=\s*)(.*?)\s*(?:\s+[;#].*)?$")

# Defaults added if absent; legacy_values replaced during v0.1.x -> v0.2.0 migration so old configs
# cannot silently disable P3 improvements while still preserving explicit user preferences.
P3_CONFIG_POLICY = (
    # (section, key, default_value, legacy_values_to_upgrade)
    ("ouroboros", "sdk_mutex_hle", "1", ()),
    ("upscale", "render_quality", "native", ()),
    ("upscale", "internal_resolution", "fixed_1080p", ()),
    ("dlss", "upscaler", "taau", ()),
    ("dlss", "frame_gen", "off", ()),
    ("nvn", "gob_switch1", "1", ()),
    ("nvn", "tex_preupload", "1", ()),
    ("nvn", "multipool_snap", "1", ()),
    ("nvn", "multipool_strict_sync", "0", ()),
    ("nvn", "tex_prep_mb", "192", ()),
    ("nvn", "mirror_valid_s", "20", ("120",)),
    ("nvn", "gpl_cold", "0", ("1", "true")),
    ("nvn", "gpl_async", "0", ("1", "true")),
    ("nvn", "mirror_granule_mb", "128", ("32",)),
    ("nvn", "mirror_max_bind_mb", "256", ("64",)),
    ("nvn", "p3_rec_dedup", "1", ()),
    ("nvn", "mirror_capture", "auto", ()),
    ("nvn", "front_face_mode", "0", ()),
    ("nvn", "mirror_gfx_storage_writeback", "0", ()),
    ("nvn", "shader_preload_mb", "256", ()),
    ("nvn", "shader_preload_threads", "2", ()),
    ("nvn", "mod_shader_cache", "mods/game/shaders/spirv", ()),
    ("nvn", "shader_pack_write", "0", ("1", "true")),
    ("nvn", "mod_vs_zprepass_align", "1", ()),
    ("memory", "vamm_lazy_commit", "1", ()),
    ("gfx", "vma_tex_pool", "1", ()),
    ("gfx", "frames_in_flight", "2", ()),
    ("gfx", "guard_buffer_ranges", "1", ()),
    ("gfx", "fault_address_bindings", "0", ()),
    ("media", "hwdec", "1", ()),
    ("media", "hwdec_backend", "auto", ()),
    ("am", "resolution", "1920x1080", ()),
    ("fs", "mods", "mods/game/packages", ()),
)


def merge_nxrt_config(ini_path: Path, shader_cache: Path | None = None) -> dict[str, list[str]]:
    """Safely merge required v0.2.0 / P3 runtime defaults into an existing nxrt.ini.

    Preserves user language, upscaler, controller prompts, audio latency, DLSS/FSR paths,
    mod ordering/disabled lists, and explicit resolution policies while ensuring missing
    or obsolete pre-P3 keys cannot silently disable P3 improvements.
    """
    lines = ini_path.read_text(encoding="utf-8", errors="replace").splitlines() if ini_path.is_file() else []
    added: list[str] = []
    updated: list[str] = []

    def locate(section: str, key: str) -> tuple[int, int, int]:
        start, end, entry = -1, len(lines), -1
        for idx, line in enumerate(lines):
            sec_m = _INI_SECTION.match(line)
            if sec_m:
                if start >= 0:
                    end = idx
                    break
                if sec_m.group(1).strip().lower() == section.lower():
                    start = idx
            elif start >= 0:
                assign_m = _INI_ASSIGN.match(line)
                if assign_m and assign_m.group(2).strip().lower() == key.lower():
                    entry = idx
        return start, end, entry

    def apply_entry(section: str, key: str, value: str, legacy: tuple[str, ...]) -> None:
        start, end, entry = locate(section, key)
        if entry >= 0:
            current_val = _INI_ASSIGN.match(lines[entry]).group(3).strip().lower()
            if current_val in legacy:
                lines[entry] = f"{key} = {value}"
                updated.append(f"[{section}] {key}: {current_val} -> {value}")
            return
        replacement = f"{key} = {value}"
        if start >= 0:
            insert_at = end
            while insert_at > start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, replacement)
        else:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend([f"[{section}]", replacement])
        added.append(f"[{section}] {key} = {value}")

    if shader_cache is not None:
        apply_entry("nvn", "shader_cache", str(shader_cache), ())
    for section, key, default_val, legacy_vals in P3_CONFIG_POLICY:
        apply_entry(section, key, default_val, legacy_vals)

    payload = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=ini_path.parent, prefix="." + ini_path.name, delete=False) as sink:
        sink.write(payload)
        sink.flush()
        os.fsync(sink.fileno())
        candidate = Path(sink.name)
    try:
        candidate.replace(ini_path)
    finally:
        candidate.unlink(missing_ok=True)
    return {"added": added, "updated": updated}


def _copy_file_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dst.parent, prefix="." + dst.name, delete=False) as sink:
        with src.open("rb") as reader:
            shutil.copyfileobj(reader, sink, length=1024 * 1024)
        sink.flush()
        os.fsync(sink.fileno())
        tmp = Path(sink.name)
    try:
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)


def recover_runtime_upgrade(dest: Path) -> dict[str, object]:
    """Restore backed-up installation files if a prior runtime upgrade was interrupted."""
    dest = dest.resolve()
    backup_dir = dest / ".runtime-upgrade-backup"
    state_path = backup_dir / "state.json"
    if not state_path.is_file():
        return {"recovered": False}
    state = json.loads(state_path.read_text(encoding="utf-8"))
    restored = []
    for rel, meta in state.get("files", {}).items():
        saved = backup_dir / meta["backup_name"]
        target = dest / rel
        if saved.is_file():
            _copy_file_atomic(saved, target)
            restored.append(rel)
    stage_dir = dest / ".runtime-upgrade-stage"
    if stage_dir.is_dir():
        shutil.rmtree(stage_dir, ignore_errors=True)
    shutil.rmtree(backup_dir, ignore_errors=True)
    return {"recovered": True, "restored": restored}


def upgrade_installation(dest: Path, descriptor: Path, backend) -> dict[str, object]:
    """Transactionally upgrade an existing v0.1.x source-build installation to v0.2.0-preview.

    Reuses verified prepared game data, saves, mods, controller artwork, verified 30,776-entry
    shader pack, and compatible /O1 cold CPU objects; recompiles only the 25 hot CPU shards at
    /O2 + detected host march, builds & audits the new P3 runtime in staging, safely merges
    nxrt.ini, and atomically activates with automatic rollback on any failure or cancellation.
    """
    dest, descriptor = dest.resolve(strict=True), descriptor.resolve(strict=True)
    backend.check_idle()
    tools = verify_toolchain(descriptor)
    with lock_directory(dest):
        if (dest / ".runtime-upgrade-backup/state.json").is_file():
            print("Recovering an incomplete previous runtime upgrade before retrying...", flush=True)
            recover_runtime_upgrade(dest)
        marker_path = dest / backend.MARKER
        if not marker_path.is_file():
            raise ValueError("No existing installation marker (ouroboros-install.json) was found in this folder.")
        info = json.loads(marker_path.read_text(encoding="utf-8"))
        if info.get("mode") != "source-build":
            raise ValueError("In-place runtime upgrade is supported only for standalone source-build installations.")
        if info.get("version") != backend.VERSION or info.get("program") != backend.TITLE:
            raise ValueError("Unsupported installation game version or program ID.")
        previous_runtime = info.get("runtime_version") or "legacy-v0.1.x"

        source_root = Path(__file__).resolve().parents[1]
        env = native_environment(tools, temp_dir=dest / ".tmp")
        print("[UPGRADE 1/4] Verifying toolchain, game data, and shader pack...", flush=True)
        backend.check_cancel()
        host_march = verify_lifted_toolchain(tools, env, dest / "logs")
        effective_nasm = None
        if "Nasm" in tools:
            from nasm_compat import prepare_effective_nasm
            backend.check_cancel()
            effective_nasm = prepare_effective_nasm(tools, env, dest, dest / "logs", source_root)
        toolchain_id = link_toolchain_identity(tools, env)

        exefs = Path(info["exefs"]).resolve()
        content = Path(info["content"]).resolve()
        for name, wanted in backend.MODULES.items():
            path = exefs / name
            if not path.is_file() or digest(path) != wanted:
                raise ValueError(f"Existing ExeFS verification failed for {name}. Re-select your game source to repair.")
        pack = Path(info["shader_pack"]).resolve()
        if not pack.is_file():
            raise ValueError("Existing shader pack is missing; full installation repair is required.")
        expected_pack_sha = info.get("shader_pack_sha256")
        if expected_pack_sha and digest(pack) != expected_pack_sha:
            raise ValueError("Existing shader pack failed SHA-256 verification; refusing to upgrade over corrupt shaders.")
        catalog = shader_cache_path(pack) / "results.tsv"
        if not catalog.is_file():
            raise ValueError("Existing shader catalog (results.tsv) is missing.")
        if info.get("shader_catalog_sha256") and digest(catalog) != info["shader_catalog_sha256"]:
            raise ValueError("Existing shader catalog failed SHA-256 verification.")

        # Backup critical live files BEFORE modifying anything so rollback is 100% deterministic.
        backup_dir = dest / ".runtime-upgrade-backup"
        stage_dir = dest / ".runtime-upgrade-stage"
        if backup_dir.exists():
            shutil.rmtree(backup_dir)
        if stage_dir.exists():
            shutil.rmtree(stage_dir)
        backup_dir.mkdir(parents=True, exist_ok=True)
        stage_dir.mkdir(parents=True, exist_ok=True)

        live_exe = Path(info["exe"]).resolve()
        live_encoder = Path(info["encoder"]).resolve() if info.get("encoder") else (dest / "link/texture-tools/r8_bc7.dll").resolve()
        backup_targets = [
            backend.MARKER,
            "nxrt.ini",
            "controls.ini",
            "relr.tsv",
            "checkpoints.json",
        ]
        for extra in (live_exe, live_encoder, dest / "audit/relr.tsv"):
            if extra.is_file() and extra.is_relative_to(dest):
                backup_targets.append(extra.relative_to(dest).as_posix())

        backup_records = {}
        for idx, rel in enumerate(dict.fromkeys(backup_targets)):
            src = dest / rel
            if src.is_file():
                bname = f"f{idx:02d}_{src.name}"
                _copy_file_atomic(src, backup_dir / bname)
                backup_records[rel] = {"backup_name": bname, "sha256": digest(src)}
        atomically_write_json(backup_dir / "state.json", {
            "state": "in_progress",
            "previous_runtime_version": previous_runtime,
            "target_runtime_version": backend.RUNTIME_VERSION,
            "files": backup_records,
        })

        try:
            audit = dest / "audit"
            audit.mkdir(exist_ok=True)
            from preflight import generate_manifest
            manifest = audit / "module-map.csv"
            generate_manifest(exefs, backend.MODULES, manifest)

            cpu = dest / "cpu"
            cpu.mkdir(exist_ok=True)
            jobs = safe_compile_jobs()
            native_jobs = safe_native_jobs()

            print(f"[UPGRADE 2/4] Updating hot CPU modules ({host_march}, reusing verified cold objects)...", flush=True)
            backend.check_cancel()
            backend.check_idle()
            cpu_cmd = [
                sys.executable, "-B", "-X", "utf8", str(source_root / "launcher" / CPU),
                "--exefs", str(exefs), "--backend", str(tools["Lifter"]), "--out", str(cpu),
                "--clang-cl", str(tools["ClangCl"]), "--manifest", str(manifest),
                "--march", host_march, "--jobs", str(jobs),
            ]
            res = subprocess.run(cpu_cmd, cwd=source_root, env=env)
            if res.returncode != 0:
                raise ValueError(f"Hot CPU shard upgrade failed with exit code {res.returncode}.")
            cpu_manifest = json.loads((cpu / "objects/build_manifest.json").read_text(encoding="utf-8"))
            if cpu_manifest.get("verified_objects") != 153 or cpu_manifest.get("failed_shards") != 0:
                raise ValueError("Upgraded CPU object build_manifest did not verify all 153 objects.")

            print(f"[UPGRADE 3/4] Compiling & auditing v{backend.RUNTIME_VERSION} native runtime in staging...", flush=True)
            backend.check_cancel()
            backend.check_idle()
            staged_link = stage_dir / "link"
            staged_audit = stage_dir / "audit"
            staged_audit.mkdir(parents=True, exist_ok=True)
            normalize_future_build_timestamps(
                [
                    source_root / "runtime", source_root / "tools", source_root / "localization",
                    source_root / "launcher", source_root / "resources", source_root / "assets",
                    tools["Nxrt"] / "third_party/fefw-recomp/runtime", tools["Graphics"],
                    cpu / "module_table.inc", cpu / "objects/build_manifest.json",
                ],
                build_dirs=[staged_link / "nxrt", staged_link / "native"],
            )
            native_args = [
                str(tools["PowerShell"]), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(source_root / "launcher/build_native.ps1"),
                "-NxrtCheckout", str(tools["Nxrt"]), "-Media", str(tools["Media"]),
                "-GraphicsSources", str(tools["Graphics"]), "-Validator", str(tools["Validator"]),
                "-ClangCl", str(tools["ClangCl"]), "-ExeFs", str(exefs), "-CpuOutput", str(cpu),
                "-Output", str(staged_link), "-Python", sys.executable, "-HostMarch", host_march,
                "-ParallelJobs", str(native_jobs), "-ToolchainIdentity", toolchain_id,
                "-LldLink", str(tools.get("LldLink", tools["ClangCl"].with_name("lld-link.exe"))),
                "-LlvmLib", str(tools.get("LlvmLib", tools["ClangCl"].with_name("llvm-lib.exe"))),
            ]
            existing_nxrt = dest / "link/nxrt"
            if (existing_nxrt / "nxrt.lib").is_file() and (existing_nxrt / "nxrt_gfx.lib").is_file():
                native_args.extend(["-VerifiedGenericRuntime", str(existing_nxrt)])
            if "SdkBin" in tools:
                native_args.extend(["-SdkBin", str(tools["SdkBin"])])
            if effective_nasm is not None:
                native_args.extend(["-Nasm", str(effective_nasm)])
            elif "Nasm" in tools:
                native_args.extend(["-Nasm", str(tools["Nasm"])])
            if "Glslang" in tools:
                native_args.extend(["-Glslang", str(tools["Glslang"])])
            res = subprocess.run(native_args, cwd=source_root, env=env)
            if res.returncode != 0:
                raise ValueError(f"v{backend.RUNTIME_VERSION} runtime compilation failed with exit code {res.returncode}.")

            staged_exe = staged_link / "native/xc3.exe"
            staged_encoder = staged_link / "texture-tools/r8_bc7.dll"
            if not staged_exe.is_file() or not staged_encoder.is_file():
                raise ValueError(f"Staged v{backend.RUNTIME_VERSION} runtime build is incomplete.")

            relr_cmd = [
                sys.executable, "-B", str(source_root / "tools/m4_relocations.py"),
                "--exefs", str(exefs), "--loader", str(tools["NsoReader"]), "--manifest", str(manifest),
                "--output", str(staged_audit / "relr.tsv"), "--link-map", str(staged_audit / "link-map.csv"),
            ]
            res = subprocess.run(relr_cmd, cwd=source_root, env=env)
            if res.returncode != 0:
                raise ValueError(f"RELR audit failed with exit code {res.returncode}.")

            audit_res = subprocess.run([str(staged_exe), str(exefs), str(content), "--link-audit"],
                                       cwd=staged_audit, env=env)
            if audit_res.returncode != 0 or not (staged_audit / "boot.log").is_file():
                raise ValueError(f"New v{backend.RUNTIME_VERSION} executable failed --link-audit (exit {audit_res.returncode}).")

            print("[UPGRADE 4/4] Merging configuration, activating runtime, and verifying integrity...", flush=True)
            backend.check_cancel()
            backend.check_idle()

            live_native_dir = dest / "link/native"
            live_tex_dir = dest / "link/texture-tools"
            live_native_dir.mkdir(parents=True, exist_ok=True)
            live_tex_dir.mkdir(parents=True, exist_ok=True)
            final_exe = live_native_dir / "xc3.exe"
            final_encoder = live_tex_dir / "r8_bc7.dll"
            _copy_file_atomic(staged_exe, final_exe)
            _copy_file_atomic(staged_encoder, final_encoder)
            stage_overlay_font(live_native_dir, tools["Nxrt"])

            media = dest / "media/bin"
            media_hashes = stage_media(tools["Media"], media, backend.MEDIA)

            _copy_file_atomic(staged_audit / "relr.tsv", audit / "relr.tsv")
            _copy_file_atomic(staged_audit / "link-map.csv", audit / "link-map.csv")
            _copy_file_atomic(staged_audit / "boot.log", audit / "boot.log")
            _copy_file_atomic(staged_audit / "relr.tsv", dest / "relr.tsv")

            merge_summary = merge_nxrt_config(dest / "nxrt.ini", shader_cache=shader_cache_path(pack))
            if not (dest / "controls.ini").is_file():
                restore_source_file(dest, "controls.ini", info)

            updated_marker = dict(info)
            updated_marker.update({
                "mode": "source-build",
                "version": backend.VERSION,
                "runtime_version": backend.RUNTIME_VERSION,
                "runtime_profile": backend.COMPATIBLE_RUNTIME_PROFILE,
                "host_march": host_march,
                "migrated_from_runtime": previous_runtime,
                "program": backend.TITLE,
                "exe": str(final_exe),
                "exe_sha256": digest(final_exe),
                "media": str(media),
                "media_sha256": media_hashes,
                "shader_pack": str(pack),
                "shader_pack_sha256": digest(pack),
                "shader_catalog_sha256": digest(catalog),
                "relr_sha256": digest(audit / "relr.tsv"),
                "encoder": str(final_encoder),
                "encoder_sha256": digest(final_encoder),
                "exefs": str(exefs),
                "content": str(content),
            })
            atomically_write_json(marker_path, updated_marker)

            verified = backend.check_installation(dest, dest)
            if verified.get("health") != "ready" or verified.get("failures"):
                raise ValueError(f"Post-upgrade verification failed: {', '.join(verified.get('failures', []))}")

            shutil.rmtree(stage_dir, ignore_errors=True)
            shutil.rmtree(backup_dir, ignore_errors=True)
            updated_marker["config_merge"] = merge_summary
            return updated_marker
        except BaseException:
            print("Runtime upgrade interrupted or failed; rolling back to previous installation...", flush=True)
            recover_runtime_upgrade(dest)
            raise
