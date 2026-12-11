"""Launcher-only transaction state, staging, apply and rollback."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

import qol_update as U
from win_process import is_process_running

STAGED = "Staged"
RECOVERABLE = {"Applying", "Verifying", "Pending startup confirmation", "Rolling back", "Recovery required"}
EXE = "xc3-launcher.exe"
LOCAL = ".ouroboros-update"
WORKER = ("qol_cli.py", "qol_update.py", "qol_transaction.py", "qol_steam.py", "win_process.py")
LIMIT = 1024**3


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    U.reject_link(path)
    try:
        with path.open("rb") as stream:
            return U.parse(stream.read(U.MAX_META + 1))
    except FileNotFoundError:
        return None


def atomic_data(path, source=None, data=None):
    U.reject_link(path)
    U.reject_link(path.parent)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ouroboros-", delete=False) as file:
        tmp = Path(file.name)
        try:
            if source is not None:
                U.reject_link(source)
                with source.open("rb") as stream:
                    shutil.copyfileobj(stream, file, length=1024**2)
            else:
                file.write(data)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            os.replace(tmp, path)
        finally:
            file.close()
            tmp.unlink(missing_ok=True)


def json_write(path, value):
    atomic_data(path, data=(json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def installed(root):
    info = read(U.child(root, "BUILD_INFO.json"))
    if not isinstance(info, dict) or not info.get("launcher_version"):
        return U.UPDATER
    U.version_key(info["launcher_version"])
    return info["launcher_version"]


def root_owner(root):
    root = U.canonical(root)
    if not root.is_dir() or not U.child(root, EXE).is_file() or not U.child(root, "BUILD_INFO.json").is_file():
        raise U.UpdateError("unsafe_destination", "Select an extracted portable launcher package")
    if U.child(root, "ouroboros-install.json").exists() or any(
        (root / name).exists() for name in ("cpu", "game-input", "save", "romfs")
    ):
        raise U.UpdateError("unsafe_destination", "Launcher and game require separate folders")
    return root


class Journal:
    def __init__(self, root, create=False):
        self.root = root_owner(root)
        self.directory = U.child(self.root, LOCAL)
        if create:
            self.directory.mkdir(exist_ok=True)
        self.path = U.child(self.directory, "journal.json")
        self.data = read(self.path) or {}

    def set(self, state, **fields):
        self.data.update(fields, state=state, updated=now())
        self.data["history"] = [*self.data.get("history", [])[-23:], state]
        json_write(self.path, self.data)

    def diagnostics(self):
        return {key: self.data[key] for key in ("state", "tag", "asset", "expected_sha256", "actual_sha256",
                                               "history", "updated", "error", "error_code", "paths", "rollback") if key in self.data}


@contextmanager
def lock(directory, filename="transaction.lock"):
    import msvcrt
    path = U.child(directory, filename)
    with path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise U.UpdateError("update_busy") from exc
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def current_sha(path):
    if not path.exists():
        return None
    if not path.is_file():
        raise U.UpdateError("unsafe_destination", "A managed file is a directory")
    return U.digest(path)


def operations(root, asset):
    result = []
    for item in asset["files"]:
        target = U.child(root, item["path"])
        current = current_sha(target)
        if current == item["sha256"]:
            continue
        if current != item["previous"]:
            raise U.UpdateError("different_base", item["path"])
        result.append(item)
    return result


def discover(root, fetcher=U.fetch, keys=None):
    current = installed(root)
    info = U.published_release(current, fetcher)
    assets = info.pop("assets", [])
    if info["code"] != "available":
        return info
    tag = info["tag"]
    info["choices"] = []
    trust = U.TRUSTED_KEYS if keys is None else keys
    if not trust:
        info["code"] = "signing_unavailable"
        return info
    names = {item.get("name") for item in assets if isinstance(item, dict) and isinstance(item.get("name"), str)}
    if not {U.MANIFEST, U.SIGNATURE} <= names:
        info["code"] = "unsigned_release"
        return info
    try:
        raw, signature = (fetcher(U.asset_url(tag, name)) for name in (U.MANIFEST, U.SIGNATURE))
        U.authenticate(raw, signature, trust)
        data = U.manifest(raw, tag)
        if data["compatibility"].get("scope") == U.RUNTIME_COMPAT_SCOPE:
            info["code"] = "runtime_migration_required"
            info["migration"] = data["compatibility"]
            return info
        for item in U.select_assets(data, current, assets):
            try:
                operations(root_owner(root), item)
            except U.UpdateError as exc:
                if exc.code != "different_base":
                    raise
            else:
                info["choices"].append({key: item[key] for key in ("name", "kind", "size", "sha256")})
        if not info["choices"]:
            info["code"] = "different_base"
    except U.UpdateError as exc:
        info["code"] = exc.code
    return info


def save_metadata(journal, raw, signature):
    atomic_data(U.child(journal.directory, U.MANIFEST), data=raw)
    atomic_data(U.child(journal.directory, U.SIGNATURE), data=signature)


def load_plan(journal, keys=None):
    raw = U.child(journal.directory, U.MANIFEST).read_bytes()
    signature = U.child(journal.directory, U.SIGNATURE).read_bytes()
    U.authenticate(raw, signature, keys)
    data = U.manifest(raw, journal.data["tag"])
    choices = U.select_assets(data, journal.data["base"])
    chosen = next((item for item in choices if item["name"] == journal.data["asset"]), None)
    if chosen is None:
        raise U.UpdateError("invalid_manifest")
    return data, chosen


def extract_selected(packet, journal, asset, emit):
    with zipfile.ZipFile(packet) as bundle:
        entries = U.zip_index(bundle)
        allowed = {item["path"].lower() for item in asset["files"]}
        if asset["kind"] == "incremental" and entries.keys() != allowed:
            raise U.UpdateError("unsafe_archive", "Unexpected incremental archive contents")
        for index, item in enumerate(asset["files"], 1):
            entry = entries.get(item["path"].lower())
            if not entry or entry.filename != item["path"] or entry.file_size != item["size"]:
                raise U.UpdateError("unsafe_archive", "Signed file absent or size differs")
            target = U.child(journal.directory, "new/" + item["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as source, target.open("wb") as out:
                sha = hashlib.sha256()
                while block := source.read(256 * 1024):
                    sha.update(block)
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
            if sha.hexdigest() != item["sha256"]:
                raise U.UpdateError("incorrect_hash", item["path"])
            emit("Staged", index, len(asset["files"]))


def check_space(journal, asset, changes, include_download):
    old_bytes = sum(U.child(journal.root, item["path"]).stat().st_size for item in changes if item["previous"] is not None)
    required = sum(item["size"] for item in asset["files"]) + old_bytes + max(
        (item["size"] for item in changes), default=0) + (asset["size"] if include_download else 0)
    if old_bytes > LIMIT or shutil.disk_usage(journal.root).free < required + 16 * 1024**2:
        raise U.UpdateError("insufficient_space")


def download(packet, url, asset, cancel, emit, opener=U.url_stream):
    sha, count = hashlib.sha256(), 0
    partial = packet.with_suffix(".partial")
    try:
        with opener(url) as response, partial.open("wb") as stream:
            emit("Downloading", 0, asset["size"])
            while block := response.read(256 * 1024):
                if cancel():
                    raise U.UpdateError("canceled")
                count += len(block)
                if count > asset["size"]:
                    raise U.UpdateError("incorrect_hash", "Asset size limit exceeded")
                sha.update(block)
                stream.write(block)
                emit("Downloading", count, asset["size"])
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(partial, packet)
    finally:
        partial.unlink(missing_ok=True)
    return count, sha.hexdigest()


def clear_workspace(journal):
    """Remove only our fixed staging artifacts. Do not recurse into reparse points."""
    def remove_tree(path):
        U.reject_link(path)
        if path.is_dir():
            with os.scandir(path) as it:
                children = [Path(item.path) for item in it]
            for child_path in children:
                remove_tree(child_path)
            path.rmdir()
        else:
            path.unlink(missing_ok=True)

    for name in ("new", "backup", "bootstrap"):
        remove_tree(U.child(journal.directory, name))
    for name in ("package.zip", "package.partial", U.MANIFEST, U.SIGNATURE, "ack.json"):
        U.child(journal.directory, name).unlink(missing_ok=True)


def prepare(root, tag, name, expected, cancel, emit, fetcher=U.fetch, opener=U.url_stream, keys=None):
    journal = Journal(root, create=True)
    with lock(journal.directory):
        previous = Journal(journal.root)
        if previous.data.get("state") in RECOVERABLE:
            raise U.UpdateError("recovery_required")
        if is_process_running("xc3.exe"):
            raise U.UpdateError("game_running")
        if not (U.TRUSTED_KEYS if keys is None else keys):
            raise U.UpdateError("signing_unavailable")
        info = U.published_release(installed(journal.root), fetcher)
        if info.get("tag") != tag or info.get("code") != "available":
            raise U.UpdateError("different_release")
        raw, sig = (fetcher(U.asset_url(tag, item)) for item in (U.MANIFEST, U.SIGNATURE))
        U.authenticate(raw, sig, keys)
        data = U.manifest(raw, tag)
        if data["compatibility"].get("scope") == U.RUNTIME_COMPAT_SCOPE:
            raise U.UpdateError("runtime_migration_required", "This release updates the native runtime and requires extracting the full package")
        asset = next((item for item in U.select_assets(data, installed(journal.root), info["assets"])
                      if item["name"] == name and item["sha256"] == expected), None)
        if asset is None:
            raise U.UpdateError("different_release")
        changes = operations(journal.root, asset)
        check_space(journal, asset, changes, True)
        clear_workspace(journal)
        journal.data = {}
        journal.set("Downloading", tag=tag, base=installed(journal.root), asset=name, expected_sha256=expected,
                    token=secrets.token_hex(24), paths=[item["path"] for item in changes])
        try:
            save_metadata(journal, raw, sig)
            packet = U.child(journal.directory, "package.zip")
            size, actual = download(packet, U.asset_url(tag, name), asset, cancel, emit, opener)
            journal.set("Downloaded", actual_sha256=actual)
            if size != asset["size"] or actual != expected:
                raise U.UpdateError("incorrect_hash")
            journal.set("Verified")
            if cancel():
                raise U.UpdateError("canceled")
            def stage_progress(state, done, total):
                if cancel():
                    raise U.UpdateError("canceled")
                emit(state, done, total)
            extract_selected(packet, journal, asset, stage_progress)
            info = read(U.child(journal.directory, "new/BUILD_INFO.json"))
            if (not isinstance(info, dict) or U.version_key(info.get("launcher_version")) != U.version_key(tag)
                    or info.get("source_commit") != data["source_commit"]):
                raise U.UpdateError("invalid_manifest", "Version receipt does not match the signed release")
            bootstrap = U.child(journal.directory, "bootstrap")
            bootstrap.mkdir()
            for name in WORKER:
                atomic_data(U.child(bootstrap, name), source=U.child(journal.root, f"launcher/{name}"))
            journal.set(STAGED)
        except (OSError, U.UpdateError, zipfile.BadZipFile, RuntimeError) as exc:
            journal.set("Rolled back", error=getattr(exc, "code", "update_failed"), rollback="no managed files changed")
            clear_workspace(journal)
            raise
        return journal.diagnostics()


def validate_changes(journal, asset):
    signed = {item["path"]: item for item in asset["files"]}
    changed = journal.data["paths"]
    if not isinstance(changed, list) or any(not isinstance(path, str) or path not in signed for path in changed):
        raise U.UpdateError("invalid_manifest")
    if len(set(changed)) != len(changed):
        raise U.UpdateError("invalid_manifest")
    return [signed[path] for path in changed]


def rollback(journal, asset):
    journal.set("Rolling back")
    try:
        for item in reversed(validate_changes(journal, asset)):
            target = U.child(journal.root, item["path"])
            actual = current_sha(target)
            if actual == item["previous"]:
                continue
            if actual != item["sha256"]:
                raise U.UpdateError("recovery_required", item["path"])
            if item["previous"] is None:
                target.unlink()
            else:
                backup = U.child(journal.directory, "backup/" + item["path"])
                if current_sha(backup) != item["previous"]:
                    raise U.UpdateError("recovery_required", item["path"])
                atomic_data(target, source=backup)
            if current_sha(target) != item["previous"]:
                raise U.UpdateError("recovery_required", item["path"])
        journal.set("Rolled back", rollback="verified")
    except (OSError, U.UpdateError):
        journal.set("Recovery required", rollback="incomplete")
        raise


def apply_files(journal, asset, changed, replace=atomic_data):
    for item in changed:
        target = U.child(journal.root, item["path"])
        source = U.child(journal.directory, "new/" + item["path"])
        if current_sha(source) != item["sha256"] or current_sha(target) != item["previous"]:
            raise U.UpdateError("incorrect_hash", item["path"])
        if item["previous"] is not None:
            backup = U.child(journal.directory, "backup/" + item["path"])
            backup.parent.mkdir(parents=True, exist_ok=True)
            atomic_data(backup, source=target)
            if current_sha(backup) != item["previous"]:
                raise U.UpdateError("incorrect_hash", item["path"])
    journal.set("Applying")
    for item in changed:
        target = U.child(journal.root, item["path"])
        if current_sha(target) != item["previous"]:
            raise U.UpdateError("different_base", item["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        replace(target, source=U.child(journal.directory, "new/" + item["path"]))
    journal.set("Verifying")
    verify_installed(journal, asset)


def verify_installed(journal, asset):
    for item in asset["files"]:
        if current_sha(U.child(journal.root, item["path"])) != item["sha256"]:
            raise U.UpdateError("incorrect_hash", item["path"])


def wait_launcher(pid, expected):
    if pid <= 0:
        raise U.UpdateError("wrong_launcher")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k.OpenProcess(0x101000, False, pid)
    if not handle:
        if ctypes.get_last_error() != 87:  # no process with this PID
            raise U.UpdateError("wrong_launcher")
        return
    try:
        image = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(image))
        if not k.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)) or Path(image.value).resolve() != expected.resolve():
            raise U.UpdateError("wrong_launcher")
        if k.WaitForSingleObject(handle, 35000) != 0:
            raise U.UpdateError("launcher_busy")
    finally:
        k.CloseHandle(handle)


def start_launcher(journal, args=()):
    exe = U.child(journal.root, EXE)
    return subprocess.Popen([str(exe), *args], cwd=journal.root)


def startup_acknowledged(journal):
    data = read(U.child(journal.directory, "ack.json"))
    return isinstance(data, dict) and secrets.compare_digest(str(data.get("token")), journal.data["token"])


def update_helper(root, pid, keys=None, wait=wait_launcher, start=start_launcher, running=is_process_running,
                  startup_timeout=45, replace=atomic_data):
    journal = Journal(root)
    with lock(journal.directory):
        journal = Journal(root)
        if journal.data.get("state") != STAGED:
            raise U.UpdateError("recovery_required")
        wait(pid, U.child(journal.root, EXE))
        process, asset = None, None
        try:
            if running("xc3.exe"):
                raise U.UpdateError("game_running")
            if running(EXE):
                raise U.UpdateError("launcher_busy")
            data, asset = load_plan(journal, keys)
            current = U.version_key(installed(journal.root))
            if U.version_key(data["version"]) <= current:
                raise U.UpdateError("downgrade_blocked")
            if U.version_key(journal.data["base"]) != current:
                raise U.UpdateError("different_base")
            changed = validate_changes(journal, asset)
            if operations(journal.root, asset) != changed:
                raise U.UpdateError("different_base")
            check_space(journal, asset, changed, False)
            apply_files(journal, asset, changed, replace)
            journal.set("Pending startup confirmation")
            process = start(journal, ("--update-confirm", journal.data["token"]))
            deadline = time.monotonic() + startup_timeout
            while not startup_acknowledged(journal):
                if time.monotonic() >= deadline or process.poll() is not None:
                    raise U.UpdateError("startup_failed")
                time.sleep(0.15)
            if process.poll() not in (None, 0):
                raise U.UpdateError("startup_failed")
            verify_installed(journal, asset)
            journal.set("Committed")
        except (OSError, U.UpdateError) as exc:
            if process is not None and process.poll() is None:
                process.terminate()  # only the launcher process this helper created
                process.wait(timeout=10)
            journal.set(journal.data["state"], error=getattr(exc, "code", "update_failed"),
                        error_code=getattr(exc, "winerror", None) or getattr(exc, "errno", None))
            if journal.data["state"] in RECOVERABLE:
                rollback(journal, asset)
            else:
                journal.set("Rolled back", rollback="no managed files changed")
            if not running(EXE):
                start(journal)
        try:
            clear_workspace(journal)
        except OSError:
            pass  # a later retry can clear locked staging after a terminal result
        return journal.diagnostics()


def recover(root, keys=None, start=start_launcher, running=is_process_running, closed_pid=None):
    journal = Journal(root)
    with lock(journal.directory):
        journal = Journal(root)
        state = journal.data.get("state")
        if state not in RECOVERABLE:
            return journal.diagnostics()
        if closed_pid is not None:
            wait_launcher(closed_pid, U.child(journal.root, EXE))
        if running("xc3.exe") or running(EXE):
            raise U.UpdateError("launcher_busy")
        _, asset = load_plan(journal, keys)
        if state == "Pending startup confirmation" and startup_acknowledged(journal):
            try:
                verify_installed(journal, asset)
            except (OSError, U.UpdateError):
                rollback(journal, asset)
            else:
                journal.set("Committed")
        else:
            rollback(journal, asset)
        start(journal)
        try:
            clear_workspace(journal)
        except OSError:
            pass
        return journal.diagnostics()
