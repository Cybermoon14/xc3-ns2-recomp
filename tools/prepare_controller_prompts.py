#!/usr/bin/env python3
"""Import the verified local controller mods and prepare XC3 Switch 2 ARD overlays."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import zstandard
from PIL import Image

from audit_xc3_corpus import ARH_ENTRY, ArchiveIndex
from extract_xc3_shader_containers import nso_segments
from wilay_prompts import BC7Encoder, image, mip_layout, read_textures, replace_image

ARCHIVES = {
    "ps4": ("ps4buttons.7z", "ff61a27c2faf4e3355a2ec1b26914904f0f7f237224bc084af96bc0c9c777201"),
    "ps5": ("ps5buttons.7z", "5d9d40dd3401d468a93267e33da61554d527774bb425bd60722c22236fbd46fc"),
    "xbox": ("xc3_xbox_button_prompts.zip", "ef0609f41d1a34674134176d936c3545326c3c9a95d48bbd39d8745661c59ed3"),
}
CORE = ("font_icon.wilay", "icon_button.wilay", "icon_button_y.wilay")
# GOB heights were verified by decoding each Switch 1 illustration, including
# intentionally transparent shoulder callouts supplied alongside the full diagram.
ILLUSTRATIONS = {
    "mnu104_cont02.wilay": (5, 2), "mnu403_cont01.wilay": (180, 1),
    "mnu613_cont.wilay": (1000, 16), "mnu613_l.wilay": (1000, 1),
    "mnu613_lr.wilay": (1000, 2), "mnu613_lunder00.wilay": (1000, 2),
    "mnu613_lunder01.wilay": (1000, 4), "mnu613_lzl.wilay": (1000, 1),
    "mnu613_runder02.wilay": (1000, 2), "mnu613_zl.wilay": (1000, 1),
}
ARCHIVE_ROOT = "aoc/010074f013263009/romfs"
ARCHIVE_IDS = {"bf3": "bf3", **{f"dlc{i:02}/bf3_dlc{i:02}": f"bf3_dlc{i:02}" for i in range(1,5)}}
BUNDLE = struct.Struct("<8sQQ32sI")
RECORD = struct.Struct("<I24sI32s")
MAX_FILE = 32 << 20


def digest(data):
    return hashlib.sha256(data).digest()


def import_archive(directory, profile):
    name, expected = ARCHIVES[profile]
    source = directory / name
    if source.stat().st_size > 4 << 20 or digest(source.read_bytes()).hex() != expected:
        raise ValueError(f"Unverified mod archive: {name}")
    raw_names = subprocess.check_output(["tar.exe", "-tf", str(source)])
    try:
        names = raw_names.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        names = raw_names.decode("mbcs" if hasattr(raw_names, "decode") else "latin-1", errors="replace").splitlines()
    resources = {}
    for member in names:
        if not re.fullmatch(r"[A-Za-z0-9 _-]+/romfs/menu/image/[a-z0-9_]+\.wilay", member):
            continue
        asset = member.rsplit("/", 1)[-1]
        if asset in resources:
            raise ValueError(f"Duplicate archive member: {asset}")
        raw = subprocess.check_output(["tar.exe", "-xOf", str(source), member])
        if len(raw) > MAX_FILE:
            raise ValueError(f"Oversized WILAY: {asset}")
        resources[asset] = raw
    if len(resources) != (3 if profile == "xbox" else 19):
        raise ValueError(f"Unexpected asset count: {name}")
    return resources


def verified_crc_table(exefs):
    main = exefs / "main"
    if digest(main.read_bytes()).hex() != "06ed1e637c97b182d944bf261d521f9f91ffd0f5a10c45df45fe92033f59563b":
        raise ValueError("XC3 3.0.0 main module identity differs")
    signature = struct.pack("<4I", 0x46d1e192, 0x66edf9aa, 0x927fc9e5, 0xa53baacc)
    for index, _, base, body in nso_segments(main):
        at = 0x14ea73c - base
        if index == 1 and 0 <= at <= len(body)-1024 and body.startswith(signature,at):
            return struct.unpack_from("<256I",body,at)
    raise ValueError("Cannot locate the verified XBC1 hash table")


def xbc_hash(raw, table):
    value = len(raw)
    for byte in raw:
        value = table[(value^byte)&255] ^ (value>>8)
    return value


def decode_record(stream, entry, table):
    stream.seek(entry.offset)
    raw = stream.read(entry.size)
    if len(raw) != entry.size or len(raw) < 48 or raw[:4] != b"xbc1":
        raise ValueError("Expected a complete indexed XBC1 record")
    codec, size, packed, check = struct.unpack_from("<4I",raw,4)
    if not entry.flags & 2 or packed != entry.packed or size != entry.decoded or size > MAX_FILE:
        raise ValueError("ARH and XBC1 declared sizes differ")
    if codec == 3:
        payload = zstandard.ZstdDecompressor().decompress(raw[48:],max_output_size=size)
    elif codec == 1:
        decoder = zlib.decompressobj()
        payload = decoder.decompress(raw[48:],size+1)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Zlib extent does not end at its record")
    else:
        raise ValueError(f"Unsupported XBC1 codec {codec}")
    if len(payload) != size or xbc_hash(payload,table) != check:
        raise ValueError("Original XBC1 payload identity differs")
    return raw[:48], payload


def encode_record(header, raw, table):
    codec, = struct.unpack_from("<I",header,4)
    packed = (zstandard.ZstdCompressor(level=11).compress(raw) if codec == 3
              else zlib.compress(raw, 9))
    result = bytearray(header)
    struct.pack_into("<3I",result,8,len(raw),len(packed),xbc_hash(raw,table))
    return bytes(result)+packed


def cell_size(name, texture):
    if texture.width % 8:
        raise ValueError("Prompt atlas width does not divide into eight columns")
    pitch = texture.width // 8
    if name == "font_icon.wilay":
        heights = {192: 28, 224: 32, 384: 56, 448: 64}
        if texture.width not in heights:
            raise ValueError("Unknown font icon grid")
        return pitch, heights[texture.width]
    if pitch*4 != texture.height:
        raise ValueError("Unknown button grid")
    return pitch,pitch


def source_column(variant, row, column):
    return column ^ 1 if variant == "pc" and row == 0 and column >= 4 else column


def remap_atlas(name, target, source, variant, encoder):
    t = read_textures(target).get(1000)
    s = read_textures(source).get(1000)
    if not t or not s or s.format != 77 or t.format != 77:
        raise ValueError("Incompatible prompt atlas texture")
    tw, th = cell_size(name,t)
    sw, sh = cell_size(name,s)
    source_mip = list(next(mip_layout(s)))
    source_mip[6] = min(8,source_mip[6])
    target_mip = list(next(mip_layout(t)))
    if name == CORE[0] and (t.width, t.height) not in ((384,560),(448,653)):
        raise ValueError("Unknown Switch 2 font atlas")
    src, dst = image(source,s,tuple(source_mip)), image(target,t,tuple(target_mip))
    regions = []
    for row in range(4):
        for col in range(8 if row<3 else 5):
            scol = source_column(variant, row, col)
            art = src.crop((scol*sw,row*sh,(scol+1)*sw,(row+1)*sh))
            if not art.getchannel("A").getbbox():
                continue
            region = (col*tw,row*th,(col+1)*tw,(row+1)*th)
            dst.paste(art.resize((tw,th),Image.Resampling.LANCZOS),region[:2])
            regions.append(region)
    result = bytearray(target)
    replace_image(result,t,dst,regions,encoder)
    return bytes(result), [t.index]


def transplant(target, source, spec, encoder):
    key, source_gob_height = spec
    t, s = read_textures(target).get(key), read_textures(source).get(key)
    if not t or not s or (t.format,s.format) not in ((77,77),(37,77)) or not (
           (t.width,t.height) == (s.width,s.height) or (t.width,t.height) == (s.width*2,s.height*2)):
        raise ValueError("Texture identity or dimensions differ")
    base = list(next(mip_layout(s)))
    base[6] = source_gob_height
    src = image(source,s,tuple(base))
    result = bytearray(target)
    replace_image(result,t,src.resize((t.width,t.height),Image.Resampling.LANCZOS),
                  [(0,0,t.width,t.height)],encoder)
    return bytes(result), [key]


def prepare(content, exefs, archives, output, encoder, selected=tuple(ARCHIVES)):
    crc = verified_crc_table(exefs)
    output.mkdir(parents=True,exist_ok=True)
    profiles = {profile: import_archive(archives,profile) for profile in selected}
    audited = []
    for stem,bundle_name in ARCHIVE_IDS.items():
        ard = content / ARCHIVE_ROOT / (stem+".ard")
        arh = ard.with_suffix(".arh")
        if not ard.is_file() or not arh.is_file():
            continue
        index_data = arh.read_bytes()
        index = ArchiveIndex(index_data)
        entry_at, = struct.unpack_from("<I",index_data,0x1c)
        staged = defaultdict(list)
        with ard.open("rb") as stream:
            for i, paths in sorted(index.paths.items()):
                for path in sorted(paths):
                    if not re.fullmatch(r"menu/image/[a-z0-9_]+\.wilay", path):
                        continue
                    name = path.rsplit("/",1)[-1]
                    for profile, assets in profiles.items():
                        if name not in assets:
                            continue
                        summary = {"archive": stem, "entry": i, "path": path, "profile": profile,
                                   "mod_sha256": digest(assets[name]).hex()}
                        try:
                            original = index.entries[i]
                            if any(p != path for p in paths):
                                raise ValueError("ARH entry has a second resource alias")
                            if original.offset + original.size > ard.stat().st_size:
                                raise ValueError("ARD record exceeds the source extent")
                            header, target = decode_record(stream,original,crc)
                            summary["target_sha256"] = digest(target).hex()
                            summary["target_textures"] = [vars(item) for item in read_textures(target).values()]
                            summary["source_textures"] = [vars(item) for item in read_textures(assets[name]).values()]
                            variants = {}
                            at = entry_at + i*ARH_ENTRY.size
                            row = index_data[at:at+ARH_ENTRY.size]
                            for variant in ("pc","nintendo"):
                                if name in ILLUSTRATIONS and variant == "nintendo":
                                    variants[variant] = variants["pc"]
                                    continue
                                if name in CORE:
                                    result, ids = remap_atlas(name,target,assets[name],variant,encoder)
                                elif name in ILLUSTRATIONS:
                                    result, ids = transplant(target,assets[name],ILLUSTRATIONS[name],encoder)
                                else:
                                    raise ValueError("Tutorial layout requires sprite-level identification")
                                if len(result) != len(target) or read_textures(result) != read_textures(target):
                                    raise ValueError("Generated resource altered the texture layout")
                                record = encode_record(header,result,crc)
                                payload = RECORD.pack(at,row,len(record),digest(record))+record
                                variants[variant] = payload, digest(result).hex()
                            for variant,(payload,identity) in variants.items():
                                staged[profile,variant].append(payload)
                                summary.setdefault("outputs",{})[variant] = identity
                            summary.update(status="TEXTURE_TRANSPLANT_REQUIRED",textures=ids)
                        except ValueError as exc:
                            summary.update(status="RECONSTRUCTION_REQUIRED", reason=str(exc))
                        audited.append(summary)
        for (profile,variant), records in staged.items():
            path = output / profile / variant
            path.mkdir(parents=True,exist_ok=True)
            data = BUNDLE.pack(b"XCPR6A1\0",ard.stat().st_size,len(index_data),digest(index_data),len(records))
            out_file = path / (bundle_name+".bin")
            pending = out_file.with_suffix(".tmp")
            pending.write_bytes(data+b"".join(records))
            pending.replace(out_file)
    covered = {(item["profile"], item["path"].rsplit("/",1)[-1]) for item in audited}
    for profile, resources in profiles.items():
        for name,data in sorted(resources.items()):
            if (profile,name) not in covered:
                audited.append({"profile":profile,"path":f"menu/image/{name}", "mod_sha256":digest(data).hex(),
                                "status":"UNSUPPORTED","reason":"No matching archive entry in the mounted upgrade or nested DLC"})
    (output/"manifest.json").write_text(json.dumps({"inputs":{key: ARCHIVES[key] for key in profiles},"resources":audited},indent=2,sort_keys=True)+"\n",
                                        encoding="utf-8")
    print(f"{sum('outputs' in item for item in audited)}/{len(audited)} archive/profile entries prepared")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("content","exefs","archives","output","encoder"):
        parser.add_argument("--"+name, type=Path,required=True)
    args=parser.parse_args()
    prepare(args.content,args.exefs,args.archives,args.output,BC7Encoder(args.encoder))


if __name__ == "__main__":
    main()
