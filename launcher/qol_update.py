"""Published preview discovery and authenticated launcher update metadata."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REPO = "Cybermoon14/xc3-ns2-recomp"
API = f"https://api.github.com/repos/{REPO}/releases"
RELEASES = f"https://github.com/{REPO}/releases"
MANIFEST = "ouroboros-update-v1.json"
SIGNATURE = "ouroboros-update-v1.sig"
UPDATER = "0.2.2-preview"
LAUNCHER_COMPAT = {"scope": "launcher", "migrations": [], "invalidates": [], "rollback": "copy-before-replace"}
RUNTIME_COMPAT_SCOPE = "launcher+runtime"
TRUSTED_KEYS = {
    'ouroboros-43d15f7e6d803843131bc680': ('w/aussvGQ6beov0aKx5VX0OibS3VsYVSMpfAN5vUuEc1HJpHYODuS4cchgoINemx9sa2sMr/GP1XGnA+LKLae9d2VOQhj40iKwdJmKSW/O2UAUHPiZhjXAg12RsL0JYAFoXzxzd8aZT7U6oyBOjnkJx5OjaenVeE+b+3Bz9oHaEisPT8wOOJUCCMd22k3np3mnQAtPN7d7wU/38mMchllJQAI4BiKWA4kV70z9HNp+Ao0tSMJauWPVpO3gwZK/l9gZYhpSRon0n3VduKXtvDHZpL8Z2AE9ndnBdh5WeUzinDOqxPANUrvmDRPsir6HlhjOfUr41dKzIhXV1GFaGy2VvhOGqdKDRG7OJN/ZtJ39wuaHMLlptd2iw+82/4UrhVLmF7C+jw3p+NK7Rh9a9FbNYwAezuMAJX/RYETON8t4ERGEAqbi3CmLAekrZTY6WIlETP9vG3+wcJOX2kF8x8Z5mfDBnZmaf8YkqU/8hmSqFmLpsHVN17OhANrFobldU1', 'AQAB'),
}
MAX_META = 4 * 1024**2
MAX_ASSET = 1024**3
HEX = re.compile(r"[0-9a-f]{64}\Z")
VERSION = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([\da-zA-Z-]+(?:\.[\da-zA-Z-]+)*))?(?:\+[\da-zA-Z-]+(?:\.[\da-zA-Z-]+)*)?\Z")
SAFE_PART = re.compile(r'[^<>:"/\\|?*\x00-\x1f]+?\Z')
WINDOWS_DEVICES = {"con", "prn", "aux", "nul", "conin$", "conout$", "com¹", "com²", "com³", "lpt¹", "lpt²", "lpt³", *(f"com{i}" for i in range(1, 10)),
                   *(f"lpt{i}" for i in range(1, 10))}
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class UpdateError(ValueError):
    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise UpdateError("invalid_manifest", "Duplicate JSON key")
        obj[key] = value
    return obj


def parse(raw):
    if len(raw) > MAX_META:
        raise UpdateError("invalid_manifest", "Metadata exceeds the permitted size")
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: None)
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError("invalid_manifest", "Invalid JSON metadata") from exc


def version_key(value):
    if not isinstance(value, str) or len(value) > 90 or not (match := VERSION.fullmatch(value)):
        raise UpdateError("invalid_manifest", "Invalid semantic version")
    parts = match.group(4)
    pre = []
    for part in parts.split(".") if parts else ():
        if part.isdigit() and len(part) > 1 and part.startswith("0"):
            raise UpdateError("invalid_manifest", "Invalid numeric prerelease identifier")
        pre.append((0, int(part)) if part.isdigit() else (1, part))
    return (*map(int, match.group(1, 2, 3)), parts is None, tuple(pre))


def safe_path(name):
    if not isinstance(name, str) or not name or len(name) > 240:
        raise UpdateError("unsafe_path", "Invalid package path length")
    parts = name.split("/")
    for part in parts:
        if (not SAFE_PART.fullmatch(part) or part in (".", "..") or part.endswith((".", " "))
                or part.split(".")[0].lower() in WINDOWS_DEVICES):
            raise UpdateError("unsafe_path", "Invalid Windows path")
    return name


def managed(name):
    parts = safe_path(name).split("/")
    leaf = parts[-1].lower()
    if len(parts) == 1:
        return (leaf in {"build_info.json", "sha256sums.txt", "readme.md", "changelog.md", "quickstart.txt",
                         "xc3-launcher.exe", "xc3-launcher.dll", "xc3-launcher.deps.json",
                         "xc3-launcher.runtimeconfig.json", "dependencies.json"}
                or bool(re.fullmatch(r"(?:system|microsoft|presentation|windowsbase|accessibility|reachframework|ui automation|uiautomation|netstandard|mscorlib|clr|coreclr|hostfxr|hostpolicy|wpfgfx|vcruntime|penimc|directwrite|d3dcompiler|msquic|createdump)[\w.-]*\.dll", leaf)))
    if len(parts) == 2:
        group = parts[0].lower()
        if group == "launcher":
            return (leaf.endswith((".py", ".ps1", ".cs", ".xaml", ".csproj", ".json", ".tsv", ".txt"))
                    and leaf not in {"launcher.paths.json", "launcher.user.json", "toolchain.local.json"})
        if group == "docs":
            return leaf.endswith((".md", ".txt"))
        if group == "localization":
            return leaf in {"en-us.json", "pt-br.json", "ja-jp.json", "es-es.json", "zh-cn.json"}
        return bool(re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})?", group)) and leaf.endswith(".resources.dll")
    return len(parts) == 3 and parts[0:2] == ["assets", "branding"] and leaf in {"ouroboros.ico", "ouroboros-logo.png"}


def reject_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & REPARSE:
        raise UpdateError("unsafe_path", "Reparse point or symbolic link")


def _win32_long_path(path):
    if os.name != "nt":
        return path
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    kernel32.GetLongPathNameW.restype = wintypes.DWORD
    text = str(path)
    buf = ctypes.create_unicode_buffer(max(32768, len(text) + 260))
    count = kernel32.GetLongPathNameW(text, buf, len(buf))
    if count > len(buf):
        buf = ctypes.create_unicode_buffer(count + 1)
        count = kernel32.GetLongPathNameW(text, buf, len(buf))
    if count == 0:
        raise UpdateError("unsafe_path", "Unexpected canonical path")
    return Path(buf.value)


def canonical(path):
    raw_text = os.fspath(path)
    path = Path(os.path.abspath(raw_text))
    if os.name == "nt" and (raw_text.startswith("\\\\") or str(path).startswith("\\\\")):
        raise UpdateError("unsafe_path", "Network or device paths are unsupported")
    for item in (*reversed(path.parents), path):
        reject_link(item)
    existing = path
    missing = []
    while not existing.exists():
        if existing == existing.parent:
            raise UpdateError("unsafe_path", "Unexpected canonical path")
        missing.append(existing.name)
        existing = existing.parent
    if missing:
        safe_path("/".join(reversed(missing)))
    resolved = existing.resolve()
    if _win32_long_path(existing) != resolved:
        raise UpdateError("unsafe_path", "Unexpected canonical path")
    reject_link(resolved)
    for segment in reversed(missing):
        resolved = resolved / segment
        reject_link(resolved)
    return resolved


def child(root, relative):
    path = root.joinpath(*safe_path(relative).split("/"))
    for parent in reversed(path.parents):
        if parent == root or parent.is_relative_to(root):
            reject_link(parent)
    reject_link(path)
    return path


def hash_value(value, optional=False):
    return (optional and value is None) or (isinstance(value, str) and HEX.fullmatch(value))


def bounded_size(value, limit=MAX_ASSET):
    return type(value) is int and 0 < value <= limit


def asset_url(tag, filename):
    return f"{RELEASES}/download/{urllib.parse.quote(tag, safe='')}/{urllib.parse.quote(filename, safe='')}"


def permitted_url(url):
    uri = urllib.parse.urlsplit(url)
    if uri.scheme != "https" or uri.username or uri.password or uri.port not in (None, 443) or uri.fragment:
        return False
    if uri.hostname == "api.github.com":
        return uri.path == urllib.parse.urlsplit(API).path
    if uri.hostname == "github.com":
        return uri.path.startswith(f"/{REPO}/releases/download/")
    return uri.hostname in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            valid = permitted_url(newurl)
        except ValueError:
            valid = False
        if not valid:
            raise UpdateError("untrusted_source", "Redirect target rejected")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@contextmanager
def url_stream(url):
    if not permitted_url(url):
        raise UpdateError("untrusted_source")
    req = urllib.request.Request(url, headers={"User-Agent": "Project-Ouroboros-Updater/1",
                                              "Accept": "application/json" if url.startswith(API) else "*/*"})
    try:
        with urllib.request.build_opener(SafeRedirect()).open(req, timeout=12) as response:
            if not permitted_url(response.geturl()):
                raise UpdateError("untrusted_source")
            yield response
    except urllib.error.HTTPError as exc:
        limited = exc.code == 429 or (exc.code == 403 and
                    (exc.headers.get("X-RateLimit-Remaining") == "0" or exc.headers.get("Retry-After")))
        retry = exc.headers.get("Retry-After", "") if limited else ""
        raise UpdateError("rate_limited" if limited else "api_error",
                          f"HTTP {exc.code}" + (f" / retry in {retry} s" if retry.isdecimal() else "")) from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise UpdateError("offline") from exc


def fetch(url):
    with url_stream(url) as response:
        raw = response.read(MAX_META + 1)
    if len(raw) > MAX_META:
        raise UpdateError("invalid_manifest")
    return raw


def rsa_check(raw, signature, modulus, exponent):
    """RSA PKCS#1 SHA-256 verification via Windows CNG."""
    if os.name != "nt" or len(modulus) < 256 or len(signature) != len(modulus):
        return False
    cng = ctypes.WinDLL("bcrypt")
    H, P, W, U = ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32
    prototypes = {
        "BCryptOpenAlgorithmProvider": [ctypes.POINTER(H), W, W, U],
        "BCryptImportKeyPair": [H, H, W, ctypes.POINTER(H), P, U, U],
        "BCryptVerifySignature": [H, P, P, U, P, U, U],
        "BCryptDestroyKey": [H],
        "BCryptCloseAlgorithmProvider": [H, U],
    }
    for name, args in prototypes.items():
        getattr(cng, name).argtypes = args
        getattr(cng, name).restype = ctypes.c_long
    alg, key = H(), H()
    if cng.BCryptOpenAlgorithmProvider(ctypes.byref(alg), "RSA", None, 0):
        return False
    try:
        blob = struct.pack("<6I", 0x31415352, 8 * len(modulus), len(exponent), len(modulus), 0, 0) + exponent + modulus
        digest_bytes = hashlib.sha256(raw).digest()
        padding = W("SHA256")
        if cng.BCryptImportKeyPair(alg, None, "RSAPUBLICBLOB", ctypes.byref(key), blob, len(blob), 0):
            return False
        return not cng.BCryptVerifySignature(key, ctypes.byref(padding), digest_bytes, len(digest_bytes),
                                             signature, len(signature), 2)
    finally:
        if key:
            cng.BCryptDestroyKey(key)
        cng.BCryptCloseAlgorithmProvider(alg, 0)


