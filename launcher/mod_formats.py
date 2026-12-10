"""Untrusted XC3 RomFS mod archive/folder inspection, normalization, and safety validation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import zlib
import zipfile

MAX_MOD_ENTRIES = 8192
MAX_SINGLE_FILE_BYTES = 512 << 20
MAX_TOTAL_EXTRACTED_BYTES = 2 << 30
MAX_ARCHIVE_FILE_BYTES = 2 << 30
MAX_PREVIEW_BYTES = 8 << 20

WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
INVALID_WIN_CHARS = set('<>:"|?*')
EXEFS_FILE_RE = re.compile(r"^(?:main(?:\.npdm)?|rtld|sdk|subsdk\d+)$", re.IGNORECASE)
EXE_PATCH_EXTS = {".ips", ".pchtxt", ".nso", ".nro", ".kip"}
ROMFS_KNOWN_ROOTS = {
    "chr", "menu", "bdat", "map", "effect", "eff", "sound", "movie",
    "monolib", "stream", "event", "btl", "fld", "sys", "ui", "shader", "tex",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
XC3_TID_PREFIXES = ("040074f01326", "010074f01326")
KNOWN_CONTROLLER_ARTWORK = {
    ("ps4buttons.7z", "ff61a27c2faf4e3355a2ec1b26914904f0f7f237224bc084af96bc0c9c777201"): "ps4",
    ("ps5buttons.7z", "5d9d40dd3401d468a93267e33da61554d527774bb425bd60722c22236fbd46fc"): "ps5",
    ("xc3_xbox_button_prompts.zip", "ef0609f41d1a34674134176d936c3545326c3c9a95d48bbd39d8745661c59ed3"): "xbox",
}


class ModValidationError(ValueError):
    """Raised cleanly for rejected untrusted mod archives, ExeFS payloads, or unsafe paths."""


def is_plain_path(path: Path) -> bool:
    """Return True if path exists and is neither a symlink nor a Windows reparse point."""
    try:
        st = path.lstat()
    except OSError:
        return False
    if path.is_symlink() or stat.S_ISLNK(st.st_mode):
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return (attrs & reparse) == 0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def is_controller_artwork_archive(path: Path) -> str | None:
    """Return controller profile if path matches one of the 3 known controller prompt archives."""
    if not path.is_file():
        return None
    name = path.name.lower()
    if not any(name == k[0] for k in KNOWN_CONTROLLER_ARTWORK):
        return None
    digest = sha256_file(path)
    return KNOWN_CONTROLLER_ARTWORK.get((name, digest))


def _check_safe_parts(parts: list[str], raw_display: str) -> None:
    if not parts:
        raise ModValidationError(f"Empty path inside mod source: {raw_display}")
    for i, part in enumerate(parts):
        if not part or part in (".", ".."):
            raise ModValidationError(f"Path traversal segment rejected: {raw_display}")
        if part.startswith("/") or part.startswith("\\") or ":" in part:
            raise ModValidationError(f"Absolute path or Alternate Data Stream rejected: {raw_display}")
        if any(ord(c) < 32 or c in INVALID_WIN_CHARS for c in part):
            raise ModValidationError(f"Illegal filename characters rejected: {raw_display}")
        if i == 0 and len(part) >= 2 and part[1] == ":":
            raise ModValidationError(f"Drive-rooted path rejected: {raw_display}")
        if part.endswith(" ") or part.endswith("."):
            raise ModValidationError(f"Trailing dot/space in filename rejected: {raw_display}")
        stem = part.split(".", 1)[0].upper()
        if stem in WINDOWS_RESERVED:
            raise ModValidationError(f"Reserved Windows device name rejected: {raw_display}")


def split_untrusted_path(raw: str) -> list[str]:
    if "\x00" in raw or raw.startswith("/") or raw.startswith("\\") or raw.startswith("\\\\"):
        raise ModValidationError(f"Unsafe absolute or null-byte path rejected: {raw!r}")
    norm = raw.replace("\\", "/")
    parts = [p for p in norm.split("/") if p != ""]
    _check_safe_parts(parts, raw)
    return parts


def _detect_exefs_member(parts_low: list[str], raw_display: str) -> None:
    if "exefs" in parts_low or "exefs_patches" in parts_low:
        raise ModValidationError(
            f"ExeFS / executable patches are not supported by Game Mods ({raw_display}). "
            "Only RomFS asset mods are allowed to preserve executable verification."
        )
    leaf = parts_low[-1]
    if EXEFS_FILE_RE.fullmatch(leaf) or any(leaf.endswith(ext) for ext in EXE_PATCH_EXTS):
        raise ModValidationError(
            f"Executable / NSO / IPS / pchtxt patch rejected ({raw_display}). "
            "Only RomFS asset mods are permitted."
        )


def resolve_romfs_mapping(raw_files: list[tuple[str, int]]) -> tuple[dict[str, str], str | None, str]:
    """Normalize arbitrary archive/folder file list to `{rel_romfs_path: original_raw_name}` plus preview & layout.

    Returns (romfs_map, preview_raw_name, layout_kind).
    Rejects traversal, duplicates (case-insensitive), ExeFS payloads, and empty mods.
    """
    if len(raw_files) > MAX_MOD_ENTRIES:
        raise ModValidationError(f"Mod exceeds entry limit ({len(raw_files)} > {MAX_MOD_ENTRIES}).")

    parsed: list[tuple[str, list[str], list[str], int]] = []
    total_size = 0
    for raw_name, sz in raw_files:
        if sz < 0 or sz > MAX_SINGLE_FILE_BYTES:
            raise ModValidationError(f"Mod member exceeds size safety limit: {raw_name} ({sz} bytes).")
        total_size += sz
        if total_size > MAX_TOTAL_EXTRACTED_BYTES:
            raise ModValidationError("Total extracted mod size exceeds the 2 GiB safety limit.")
        parts = split_untrusted_path(raw_name)
        parts_low = [p.lower() for p in parts]
        _detect_exefs_member(parts_low, raw_name)
        parsed.append((raw_name, parts, parts_low, sz))

    # Strip single common wrapper dir if every non-empty file shares parts[0] (and isn't already a structured root)
    prefix_strip = 0
    if parsed and all(len(p[1]) >= 2 for p in parsed):
        first = parsed[0][2][0]
        if (
            first not in ("romfs", "atmosphere", "contents", *ROMFS_KNOWN_ROOTS)
            and not re.fullmatch(r"[0-9a-f]{16}", first)
            and all(p[2][0] == first for p in parsed)
        ):
            prefix_strip = 1

    romfs_map: dict[str, str] = {}
    seen_lower: dict[str, str] = {}
    preview_cand: tuple[int, str] | None = None
    layout_kind = "direct-romfs"

    for raw_name, orig_parts, low_parts, sz in parsed:
        parts = orig_parts[prefix_strip:]
        low = low_parts[prefix_strip:]
        rel_parts: list[str] | None = None

        # Layout 1: .../atmosphere/contents/<tid>/romfs/... or .../contents/<tid>/romfs/...
        if len(low) >= 5 and low[0] == "atmosphere" and low[1] == "contents" and low[3] == "romfs":
            if not re.fullmatch(r"[0-9a-f]{16}", low[2]):
                raise ModValidationError(f"Invalid title ID folder in mod: {raw_name}")
            if not low[2].startswith(XC3_TID_PREFIXES):
                raise ModValidationError(f"Mod targets unsupported title ID {low[2]} (expected XC3 010074F01326... or 040074F01326...).")
            layout_kind = f"atmosphere/{low[2]}"
            rel_parts = parts[4:]
        elif len(low) >= 4 and low[0] == "contents" and low[2] == "romfs":
            if not re.fullmatch(r"[0-9a-f]{16}", low[1]) or not low[1].startswith(XC3_TID_PREFIXES):
                raise ModValidationError(f"Mod targets unsupported title ID {low[1]}.")
            layout_kind = f"contents/{low[1]}"
            rel_parts = parts[3:]
        elif len(low) >= 2 and low[0] == "romfs":
            layout_kind = "romfs"
            rel_parts = parts[1:]
        elif len(low) >= 2 and re.fullmatch(r"[0-9a-f]{16}", low[0]) and low[1] == "romfs":
            if not low[0].startswith(XC3_TID_PREFIXES):
                raise ModValidationError(f"Mod targets unsupported title ID {low[0]}.")
            layout_kind = low[0]
            rel_parts = parts[2:]
        elif low[0] in ROMFS_KNOWN_ROOTS:
            rel_parts = parts
        elif len(low) == 1 and Path(low[0]).suffix.lower() in IMAGE_EXTS:
            # Top-level screenshot / preview image outside romfs
            if 0 < sz <= MAX_PREVIEW_BYTES:
                score = 0 if "preview" in low[0] else 1 if "screenshot" in low[0] else 2
                if preview_cand is None or score < preview_cand[0]:
                    preview_cand = (score, raw_name)
            continue
        else:
            # Skip harmless readme / metadata text files outside romfs; warn or treat image as preview
            ext = Path(low[-1]).suffix.lower()
            if ext in IMAGE_EXTS and 0 < sz <= MAX_PREVIEW_BYTES:
                score = 1 if "preview" in low[-1] or "screenshot" in low[-1] else 3
                if preview_cand is None or score < preview_cand[0]:
                    preview_cand = (score, raw_name)
                continue
            if ext in {".txt", ".md", ".url"} or low[-1] in {"readme", "license", "credits"}:
                continue
            # Also check nested 'romfs' in deeper wrapper directory (e.g., pack/variant/romfs/chr/...)
            if "romfs" in low[:-1]:
                r_idx = low.index("romfs")
                layout_kind = "nested-romfs"
                rel_parts = parts[r_idx + 1:]
            else:
                raise ModValidationError(
                    f"Unrecognized file layout outside romfs/: {raw_name}. "
                    "Place game assets under romfs/ (e.g. romfs/chr/ch/...)."
                )

        if not rel_parts:
            continue
        rel_norm = "/".join(rel_parts)
        key = rel_norm.lower()
        if key in seen_lower:
            raise ModValidationError(
                f"Duplicate case-insensitive resource path in mod: {rel_norm} vs {seen_lower[key]}"
            )
        seen_lower[key] = raw_name
        romfs_map[rel_norm] = raw_name

    if not romfs_map:
        raise ModValidationError("No usable RomFS game asset files were found in the selected source.")

    return romfs_map, (preview_cand[1] if preview_cand else None), layout_kind


def classify_resource_category(rel_paths: list[str]) -> str:
    low = [p.lower() for p in rel_paths]
    if any(p.startswith("chr/") or p.endswith((".wimdo", ".wismt", ".chr")) for p in low):
        return "Character"
    if any(p.startswith("menu/") or p.endswith(".wilay") for p in low):
        return "UI"
    if any(p.startswith("sound/") or p.endswith((".pck", ".wem", ".dsp")) for p in low):
        return "Audio"
    if any(p.startswith("bdat/") or p.endswith(".bdat") for p in low):
        return "Gameplay"
    if any(p.startswith("effect/") or p.startswith("monolib/") for p in low):
        return "Visuals"
    return "General"


def _decomp_xbc1(blob: bytes) -> bytes | None:
    if len(blob) < 0x30 or blob[:4] != b"xbc1":
        return None
    ver, dec_sz, comp_sz = struct.unpack_from("<III", blob, 4)
    if 0x30 + comp_sz > len(blob) or dec_sz > 256 << 20:
        return None
    payload = blob[0x30 : 0x30 + comp_sz]
    if ver == 1:
        return zlib.decompress(payload)
    if ver == 3:
        import zstandard as zstd
        return zstd.ZstdDecompressor().decompress(payload, max_output_size=dec_sz + 65536)
    return None


def inspect_wismt_binary(data: bytes) -> dict:
    """Inspect .wismt DRSM container revision and embedded NVN shader formats (NVN1 vs NVN2)."""
    info = {
        "drsm_rev": None,
        "xbc1_chunks": 0,
        "shader_format": "none",
        "shader_blocks": 0,
        "nvn1_shaders": 0,
        "nvn2_shaders": 0,
        "mibl_count": 0,
    }
    if len(data) < 0x5c or data[:4] != b"DRSM":
        return info
    rev = struct.unpack_from("<I", data, 0x14)[0]
    info["drsm_rev"] = f"0x{rev:02x}"
    # Count xbc1 chunks & decompress ST[0] (chunk 0) to inspect embedded HCPS/SPCH shaders
    pos = 0
    xlocs: list[tuple[int, int]] = []
    while True:
        i = data.find(b"xbc1", pos)
        if i < 0:
            break
        if i + 0x30 <= len(data):
            ver, dec_sz, comp_sz = struct.unpack_from("<III", data, i + 4)
            if ver in (1, 3) and comp_sz > 0 and i + 0x30 + comp_sz <= len(data):
                xlocs.append((i, 0x30 + comp_sz))
        pos = i + 4
    info["xbc1_chunks"] = len(xlocs)
    if xlocs:
        try:
            st0 = _decomp_xbc1(data[xlocs[0][0] : xlocs[0][0] + xlocs[0][1]])
        except Exception:
            st0 = None
        if st0:
            hcps = st0.find(b"HCPS")
            if hcps >= 0 and hcps + 0x30 <= len(st0):
                sp = st0[hcps:]
                p = 0
                while True:
                    j = sp.find(b"\x34\x12\x76\x98", p)
                    if j < 0:
                        break
                    if j + 8 <= len(sp):
                        cid = struct.unpack_from("<I", sp, j + 4)[0]
                        info["shader_blocks"] += 1
                        if cid == 201:
                            info["nvn2_shaders"] += 1
                        elif cid == 1:
                            info["nvn1_shaders"] += 1
                    p = j + 4
                if info["nvn1_shaders"] > 0 and info["nvn2_shaders"] == 0:
                    info["shader_format"] = "switch1-nvn1"
                elif info["nvn2_shaders"] > 0 and info["nvn1_shaders"] == 0:
                    info["shader_format"] = "switch2-nvn2"
                elif info["shader_blocks"] > 0:
                    info["shader_format"] = "mixed"
    if len(xlocs) > 1:
        try:
            st1 = _decomp_xbc1(data[xlocs[1][0] : xlocs[1][0] + xlocs[1][1]])
            if st1:
                info["mibl_count"] = st1.count(b"LBIM")
        except Exception:
            pass
    return info


def extract_source_safely(source: Path, dest_dir: Path, romfs_map: dict[str, str], preview_raw: str | None) -> tuple[dict[str, Path], Path | None]:
    """Materialize validated RomFS files and optional preview image into dest_dir safely (no symlinks/reparse points)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    romfs_out = dest_dir / "romfs"
    romfs_out.mkdir(parents=True, exist_ok=True)
    staged: dict[str, Path] = {}
    preview_out: Path | None = None

    if source.is_dir():
        if not is_plain_path(source):
            raise ModValidationError("Selected mod folder is a symbolic link or Windows reparse point.")
        for rel_norm, raw_rel in romfs_map.items():
            src_file = (source / Path(raw_rel))
            if not src_file.is_file() or not is_plain_path(src_file):
                raise ModValidationError(f"Unsafe or missing file in mod folder: {raw_rel}")
            target = romfs_out / Path(rel_norm)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_file, target)
            staged[rel_norm] = target
        if preview_raw:
            psrc = source / Path(preview_raw)
            if psrc.is_file() and is_plain_path(psrc) and psrc.stat().st_size <= MAX_PREVIEW_BYTES:
                preview_out = dest_dir / ("preview" + psrc.suffix.lower())
                shutil.copyfile(psrc, preview_out)
        return staged, preview_out

    ext = source.suffix.lower()
    if ext == ".zip":
        with zipfile.ZipFile(source, "r") as zf:
            # Lookup map
            by_name = {zi.filename: zi for zi in zf.infolist() if not zi.is_dir()}
            total_written = 0
            for rel_norm, raw_name in romfs_map.items():
                zi = by_name[raw_name]
                # Reject Unix symlink mode (0120000 << 16)
                if ((zi.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ModValidationError(f"Symbolic link inside ZIP archive rejected: {raw_name}")
                target = romfs_out / Path(rel_norm)
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with zf.open(zi, "r") as src_s, target.open("wb") as dst_s:
                    while chunk := src_s.read(1 << 20):
                        written += len(chunk)
                        total_written += len(chunk)
                        if written > MAX_SINGLE_FILE_BYTES or total_written > MAX_TOTAL_EXTRACTED_BYTES:
                            raise ModValidationError(f"Extracted size exceeded budget while unpacking {raw_name}")
                        dst_s.write(chunk)
                staged[rel_norm] = target
            if preview_raw and preview_raw in by_name:
                zi = by_name[preview_raw]
                pext = Path(preview_raw).suffix.lower()
                if pext in IMAGE_EXTS and zi.file_size <= MAX_PREVIEW_BYTES:
                    preview_out = dest_dir / ("preview" + pext)
                    with zf.open(zi, "r") as src_s, preview_out.open("wb") as dst_s:
                        data = src_s.read(MAX_PREVIEW_BYTES + 1)
                        if len(data) <= MAX_PREVIEW_BYTES:
                            dst_s.write(data)
                        else:
                            preview_out.unlink(missing_ok=True)
                            preview_out = None
        return staged, preview_out

    # .7z / .tar / bsdtar-supported archives on Windows via tar.exe
    tar_exe = shutil.which("tar.exe") or "tar.exe"
    for rel_norm, raw_name in romfs_map.items():
        target = romfs_out / Path(rel_norm)
        target.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run([tar_exe, "-xOf", str(source), raw_name], capture_output=True)
        if res.returncode != 0:
            raise ModValidationError(f"Failed to extract archive member {raw_name} (exit {res.returncode}).")
        if len(res.stdout) > MAX_SINGLE_FILE_BYTES:
            raise ModValidationError(f"Member exceeds file size budget: {raw_name}")
        target.write_bytes(res.stdout)
        staged[rel_norm] = target
    if preview_raw:
        pext = Path(preview_raw).suffix.lower()
        res = subprocess.run([tar_exe, "-xOf", str(source), preview_raw], capture_output=True)
        if res.returncode == 0 and 0 < len(res.stdout) <= MAX_PREVIEW_BYTES and pext in IMAGE_EXTS:
            preview_out = dest_dir / ("preview" + pext)
            preview_out.write_bytes(res.stdout)
    return staged, preview_out


def scan_source_entries(source: Path) -> list[tuple[str, int]]:
    """Inspect an untrusted folder or archive without writing game assets to disk."""
    if not source.exists() or not is_plain_path(source):
        raise ModValidationError(f"Mod source does not exist or is a reparse point: {source.name}")
    if source.is_dir():
        out: list[tuple[str, int]] = []
        for root_dir, dirs, files in os.walk(source, followlinks=False):
            rpath = Path(root_dir)
            if not is_plain_path(rpath):
                raise ModValidationError(f"Symbolic link / junction directory rejected: {rpath}")
            for d in list(dirs):
                if not is_plain_path(rpath / d):
                    raise ModValidationError(f"Symbolic link / junction directory rejected: {rpath / d}")
            for f in files:
                fp = rpath / f
                if not is_plain_path(fp):
                    raise ModValidationError(f"Symbolic link file rejected: {fp}")
                rel = fp.relative_to(source).as_posix()
                out.append((rel, fp.stat().st_size))
        return out

    if source.stat().st_size > MAX_ARCHIVE_FILE_BYTES:
        raise ModValidationError("Archive exceeds maximum supported size (2 GiB).")

    ext = source.suffix.lower()
    if ext == ".zip":
        try:
            with zipfile.ZipFile(source, "r") as zf:
                out = []
                for zi in zf.infolist():
                    if zi.is_dir():
                        continue
                    if ((zi.external_attr >> 16) & 0o170000) == 0o120000:
                        raise ModValidationError(f"Symbolic link inside ZIP archive rejected: {zi.filename}")
                    out.append((zi.filename, zi.file_size))
                return out
        except zipfile.BadZipFile as exc:
            raise ModValidationError(f"Corrupt or unreadable ZIP archive: {exc}") from exc

    if ext in (".7z", ".tar", ".gz", ".xz"):
        tar_exe = shutil.which("tar.exe")
        if not tar_exe:
            raise ModValidationError(f"tar.exe is required to inspect {ext} archives.")
        res = subprocess.run([tar_exe, "-tvf", str(source)], capture_output=True)
        if res.returncode != 0:
            raise ModValidationError(f"Failed to list archive {source.name} (exit {res.returncode}).")
        try:
            text = res.stdout.decode("utf-8")
        except UnicodeDecodeError:
            text = res.stdout.decode("mbcs", errors="replace")
        out = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            # bsdtar -tvf format: perms links owner group size month day time_or_year name
            parts = line.split(None, 8)
            if len(parts) < 9:
                continue
            perms, size_s, name = parts[0], parts[4], parts[8]
            if perms.startswith("l"):
                raise ModValidationError(f"Symbolic link inside archive rejected: {name}")
            if perms.startswith("d") or name.endswith("/"):
                continue
            out.append((name, int(size_s) if size_s.isdigit() else 0))
        return out

    raise ModValidationError(f"Unsupported mod format ({ext}). Select a .zip, .7z archive, or extracted mod folder.")
