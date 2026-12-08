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

SAVE = re.compile(r"bf3(?:game\d{2}\.(?:sav|tmb)|system\d{2}\.sav)")
PLAYER = re.compile(r"[0-9a-f]{32}")
LIMIT = 96 << 20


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
    account=root/"account"
    if not account.is_dir() or not plain(root) or not plain(account):
        raise ValueError("Select a standard XC3 save directory containing the account folder.")
    result=[]
    for player in sorted(account.iterdir()):
        if player.is_dir() and PLAYER.fullmatch(player.name) and plain(player):
            meta=player.with_suffix(".meta")
            if meta.is_file() and plain(meta):
                result.append(meta)
            result.extend(p for p in sorted(player.iterdir()) if p.is_file() and plain(p) and SAVE.fullmatch(p.name))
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
        return {"saves":[{"name":path.name,"modified":datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()}
                         for path in save_files(live) if path.suffix==".sav"]}
    if operation in ("backup","export"):
        if operation=="backup":
            backups=safe_folder(root,"save-backups")
            external=backups/(datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:8])
        if external.exists() and (not external.is_dir() or not plain(external) or any(external.iterdir())):
            raise ValueError("Select a new or empty save export folder.")
        return {"files":copy_saves(live,external),"destination":str(external)}
    if not save_files(external):
        raise ValueError("No recognized XC3 save files found in the source.")
    current=save_files(live)
    if current:
        snapshot=manage_saves(root,"backup",None)["destination"]
    else:
        snapshot=None
    return {"files":copy_saves(external,live),"backup":snapshot}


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
    text=re.sub(r"(?i)[A-Z]:[\\/][^\r\n\"'|<>;,]+","<local-path>",text)
    return re.sub(r"(?i)(token|password|key)\s*[:=]\s*\S+",r"\1=<redacted>",text)