def authenticate(raw, detached, keys=None):
    keys = TRUSTED_KEYS if keys is None else keys
    if not keys:
        raise UpdateError("signing_unavailable")
    info = parse(detached)
    if not isinstance(info, dict) or set(info) != {"key_id", "signature", "algorithm"}:
        raise UpdateError("bad_signature")
    if info["algorithm"] != "rsa-pkcs1-sha256" or not isinstance(info["key_id"], str) or info["key_id"] not in keys:
        raise UpdateError("bad_signature")
    try:
        signature = base64.b64decode(info["signature"], validate=True)
        modulus, exponent = (base64.b64decode(part, validate=True) for part in keys[info["key_id"]])
    except (TypeError, ValueError) as exc:
        raise UpdateError("bad_signature") from exc
    if not rsa_check(raw, signature, modulus, exponent):
        raise UpdateError("bad_signature")


def manifest(raw, tag):
    data = parse(raw)
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1:
        raise UpdateError("invalid_manifest", "Unsupported manifest schema")
    expected = {"schema", "version", "source_commit", "min_updater", "platform", "compatibility", "assets"}
    if set(data) != expected or data["version"] != tag or data["platform"] != "windows-x64" or not re.fullmatch(
            r"[a-f0-9]{40}", str(data["source_commit"])):
        raise UpdateError("invalid_manifest", "Unexpected release, platform, or commit")
    version_key(tag)
    if version_key(data["min_updater"]) > version_key(UPDATER):
        raise UpdateError("incompatible_update", "A newer updater is required")
    compat = data["compatibility"]
    is_launcher_scope = compat == LAUNCHER_COMPAT
    is_runtime_scope = (
        isinstance(compat, dict)
        and set(compat) == {"scope", "migrations", "invalidates", "rollback"}
        and compat["scope"] == RUNTIME_COMPAT_SCOPE
        and isinstance(compat["migrations"], list)
        and bool(compat["migrations"])
        and all(isinstance(m, str) and m for m in compat["migrations"])
        and isinstance(compat["invalidates"], list)
        and all(isinstance(i, str) and i for i in compat["invalidates"])
        and compat["rollback"] in ("backup-and-restore", "copy-before-replace")
    )
    if not is_launcher_scope and not is_runtime_scope:
        raise UpdateError("incompatible_update", "This update requires a manual installation or migration")
    if not isinstance(data["assets"], list) or not 1 <= len(data["assets"]) <= 12:
        raise UpdateError("invalid_manifest", "Invalid update asset count")
    if is_runtime_scope and len(data["assets"]) != 1:
        raise UpdateError("invalid_manifest", "Runtime migration manifests must list only the full package")
    used = set()
    for asset in data["assets"]:
        if not isinstance(asset, dict) or set(asset) != {"name", "kind", "from", "size", "sha256", "files"}:
            raise UpdateError("invalid_manifest", "Invalid update asset")
        name = safe_path(asset["name"])
        allowed_kinds = ("full",) if is_runtime_scope else ("incremental", "full")
        if ("/" in name or not name.lower().endswith(".zip") or name.lower() in used or
            asset["kind"] not in allowed_kinds or not bounded_size(asset["size"]) or
            not hash_value(asset["sha256"])):
            raise UpdateError("invalid_manifest", "Invalid asset identity")
        used.add(name.lower())
        if not isinstance(asset["from"], list) or not 1 <= len(asset["from"]) <= 20:
            raise UpdateError("invalid_manifest", "Invalid update base versions")
        base = [version_key(value) for value in asset["from"]]
        if len(set(base)) != len(base) or any(value >= version_key(tag) for value in base):
            raise UpdateError("invalid_manifest", "Invalid version ordering")
        if is_runtime_scope:
            if asset["files"] != []:
                raise UpdateError("invalid_manifest", "Runtime migration assets must not list launcher-only delta files")
            continue
        if not isinstance(asset["files"], list) or not 1 <= len(asset["files"]) <= 2048:
            raise UpdateError("invalid_manifest", "Invalid managed file count")
        seen = set()
        for item in asset["files"]:
            if not isinstance(item, dict) or set(item) != {"path", "size", "sha256", "previous"}:
                raise UpdateError("invalid_manifest", "Invalid managed file record")
            path = safe_path(item["path"])
            if (not managed(path) or path.lower() in seen or not hash_value(item["previous"], True)
                    or not hash_value(item["sha256"]) or not bounded_size(item["size"])):
                raise UpdateError("invalid_manifest", "Invalid managed file identity")
            seen.add(path.lower())
        if "build_info.json" not in seen or sum(item["size"] for item in asset["files"]) > MAX_ASSET:
            raise UpdateError("invalid_manifest", "Managed version receipt missing or expanded update exceeds limit")
    return data


