"""Transactional, COFF-verified, memory-aware lifted C++ shard compiler.

Compiles ETW-verified hot lifted .cpp shards (or all 153 shards under --all) into
unique temporary object files, validates exit status, nonzero size, and x86-64 COFF
headers, and atomically publishes both each .cpp.obj and its per-object receipt JSON.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import argparse
import ctypes
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
LIFT_ROOT = ROOT / "local" / "lifted-sources"
DEFAULT_COLD_BASE = ROOT / "local" / "lifted-o1"
DEFAULT_RECOMP_INC = ROOT / "references" / "xc2-ns2-recomp" / "third_party" / "fefw-recomp" / "recomp" / "include"
MODULES = ["main-lift", "sdk-lift", "subsdk0-lift", "subsdk1-lift", "subsdk2-lift", "subsdk3-lift", "rtld-lift"]

IMAGE_FILE_MACHINE_AMD64 = 0x8664
BIGOBJ_MAGIC = b"\xd1\xba\xa1\x1e\xe9\x5e\x07\x48\x82\xba\x94\x6e\xe5\x5a\x72\xa5"
# BigObj UUID {D1BAA11E-5EE9-4807-82BA-946EE55A72A5} (canonical bigobj CLSID):
BIGOBJ_CLSID = bytes.fromhex("c79ff2d1862511d3861600c04f688a83")
MIN_FREE_DISK_MIB = 64.0
DEFAULT_MIN_AVAIL_RAM_GIB = 2.0

# Top 25 ETW-hottest lifted shards from R3-CLEAN-PRODUCTION profile (etw_r3_analysis.json):
# Covers >90% of all lifted guest CPU across xc3 main, guest-83, guest-115, and guest-119.
DEFAULT_HOT_SHARDS = [
    "main-lift/c_063.cpp",
    "main-lift/c_053.cpp",
    "main-lift/c_048.cpp",
    "main-lift/c_052.cpp",
    "main-lift/c_062.cpp",
    "main-lift/c_050.cpp",
    "main-lift/c_054.cpp",
    "main-lift/c_061.cpp",
    "main-lift/c_056.cpp",
    "main-lift/c_057.cpp",
    "main-lift/c_000.cpp",
    "main-lift/c_049.cpp",
    "main-lift/c_060.cpp",
    "main-lift/c_059.cpp",
    "main-lift/c_001.cpp",
    "main-lift/c_051.cpp",
    "main-lift/c_055.cpp",
    "main-lift/c_058.cpp",
    "main-lift/c_002.cpp",
    "sdk-lift/c_002.cpp",
    "sdk-lift/c_012.cpp",
    "sdk-lift/c_014.cpp",
    "sdk-lift/c_010.cpp",
    "sdk-lift/c_000.cpp",
    "sdk-lift/c_001.cpp",
]


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        with tmp.open("wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_json(path: Path, data: object) -> None:
    atomic_write_bytes(path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def receipt_path_for(obj: Path) -> Path:
    return obj.parent / f"{obj.name}.receipt.json"


def validate_coff_x64(path: Path) -> tuple[bool, str]:
    """Verify standard or /bigobj x86-64 COFF structure and section/symbol bounds."""
    if not path.is_file():
        return False, "object file does not exist"
    size = path.stat().st_size
    if size < 20:
        return False, f"object file truncated ({size} bytes < 20-byte COFF header)"
    with path.open("rb") as stream:
        head = stream.read(56)
        machine, nsec, _ts, sym_ptr, nsym, opt_size, _chars = struct.unpack_from("<HHIIIHH", head, 0)
        is_bigobj = False
        if machine == IMAGE_FILE_MACHINE_AMD64:
            if opt_size != 0:
                return False, f"unexpected COFF optional header size {opt_size}"
            sec_table_off = 20
            sym_stride = 18
        elif machine == 0 and nsec == 0xFFFF and size >= 56:
            sig1, sig2, ver, big_mach, _ts, _clsid, _sz, _fl, _msz, _moff, nsec, sym_ptr, nsym = struct.unpack_from(
                "<HHHHI16sIIIIIII", head, 0
            )
            if sig1 != 0 or sig2 != 0xFFFF or ver < 2 or big_mach != IMAGE_FILE_MACHINE_AMD64:
                return False, f"invalid /bigobj x64 header (ver={ver}, machine=0x{big_mach:04x})"
            is_bigobj = True
            sec_table_off = 56
            sym_stride = 20
        else:
            return False, f"unexpected COFF machine type 0x{machine:04x} (expected x86-64 0x8664)"

        if nsec < 1:
            return False, "COFF object declares 0 sections"
        sec_table_end = sec_table_off + nsec * 40
        if sec_table_end > size:
            return False, f"COFF section table overflows file ({sec_table_end} > {size})"

        stream.seek(sec_table_off)
        sec_bytes = stream.read(nsec * 40)
        for idx in range(nsec):
            raw_size, raw_ptr, reloc_ptr, _line_ptr, nreloc, _nline, _schar = struct.unpack_from(
                "<IIIIHHI", sec_bytes, idx * 40 + 16
            )
            if raw_ptr and raw_ptr + raw_size > size:
                return False, f"COFF section {idx} raw data overflows file ({raw_ptr + raw_size} > {size})"
            if reloc_ptr and nreloc and reloc_ptr + nreloc * 10 > size:
                return False, f"COFF section {idx} relocations overflow file"

        if sym_ptr:
            sym_end = sym_ptr + nsym * sym_stride
            if sym_end > size:
                return False, f"COFF symbol table overflows file ({sym_end} > {size})"
            if sym_end + 4 <= size:
                stream.seek(sym_end)
                str_size, = struct.unpack("<I", stream.read(4))
                if str_size < 4 or sym_end + str_size > size:
                    return False, f"COFF string table overflows file ({sym_end + str_size} > {size})"
        elif is_bigobj and nsym:
            return False, "COFF /bigobj symbol count nonzero with null symbol pointer"
    return True, "ok"


def memory_status_gib() -> tuple[float | None, float | None]:
    """Return (total_gib, avail_gib) on Windows, or (None, None) when unavailable."""
    try:
        if os.name == "nt":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                scale = 1024 ** 3
                return stat.ullTotalPhys / scale, stat.ullAvailPhys / scale
    except Exception:
        pass
    return None, None


def compiler_version(clang_cl: str) -> str:
    try:
        r = subprocess.run([clang_cl, "--version"], capture_output=True, encoding="utf-8", errors="replace", timeout=15)
        text = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
        return text.splitlines()[0].strip() if text else f"exit:{r.returncode}"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unknown ({exc})"


def collect_header_hashes(recomp_inc: Path, module_dirs: set[Path]) -> tuple[dict[str, str], dict[Path, dict[str, str]]]:
    """Hash recomp_include headers once and per-module generated headers."""
    shared: dict[str, str] = {}
    for p in sorted(recomp_inc.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".h", ".hpp", ".inc"):
            shared[f"recomp/{p.relative_to(recomp_inc).as_posix()}"] = sha256_file(p)
    per_module: dict[Path, dict[str, str]] = {}
    for mdir in sorted(module_dirs):
        local: dict[str, str] = {}
        for p in sorted(mdir.iterdir()):
            if p.is_file() and p.suffix.lower() in (".h", ".hpp", ".inc"):
                local[f"module/{p.name}"] = sha256_file(p)
        per_module[mdir] = local
    return shared, per_module


def sdk_crt_identity() -> str:
    """Compute a deterministic fingerprint of active MSVC CRT / Windows SDK INCLUDE paths and sentinel headers."""
    include_env = os.environ.get("INCLUDE", "")
    parts = [p.strip() for p in include_env.split(os.pathsep) if p.strip()]
    h = sha256()
    for p in parts:
        path = Path(p)
        h.update(path.as_posix().lower().encode("utf-8"))
        for sentinel in ("vcruntime.h", "yvals_core.h", "Windows.h", "corecrt.h", "winapifamily.h"):
            cand = path / sentinel
            if cand.is_file():
                h.update(f"|{sentinel}:{sha256_file(cand)}".encode("utf-8"))
    return h.hexdigest()


def verify_cached_object(obj: Path, receipt_path: Path, expected_meta: dict[str, object]) -> tuple[bool, str]:
    """Validate object file, COFF structure, receipt completeness, metadata match, and output hash."""
    if not obj.is_file() or obj.stat().st_size == 0:
        return False, "missing or empty object"
    coff_ok, coff_reason = validate_coff_x64(obj)
    if not coff_ok:
        return False, f"invalid COFF: {coff_reason}"
    if not receipt_path.is_file():
        return False, "missing compilation receipt"
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"corrupt compilation receipt: {exc}"
    if receipt.get("exit_code") != 0:
        return False, f"receipt recorded nonzero exit code {receipt.get('exit_code')}"
    for key, expected_val in expected_meta.items():
        if receipt.get(key) != expected_val:
            return False, f"changed {key}"
    actual_sha = sha256_file(obj)
    if receipt.get("output_sha256") != actual_sha:
        return False, "object SHA-256 differs from receipt"
    return True, "valid"


def _is_oom_failure(rc: int, msg: str, avail_gib: float | None) -> bool:
    low = msg.lower()
    if any(tok in low for tok in ("out of memory", "bad_alloc", "cannot allocate memory", "paging file")):
        return True
    if rc in (-1073741801, 0xC0000017, -1073741571) or (avail_gib is not None and avail_gib < 1.0 and rc != 0):
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clang-cl", required=True)
    ap.add_argument("--recomp-include", type=Path, default=DEFAULT_RECOMP_INC)
    ap.add_argument("--lift-root", type=Path, default=LIFT_ROOT)
    ap.add_argument("--cold-base", type=Path, default=DEFAULT_COLD_BASE)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--opt", default="/O2", choices=("/O1", "/O2"))
    ap.add_argument("--march", default="cometlake")
    ap.add_argument("--all", action="store_true", help="Compile all 153 shards instead of selective hot set")
    ap.add_argument("--pgo-gen", action="store_true", help="Instrument hot shards with -fprofile-instr-generate")
    ap.add_argument("--pgo-use", type=Path, help="Optimize hot shards with -fprofile-instr-use=<profdata>")
    ap.add_argument("--lifter-revision", default=None, help="Override pinned lifter revision recorded in receipts")
    ap.add_argument("--min-avail-ram-gib", type=float, default=DEFAULT_MIN_AVAIL_RAM_GIB)
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    recomp_inc = args.recomp_include.resolve(strict=True)
    lift_root = args.lift_root.resolve(strict=True)
    cold_base = None if args.all else args.cold_base.resolve(strict=True)
    hot_set = set(DEFAULT_HOT_SHARDS)

    lifter_rev = args.lifter_revision
    if not lifter_rev and (lift_root.parent / "profile.json").is_file():
        try:
            lifter_rev = json.loads((lift_root.parent / "profile.json").read_text(encoding="utf-8")).get("nxrecomp_commit")
        except (OSError, ValueError):
            lifter_rev = None
    lifter_rev = lifter_rev or "unspecified"

    clang_path = Path(args.clang_cl).resolve()
    if not clang_path.is_file():
        raise FileNotFoundError(f"Compiler executable not found: {args.clang_cl}")
    comp_sha = sha256_file(clang_path)
    comp_ver = compiler_version(str(clang_path))
    toolchain_sdk_crt = sdk_crt_identity()

    extra_flags: list[str] = []
    if args.march:
        extra_flags.append(f"/clang:-march={args.march}")
    if args.pgo_gen:
        extra_flags.append("/clang:-fprofile-instr-generate")
    if args.pgo_use:
        prof = str(args.pgo_use.resolve(strict=True))
        extra_flags.append(f"/clang:-fprofile-instr-use={prof}")
        extra_flags.append("-Wno-profile-instr-out-of-date")
        extra_flags.append("-Wno-profile-instr-unprofiled")

    semantic_args = [
        "/nologo", "/c", args.opt, "/w",
        "/EHs-c-", "/GR-", "/GS-",
        "-std:c++20", "-MT",
        "-fno-strict-aliasing",
        "/clang:-ffp-contract=off",
        "-fno-math-errno",
        "-fno-threadsafe-statics",
        "-mcx16", "-mfma",
        "-DNX_INLINE_INDIRECT",
        *extra_flags,
    ]

    all_tasks: list[tuple[str, Path, Path, bool]] = []
    module_dirs: set[Path] = set()
    for mod in MODULES:
        mdir = lift_root / mod
        module_dirs.add(mdir)
        (out_dir / mod).mkdir(parents=True, exist_ok=True)
        for cpp in sorted(mdir.glob("*.cpp")):
            rel = f"{mod}/{cpp.name}"
            is_hot = args.all or (rel in hot_set)
            obj = out_dir / mod / (cpp.stem + ".cpp.obj")
            all_tasks.append((mod, cpp, obj, is_hot))

    if len(all_tasks) != 153:
        raise RuntimeError(f"Expected 153 lifted shards, found {len(all_tasks)}")

    shared_headers, mod_headers = collect_header_hashes(recomp_inc, module_dirs)
    gen_identities = {}
    for mdir in module_dirs:
        gmanifest = mdir / "generated-files.json"
        gen_identities[mdir] = sha256_file(gmanifest) if gmanifest.is_file() else None

    linked_cold = 0
    reused_hot = 0
    to_compile: list[tuple[str, Path, Path, dict[str, object]]] = []
    for mod, cpp, obj, is_hot in all_tasks:
        if not is_hot:
            src_obj = cold_base / mod / obj.name
            ok_cold, cold_reason = validate_coff_x64(src_obj)
            if not ok_cold:
                raise FileNotFoundError(f"Invalid cold baseline object {src_obj}: {cold_reason}")
            expected_cold = sha256_file(src_obj)
            if not (obj.is_file() and sha256_file(obj) == expected_cold):
                tmp = obj.parent / f".{obj.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
                try:
                    try:
                        os.link(src_obj, tmp)
                    except OSError:
                        shutil.copyfile(src_obj, tmp)
                    os.replace(tmp, obj)
                finally:
                    tmp.unlink(missing_ok=True)
            linked_cold += 1
            continue

        headers_for_shard = {**shared_headers, **mod_headers[cpp.parent]}
        meta: dict[str, object] = {
            "source_rel": f"{mod}/{cpp.name}",
            "source_sha256": sha256_file(cpp),
            "header_hashes": headers_for_shard,
            "compiler_sha256": comp_sha,
            "compiler_version": comp_ver,
            "compiler_args": semantic_args,
            "target_arch": args.march or "x86-64",
            "opt_flags": args.opt,
            "sdk_crt_identity": toolchain_sdk_crt,
            "lifter_revision": lifter_rev,
            "generated_source_identity": gen_identities[cpp.parent],
        }
        rpath = receipt_path_for(obj)
        ok, reason = verify_cached_object(obj, rpath, meta)
        if ok:
            reused_hot += 1
            continue

        # Clean up corrupt / unreceipted / hash-mismatched artifacts right away, while
        # preserving valid objects from an older compatible input until replacement succeeds.
        if obj.is_file():
            coff_ok, _ = validate_coff_x64(obj)
            if not coff_ok or not rpath.is_file():
                obj.unlink(missing_ok=True)
                rpath.unlink(missing_ok=True)
        print(f"[cache-miss] {mod}/{cpp.name}: {reason}", flush=True)
        to_compile.append((mod, cpp, obj, meta))

    if to_compile:
        free_mib = shutil.disk_usage(out_dir).free / (1024 ** 2)
        if free_mib < MIN_FREE_DISK_MIB:
            raise OSError(
                f"Insufficient storage in {out_dir}: {free_mib:.1f} MiB free "
                f"(require at least {MIN_FREE_DISK_MIB:.0f} MiB before compiling {len(to_compile)} shards)."
            )

    print(
        f"[lifted-r3] total=153 reused={reused_hot} cold_linked={linked_cold} compiling={len(to_compile)} "
        f"opt={args.opt} march={args.march} jobs={args.jobs} extra={extra_flags}",
        flush=True,
    )

    t0 = time.monotonic()
    failed: list[dict[str, object]] = []
    done = 0
    throttle_logged = False
    recomp_inc_str = str(recomp_inc)

    def compile_one(item: tuple[str, Path, Path, dict[str, object]]) -> dict[str, object]:
        mod, cpp, obj, meta = item
        s = time.monotonic()
        tid = threading.get_ident()
        tmp_obj = obj.parent / f".{cpp.stem}.{os.getpid()}.{tid}.{uuid.uuid4().hex}.obj.tmp"
        cmd = [
            str(clang_path),
            *semantic_args,
            f"/I{recomp_inc_str}",
            f"/I{cpp.parent}",
            f"/Fo{tmp_obj}",
            str(cpp),
        ]
        rc = -1
        msg = ""
        publish_err = ""
        try:
            r = subprocess.run(cmd, capture_output=True)
            out_txt = (r.stdout or b"").decode("utf-8", errors="replace")
            err_txt = (r.stderr or b"").decode("utf-8", errors="replace")
            rc = r.returncode
            msg = (out_txt + ("\n" if out_txt and err_txt else "") + err_txt).strip()
            if rc == 0:
                if not tmp_obj.is_file() or tmp_obj.stat().st_size == 0:
                    rc = -2
                    publish_err = "Compiler exited 0 but produced missing or empty temporary object."
                else:
                    coff_ok, coff_reason = validate_coff_x64(tmp_obj)
                    if not coff_ok:
                        rc = -3
                        publish_err = f"Compiler produced invalid COFF object: {coff_reason}"
                    else:
                        obj_sha = sha256_file(tmp_obj)
                        os.replace(tmp_obj, obj)
                        if sha256_file(obj) != obj_sha:
                            raise OSError(f"Published object digest mismatch on {obj}")
                        receipt = dict(meta)
                        receipt["output_sha256"] = obj_sha
                        receipt["output_bytes"] = obj.stat().st_size
                        receipt["exit_code"] = 0
                        atomic_write_json(receipt_path_for(obj), receipt)
        except OSError as exc:
            if rc == 0:
                rc = -4
            publish_err = f"I/O failure during compilation or atomic publish: {exc}"
        finally:
            tmp_obj.unlink(missing_ok=True)

        if publish_err:
            msg = (msg + "\n" + publish_err).strip() if msg else publish_err
        dt = time.monotonic() - s
        total_ram, avail_ram = memory_status_gib()
        disk_free_mib = shutil.disk_usage(out_dir).free / (1024 ** 2)
        return {
            "module": mod,
            "shard": cpp.name,
            "source": str(cpp),
            "object": str(obj),
            "command": cmd,
            "cwd": os.getcwd(),
            "exit_code": rc,
            "duration_s": round(dt, 2),
            "compiler_version": comp_ver,
            "total_ram_gib": round(total_ram, 2) if total_ram is not None else None,
            "avail_ram_gib": round(avail_ram, 2) if avail_ram is not None else None,
            "disk_free_mib": round(disk_free_mib, 1),
            "output": msg,
        }

    # Larger files first so heavy shards do not collide at the end when RAM is tight.
    queue = sorted(to_compile, key=lambda x: x[1].stat().st_size, reverse=True)
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        in_flight: set[Future[dict[str, object]]] = set()
        idx = 0
        while idx < len(queue) or in_flight:
            _, avail_now = memory_status_gib()
            allowed = max(1, args.jobs)
            if avail_now is not None and avail_now < args.min_avail_ram_gib and allowed > 1:
                allowed = 1
                if not throttle_logged:
                    print(
                        f"[lifted-r3] Low available memory ({avail_now:.2f} GiB < {args.min_avail_ram_gib:.2f} GiB); "
                        "throttling concurrent compiler jobs to 1.",
                        flush=True,
                    )
                    throttle_logged = True
            while idx < len(queue) and len(in_flight) < allowed:
                in_flight.add(pool.submit(compile_one, queue[idx]))
                idx += 1
            if not in_flight:
                break
            finished, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
            for fut in finished:
                res = fut.result()
                done += 1
                mod = str(res["module"])
                name = str(res["shard"])
                rc = int(res["exit_code"])
                dt = float(res["duration_s"])
                if rc != 0:
                    log_file = logs_dir / f"{mod}_{Path(name).stem}.log"
                    oom_hint = _is_oom_failure(rc, str(res["output"]), res["avail_ram_gib"])  # type: ignore[arg-type]
                    full_text = (
                        f"Module: {mod}\n"
                        f"Shard: {res['source']}\n"
                        f"Target Object: {res['object']}\n"
                        f"Compiler Version: {res['compiler_version']}\n"
                        f"Working Directory: {res['cwd']}\n"
                        f"Command: {subprocess.list2cmdline([str(x) for x in res['command']])}\n"
                        f"Exit Code: {rc}\n"
                        f"Duration: {dt:.2f}s\n"
                        f"System RAM (avail/total GiB): {res['avail_ram_gib']} / {res['total_ram_gib']}\n"
                        f"Free Disk Space: {res['disk_free_mib']} MiB\n"
                        + ("Diagnostic Hint: Possible compiler out-of-memory condition. Close heavy background apps and Retry.\n"
                           if oom_hint else "")
                        + "--- COMPLETE COMPILER OUTPUT ---\n"
                        + f"{res['output']}\n"
                    )
                    atomic_write_bytes(log_file, full_text.encode("utf-8"))
                    res["log_file"] = str(log_file)
                    res["oom_suspected"] = oom_hint
                    failed.append(res)
                    first_err = next((ln.strip() for ln in str(res["output"]).splitlines() if ln.strip()), f"exit {rc}")
                    print(
                        f"[FAIL {done}/{len(to_compile)}] {mod}/{name} rc={rc} ({dt:.1f}s) "
                        f"log={log_file}: {first_err}",
                        flush=True,
                    )
                else:
                    print(
                        f"[OK {done:2d}/{len(to_compile)}] {mod}/{name} ({dt:.1f}s, elapsed={time.monotonic()-t0:.0f}s)",
                        flush=True,
                    )

    elapsed = time.monotonic() - t0
    if failed:
        atomic_write_json(out_dir / "build_failures.json", {"failed_count": len(failed), "failures": failed})
        print(
            f"[lifted-r3] FAILED {len(failed)} shard(s)! Full per-shard diagnostics saved in {logs_dir} "
            f"and {out_dir / 'build_failures.json'}.",
            flush=True,
        )
        return 1

    (out_dir / "build_failures.json").unlink(missing_ok=True)
    # Final post-compile verification pass before publishing build_manifest.json.
    for mod, cpp, obj, is_hot in all_tasks:
        coff_ok, coff_reason = validate_coff_x64(obj)
        if not coff_ok:
            raise RuntimeError(f"Post-build COFF verification failed on {obj}: {coff_reason}")
        if is_hot and not receipt_path_for(obj).is_file():
            raise RuntimeError(f"Post-build receipt missing on {obj}")

    total_bytes = sum(o.stat().st_size for (_, _, o, _) in all_tasks)
    manifest = {
        "source_root": str(lift_root),
        "cold_base": str(cold_base) if cold_base else None,
        "out_dir": str(out_dir),
        "total_shards": 153,
        "reused_shards": reused_hot,
        "compiled_shards": len(to_compile),
        "failed_shards": 0,
        "verified_objects": 153,
        "hot_shards": sorted(hot_set) if not args.all else "ALL",
        "opt": args.opt,
        "march": args.march,
        "compiler_sha256": comp_sha,
        "compiler_version": comp_ver,
        "lifter_revision": lifter_rev,
        "sdk_crt_identity": toolchain_sdk_crt,
        "pgo_gen": args.pgo_gen,
        "pgo_use": str(args.pgo_use) if args.pgo_use else None,
        "jobs": args.jobs,
        "elapsed_seconds": round(elapsed, 2),
        "total_obj_bytes": total_bytes,
    }
    atomic_write_json(out_dir / "build_manifest.json", manifest)
    print(f"[lifted-r3] ALL 153 OBJECTS READY in {elapsed:.1f}s! total_obj_bytes={total_bytes:,}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
