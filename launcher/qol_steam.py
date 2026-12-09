"""Standard Windows Steam non-Steam shortcuts, with lossless known-wire parsing."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct
import zlib

from qol_update import UpdateError, canonical, child, reject_link
from qol_transaction import atomic_data, lock
from win_process import is_process_running

NAME = "Xenoblade Chronicles 3 — Project Ouroboros"
OPTIONS = "--steam-play"
MAX_VDF = 16 * 1024**2
END = 8


@dataclass
class Field:
    wire: int
    key: bytes
    value: bytes | list[Field]


class Parser:
    def __init__(self, data):
        if len(data) > MAX_VDF:
            raise UpdateError("steam_invalid", "Shortcuts database exceeds size limit")
        self.data, self.offset, self.count = data, 0, 0

    def take(self, length):
        end = self.offset + length
        if end > len(self.data):
            raise UpdateError("steam_invalid", "Truncated binary KeyValues")
        block = self.data[self.offset:end]
        self.offset = end
        return block

    def string(self):
        end = self.data.find(b"\0", self.offset)
        if end == -1:
            raise UpdateError("steam_invalid", "Unterminated KeyValues string")
        return self.take(end - self.offset + 1)[:-1]

    def fields(self, depth=0):
        if depth > 24:
            raise UpdateError("steam_invalid", "Shortcuts nesting limit exceeded")
        result = []
        while True:
            wire = self.take(1)[0]
            if wire == END:
                return result
            self.count += 1
            if self.count > 160000:
                raise UpdateError("steam_invalid", "Shortcuts field limit exceeded")
            key = self.string()
            if wire == 0:
                value = self.fields(depth + 1)
            elif wire == 1:
                value = self.string() + b"\0"
            elif wire in (2, 3, 4, 6, 7, 10):
                value = self.take(8 if wire in (7, 10) else 4)
            elif wire == 5:
                units = self.take(2)
                value = units + self.take(2 * struct.unpack("<H", units)[0])
            else:
                raise UpdateError("steam_invalid", "Unsupported binary KeyValues wire type")
            result.append(Field(wire, key, value))


def decode(data):
    if not data:
        root = Field(0, b"shortcuts", [])
        return [root], root.value
    parser = Parser(data)
    root = parser.fields()
    if parser.offset != len(data) or len(root) != 1 or root[0].wire != 0 or root[0].key.lower() != b"shortcuts":
        raise UpdateError("steam_invalid", "Unexpected shortcuts file root")
    entries = root[0].value
    keys = set()
    for field in entries:
        if field.wire != 0 or not field.key.isdigit() or field.key in keys:
            raise UpdateError("steam_invalid", "Invalid or duplicate shortcut entry index")
        keys.add(field.key)
    return root, entries


def encode(fields):
    parts = []
    for field in fields:
        parts.append(bytes([field.wire]) + field.key + b"\0")
        parts.append(encode(field.value) if field.wire == 0 else field.value)
    return b"".join(parts) + bytes([END])


def strings(fields, name):
    return [f.value[:-1].decode("utf-8", errors="replace") for f in fields if f.wire == 1 and f.key.lower() == name]


def own(fields):
    return NAME in strings(fields, b"appname") and OPTIONS in strings(fields, b"launchoptions")


def set_field(fields, entry):
    matches = [field for field in fields if field.key.lower() == entry.key.lower()]
    if len(matches) > 1:
        raise UpdateError("steam_invalid", "Ambiguous owned shortcut fields")
    if matches:
        matches[0].wire, matches[0].value = entry.wire, entry.value
    else:
        fields.append(entry)


def requested(root):
    root = canonical(root)
    exe = child(root, "xc3-launcher.exe")
    if not exe.is_file():
        raise UpdateError("unsafe_destination")
    icon = child(root, "assets/branding/ouroboros.ico")
    text = {b"AppName": NAME, b"Exe": f'"{exe}"', b"StartDir": f'"{root}"',
            b"icon": str(icon if icon.is_file() else exe), b"LaunchOptions": OPTIONS}
    return text


def revise(data, values, mode):
    if mode not in ("add", "remove", "status"):
        raise UpdateError("steam_invalid")
    tree, entries = decode(data)
    existing = [entry for entry in entries if own(entry.value)]
    if len(existing) > 1:
        raise UpdateError("steam_duplicate", "More than one owned shortcut already exists")
    if mode == "status":
        return data, "steam_present" if existing else "steam_absent"
    if mode == "remove":
        if not existing:
            return data, "steam_absent"
        entries.remove(existing[0])
        return encode(tree), "steam_removed"
    if existing:
        fields = existing[0].value
    else:
        used = {int(entry.key) for entry in entries}
        key = next(i for i in range(len(used) + 1) if i not in used)
        appid = zlib.crc32((values[b"Exe"] + values[b"AppName"]).encode()) | 0x80000000
        fields = [Field(2, b"appid", struct.pack("<I", appid)),
                  Field(2, b"AllowDesktopConfig", struct.pack("<I", 1)),
                  Field(2, b"AllowOverlay", struct.pack("<I", 1)),
                  Field(0, b"tags", [])]
        entries.append(Field(0, str(key).encode(), fields))
    for name, value in values.items():
        set_field(fields, Field(1, name, value.encode("utf-8") + b"\0"))
    output = encode(tree)
    return output, ("steam_up_to_date" if output == data else "steam_updated") if existing else "steam_added"


def registry_paths():
    import winreg
    result = []
    queries = ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath", 0),
               (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath", winreg.KEY_WOW64_32KEY),
               (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath", winreg.KEY_WOW64_64KEY))
    for hive, key, value, view in queries:
        try:
            with winreg.OpenKey(hive, key, access=winreg.KEY_READ | view) as entry:
                text, kind = winreg.QueryValueEx(entry, value)
                if kind == winreg.REG_SZ and isinstance(text, str):
                    result.append(Path(text))
        except OSError:
            pass
    return result


def accounts(candidates=None):
    result, visited = [], set()
    for candidate in registry_paths() if candidates is None else candidates:
        if not candidate.is_absolute() or not candidate.is_dir():
            continue
        try:
            root = canonical(candidate)
            if root in visited or not child(root, "steam.exe").is_file():
                continue
            userdata = child(root, "userdata")
            if not userdata.is_dir():
                continue
            visited.add(root)
            for path in sorted(userdata.iterdir()):
                if not path.name.isascii() or not path.name.isdigit() or path.name == "0" or len(path.name) > 10:
                    continue
                reject_link(path)
                if path.is_dir() and child(path, "config").is_dir():
                    token = hashlib.sha256((str(root).casefold() + "\0" + path.name).encode()).hexdigest()
                    result.append((token, path.name[-4:], child(path, "config")))
        except (OSError, UpdateError):
            continue
    return result


def steam_accounts(candidates=None):
    records = accounts(candidates)
    return {"code": "steam_accounts" if records else "steam_unavailable",
            "accounts": [{"token": token, "suffix": suffix} for token, suffix, _ in records]}


def read_database(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_VDF + 1)
    except FileNotFoundError:
        return b""
    if len(data) > MAX_VDF:
        raise UpdateError("steam_invalid")
    return data


def change(root, token, action, candidates=None, running=is_process_running):
    records = {key: folder for key, _, folder in accounts(candidates)}
    if token not in records:
        raise UpdateError("steam_unavailable")
    folder = records[token]
    file = child(folder, "shortcuts.vdf")
    if action == "status":
        return {"code": revise(read_database(file), requested(root), action)[1]}
    if running("steam.exe"):
        raise UpdateError("steam_running")
    with lock(folder, ".ouroboros-shortcuts.lock"):
        original = read_database(file)
        revised, status = revise(original, requested(root), action)
        if revised != original:
            if running("steam.exe") or read_database(file) != original:
                raise UpdateError("steam_running")
            if file.exists():
                atomic_data(child(folder, "shortcuts.ouroboros-backup.vdf"), data=original)
            if running("steam.exe") or read_database(file) != original:
                raise UpdateError("steam_running")
            atomic_data(file, data=revised)
        return {"code": status}