def published_release(current, fetcher=fetch):
    records = parse(fetcher(f"{API}?per_page=50"))
    if not isinstance(records, list):
        raise UpdateError("api_error", "Unexpected releases response")
    options = []
    for record in records:
        if (not isinstance(record, dict) or record.get("draft") is not False or record.get("prerelease") is not True
                or not record.get("published_at")):
            continue
        tag = record.get("tag_name")
        try:
            key = version_key(tag)
        except UpdateError:
            continue
        if key[3] or not re.match(r"preview(?:[.-]|$)", tag.removeprefix("v").split("-", 1)[1]):
            continue
        assets = [a for a in record.get("assets", []) if isinstance(a, dict)]
        names = {a.get("name") for a in assets if isinstance(a.get("name"), str)}
        if MANIFEST not in names and f"xc3-ns2-recomp-{tag}-windows-x64.zip" not in names:
            continue
        options.append((key, record))
    if not options:
        return {"code": "no_release", "current": current}
    key, record = max(options, key=lambda item: item[0])
    tag = record["tag_name"]
    full = next((asset for asset in record.get("assets", []) if isinstance(asset, dict) and
                 asset.get("name") == f"xc3-ns2-recomp-{tag}-windows-x64.zip" and bounded_size(asset.get("size"))), {})
    return {"code": "available" if key > version_key(current) else "up_to_date",
            "full_size": full.get("size"),
            "current": current, "tag": tag, "published": str(record["published_at"])[:32],
            "notes": str(record.get("body") or "")[:16000], "url": f"{RELEASES}/tag/{tag}",
            "assets": record.get("assets", [])}


