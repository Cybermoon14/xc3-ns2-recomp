"""Transactional universal XC3 game mod catalog, staging, conflict detection, and INI synchronization."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from uuid import uuid4

from mod_converter import (
    analyze_and_convert_mod_shaders,
    rebuild_active_mod_shader_cache,
)
from mod_formats import (
    MAX_ARCHIVE_FILE_BYTES,
    ModValidationError,
    classify_resource_category,
    extract_source_safely,
    inspect_wismt_binary,
    is_controller_artwork_archive,
    is_plain_path,
    resolve_romfs_mapping,
    scan_source_entries,
    sha256_file,
)

CATALOG_SCHEMA = 1
XC3_ARCHIVES = (
    ("bf3", "bf3.arh"),
    ("dlc01", "dlc01/bf3_dlc01.arh"),
    ("dlc02", "dlc02/bf3_dlc02.arh"),
    ("dlc03", "dlc03/bf3_dlc03.arh"),
    ("dlc04", "dlc04/bf3_dlc04.arh"),
)
HEADER_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$")
ASSIGN_RE = re.compile(r"^(\s*([^=;#]+?)\s*=\s*)(.*?)\s*(?:\s+[;#].*)?$")


def _atomic_write_text(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix="." + path.name + "-", delete=False, mode="w", encoding="utf-8", newline="\n"
    ) as stream:
        stream.write(body)
        tmp = Path(stream.name)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _atomic_write_json(path: Path, data: dict) -> None:
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _game_mods_root(install_root: Path) -> Path:
    return install_root / "mods" / "game"


def _catalog_path(install_root: Path) -> Path:
    return _game_mods_root(install_root) / "catalog.json"


def _packages_root(install_root: Path) -> Path:
    return _game_mods_root(install_root) / "packages"


def _safe_slug(name: str, existing_ids: set[str]) -> str:
    stem = Path(name).stem if name.lower().endswith((".zip", ".7z", ".tar", ".xz", ".gz")) else name
    slug = re.sub(r"[^a-z0-9_-]+", "-", stem.lower()).strip("-_")
    if not slug or not slug[0].isalnum():
        slug = "mod-" + (slug or uuid4().hex[:6])
    slug = slug[:48].rstrip("-_") or "mod"
    candidate = slug
    idx = 2
    while candidate in existing_ids:
        candidate = f"{slug[:42]}-{idx}"
        idx += 1
    return candidate


def _load_catalog(install_root: Path) -> dict:
    cpath = _catalog_path(install_root)
    if cpath.is_file():
        data = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("mods"), list):
            return data
    return {"schema": CATALOG_SCHEMA, "mods": []}


def _decode_arh_paths(data: bytes) -> list[str]:
    """Pure-stdlib Monolith Soft 'arh1' radix trie path decoder (zero external dependencies)."""
    import struct
    if len(data) < 0x28 or data[:4] != b"arh1":
        return []
    str_off, str_sz, trie_off, trie_sz, ent_off, ent_cnt, key = struct.unpack_from("<7I", data, 0x0C)
    if (
        str_off < 0x28 or str_sz < 4 or trie_off < 0x28 or trie_sz < 8
        or str_off + str_sz > len(data) or trie_off + trie_sz > len(data)
        or ent_off + ent_cnt * 24 > len(data)
    ):
        return []
    str_mask = ((key ^ 0xF3F35353) & 0xFFFFFFFF).to_bytes(4, "little")
    trie_mask = ((key ^ 0x0C0CACAC) & 0xFFFFFFFF).to_bytes(4, "little")
    dec_str = bytes(b ^ str_mask[i & 3] for i, b in enumerate(data[str_off : str_off + str_sz]))
    dec_trie = bytes(b ^ trie_mask[i & 3] for i, b in enumerate(data[trie_off : trie_off + trie_sz]))
    n_nodes = len(dec_trie) // 8
    nodes = [struct.unpack_from("<ii", dec_trie, i * 8) for i in range(n_nodes)]
    paths: list[str] = []
    for node in range(1, n_nodes):
        a, b = nodes[node]
        if b >= 0:
            continue
        par = -b - 1
        if par < 0 or par >= n_nodes:
            continue
        pa = nodes[par][0]
        if pa >= 0:
            continue
        edge = (-pa - 1) ^ node
        if edge < 0 or edge >= 256:
            continue
        if a > 0:
            pos = a + 1
            nul = dec_str.find(0, pos)
            if nul < 0 or nul + 5 > len(dec_str):
                continue
            tail = dec_str[pos:nul].decode("utf-8", errors="ignore")
            eidx = struct.unpack_from("<I", dec_str, nul + 1)[0]
        elif edge == 0 and a < 0:
            tail = ""
            eidx = -a - 1
        else:
            continue
        if eidx >= ent_cnt:
            continue
        cur = node
        rev_chars: list[int] = []
        ok = True
        steps = 0
        while cur > 0 and steps < 512:
            steps += 1
            cb = nodes[cur][1]
            if cb >= 0:
                ok = False
                break
            cpar = -cb - 1
            if cpar < 0 or cpar >= n_nodes:
                ok = False
                break
            cpa = nodes[cpar][0]
            if cpa >= 0:
                ok = False
                break
            cedge = (-cpa - 1) ^ cur
            if cedge < 0 or cedge >= 256:
                ok = False
                break
            if cedge != 0:
                rev_chars.append(cedge)
            cur = cpar
        if not ok or cur != 0:
            continue
        rev_chars.reverse()
        full = bytes(rev_chars).decode("utf-8", errors="ignore") + tail
        if full:
            paths.append(full)
    return paths


def _ensure_arh_path_index(install_root: Path) -> dict[str, list[str]]:
    """Return `{normalized_lowercase_relpath: [archive_names...]}` using a cached hash-keyed index."""
    marker_path = install_root / "ouroboros-install.json"
    if not marker_path.is_file():
        return {}
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        content = Path(marker["content"])
    except (OSError, ValueError, KeyError):
        return {}
    romfs = content / "aoc" / "010074f013263009" / "romfs"
    if not romfs.is_dir():
        return {}

    digests: dict[str, str] = {}
    for label, rel in XC3_ARCHIVES:
        p = romfs / rel
        if p.is_file():
            digests[label] = f"{p.stat().st_size}:{int(p.stat().st_mtime)}"
    if not digests:
        return {}

    cache_path = _game_mods_root(install_root) / "cache" / "arh-paths.json"
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("stamp") == digests and isinstance(cached.get("paths"), dict):
                return cached["paths"]
        except (OSError, ValueError):
            pass

    mapping: dict[str, list[str]] = {}
    for label, rel in XC3_ARCHIVES:
        p = romfs / rel
        if not p.is_file():
            continue
        for raw_p in _decode_arh_paths(p.read_bytes()):
            key = raw_p.lstrip("/").lower()
            mapping.setdefault(key, [])
            if label not in mapping[key]:
                mapping[key].append(label)

    try:
        _atomic_write_json(cache_path, {"stamp": digests, "paths": mapping})
    except OSError:
        pass
    return mapping


def _update_ini_settings(ini_path: Path, updates: dict[tuple[str, str], str]) -> None:
    if ini_path.is_file():
        lines = ini_path.read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        lines = []
    for (section, key), value in updates.items():
        start = -1
        end = len(lines)
        entry = -1
        for i, line in enumerate(lines):
            hm = HEADER_RE.match(line)
            if hm:
                if start >= 0:
                    end = i
                    break
                if hm.group(1).strip().lower() == section.lower():
                    start = i
            elif start >= 0:
                am = ASSIGN_RE.match(line)
                if am and am.group(2).strip().lower() == key.lower():
                    entry = i
        line_out = f"{key} = {value}"
        if entry >= 0:
            lines[entry] = line_out
        elif start >= 0:
            lines.insert(end, line_out)
        else:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend([f"[{section}]", line_out])
    _atomic_write_text(ini_path, "\n".join(lines) + "\n")


def sync_runtime_state(install_root: Path) -> dict:
    """Synchronize nxrt.ini `[fs]`/`[mods]`/`[nvn]` and merged active mod shader cache."""
    catalog = _load_catalog(install_root)
    mods = catalog["mods"]
    order_ids = [m["id"] for m in mods]
    disabled_ids = [m["id"] for m in mods if not m.get("enabled", True)]
    enabled_ids = [m["id"] for m in mods if m.get("enabled", True)]

    sh_summary = rebuild_active_mod_shader_cache(install_root, enabled_ids)
    _packages_root(install_root).mkdir(parents=True, exist_ok=True)
    _update_ini_settings(
        install_root / "nxrt.ini",
        {
            ("fs", "mods"): "mods/game/packages",
            ("mods", "order"): ",".join(order_ids),
            ("mods", "disabled"): ",".join(disabled_ids),
            ("nvn", "mod_shader_cache"): "mods/game/shaders/spirv" if sh_summary["enabled"] else "",
        },
    )
    return sh_summary


def _compute_conflicts(mods: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    """Return per-mod conflicts AND global file overlap summary based on priority (`mods[0]` = highest)."""
    by_file: dict[str, list[tuple[int, dict]]] = {}
    for idx, mod in enumerate(mods):
        if not mod.get("enabled", True):
            continue
        for f in mod.get("files", []):
            key = f["path"].lower()
            by_file.setdefault(key, []).append((idx, mod))

    per_mod: dict[str, list[dict]] = {m["id"]: [] for m in mods}
    file_conflicts: list[dict] = []
    for key, owners in sorted(by_file.items()):
        if len(owners) < 2:
            continue
        winner_idx, winner = owners[0]
        overridden = [m["id"] for _, m in owners[1:]]
        file_conflicts.append({
            "path": owners[0][1]["files"][0]["path"] if False else key,
            "winner_id": winner["id"],
            "winner_name": winner["name"],
            "overridden_ids": overridden,
            "owners": [{"id": m["id"], "name": m["name"], "priority": i + 1} for i, (_, m) in enumerate(owners)],
        })
        per_mod[winner["id"]].append({"path": key, "role": "wins", "against": overridden})
        for _, loser in owners[1:]:
            per_mod[loser["id"]].append({"path": key, "role": "overridden", "winner": winner["id"]})
    return per_mod, file_conflicts


def inspect_mod_source(install_root: Path, source: Path) -> dict:
    """Inspect a candidate mod archive or folder read-only without installing it."""
    art_profile = is_controller_artwork_archive(source)
    if art_profile:
        raise ModValidationError(
            f"This file is a Controller Button Prompts pack ({art_profile.upper()}). "
            "Use Controller Prompts -> Import local artwork instead."
        )
    raw_entries = scan_source_entries(source)
    romfs_map, preview_raw, layout_kind = resolve_romfs_mapping(raw_entries)
    rel_paths = sorted(romfs_map.keys())
    arh_map = _ensure_arh_path_index(install_root)

    targets: set[str] = set()
    loose_count = 0
    for rel in rel_paths:
        archs = arh_map.get(rel.lower())
        if archs:
            targets.update(archs)
        else:
            loose_count += 1

    catalog = _load_catalog(install_root)
    existing_owners: dict[str, list[str]] = {}
    for m in catalog["mods"]:
        for f in m.get("files", []):
            existing_owners.setdefault(f["path"].lower(), []).append(m["name"])
    overlaps = [{"path": r, "existing_mods": existing_owners[r.lower()]} for r in rel_paths if r.lower() in existing_owners]

    return {
        "source_name": source.name,
        "source_type": "folder" if source.is_dir() else source.suffix.lower().lstrip("."),
        "source_sha256": sha256_file(source) if source.is_file() else None,
        "layout": layout_kind,
        "category": classify_resource_category(rel_paths),
        "file_count": len(rel_paths),
        "files": rel_paths,
        "has_preview": preview_raw is not None,
        "target_archives": sorted(targets),
        "loose_only_files": loose_count,
        "overlaps": overlaps,
    }


def import_mod(
    install_root: Path,
    source: Path,
    translator: Path | None = None,
    validator: Path | None = None,
    display_name: str | None = None,
) -> dict:
    """Safely inspect, extract, analyze, translate Switch 1 shaders, and stage a universal game mod."""
    if not (install_root / "ouroboros-install.json").is_file():
        raise ModValidationError("Select an installed Project Ouroboros directory first.")
    art_profile = is_controller_artwork_archive(source)
    if art_profile:
        raise ModValidationError(
            f"This archive is verified {art_profile.upper()} controller artwork, not a general game mod. "
            "Switch to Controller Prompts to import button prompts."
        )

    raw_entries = scan_source_entries(source)
    romfs_map, preview_raw, layout_kind = resolve_romfs_mapping(raw_entries)
    rel_paths = sorted(romfs_map.keys())
    source_sha = sha256_file(source) if source.is_file() else None

    catalog = _load_catalog(install_root)
    # Reject exact duplicate archive import unless removed first (folder imports can share display names with suffix)
    if source_sha and any(m.get("source_sha256") == source_sha for m in catalog["mods"]):
        dup = next(m for m in catalog["mods"] if m.get("source_sha256") == source_sha)
        raise ModValidationError(f"Mod archive is already installed as '{dup['name']}' (ID: {dup['id']}).")

    existing_ids = {m["id"] for m in catalog["mods"]}
    chosen_name = (display_name or source.stem if source.is_file() else source.name).strip() or "Custom Mod"
    mod_id = _safe_slug(chosen_name, existing_ids)

    packages = _packages_root(install_root)
    packages.mkdir(parents=True, exist_ok=True)
    if not all(is_plain_path(p) for p in (install_root, _game_mods_root(install_root), packages)):
        raise ModValidationError("Mod directory contains an unsafe symbolic link or Windows reparse point.")

    arh_map = _ensure_arh_path_index(install_root)
    final_dir = packages / mod_id

    with tempfile.TemporaryDirectory(dir=packages, prefix=f".stage-{mod_id}-") as work_s:
        staged_dir = Path(work_s) / mod_id
        staged_files, preview_out = extract_source_safely(source, staged_dir, romfs_map, preview_raw)

        file_records: list[dict] = []
        target_archives: set[str] = set()
        total_bytes = 0
        for rel_norm in rel_paths:
            fp = staged_files[rel_norm]
            sz = fp.stat().st_size
            total_bytes += sz
            archs = arh_map.get(rel_norm.lower(), [])
            target_archives.update(archs)
            rec = {
                "path": rel_norm,
                "size": sz,
                "sha256": sha256_file(fp),
                "archives": archs if archs else ["loose"],
            }
            if rel_norm.lower().endswith(".wismt"):
                w_info = inspect_wismt_binary(fp.read_bytes())
                rec["drsm_rev"] = w_info.get("drsm_rev")
                rec["shader_format"] = w_info.get("shader_format")
            file_records.append(rec)

        shader_summary = analyze_and_convert_mod_shaders(
            install_root, mod_id, staged_dir / "romfs", rel_paths, translator=translator, validator=validator
        )
        warnings = list(shader_summary.get("warnings", []))
        if arh_map and all(fr["archives"] == ["loose"] for fr in file_records):
            warnings.append("No files matched base/DLC ARH tables; assets will load only if requested as loose RomFS files.")

        entry = {
            "id": mod_id,
            "name": chosen_name,
            "enabled": True,
            "category": classify_resource_category(rel_paths),
            "layout": layout_kind,
            "source_name": source.name,
            "source_type": "folder" if source.is_dir() else source.suffix.lower().lstrip("."),
            "source_sha256": source_sha,
            "installed_at": datetime.now(timezone.utc).isoformat(),
            "file_count": len(file_records),
            "total_bytes": total_bytes,
            "target_archives": sorted(target_archives),
            "preview_file": preview_out.name if preview_out else None,
            "conversion": shader_summary,
            "warnings": warnings,
            "files": file_records,
        }
        _atomic_write_json(staged_dir / "mod.ouroboros.json", entry)
        if final_dir.exists():
            raise ModValidationError(f"Mod folder already exists: {mod_id}")
        staged_dir.replace(final_dir)

    # New mod enters at top priority (index 0 = wins conflicts cleanly until user reorders)
    catalog["mods"].insert(0, entry)
    _atomic_write_json(_catalog_path(install_root), catalog)
    sync_info = sync_runtime_state(install_root)
    return {"mod": entry, "shader_cache": sync_info}


def list_mods(install_root: Path) -> dict:
    catalog = _load_catalog(install_root)
    mods = catalog["mods"]
    packages = _packages_root(install_root)
    per_mod_conflicts, file_conflicts = _compute_conflicts(mods)

    enriched: list[dict] = []
    for idx, m in enumerate(mods):
        pkg = packages / m["id"]
        romfs_ok = (pkg / "romfs").is_dir() and is_plain_path(pkg)
        missing_files = [f["path"] for f in m.get("files", []) if not (pkg / "romfs" / Path(f["path"])).is_file()]
        preview_abs = str(pkg / m["preview_file"]) if m.get("preview_file") and (pkg / m["preview_file"]).is_file() else None
        copy = dict(m)
        copy["priority"] = idx + 1
        copy["healthy"] = romfs_ok and not missing_files
        copy["missing_files"] = missing_files
        copy["preview_path"] = preview_abs
        copy["package_path"] = str(pkg)
        copy["conflicts"] = per_mod_conflicts.get(m["id"], [])
        enriched.append(copy)

    return {
        "schema": CATALOG_SCHEMA,
        "mods_root": str(_game_mods_root(install_root)),
        "mods": enriched,
        "conflicts": file_conflicts,
        "enabled_count": sum(1 for m in enriched if m.get("enabled", True)),
        "total_count": len(enriched),
        "cheat_engine_available": False,
    }


def toggle_mod(install_root: Path, mod_id: str, enabled: bool) -> dict:
    catalog = _load_catalog(install_root)
    hit = next((m for m in catalog["mods"] if m["id"] == mod_id), None)
    if hit is None:
        raise ModValidationError(f"Unknown game mod: {mod_id}")
    hit["enabled"] = bool(enabled)
    _atomic_write_json(_catalog_path(install_root), catalog)
    sync_info = sync_runtime_state(install_root)
    return {"id": mod_id, "enabled": hit["enabled"], "shader_cache": sync_info}


def reorder_mod(install_root: Path, mod_id: str, direction_or_index: str) -> dict:
    catalog = _load_catalog(install_root)
    mods = catalog["mods"]
    idx = next((i for i, m in enumerate(mods) if m["id"] == mod_id), -1)
    if idx < 0:
        raise ModValidationError(f"Unknown game mod: {mod_id}")
    if direction_or_index == "up":
        target = max(0, idx - 1)
    elif direction_or_index == "down":
        target = min(len(mods) - 1, idx + 1)
    elif direction_or_index == "top":
        target = 0
    elif direction_or_index == "bottom":
        target = len(mods) - 1
    else:
        try:
            target = max(0, min(len(mods) - 1, int(direction_or_index)))
        except ValueError as exc:
            raise ModValidationError(f"Invalid reorder target: {direction_or_index}") from exc
    if target != idx:
        item = mods.pop(idx)
        mods.insert(target, item)
        _atomic_write_json(_catalog_path(install_root), catalog)
        sync_runtime_state(install_root)
    return {"id": mod_id, "priority": target + 1}


def remove_mod(install_root: Path, mod_id: str) -> dict:
    catalog = _load_catalog(install_root)
    idx = next((i for i, m in enumerate(catalog["mods"]) if m["id"] == mod_id), -1)
    if idx < 0:
        raise ModValidationError(f"Unknown game mod: {mod_id}")
    removed = catalog["mods"].pop(idx)
    _atomic_write_json(_catalog_path(install_root), catalog)

    pkg = _packages_root(install_root) / mod_id
    if pkg.exists():
        quarantine = _game_mods_root(install_root) / "quarantine"
        quarantine.mkdir(parents=True, exist_ok=True)
        trash = quarantine / f"{mod_id}-{uuid4().hex[:8]}"
        pkg.replace(trash)
        shutil.rmtree(trash, ignore_errors=True)

    per_mod_sh = _game_mods_root(install_root) / "shaders" / "by-mod" / mod_id
    if per_mod_sh.exists():
        shutil.rmtree(per_mod_sh, ignore_errors=True)

    sync_info = sync_runtime_state(install_root)
    return {"removed": mod_id, "name": removed.get("name"), "shader_cache": sync_info}


def repair_mods(install_root: Path, translator: Path | None = None, validator: Path | None = None) -> dict:
    """Verify staged mod files and SHA-256 digests, re-run shader conversion if needed, and resync nxrt.ini."""
    catalog = _load_catalog(install_root)
    packages = _packages_root(install_root)
    checked = 0
    repaired = 0
    faults: list[str] = []

    arh_map = _ensure_arh_path_index(install_root)
    for mod in catalog["mods"]:
        checked += 1
        mod_id = mod["id"]
        pkg = packages / mod_id
        romfs = pkg / "romfs"
        if not romfs.is_dir() or not is_plain_path(pkg):
            mod["enabled"] = False
            faults.append(f"{mod_id}: missing package folder")
            continue
        bad_files = []
        for f in mod.get("files", []):
            fp = romfs / Path(f["path"])
            if not fp.is_file() or sha256_file(fp) != f["sha256"]:
                bad_files.append(f["path"])
        if bad_files:
            mod["enabled"] = False
            faults.append(f"{mod_id}: {len(bad_files)} missing or modified file(s)")
            continue
        if arh_map:
            new_targets: set[str] = set()
            for f in mod.get("files", []):
                archs = arh_map.get(f["path"].lower(), [])
                f["archives"] = archs if archs else ["loose"]
                new_targets.update(archs)
            mod["target_archives"] = sorted(new_targets)
        rel_paths = [f["path"] for f in mod.get("files", [])]
        sh_info = analyze_and_convert_mod_shaders(
            install_root, mod_id, romfs, rel_paths, translator=translator, validator=validator
        )
        new_warnings = list(sh_info.get("warnings", []))
        if arh_map and all(fr.get("archives") == ["loose"] for fr in mod.get("files", [])):
            new_warnings.append("No files matched base/DLC ARH tables; assets will load only if requested as loose RomFS files.")
        if mod.get("conversion") != sh_info or mod.get("warnings") != new_warnings:
            mod["conversion"] = sh_info
            mod["warnings"] = new_warnings
            repaired += 1
        _atomic_write_json(pkg / "mod.ouroboros.json", mod)

    _atomic_write_json(_catalog_path(install_root), catalog)
    sync_info = sync_runtime_state(install_root)
    return {"checked": checked, "repaired": repaired, "faults": faults, "shader_cache": sync_info}


def redacted_mod_diagnostics(install_root: Path) -> str:
    """Build a privacy-safe text summary of installed game mods, controller artwork, and active conflicts."""
    state = list_mods(install_root)
    lines = [
        "\n--- Game Mods & RomFS Overlay Summary ---",
        f"Installed game mods: {state['total_count']} ({state['enabled_count']} enabled)",
    ]
    for m in state["mods"]:
        conv = m.get("conversion", {})
        lines.append(
            f"  [#{m['priority']}] id={m['id']} enabled={m.get('enabled', True)} category={m.get('category')} "
            f"files={m.get('file_count', 0)} bytes={m.get('total_bytes', 0)} "
            f"archives={','.join(m.get('target_archives', [])) or 'loose'} "
            f"shaders={conv.get('status', 'none')}({conv.get('translated_count', 0)}/{conv.get('total_unique_custom_shaders', 0)}) "
            f"healthy={m.get('healthy')}"
        )
    if state["conflicts"]:
        lines.append(f"Active resource overlaps: {len(state['conflicts'])}")
        for c in state["conflicts"][:25]:
            losers = ",".join(c["overridden_ids"])
            lines.append(f"  conflict: {c['path']} -> winner={c['winner_id']} (overrides {losers})")
    cp_root = install_root / "mods" / "controller-prompts"
    if cp_root.is_dir():
        profiles = sorted(p.name for p in cp_root.iterdir() if p.is_dir() and is_plain_path(p))
        lines.append(f"Controller prompt packs: {', '.join(profiles) if profiles else 'none'}")
    else:
        lines.append("Controller prompt packs: none")
    return "\n".join(lines) + "\n"
