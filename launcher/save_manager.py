"""Universal Xenoblade Chronicles 3 save inspection, account mapping, and transactional migration."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile
from uuid import uuid4
import zipfile


DEFAULT_RUNTIME_UID = "0100000000000000726573757472786e"  # uid[0]=1, uid[1]="nxrtuser"
DEFAULT_PROGRAM_ID = 0x040074F013262001
DEFAULT_OWNER_ID = 0x010074F013262000
DEFAULT_SAVE_SIZE = 20 * 1024 * 1024
DEFAULT_SAVE_JOURNAL = 10 * 1024 * 1024

GAME_SAVE_MAGIC = 0xB368FA6A
SYSTEM_SAVE_MAGIC = 0xE6AB6074
THUMBNAIL_BYTES = 172800  # 320x180 RGB24/RGBA (0x2a300)

SUPPORTED_GAME_VERSIONS: dict[int, tuple[str, tuple[int, ...]]] = {
    4: ("Switch 1 v1.0–v1.1 (Save v4)", (0x192000,)),
    6: ("Switch 1 v1.2.x (Save v6)", (0x1BE000,)),
    9: ("Switch 1 v1.3.0–v2.x / DLC Wave 3 (Save v9)", (0x1C7000,)),
    10: ("Switch 1 v2.2.0 / Future Redeemed (Save v10)", (0x1C7000,)),
    11: ("Switch 2 Edition v3.0.0 Native (Save v11)", (0x1C7000, 0x1C8000)),
}

GAME_SAVE_RE = re.compile(r"^bf3game(\d{2})([a-z])?\.(sav|tmb)$", re.IGNORECASE)
SYSTEM_SAVE_RE = re.compile(r"^bf3system(\d{2})\.sav$", re.IGNORECASE)
UID_HEX_RE = re.compile(r"^[0-9a-f]{32}$", re.IGNORECASE)
META_FILE_RE = re.compile(r"^([0-9a-f]{32})\.meta$", re.IGNORECASE)

MAX_ARCHIVE_BYTES = 128 << 20
MAX_EXTRACTED_BYTES = 96 << 20
MAX_ARCHIVE_ENTRIES = 512
MAX_SINGLE_SAVE_BYTES = 16 << 20

WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
FORBIDDEN_EXECUTABLE_EXTS = {
    ".exe", ".dll", ".sys", ".bat", ".cmd", ".ps1", ".vbs", ".js",
    ".msi", ".com", ".scr", ".nso", ".nro", ".kip", ".ips", ".pchtxt",
}
SAFE_TAR_CANDIDATES = (
    Path(r"C:\Windows\System32\tar.exe"),
    Path("tar.exe"),
)
SEVEN_ZIP_CANDIDATES = (
    Path(r"C:\Program Files\7-Zip\7z.exe"),
    Path(r"C:\Program Files (x86)\7-Zip\7z.exe"),
)
UNRAR_CANDIDATES = (
    Path(r"C:\Program Files\WinRAR\UnRAR.exe"),
    Path(r"C:\Program Files (x86)\WinRAR\UnRAR.exe"),
)


class SaveValidationError(ValueError):
    """Raised when an untrusted save source, archive, or binary fails validation."""


def plain(path: Path) -> bool:
    """Return True if path exists and is neither a symlink nor a Windows reparse point."""
    try:
        st = path.stat(follow_symlinks=False)
    except OSError:
        return False
    if path.is_symlink():
        return False
    return not (getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def split_untrusted_path(raw: str) -> list[str]:
    """Validate and split a relative archive/tree path, rejecting traversal, ADS, drives, and DOS names."""
    if not raw or any(ord(ch) < 0x20 for ch in raw):
        raise SaveValidationError(f"Unsafe control characters in save path: {raw!r}")
    norm = raw.replace("\\", "/")
    if norm.startswith("/") or norm.startswith("//"):
        raise SaveValidationError(f"Absolute or UNC path is not permitted: {raw!r}")
    if re.match(r"^[A-Za-z]:", norm) or ":" in norm:
        raise SaveValidationError(f"Drive or Alternate Data Stream syntax not permitted: {raw!r}")
    parts = [p for p in norm.split("/") if p != ""]
    if not parts:
        raise SaveValidationError("Empty save path entry.")
    for part in parts:
        if part in (".", ".."):
            raise SaveValidationError(f"Path traversal component rejected: {raw!r}")
        if part.endswith(" ") or part.endswith("."):
            raise SaveValidationError(f"Trailing dot or space rejected: {raw!r}")
        if any(ch in '<>:"|?*' for ch in part):
            raise SaveValidationError(f"Forbidden Windows character in path: {raw!r}")
        stem = part.split(".", 1)[0].upper()
        if stem in WINDOWS_RESERVED_NAMES:
            raise SaveValidationError(f"Reserved Windows device name rejected: {raw!r}")
    return parts


def is_recognized_save_filename(name: str) -> bool:
    return bool(GAME_SAVE_RE.fullmatch(name) or SYSTEM_SAVE_RE.fullmatch(name))


def slot_label_for(filename: str) -> str:
    low = filename.lower()
    if low == "bf3system00.sav":
        return "System Settings & Global Data"
    m = GAME_SAVE_RE.fullmatch(low)
    if not m:
        return filename
    slot_num, suffix, ext = m.group(1), m.group(2) or "", m.group(3)
    if ext == "tmb":
        return f"Thumbnail ({low})"
    if slot_num == "00" and suffix == "a":
        return "Auto-Save Slot"
    if slot_num == "01" and not suffix:
        return "Quick Save / Slot 1"
    return f"Manual Save Slot {int(slot_num)}{suffix.upper()}"


def parse_ini_account_uid(install_root: Path) -> str:
    """Resolve active NXRT account UID from nxrt.ini [account] uid or default."""
    ini = install_root / "nxrt.ini"
    if ini.is_file() and plain(ini):
        section = ""
        for raw_line in ini.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith((";", "#")):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
                continue
            if section == "account" and "=" in line:
                k, v = line.split("=", 1)
                if k.strip().lower() == "uid":
                    candidate = v.strip().lower()
                    if UID_HEX_RE.fullmatch(candidate):
                        return candidate
    return DEFAULT_RUNTIME_UID


def _uid_hex_to_hi_lo(uid_hex: str) -> tuple[int, int]:
    uid_norm = uid_hex.lower()
    if not UID_HEX_RE.fullmatch(uid_norm):
        raise SaveValidationError(f"Invalid 32-hex account identifier: {uid_hex!r}")
    raw = bytes.fromhex(uid_norm)
    return struct.unpack("<QQ", raw)


def build_nxrt_meta_bytes(uid_hex: str) -> bytes:
    """Construct an NXRT account .meta descriptor matching services/fs.cpp format."""
    uid_norm = uid_hex.lower()
    if not UID_HEX_RE.fullmatch(uid_norm):
        raise SaveValidationError(f"Invalid target account UID: {uid_hex!r}")
    uid_bytes = bytes.fromhex(uid_norm)
    attr = bytearray(0x40)
    struct.pack_into("<Q", attr, 0x00, DEFAULT_PROGRAM_ID)
    attr[0x08:0x18] = uid_bytes
    attr[0x20] = 1  # SaveDataType::Account
    text = (
        f"size={DEFAULT_SAVE_SIZE}\n"
        f"journal={DEFAULT_SAVE_JOURNAL}\n"
        f"owner={DEFAULT_OWNER_ID:x}\n"
        f"attr={attr.hex()}\n"
    )
    return text.encode("utf-8")


def resolve_runtime_accounts(install_root: Path) -> dict:
    """Return active runtime UID and all account save directories found in <install>/save/account."""
    active_uid = parse_ini_account_uid(install_root)
    live_save = install_root / "save"
    acc_dir = live_save / "account"
    accounts: list[dict] = []
    seen_uids: set[str] = set()

    if acc_dir.is_dir() and plain(acc_dir):
        for child in sorted(acc_dir.iterdir()):
            if child.is_dir() and UID_HEX_RE.fullmatch(child.name) and plain(child):
                uid = child.name.lower()
                seen_uids.add(uid)
                meta_path = acc_dir / f"{child.name}.meta"
                saves = [
                    p for p in sorted(child.iterdir())
                    if p.is_file() and plain(p) and is_recognized_save_filename(p.name)
                ]
                accounts.append({
                    "uid": uid,
                    "is_active": uid == active_uid,
                    "has_meta": meta_path.is_file() and plain(meta_path),
                    "slot_count": sum(1 for p in saves if p.suffix.lower() == ".sav"),
                    "file_count": len(saves),
                    "exists": True,
                })

    if active_uid not in seen_uids:
        meta_path = acc_dir / f"{active_uid}.meta"
        accounts.insert(0, {
            "uid": active_uid,
            "is_active": True,
            "has_meta": meta_path.is_file() and plain(meta_path),
            "slot_count": 0,
            "file_count": 0,
            "exists": False,
        })
    else:
        accounts.sort(key=lambda item: (not item["is_active"], -item["slot_count"], item["uid"]))

    return {
        "active_uid": active_uid,
        "is_default_uid": active_uid == DEFAULT_RUNTIME_UID,
        "accounts": accounts,
    }


def inspect_save_binary(filename: str, data: bytes, *, strict: bool = True) -> dict:
    """Validate and inspect save file format, binary magic, and migration compatibility."""
    size = len(data)
    low = filename.lower()
    if size > MAX_SINGLE_SAVE_BYTES:
        raise SaveValidationError(f"Save file exceeds safety limit ({size} bytes): {filename}")
    if data[:2] == b"MZ" or data[:4] == b"\x7fELF":
        raise SaveValidationError(f"Executable payload disguised as save file rejected: {filename}")
    if size == 0:
        raise SaveValidationError(f"Corrupted empty save file (0 bytes): {filename}")

    m_game = GAME_SAVE_RE.fullmatch(low)
    if m_game and m_game.group(3) == "tmb":
        if strict and size != THUMBNAIL_BYTES:
            raise SaveValidationError(
                f"Invalid thumbnail size for {filename}: {size} bytes (expected {THUMBNAIL_BYTES})."
            )
        return {
            "kind": "thumbnail",
            "filename": low,
            "size": size,
            "version": None,
            "format_label": "XC3 Slot Thumbnail (320x180)",
            "migration": "identical",
        }

    if m_game and m_game.group(3) == "sav":
        if not strict and size < 16:
            return {
                "kind": "game",
                "filename": low,
                "size": size,
                "version": None,
                "format_label": "Synthetic test save stub",
                "migration": "stub",
            }
        if size < 0x80:
            raise SaveValidationError(f"Truncated XC3 game save ({size} bytes): {filename}")
        magic, version = struct.unpack_from("<II", data, 0)
        if magic != GAME_SAVE_MAGIC:
            raise SaveValidationError(
                f"Corrupted or unsupported XC3 save header in {filename}: "
                f"magic 0x{magic:08x} (expected 0x{GAME_SAVE_MAGIC:08x})."
            )
        if version not in SUPPORTED_GAME_VERSIONS:
            if not (1 <= version <= 20):
                raise SaveValidationError(f"Invalid XC3 save format version {version} in {filename}.")
            label = f"Unknown XC3 Save v{version}"
            migration = "unverified_version"
        else:
            label, expected_sizes = SUPPORTED_GAME_VERSIONS[version]
            min_expected = min(expected_sizes)
            if strict and size < min_expected:
                raise SaveValidationError(
                    f"Truncated Save v{version} file {filename}: {size} bytes (minimum expected {min_expected})."
                )
            migration = "native_current" if version == 11 else "native_v3_0_0_migrates"
        if not any(data[8:min(size, 0x200)]):
            raise SaveValidationError(f"Save payload after header is blank/corrupted: {filename}")
        return {
            "kind": "game",
            "filename": low,
            "size": size,
            "version": version,
            "format_label": label,
            "migration": migration,
        }

    if SYSTEM_SAVE_RE.fullmatch(low):
        if not strict and size < 16:
            return {
                "kind": "system",
                "filename": low,
                "size": size,
                "version": None,
                "format_label": "Synthetic test system save",
                "migration": "stub",
            }
        if size < 0x40:
            raise SaveValidationError(f"Truncated XC3 system save ({size} bytes): {filename}")
        magic, version, subver = struct.unpack_from("<III", data, 0)
        if magic != SYSTEM_SAVE_MAGIC:
            raise SaveValidationError(
                f"Corrupted or unsupported XC3 system save header in {filename}: "
                f"magic 0x{magic:08x} (expected 0x{SYSTEM_SAVE_MAGIC:08x})."
            )
        return {
            "kind": "system",
            "filename": low,
            "size": size,
            "version": version,
            "subversion": subver,
            "format_label": f"XC3 System Save (v{version}.{subver})",
            "migration": "identical",
        }

    raise SaveValidationError(f"Unrecognized save filename: {filename}")


def _find_tar_exe() -> Path | None:
    for cand in SAFE_TAR_CANDIDATES:
        if cand.is_absolute():
            if cand.is_file():
                return cand
        else:
            found = shutil.which(str(cand))
            if found:
                return Path(found)
    return None


def _find_fallback_extractor(ext: str) -> tuple[str, Path] | None:
    for cand in SEVEN_ZIP_CANDIDATES:
        if cand.is_file():
            return ("7z", cand)
    if ext == ".rar":
        for cand in UNRAR_CANDIDATES:
            if cand.is_file():
                return ("unrar", cand)
    return None


def _safe_extract_zip(archive: Path, out_dir: Path) -> None:
    if archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise SaveValidationError(f"Save archive exceeds safety size limit ({MAX_ARCHIVE_BYTES} bytes).")
    try:
        zf_ctx = zipfile.ZipFile(archive, "r")
    except zipfile.BadZipFile as exc:
        raise SaveValidationError(f"Corrupted ZIP save archive: {archive.name}") from exc

    total_bytes = 0
    seen_lower: set[str] = set()
    with zf_ctx as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise SaveValidationError(f"Archive entry count ({len(infos)}) exceeds save limit ({MAX_ARCHIVE_ENTRIES}).")
        for zi in infos:
            is_dir = zi.is_dir()
            if (zi.external_attr >> 16) & 0o170000 == 0o120000:
                raise SaveValidationError(f"Symbolic link rejected inside save archive: {zi.filename}")
            if is_dir:
                split_untrusted_path(zi.filename.rstrip("/\\"))
                continue
            parts = split_untrusted_path(zi.filename)
            ext = Path(parts[-1]).suffix.lower()
            if ext in FORBIDDEN_EXECUTABLE_EXTS:
                raise SaveValidationError(f"Executable payload rejected inside save archive: {zi.filename}")
            key = "/".join(parts).lower()
            if key in seen_lower:
                raise SaveValidationError(f"Duplicate case-insensitive archive path: {zi.filename}")
            seen_lower.add(key)
            if zi.file_size > MAX_SINGLE_SAVE_BYTES:
                raise SaveValidationError(f"Archive member exceeds size safety limit: {zi.filename}")
            total_bytes += zi.file_size
            if total_bytes > MAX_EXTRACTED_BYTES:
                raise SaveValidationError("Archive extracted size exceeds save budget.")

        running_total = 0
        for zi in infos:
            if zi.is_dir():
                continue
            parts = split_untrusted_path(zi.filename)
            target = out_dir.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with zf.open(zi, "r") as src, target.open("wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    running_total += len(chunk)
                    if written > MAX_SINGLE_SAVE_BYTES or running_total > MAX_EXTRACTED_BYTES:
                        raise SaveValidationError(f"Compressed stream exceeded safety budget: {zi.filename}")
                    dst.write(chunk)


def _safe_extract_tar_or_rar(archive: Path, out_dir: Path) -> None:
    if archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise SaveValidationError(f"Save archive exceeds safety size limit ({MAX_ARCHIVE_BYTES} bytes).")
    tar_exe = _find_tar_exe()
    ext = archive.suffix.lower()
    if tar_exe is not None:
        lst = subprocess.run(
            [str(tar_exe), "-tvf", str(archive)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if lst.returncode == 0:
            lines = [ln for ln in lst.stdout.splitlines() if ln.strip()]
            if len(lines) > MAX_ARCHIVE_ENTRIES:
                raise SaveValidationError("Archive exceeds maximum safe entry count.")
            total_bytes = 0
            for ln in lines:
                toks = ln.split(None, 8)
                if len(toks) < 9:
                    continue
                perms = toks[0]
                if perms.startswith(("l", "h", "c", "b", "p")):
                    raise SaveValidationError(f"Link or special file entry rejected in save archive: {ln}")
                try:
                    sz = int(toks[4])
                except ValueError:
                    sz = 0
                raw_name = toks[8]
                if perms.startswith("d") and not is_recognized_save_filename(Path(raw_name.rstrip("/")).name):
                    if raw_name.strip("/"):
                        split_untrusted_path(raw_name.rstrip("/\\"))
                    continue
                parts = split_untrusted_path(raw_name)
                if Path(parts[-1]).suffix.lower() in FORBIDDEN_EXECUTABLE_EXTS:
                    raise SaveValidationError(f"Executable payload rejected inside save archive: {raw_name}")
                if sz > MAX_SINGLE_SAVE_BYTES:
                    raise SaveValidationError(f"Archive member exceeds size safety limit: {raw_name}")
                total_bytes += sz
                if total_bytes > MAX_EXTRACTED_BYTES:
                    raise SaveValidationError("Archive extracted size exceeds save budget.")
            ext_run = subprocess.run(
                [str(tar_exe), "-xf", str(archive), "-C", str(out_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if ext_run.returncode != 0:
                raise SaveValidationError(f"Failed to extract {archive.name}: {ext_run.stderr.strip() or ext_run.stdout.strip()}")
            _verify_extracted_tree(out_dir)
            return

    fallback = _find_fallback_extractor(ext)
    if fallback is None:
        raise SaveValidationError(
            f"Cannot safely extract {archive.name} on this system: archive tool missing. "
            "Extract the save folder manually or repackage as .zip and re-import."
        )
    tool_kind, tool_path = fallback
    if tool_kind == "7z":
        probe = subprocess.run([str(tool_path), "l", "-slt", str(archive)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if probe.returncode != 0:
            raise SaveValidationError(f"Corrupted archive {archive.name}.")
        cur_path, cur_size, is_link = "", 0, False
        entries = 0
        total = 0
        for raw_line in probe.stdout.splitlines() + [""]:
            line = raw_line.strip()
            if not line:
                if cur_path:
                    entries += 1
                    if entries > MAX_ARCHIVE_ENTRIES:
                        raise SaveValidationError("Archive exceeds maximum safe entry count.")
                    if is_link:
                        raise SaveValidationError(f"Symbolic link rejected in archive: {cur_path}")
                    parts = split_untrusted_path(cur_path)
                    if Path(parts[-1]).suffix.lower() in FORBIDDEN_EXECUTABLE_EXTS:
                        raise SaveValidationError(f"Executable payload rejected in archive: {cur_path}")
                    total += cur_size
                    if cur_size > MAX_SINGLE_SAVE_BYTES or total > MAX_EXTRACTED_BYTES:
                        raise SaveValidationError("Archive size exceeds save safety limit.")
                cur_path, cur_size, is_link = "", 0, False
            elif line.startswith("Path = "):
                cur_path = line[7:]
            elif line.startswith("Size = "):
                cur_size = int(line[7:] or "0")
            elif line.startswith("Symbolic Link = ") and line[16:]:
                is_link = True
        ex = subprocess.run([str(tool_path), "x", "-y", f"-o{out_dir}", str(archive)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if ex.returncode != 0:
            raise SaveValidationError(f"Failed to extract {archive.name}: {ex.stderr.strip()}")
        _verify_extracted_tree(out_dir)
        return

    raise SaveValidationError(f"Unsupported archive extraction tool for {archive.name}; extract folder manually.")


def _verify_extracted_tree(root: Path) -> None:
    total = 0
    count = 0
    for cur, dirs, files in os.walk(root, followlinks=False):
        cp = Path(cur)
        if not plain(cp):
            raise SaveValidationError(f"Symbolic link or reparse point rejected in save tree: {cp.name}")
        for d in list(dirs):
            dp = cp / d
            if not plain(dp):
                raise SaveValidationError(f"Symbolic link directory rejected in save tree: {d}")
        for fn in files:
            count += 1
            fp = cp / fn
            if not plain(fp):
                raise SaveValidationError(f"Symbolic link file rejected in save tree: {fn}")
            if fp.suffix.lower() in FORBIDDEN_EXECUTABLE_EXTS:
                raise SaveValidationError(f"Executable payload rejected in save tree: {fn}")
            sz = fp.stat().st_size
            total += sz
            if count > MAX_ARCHIVE_ENTRIES or sz > MAX_SINGLE_SAVE_BYTES or total > MAX_EXTRACTED_BYTES:
                raise SaveValidationError("Extracted save tree exceeds safety limits.")


def _materialize_source(source: Path, temp_work: Path) -> tuple[Path, str]:
    """Return (scanned_directory, source_kind) safely validating folders and archives."""
    if not plain(source):
        raise SaveValidationError("Selected save source cannot be a symlink or Windows reparse point.")
    if source.is_dir():
        return source, "folder"
    if not source.is_file():
        raise SaveValidationError(f"Selected save source does not exist: {source.name}")
    ext = source.suffix.lower()
    if ext == ".zip":
        _safe_extract_zip(source, temp_work)
        return temp_work, "zip"
    if ext in (".rar", ".7z"):
        _safe_extract_tar_or_rar(source, temp_work)
        return temp_work, ext.lstrip(".")
    raise SaveValidationError("Unsupported save source format. Choose a save folder, .zip, .rar, or .7z archive.")


def _scan_dir_for_save_roots(scan_dir: Path, *, strict: bool, ignore_non_save: bool) -> list[dict]:
    """Discover all distinct folders containing XC3 save slots under scan_dir."""
    by_parent: dict[Path, dict[str, Path]] = {}
    meta_by_uid_parent: dict[tuple[Path, str], Path] = {}
    all_uids_seen: set[str] = set()

    for cur, dirs, files in os.walk(scan_dir, followlinks=False):
        cp = Path(cur)
        if not plain(cp):
            raise SaveValidationError(f"Unsafe reparse point in save source: {cp.name}")
        # Skip transient runtime work/journal/backup dirs when scanning an existing tree
        dirs[:] = [
            d for d in sorted(dirs)
            if ".work." not in d
            and ".journal." not in d
            and not d.startswith((".ouroboros", ".staging-", ".rollback-"))
            and plain(cp / d)
        ]
        if UID_HEX_RE.fullmatch(cp.name):
            all_uids_seen.add(cp.name.lower())
        for fn in sorted(files):
            fp = cp / fn
            if not plain(fp):
                raise SaveValidationError(f"Symbolic link file rejected in save tree: {fn}")
            m_meta = META_FILE_RE.fullmatch(fn)
            if m_meta:
                meta_by_uid_parent[(cp, m_meta.group(1).lower())] = fp
                continue
            if not is_recognized_save_filename(fn):
                if not ignore_non_save and fp.suffix.lower() in FORBIDDEN_EXECUTABLE_EXTS:
                    raise SaveValidationError(f"Executable payload rejected in save source: {fn}")
                continue
            low = fn.lower()
            slot_map = by_parent.setdefault(cp, {})
            if low in slot_map:
                raise SaveValidationError(f"Duplicate case-insensitive save filename in {cp.name}: {fn}")
            slot_map[low] = fp

    roots: list[dict] = []
    for folder, slot_map in sorted(by_parent.items(), key=lambda kv: kv[0].as_posix()):
        rel = folder.relative_to(scan_dir)
        rel_posix = "." if str(rel) == "." else rel.as_posix()
        rel_parts = [] if rel_posix == "." else rel.parts

        source_uid = None
        for part in reversed(rel_parts):
            if UID_HEX_RE.fullmatch(part):
                source_uid = part.lower()
                break

        has_empty_account_dir = (
            (folder / "account").is_dir()
            and not any(
                (p.parent == folder / "account" or str(p.relative_to(folder)).startswith("account/"))
                for other_f in by_parent
                for p in by_parent[other_f].values()
                if other_f == folder / "account" or (folder / "account") in other_f.parents
            )
        )

        if source_uid and any(p.lower() == "account" for p in rel_parts):
            layout = "account-mapped"
        elif source_uid:
            layout = "emulator-account-tree"
        elif has_empty_account_dir:
            layout = "root-with-empty-account"
        elif rel_posix == ".":
            layout = "flat"
        else:
            layout = "nested-wrapper"

        inspected_files: list[dict] = []
        versions_seen: set[int] = set()
        sav_count = 0
        tmb_count = 0
        has_system = False
        has_autosave = False
        total_bytes = 0

        for low_name, fp in sorted(slot_map.items()):
            data = fp.read_bytes()
            info = inspect_save_binary(low_name, data, strict=strict)
            total_bytes += info["size"]
            if info["kind"] == "game":
                sav_count += 1
                if info["version"] is not None:
                    versions_seen.add(info["version"])
                if low_name == "bf3game00a.sav":
                    has_autosave = True
            elif info["kind"] == "system":
                has_system = True
            elif info["kind"] == "thumbnail":
                tmb_count += 1
            inspected_files.append({
                **info,
                "slot_label": slot_label_for(low_name),
                "source_path": str(fp),
                "sha256": hashlib.sha256(data).hexdigest(),
                "modified": datetime.fromtimestamp(fp.stat().st_mtime, timezone.utc).isoformat(),
            })

        # Ignore orphaned thumbnail-only folders if zero .sav exist
        if sav_count == 0 and not has_system:
            continue

        version_labels = [
            SUPPORTED_GAME_VERSIONS[v][0] if v in SUPPORTED_GAME_VERSIONS else f"Save v{v}"
            for v in sorted(versions_seen)
        ]
        root_digest_src = f"{rel_posix}|{'|'.join(sorted(slot_map))}".encode("utf-8")
        root_id = hashlib.sha1(root_digest_src).hexdigest()[:12]

        warnings: list[str] = []
        if has_empty_account_dir:
            warnings.append("Source contains an empty account/ folder; saves were located in its parent root and will be mapped into the active runtime account.")
        if source_uid:
            warnings.append(f"Source account directory will be mapped safely to the active Ouroboros runtime account.")
        if any(v in (4, 6, 9, 10) for v in versions_seen):
            warnings.append("Switch 1 save format detected; Xenoblade Chronicles 3 Switch 2 Edition v3.0.0 migrates v4/v6/v9/v10 automatically when loaded.")

        meta_file = None
        if source_uid and (folder.parent, source_uid) in meta_by_uid_parent:
            meta_file = str(meta_by_uid_parent[(folder.parent, source_uid)])

        roots.append({
            "root_id": root_id,
            "relative_root": rel_posix,
            "layout": layout,
            "source_uid": source_uid,
            "meta_path": meta_file,
            "sav_count": sav_count,
            "has_system": has_system,
            "has_autosave": has_autosave,
            "thumbnail_count": tmb_count,
            "file_count": len(inspected_files),
            "total_bytes": total_bytes,
            "versions": sorted(versions_seen),
            "format_labels": version_labels,
            "warnings": warnings,
            "files": inspected_files,
        })

    return roots


def inspect_save_source(install_root: Path | None, source: Path, *, strict: bool = True) -> dict:
    """Safely inspect a save folder or archive and return detected layouts, versions, slots, and target accounts."""
    with tempfile.TemporaryDirectory(prefix="ouroboros-save-inspect-") as tmp:
        scan_dir, source_kind = _materialize_source(source, Path(tmp))
        roots = _scan_dir_for_save_roots(scan_dir, strict=strict, ignore_non_save=(source_kind == "folder"))
        if not roots:
            raise SaveValidationError(
                "No recognized XC3 save files found (expected bf3game00a.sav, bf3game01.sav..bf3game99.sav, or bf3system00.sav)."
            )

        runtime_info = resolve_runtime_accounts(install_root) if install_root else {
            "active_uid": DEFAULT_RUNTIME_UID,
            "is_default_uid": True,
            "accounts": [],
        }

        # Strip raw absolute host paths inside file entries before returning JSON
        sanitized_roots = []
        for r in roots:
            rcopy = {k: v for k, v in r.items() if k != "meta_path"}
            rcopy["has_source_meta"] = bool(r["meta_path"])
            rcopy["files"] = [{k: v for k, v in f.items() if k != "source_path"} for f in r["files"]]
            sanitized_roots.append(rcopy)

        selected = sanitized_roots[0]
        return {
            "source_name": source.name,
            "source_kind": source_kind,
            "multiple_roots": len(sanitized_roots) > 1,
            "selected_root_id": selected["root_id"],
            "roots": sanitized_roots,
            "runtime": runtime_info,
        }


def _safe_folder(parent: Path, child: str) -> Path:
    target = parent / child
    if (target.exists() or target.is_symlink()) and (not target.is_dir() or not plain(target)):
        raise SaveValidationError(f"Save directory is not a plain folder: {target.name}")
    target.mkdir(parents=True, exist_ok=True)
    return target


def _write_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if not plain(target.parent) or (target.exists() and not plain(target)):
        raise SaveValidationError(f"Target save path is a reparse point: {target.name}")
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".ouroboros-", delete=False) as f:
        temp = Path(f.name)
    try:
        shutil.copy2(source, temp)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def list_live_saves(install_root: Path, *, strict: bool = False) -> dict:
    """List saves actually visible to NXRT inside save/account/<uid> plus any orphaned root saves."""
    live = install_root / "save"
    if live.exists() and not plain(live):
        raise SaveValidationError("The installation save path is not a plain folder.")

    runtime = resolve_runtime_accounts(install_root)
    active_uid = runtime["active_uid"]
    acc_dir = live / "account"

    saves: list[dict] = []
    if acc_dir.is_dir() and plain(acc_dir):
        for player in sorted(acc_dir.iterdir()):
            if not (player.is_dir() and UID_HEX_RE.fullmatch(player.name) and plain(player)):
                continue
            uid = player.name.lower()
            for p in sorted(player.iterdir()):
                if not (p.is_file() and plain(p) and is_recognized_save_filename(p.name)):
                    continue
                low = p.name.lower()
                if strict or p.stat().st_size >= 16:
                    try:
                        info = inspect_save_binary(low, p.read_bytes(), strict=False)
                    except SaveValidationError:
                        info = {"kind": "corrupted", "version": None, "format_label": "Invalid save header", "migration": "error"}
                else:
                    info = {"kind": "game" if low.startswith("bf3game") else "system", "version": None, "format_label": "Test save stub", "migration": "stub"}
                saves.append({
                    "name": low,
                    "raw_name": p.name,
                    "uid": uid,
                    "is_active_account": uid == active_uid,
                    "slot_label": slot_label_for(low),
                    "kind": info["kind"],
                    "size": p.stat().st_size,
                    "version": info.get("version"),
                    "format_label": info.get("format_label"),
                    "migration": info.get("migration"),
                    "modified": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(),
                })

    orphaned_root: list[str] = []
    if live.is_dir() and plain(live):
        for p in sorted(live.iterdir()):
            if p.is_file() and plain(p) and is_recognized_save_filename(p.name):
                orphaned_root.append(p.name)

    return {
        "active_uid": active_uid,
        "accounts": runtime["accounts"],
        "saves": [s for s in saves if s["name"].endswith(".sav")],
        "all_files": saves,
        "orphaned_root_files": orphaned_root,
    }


def backup_live_saves(install_root: Path, dest: Path | None = None) -> dict:
    """Create a lightweight timestamped backup of all saves under <install>/save/account."""
    live = install_root / "save"
    if live.exists() and not plain(live):
        raise SaveValidationError("The installation save path is not a plain folder.")

    files_to_copy: list[tuple[Path, Path]] = []
    acc_dir = live / "account"
    if acc_dir.is_dir() and plain(acc_dir):
        for child in sorted(acc_dir.iterdir()):
            if child.is_file() and META_FILE_RE.fullmatch(child.name) and plain(child):
                files_to_copy.append((child, Path("account") / child.name))
            elif child.is_dir() and UID_HEX_RE.fullmatch(child.name) and plain(child):
                for fp in sorted(child.iterdir()):
                    if fp.is_file() and plain(fp) and is_recognized_save_filename(fp.name):
                        files_to_copy.append((fp, Path("account") / child.name / fp.name))

    if not files_to_copy:
        raise SaveValidationError("No recognized XC3 save files found.")
    if sum(src.stat().st_size for src, _ in files_to_copy) > MAX_EXTRACTED_BYTES:
        raise SaveValidationError("The save selection exceeds the lightweight snapshot budget.")

    if dest is None:
        backups = _safe_folder(install_root, "save-backups")
        dest = backups / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
    elif dest.exists() and (not dest.is_dir() or not plain(dest) or any(dest.iterdir())):
        raise SaveValidationError("Select a new or empty save export folder.")

    dest.mkdir(parents=True, exist_ok=True)
    for src, rel in files_to_copy:
        _write_copy(src, dest / rel)
    return {"files": len(files_to_copy), "destination": str(dest)}


def _pick_target_uid(install_root: Path, detected_root: dict, target_uid: str | None, *, legacy_preserve: bool = False) -> str:
    if target_uid:
        norm = target_uid.strip().lower()
        if not UID_HEX_RE.fullmatch(norm):
            raise SaveValidationError(f"Invalid target account UID: {target_uid!r}")
        return norm

    runtime = resolve_runtime_accounts(install_root)
    active_uid = runtime["active_uid"]

    # Preserve legacy single-account fixtures when no nxrt.ini and destination already houses the source account UID
    if legacy_preserve and not (install_root / "nxrt.ini").is_file():
        src_uid = detected_root.get("source_uid")
        if src_uid:
            acc_src = install_root / "save" / "account" / src_uid
            if acc_src.is_dir() and plain(acc_src):
                return src_uid
            existing_nonempty = [a["uid"] for a in runtime["accounts"] if a["exists"] and a["file_count"] > 0]
            if not existing_nonempty and not (install_root / "save" / "account" / f"{active_uid}.meta").is_file():
                return src_uid

    return active_uid


def import_saves(
    install_root: Path,
    source: Path,
    *,
    root_id: str | None = None,
    target_uid: str | None = None,
    strict: bool = True,
    legacy_preserve_uid: bool = False,
) -> dict:
    """Transactionally import saves from any supported folder/archive into the active Ouroboros account."""
    live = _safe_folder(install_root, "save")
    acc_root = _safe_folder(live, "account")

    with tempfile.TemporaryDirectory(prefix="ouroboros-save-imp-") as tmp:
        scan_dir, source_kind = _materialize_source(source, Path(tmp))
        roots = _scan_dir_for_save_roots(scan_dir, strict=strict, ignore_non_save=(source_kind == "folder"))
        if not roots:
            raise SaveValidationError("No recognized XC3 save files found in the source.")

        if root_id:
            matches = [r for r in roots if r["root_id"] == root_id]
            if not matches:
                raise SaveValidationError(f"Selected save root '{root_id}' was not found in {source.name}.")
            chosen = matches[0]
        elif len(roots) == 1:
            chosen = roots[0]
        else:
            # Prefer root with most game slots when caller didn't explicitly pick root_id, or tie-break deterministically
            chosen = max(roots, key=lambda r: (r["sav_count"], int(r["has_system"]), r["file_count"]))

        chosen_uid = _pick_target_uid(install_root, chosen, target_uid, legacy_preserve=legacy_preserve_uid)
        dest_account_dir = _safe_folder(acc_root, chosen_uid)
        dest_meta_path = acc_root / f"{chosen_uid}.meta"

        # Automatic backup before touching existing live saves
        existing_live = [
            p for p in dest_account_dir.iterdir()
            if p.is_file() and plain(p) and is_recognized_save_filename(p.name)
        ]
        other_existing = [
            p for child in acc_root.iterdir()
            if child.is_dir() and UID_HEX_RE.fullmatch(child.name) and plain(child)
            for p in child.iterdir()
            if p.is_file() and plain(p) and is_recognized_save_filename(p.name)
        ]
        snapshot = backup_live_saves(install_root)["destination"] if (existing_live or other_existing) else None

        # Transactional staging + rollback inside account/
        stage_dir = acc_root / f".staging-{uuid4().hex[:8]}"
        rollback_dir = acc_root / f".rollback-{uuid4().hex[:8]}"
        stage_dir.mkdir(parents=True, exist_ok=True)
        replaced_names: list[str] = []
        created_names: list[str] = []

        try:
            for item in chosen["files"]:
                src_fp = Path(item["source_path"])
                dst_name = item["filename"]
                shutil.copy2(src_fp, stage_dir / dst_name)
                if hashlib.sha256((stage_dir / dst_name).read_bytes()).hexdigest() != item["sha256"]:
                    raise SaveValidationError(f"Staging checksum mismatch for {dst_name}")

            rollback_dir.mkdir(parents=True, exist_ok=True)
            for staged in sorted(stage_dir.iterdir()):
                target_file = dest_account_dir / staged.name
                if target_file.exists():
                    if not plain(target_file):
                        raise SaveValidationError(f"Target save file is not a plain file: {staged.name}")
                    shutil.copy2(target_file, rollback_dir / staged.name)
                    replaced_names.append(staged.name)
                else:
                    created_names.append(staged.name)
                staged.replace(target_file)

            # Ensure valid NXRT .meta exists without clobbering existing live .meta
            if not dest_meta_path.exists():
                with tempfile.NamedTemporaryFile(dir=acc_root, prefix=".ouroboros-meta-", delete=False) as mf:
                    mtemp = Path(mf.name)
                try:
                    mtemp.write_bytes(build_nxrt_meta_bytes(chosen_uid))
                    mtemp.replace(dest_meta_path)
                finally:
                    mtemp.unlink(missing_ok=True)
        except Exception:
            # Roll back modified files and delete newly introduced ones
            for name in created_names:
                (dest_account_dir / name).unlink(missing_ok=True)
            if rollback_dir.is_dir():
                for rb in rollback_dir.iterdir():
                    try:
                        rb.replace(dest_account_dir / rb.name)
                    except OSError:
                        pass
            raise
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
            shutil.rmtree(rollback_dir, ignore_errors=True)

    return {
        "files": chosen["file_count"],
        "sav_count": chosen["sav_count"],
        "target_uid": chosen_uid,
        "source_uid": chosen["source_uid"],
        "layout": chosen["layout"],
        "versions": chosen["versions"],
        "format_labels": chosen["format_labels"],
        "warnings": chosen["warnings"],
        "backup": snapshot,
        "meta_ready": dest_meta_path.is_file(),
    }


def redacted_save_diagnostics(install_root: Path) -> str:
    """Build a privacy-safe diagnostic summary of save root, account mapping, and slot headers."""
    try:
        live = list_live_saves(install_root, strict=False)
    except Exception as exc:
        return f"\n[Save Diagnostics]\nError reading save state: {exc}\n"

    acc_count = len(live["accounts"])
    active_meta = any(a["is_active"] and a["has_meta"] for a in live["accounts"])
    lines = [
        "\n[Save Diagnostics]",
        f"Active Account Mapped: {'default-nxrtuser' if live['active_uid'] == DEFAULT_RUNTIME_UID else '<custom-account-uid>'} (.meta={'present' if active_meta else 'missing'})",
        f"Account Containers: {acc_count}",
        f"Active Visible Slots (.sav): {len(live['saves'])}",
    ]
    if live["orphaned_root_files"]:
        lines.append(
            f"Warning: {len(live['orphaned_root_files'])} unrecognized loose file(s) in save/ root outside active account directory: "
            + ", ".join(live["orphaned_root_files"])
        )
    for item in live["all_files"]:
        owner_tag = "active" if item["is_active_account"] else "other-account"
        lines.append(
            f"  - [{owner_tag}] {item['name']} ({item['size']} B, format={item['format_label']}, migration={item['migration']})"
        )
    backups_dir = install_root / "save-backups"
    bkp_count = sum(1 for p in backups_dir.iterdir() if p.is_dir()) if backups_dir.is_dir() else 0
    lines.append(f"Automatic Backups Preserved: {bkp_count}")
    return "\n".join(lines) + "\n"
