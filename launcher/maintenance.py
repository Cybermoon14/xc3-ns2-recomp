"""Bounded local settings, save, mod and installation maintenance."""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from datetime import datetime,timezone
from uuid import uuid4

SAVE = re.compile(r"bf3(?:game\d{2}[a-z]?\.(?:sav|tmb)|system\d{2}\.sav)", re.IGNORECASE)
PLAYER = re.compile(r"[0-9a-f]{32}")
LIMIT = 96 << 20

import save_manager as _save_manager


def managed(root,marker):
    path=root.resolve(strict=True)
    if not (path/marker).is_file():
        raise ValueError("Select a Project Ouroboros installation.")
    return path


def plain(path):
    mode=path.stat(follow_symlinks=False)
    return not path.is_symlink() and not (getattr(mode,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def save_files(root):
    if not root.is_dir():
        return []
    if not plain(root):
        raise ValueError("Select a plain save directory (not a symlink or reparse point).")
    result=[]
    account=root/"account"
    if account.is_dir():
        if not plain(account):
            raise ValueError("The save account directory is not a plain folder.")
        for player in sorted(account.iterdir()):
            if player.is_dir() and PLAYER.fullmatch(player.name) and plain(player):
                meta=player.with_suffix(".meta")
                if meta.is_file() and plain(meta):
                    result.append(meta)
                result.extend(p for p in sorted(player.iterdir()) if p.is_file() and plain(p) and SAVE.fullmatch(p.name))
    if not result:
        # Flat, nested, or root-with-empty-account fallback
        roots=_save_manager._scan_dir_for_save_roots(root,strict=False,ignore_non_save=True)
        for item in roots:
            result.extend(Path(f["source_path"]) for f in item["files"])
    if sum(path.stat().st_size for path in result)>LIMIT:
        raise ValueError("The save selection exceeds the lightweight snapshot budget.")
    return result


def write_copy(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    if not plain(target.parent) or target.exists() and not plain(target):
        raise ValueError("The selected save path is a Windows reparse point.")
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix=".ouroboros-",delete=False) as f:
        temp=Path(f.name)
    try:
        shutil.copy2(source,temp)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def safe_folder(parent,child):
    target=parent/child
    if (target.exists() or target.is_symlink()) and (not target.is_dir() or not plain(target)):
        raise ValueError("The selected save directory is not a plain folder.")
    target.mkdir(exist_ok=True)
    return target


def copy_saves(source,dest):
    files=save_files(source)
    if not files:
        raise ValueError("No recognized XC3 save files found.")
    dest.mkdir(parents=True,exist_ok=True)
    account=safe_folder(dest,"account")
    for path in files:
        relative=path.relative_to(source/"account")
        folder=account if len(relative.parts)==1 else safe_folder(account,relative.parts[0])
        write_copy(path,folder/relative.name)
    return len(files)


def manage_saves(root,operation,external):
    live=root/"save"
    if live.exists() and not plain(live):
        raise ValueError("The installation save path is not a plain folder.")
    if operation=="list":
        data=_save_manager.list_live_saves(root,strict=False)
        return {
            "saves":[{"name":s["name"],"modified":s["modified"],"uid":s["uid"],
                      "is_active_account":s["is_active_account"],"slot_label":s["slot_label"],
                      "size":s["size"],"version":s["version"],"format_label":s["format_label"]}
                     for s in data["saves"]],
            "active_uid":data["active_uid"],
            "accounts":data["accounts"],
            "orphaned_root_files":data["orphaned_root_files"],
        }
    if operation in ("backup","export"):
        target=None if operation=="backup" else external
        return _save_manager.backup_live_saves(root,dest=target)
    if operation in ("import","restore"):
        return _save_manager.import_saves(root,external,strict=False,legacy_preserve_uid=True)
    raise ValueError(f"Unsupported save operation: {operation}")


def remove_artwork(root,profile):
    if profile not in ("ps4","ps5","xbox"):
        raise ValueError("Unknown controller artwork profile.")
    mods=safe_folder(root,"mods")
    source=safe_folder(mods,"controller-prompts")/profile
    if not source.is_dir() or not plain(source):
        raise ValueError("Controller artwork is not installed.")
    removed=safe_folder(mods,"removed-controller-prompts")/(profile+"-"+uuid4().hex[:8])
    source.replace(removed)
    return {"removed":profile}


def redact(text):
    home=str(Path.home())
    text=re.sub(re.escape(home),"<user-home>",text,flags=re.IGNORECASE)
    text=re.sub(r"(?i)(?:[A-Z]:)?[\\/]Users[\\/][^\\/\r\n\"'|<>;,]+","<user-home>",text)
    text=re.sub(r"(?i)(account[\\/])[0-9a-f]{32}",r"\1<account-uid>",text)
    text=re.sub(r"(?i)[0-9a-f]{32}(\.meta|\.work\.\d+|\.journal\.\d+)",r"<account-uid>\1",text)
    text=re.sub(r"(?i)(account[_-]?uid|uid)\s*[:=]\s*[0-9a-f]{16,32}",r"\1=<account-uid>",text)
    text=re.sub(r"(?i)[A-Z]:[\\/][^\r\n\"'|<>;,]+","<local-path>",text)
    return re.sub(r"(?i)(token|password|key)\s*[:=]\s*\S+",r"\1=<redacted>",text)
