"""Switch 1 -> Switch 2 compatibility analysis and offline SPIR-V translation for XC3 game mods."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib

from mod_formats import _decomp_xbc1, inspect_wismt_binary

STAGE_NVN1 = {0: "vertex", 1: "fragment", 2: "geometry", 3: "tess_control", 4: "tess_eval", 5: "compute"}
RESULTS_HEADER = (
    "hash\tgroup\tstage\tstages_using\tstatus\tms\tspv_bytes\tresources\t"
    "translator_messages\terror\tdraw_time_queries\tglslc_reflection\n"
)


def resolve_shader_tools(install_root: Path | None = None,
                         translator: Path | None = None,
                         validator: Path | None = None) -> tuple[Path | None, Path | None]:
    """Locate portable spirv_harness.exe and spirv-val.exe without touching global PATH."""
    found_t = translator if (translator and translator.is_file()) else None
    found_v = validator if (validator and validator.is_file()) else None

    if (not found_t or not found_v) and install_root is not None:
        tc_json = install_root / "_toolchain" / "toolchain.local.json"
        if tc_json.is_file():
            try:
                tc = json.loads(tc_json.read_text(encoding="utf-8-sig"))
                paths = tc.get("paths", {})
                if not found_t and paths.get("Translator"):
                    cand = (tc_json.parent / paths["Translator"]).resolve()
                    if cand.is_file():
                        found_t = cand
                if not found_v and paths.get("Validator"):
                    cand = (tc_json.parent / paths["Validator"]).resolve()
                    if cand.is_file():
                        found_v = cand
            except (OSError, ValueError):
                pass

    here = Path(__file__).resolve()
    app_root = here.parents[1]
    ws_root = here.parents[2]
    t_cands = [
        app_root / "toolchain/translator/spirv_harness.exe",
        ws_root / "Toolchain/Portable/translator/spirv_harness.exe",
    ]
    v_cands = [
        app_root / "toolchain/spirv-tools/bin/spirv-val.exe",
        ws_root / "Toolchain/Portable/spirv-tools/bin/spirv-val.exe",
    ]
    if not found_t:
        found_t = next((p for p in t_cands if p.is_file()), None)
    if not found_v:
        found_v = next((p for p in v_cands if p.is_file()), None)
    return found_t, found_v


def load_base_shader_hashes(install_root: Path) -> set[str]:
    hashes: set[str] = set()
    for rel in ("shaders/shaders/results.tsv", "shaders/compiled/results.tsv"):
        tsv = install_root / rel
        if not tsv.is_file():
            continue
        try:
            with tsv.open("r", encoding="utf-8", errors="replace") as f:
                header = f.readline()
                for line in f:
                    tab = line.find("\t")
                    if tab > 0:
                        hashes.add(line[:tab])
            if hashes:
                return hashes
        except OSError:
            pass
    return hashes


def extract_hcps_shaders(wismt_bytes: bytes) -> list[dict]:
    """Extract NVN1 (cid=1) and NVN2 (cid=201) code/control shader blocks from ST[0] of a DRSM .wismt."""
    if len(wismt_bytes) < 0x5c or wismt_bytes[:4] != b"DRSM":
        return []
    x0 = wismt_bytes.find(b"xbc1")
    if x0 < 0 or x0 + 0x30 > len(wismt_bytes):
        return []
    ver, dec_sz, comp_sz = struct.unpack_from("<III", wismt_bytes, x0 + 4)
    if x0 + 0x30 + comp_sz > len(wismt_bytes):
        return []
    st0 = _decomp_xbc1(wismt_bytes[x0 : x0 + 0x30 + comp_sz])
    if not st0:
        return []
    hcps = st0.find(b"HCPS")
    if hcps < 0 or hcps + 0x30 > len(st0):
        return []
    sp = st0[hcps:]
    hdr = struct.unpack_from("<12I", sp, 0)
    code_start = hdr[8]
    ctrl_start = hdr[10]
    ctrl_bytes = hdr[11]
    if ctrl_start + ctrl_bytes > len(sp) or code_start > len(sp):
        return []

    first_ctrl = sp.find(b"\x34\x12\x76\x98", ctrl_start)
    if first_ctrl < 0 or first_ctrl + 8 > len(sp):
        return []
    cid = struct.unpack_from("<I", sp, first_ctrl + 4)[0]
    stride = 0xD8 if cid == 201 else 0x880
    if ctrl_bytes == 0 or ctrl_bytes % stride != 0:
        return []
    cnt = ctrl_bytes // stride
    out: list[dict] = []
    pos = code_start
    for i in range(cnt):
        c_off = ctrl_start + i * stride
        ctrl = sp[c_off : c_off + stride]
        if len(ctrl) != stride or ctrl[:4] != b"\x34\x12\x76\x98":
            break
        cur_cid = struct.unpack_from("<I", ctrl, 4)[0]
        if cur_cid == 201:
            psize = struct.unpack_from("<I", ctrl, 0x38)[0]
            csz = struct.unpack_from("<I", ctrl, 0x3C)[0]
            coff = struct.unpack_from("<I", ctrl, 0x40)[0]
            code_sz = struct.unpack_from("<I", ctrl, 0x44)[0]
            pstart = 0
            stage_w = struct.unpack_from("<H", ctrl, 0x56)[0]
        else:
            psize, csz, coff, code_sz, pstart = struct.unpack_from("<5I", ctrl, 0x6F8)
            stage_w = struct.unpack_from("<I", ctrl, 0x714)[0]
        if code_sz == 0 or pos + code_sz > len(sp):
            break
        code = sp[pos : pos + code_sz]
        h16 = hashlib.sha1(code).hexdigest()[:16]
        out.append({
            "hash": h16,
            "cid": cur_cid,
            "stage": STAGE_NVN1.get(stage_w, "unknown"),
            "code": code,
            "ctrl": ctrl,
            "pstart": pstart,
            "psize": psize,
            "coff": coff,
            "csz": csz,
        })
        pos += (code_sz + 0xFF) & ~0xFF
    return out


def align_nvn1_vs_glpos_fma_order(spv_bytes: bytes) -> tuple[bytes, int]:
    """Align Switch 1 NVN1 vertex shader gl_Position dot-product FMA order to Switch 2 NVN2.

    XC3 Switch 2 Z-prepass (e.g. dd7552fe43e1c68d) and vanilla NVN2 color vertex shaders evaluate
    skinning and ViewProjection dot products in (y, x, z, w) order:
        t0 = OpFMul(y, M1); t1 = Fma(x, M0, t0); t2 = Fma(z, M2, t1); ...
    Switch 1 NVN1 mod vertex shaders evaluate the same dot products in (x, y, z, w) order with
    NoContraction set on every op, causing 1-271 ULP D32F depth divergence that fails
    VK_COMPARE_OP_EQUAL in Z-prepass areas (e.g. Origin Interior) and leaves unwritten G-buffer holes.

    This in-place pass swaps (a0, b0) <-> (a1, b1) strictly inside the backward dependency cone of
    gl_Position.{x,y,z,w} when a single-use OpFMul feeds GLSL.std.450 Fma, both terms reference
    components 0 and 1 of the same Input or Uniform source, and SSA dominance holds strictly.
    It preserves SPIR-V word count, SSA IDs, NoContraction decorations, and is idempotent.
    """
    if len(spv_bytes) < 20 or len(spv_bytes) % 4 != 0:
        return spv_bytes, 0
    words = list(struct.unpack(f"<{len(spv_bytes) // 4}I", spv_bytes))
    if words[0] != 0x07230203:
        return spv_bytes, 0

    OP_NAME, OP_MEMBER_NAME = 5, 6
    OP_EXT_INST_IMPORT, OP_EXT_INST, OP_ENTRY_POINT = 11, 12, 15
    OP_TYPE_POINTER, OP_CONSTANT = 32, 43
    OP_VARIABLE, OP_LOAD, OP_STORE, OP_ACCESS_CHAIN = 59, 61, 62, 65
    OP_DECORATE, OP_MEMBER_DECORATE = 71, 72
    OP_FADD, OP_FMUL = 129, 133
    STORAGE_INPUT, STORAGE_UNIFORM, STORAGE_OUTPUT = 1, 2, 3
    GLSL_FMA = 50

    insts: list[tuple[int, int, list[int]]] = []
    pos = 5
    while pos < len(words):
        wc = words[pos] >> 16
        if wc == 0 or pos + wc > len(words):
            return spv_bytes, 0
        insts.append((pos, words[pos] & 0xFFFF, words[pos + 1 : pos + wc]))
        pos += wc

    is_vertex = False
    glsl_ext: set[int] = set()
    pos_types: set[int] = set()
    ptrs: dict[int, tuple[int, int]] = {}
    pos_vars: set[int] = set()
    input_vars: set[int] = set()
    uniform_vars: set[int] = set()
    int_consts: dict[int, int] = {}

    for _off, op, ops in insts:
        if op == OP_ENTRY_POINT and len(ops) >= 1 and ops[0] == 0:
            is_vertex = True
        elif op == OP_EXT_INST_IMPORT and len(ops) >= 2:
            raw = b"".join(struct.pack("<I", w) for w in ops[1:])
            if raw.split(b"\x00", 1)[0] == b"GLSL.std.450":
                glsl_ext.add(ops[0])
        elif op == OP_MEMBER_DECORATE and len(ops) >= 4 and ops[1] == 0 and ops[2] == 11 and ops[3] == 0:
            pos_types.add(ops[0])
        elif op == OP_TYPE_POINTER and len(ops) >= 3:
            ptrs[ops[0]] = (ops[1], ops[2])
        elif op == OP_VARIABLE and len(ops) >= 3:
            sc = ops[2]
            if sc == STORAGE_OUTPUT and ptrs.get(ops[0], (None, None))[1] in pos_types:
                pos_vars.add(ops[1])
            elif sc == STORAGE_INPUT:
                input_vars.add(ops[1])
            elif sc == STORAGE_UNIFORM:
                uniform_vars.add(ops[1])
        elif op == OP_CONSTANT and len(ops) == 3:
            int_consts[ops[1]] = ops[2]

    if not is_vertex or not glsl_ext or not pos_vars:
        return spv_bytes, 0

    def_i: dict[int, int] = {}
    uses: dict[int, int] = {}
    stores: dict[int, list[tuple[int, int]]] = {}
    acs: dict[int, tuple[int, list[int]]] = {}

    for idx, (_off, op, ops) in enumerate(insts):
        if op in (OP_NAME, OP_MEMBER_NAME, OP_DECORATE, OP_MEMBER_DECORATE, OP_ENTRY_POINT):
            continue
        if op in (OP_LOAD, OP_ACCESS_CHAIN, OP_FMUL, OP_FADD, OP_EXT_INST, OP_VARIABLE) and len(ops) >= 2:
            def_i[ops[1]] = idx
            used = ops[4:] if op == OP_EXT_INST else ops[2:]
            for u in used:
                uses[u] = uses.get(u, 0) + 1
            if op == OP_ACCESS_CHAIN and len(ops) >= 4:
                acs[ops[1]] = (ops[2], ops[3:])
        elif op == OP_STORE and len(ops) >= 2:
            stores.setdefault(ops[0], []).append((idx, ops[1]))
            uses[ops[0]] = uses.get(ops[0], 0) + 1
            uses[ops[1]] = uses.get(ops[1], 0) + 1
        else:
            for u in ops:
                uses[u] = uses.get(u, 0) + 1

    in_comp_var: dict[int, tuple[int, int]] = {}
    for ptr, sl in stores.items():
        if len(sl) == 1 and sl[0][1] in def_i:
            _, vop, vops = insts[def_i[sl[0][1]]]
            if vop == OP_LOAD and len(vops) >= 3 and vops[2] in acs:
                base, idxs = acs[vops[2]]
                if base in input_vars and len(idxs) == 1 and int_consts.get(idxs[0]) in (0, 1):
                    in_comp_var[ptr] = (base, int_consts[idxs[0]])

    def operand_tag(val_id: int):
        if val_id not in def_i:
            return None
        _, op, ops = insts[def_i[val_id]]
        if op != OP_LOAD or len(ops) < 3:
            return None
        ptr = ops[2]
        if ptr in acs:
            base, idxs = acs[ptr]
            if base in uniform_vars and len(idxs) >= 2:
                comp = int_consts.get(idxs[-1])
                if comp in (0, 1):
                    return ("ubo", (base, tuple(int_consts.get(x, x) for x in idxs[:-1])), comp)
            if base in input_vars and len(idxs) == 1:
                comp = int_consts.get(idxs[0])
                if comp in (0, 1):
                    return ("in", base, comp)
        if ptr in in_comp_var:
            base, comp = in_comp_var[ptr]
            return ("in", base, comp)
        return None

    roots: list[int] = []
    for aid, (base, idxs) in acs.items():
        if (
            base in pos_vars
            and len(idxs) == 2
            and int_consts.get(idxs[0]) == 0
            and int_consts.get(idxs[1]) in (0, 1, 2, 3)
            and aid in stores
        ):
            for _, val_id in stores[aid]:
                roots.append(val_id)

    visited: set[int] = set()
    stack = list(roots)
    swapped: set[int] = set()

    while stack:
        vid = stack.pop()
        if vid in visited or vid not in def_i:
            continue
        visited.add(vid)
        idx = def_i[vid]
        off, op, ops = insts[idx]
        if op == OP_LOAD and len(ops) >= 3:
            ptr = ops[2]
            if ptr in stores and len(stores[ptr]) == 1 and stores[ptr][0][0] < idx:
                stack.append(stores[ptr][0][1])
        elif op in (OP_FADD, OP_FMUL) and len(ops) >= 4:
            stack.extend((ops[2], ops[3]))
        elif op == OP_EXT_INST and len(ops) >= 7 and ops[2] in glsl_ext and ops[3] == GLSL_FMA:
            a1, b1, acc = ops[4], ops[5], ops[6]
            stack.extend((a1, b1, acc))
            if acc in def_i and acc not in swapped and uses.get(acc, 0) == 1:
                mi = def_i[acc]
                moff, mop, mops = insts[mi]
                if (
                    mop == OP_FMUL
                    and len(mops) >= 4
                    and mi < idx
                    and def_i.get(a1, len(insts)) < mi
                    and def_i.get(b1, len(insts)) < mi
                ):
                    a0, b0 = mops[2], mops[3]
                    t0 = operand_tag(a0) or operand_tag(b0)
                    t1 = operand_tag(a1) or operand_tag(b1)
                    if t0 and t1 and t0[0] == t1[0] and t0[1] == t1[1] and t0[2] == 0 and t1[2] == 1:
                        words[moff + 3] = a1
                        words[moff + 4] = b1
                        words[off + 5] = a0
                        words[off + 6] = b0
                        swapped.add(acc)

    if not swapped:
        return spv_bytes, 0
    return struct.pack(f"<{len(words)}I", *words), len(swapped)


def _file_sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def analyze_and_convert_mod_shaders(
    install_root: Path,
    mod_id: str,
    romfs_dir: Path,
    rel_paths: list[str],
    translator: Path | None = None,
    validator: Path | None = None,
) -> dict:
    """Analyze mod binaries for embedded shaders and translate missing Switch 1/NVN shaders offline."""
    tool_t, tool_v = resolve_shader_tools(install_root, translator, validator)
    base_hashes = load_base_shader_hashes(install_root)

    mod_shader_root = install_root / "mods" / "game" / "shaders"
    per_mod_dir = mod_shader_root / "by-mod" / mod_id
    wismt_reports: list[dict] = []
    unique_blocks: dict[str, dict] = {}
    input_digests: dict[str, str] = {}

    for rel in sorted(rel_paths):
        if not rel.lower().endswith(".wismt"):
            continue
        fp = romfs_dir / Path(rel)
        if not fp.is_file():
            continue
        raw = fp.read_bytes()
        info = inspect_wismt_binary(raw)
        blocks = extract_hcps_shaders(raw)
        wismt_reports.append({"path": rel, **info, "extracted_blocks": len(blocks)})
        if blocks:
            input_digests[rel] = _file_sha256(fp)
            for b in blocks:
                if b["hash"] not in base_hashes and b["hash"] not in unique_blocks:
                    unique_blocks[b["hash"]] = b

    if not unique_blocks:
        if per_mod_dir.exists():
            shutil.rmtree(per_mod_dir, ignore_errors=True)
        return {
            "status": "native-compatible" if wismt_reports else "no-shaders",
            "needs_shader_translation": False,
            "wismt": wismt_reports,
            "total_unique_custom_shaders": 0,
            "translated_count": 0,
            "failed_count": 0,
            "hashes": [],
            "warnings": [],
        }

    t_sha = _file_sha256(tool_t) if tool_t else None
    v_sha = _file_sha256(tool_v) if tool_v else None
    fp_payload = json.dumps({
        "inputs": input_digests,
        "hashes": sorted(unique_blocks),
        "translator": t_sha,
        "validator": v_sha,
        "target": "vulkan1.3",
        "nvn1_zprepass_align": 1,
    }, sort_keys=True)
    fingerprint = hashlib.sha256(fp_payload.encode("utf-8")).hexdigest()

    receipt_path = per_mod_dir / "translation.json"
    if receipt_path.is_file() and (per_mod_dir / "results.tsv").is_file():
        try:
            prev = json.loads(receipt_path.read_text(encoding="utf-8"))
            if prev.get("fingerprint") == fingerprint and all(
                (per_mod_dir / f"{h}.spv").is_file() for h in prev.get("hashes", [])
            ):
                return prev["summary"]
        except (OSError, ValueError):
            pass

    if not tool_t or not tool_v:
        return {
            "status": "missing-translator",
            "needs_shader_translation": True,
            "wismt": wismt_reports,
            "total_unique_custom_shaders": len(unique_blocks),
            "translated_count": 0,
            "failed_count": len(unique_blocks),
            "hashes": [],
            "warnings": [
                "Switch 1 NVN1 shaders detected in mod, but spirv_harness.exe / spirv-val.exe could not be located."
            ],
        }

    mod_shader_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=mod_shader_root, prefix=f".conv-{mod_id}-") as work_s:
        work = Path(work_s)
        inp = work / "in"
        out = work / "out"
        inp.mkdir()
        out.mkdir()

        manifest_lines = [
            "id\tstage\tcode_off\tcode_size\tctrl_off\tctrl_size\tprogram_start\tprogram_bytes\tconst_off\tconst_size\tcode_sha1_16\tcode_file\tctrl_file\n"
        ]
        for h16 in sorted(unique_blocks):
            b = unique_blocks[h16]
            (inp / f"code_{h16}.bin").write_bytes(b["code"])
            (inp / f"ctrl_{h16}.bin").write_bytes(b["ctrl"])
            manifest_lines.append(
                f"mod_{mod_id}_{h16}\t{b['stage']}\t0x0\t0x{len(b['code']):x}\t0x0\t0x{len(b['ctrl']):x}"
                f"\t0x{b['pstart']:x}\t0x{b['psize']:x}\t0x{b['coff']:x}\t0x{b['csz']:x}"
                f"\t{h16}\tcode_{h16}.bin\tctrl_{h16}.bin\n"
            )
        (inp / "manifest.tsv").write_text("".join(manifest_lines), encoding="utf-8", newline="\n")

        jobs = str(min(6, max(2, os.cpu_count() or 4)))
        cmd = [str(tool_t), "--batch", str(inp), "--out", str(out), "--jobs", jobs, "--spirv-val", str(tool_v)]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        if res.returncode != 0 or not (out / "results.tsv").is_file():
            detail = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            raise RuntimeError(f"Offline shader translation failed for mod '{mod_id}': {detail[:400]}")

        lines = (out / "results.tsv").read_text(encoding="utf-8").splitlines()
        cols = lines[0].split("\t")
        st_idx = cols.index("status")
        err_idx = cols.index("error")
        good_rows: list[str] = []
        good_hashes: list[str] = []
        failed_details: list[str] = []

        staged = work / "staged"
        staged.mkdir()
        aligned_vs_count = 0
        align_warnings: list[str] = []
        for row in lines[1:]:
            if not row.strip():
                continue
            parts = row.split("\t")
            h16 = parts[0]
            status = parts[st_idx]
            spv = out / f"{h16}.spv"
            if status in ("ok", "ok-retry") and spv.is_file() and spv.stat().st_size > 0:
                dst = staged / f"{h16}.spv"
                blk = unique_blocks.get(h16)
                if blk and blk.get("cid") != 201 and blk.get("stage") == "vertex":
                    raw_spv = spv.read_bytes()
                    aligned_spv, swaps = align_nvn1_vs_glpos_fma_order(raw_spv)
                    if swaps > 0:
                        cand = work / f"{h16}.aligned.spv"
                        cand.write_bytes(aligned_spv)
                        val = subprocess.run(
                            [str(tool_v), "--target-env", "vulkan1.3", str(cand)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                        )
                        if val.returncode == 0:
                            shutil.copyfile(cand, dst)
                            aligned_vs_count += 1
                        else:
                            shutil.copyfile(spv, dst)
                            align_warnings.append(f"Skipped Z-prepass FMA alignment for {h16} (spirv-val failed)")
                    else:
                        shutil.copyfile(spv, dst)
                else:
                    shutil.copyfile(spv, dst)
                good_rows.append(row)
                good_hashes.append(h16)
            else:
                failed_details.append(f"{h16}:{parts[err_idx] if err_idx < len(parts) else status}")

        warnings = list(align_warnings)
        if failed_details:
            warnings.append(
                f"{len(failed_details)} shader(s) failed offline SPIR-V translation: {', '.join(failed_details[:5])}"
            )
        summary = {
            "status": "converted" if not failed_details else "partial",
            "needs_shader_translation": True,
            "wismt": wismt_reports,
            "total_unique_custom_shaders": len(unique_blocks),
            "translated_count": len(good_hashes),
            "aligned_vertex_shaders": aligned_vs_count,
            "failed_count": len(failed_details),
            "hashes": good_hashes,
            "warnings": warnings,
        }
        (staged / "results.tsv").write_text(
            lines[0] + "\n" + "".join(r + "\n" for r in good_rows), encoding="utf-8", newline="\n"
        )
        receipt = {"fingerprint": fingerprint, "hashes": good_hashes, "summary": summary}
        (staged / "translation.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

        per_mod_dir.parent.mkdir(parents=True, exist_ok=True)
        if per_mod_dir.exists():
            old = mod_shader_root / "by-mod" / f".old-{mod_id}"
            if old.exists():
                shutil.rmtree(old, ignore_errors=True)
            per_mod_dir.replace(old)
            shutil.rmtree(old, ignore_errors=True)
        staged.replace(per_mod_dir)
        return summary


def rebuild_active_mod_shader_cache(install_root: Path, enabled_mod_ids: list[str]) -> dict:
    """Merge enabled per-mod SPIR-V caches cleanly into mods/game/shaders/spirv without mutating base shaders."""
    mod_shader_root = install_root / "mods" / "game" / "shaders"
    by_mod = mod_shader_root / "by-mod"
    spirv_dir = mod_shader_root / "spirv"

    # Collect enabled rows highest-to-lowest priority (first writer wins)
    merged_rows: dict[str, tuple[str, Path]] = {}
    header = RESULTS_HEADER.rstrip("\n")
    for mod_id in enabled_mod_ids:
        mdir = by_mod / mod_id
        tsv = mdir / "results.tsv"
        if not tsv.is_file():
            continue
        lines = tsv.read_text(encoding="utf-8").splitlines()
        if not lines:
            continue
        header = lines[0]
        for row in lines[1:]:
            if not row.strip():
                continue
            h16 = row.split("\t", 1)[0]
            spv = mdir / f"{h16}.spv"
            if h16 and h16 not in merged_rows and spv.is_file():
                merged_rows[h16] = (row, spv)

    if not merged_rows:
        if spirv_dir.exists():
            shutil.rmtree(spirv_dir, ignore_errors=True)
        return {"active_shaders": 0, "dir": str(spirv_dir), "enabled": False}

    mod_shader_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=mod_shader_root, prefix=".merge-") as work_s:
        staged = Path(work_s) / "spirv"
        staged.mkdir()
        rows_out = [header + "\n"]
        for h16 in sorted(merged_rows):
            row, spv = merged_rows[h16]
            shutil.copyfile(spv, staged / f"{h16}.spv")
            rows_out.append(row + "\n")
        (staged / "results.tsv").write_text("".join(rows_out), encoding="utf-8", newline="\n")
        if spirv_dir.exists():
            old = mod_shader_root / ".spirv-old"
            if old.exists():
                shutil.rmtree(old, ignore_errors=True)
            spirv_dir.replace(old)
            shutil.rmtree(old, ignore_errors=True)
        staged.replace(spirv_dir)

    return {"active_shaders": len(merged_rows), "dir": str(spirv_dir), "enabled": True}