def select_assets(data, current, api_assets=None):
    available = []
    for asset in data["assets"]:
        if version_key(current) not in [version_key(item) for item in asset["from"]]:
            continue
        if api_assets is not None:
            matched = [row for row in api_assets if isinstance(row, dict) and row.get("name") == asset["name"]]
            if len(matched) != 1:
                continue
            info = matched[0]
            if info.get("size") != asset["size"] or info.get("digest") not in (None, "", f'sha256:{asset["sha256"]}'):
                continue
        available.append(asset)
    return sorted(available, key=lambda asset: (asset["kind"] == "full", asset["size"]))


def zip_index(bundle):
    entries = {}
    for item in bundle.infolist():
        if item.orig_filename != item.filename or item.flag_bits & 1:
            raise UpdateError("unsafe_archive", "Unsupported ZIP entry")
        path = safe_path(item.filename)
        kind = (item.external_attr >> 16) & 0o170000
        if path.lower() in entries or item.is_dir() or kind not in (0, stat.S_IFREG):
            raise UpdateError("unsafe_archive", "Unexpected path collision, directory, or nonregular file")
        entries[path.lower()] = item
    if len(entries) > 10000 or sum(item.file_size for item in entries.values()) > 2 * MAX_ASSET:
        raise UpdateError("unsafe_archive", "Expanded package is too large")
    for name in entries:
        parts = name.split("/")
        if any("/".join(parts[:i]) in entries for i in range(1, len(parts))):
            raise UpdateError("unsafe_archive", "Package path conflicts with a file")
    return entries
