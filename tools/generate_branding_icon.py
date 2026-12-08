#!/usr/bin/env python3
"""Generate multi-resolution Windows ICO (assets/branding/ouroboros.ico) from
the approved master artwork (assets/branding/ouroboros-logo.png).

Sizes embedded: 16, 24, 32, 48, 64, 96, 128, 256 (32-bit RGBA PNG-in-ICO).
Also renders a visual inspection sheet (local/branding-preview.png) over both
dark and light backgrounds so every resolution can be verified visually.
"""
from __future__ import annotations

from collections import deque
from hashlib import sha256
import io
import math
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
MASTER_PNG = ROOT / "assets/branding/ouroboros-logo.png"
OUT_ICO = ROOT / "assets/branding/ouroboros.ico"
PREVIEW_PNG = ROOT / "local/branding-preview.png"

SIZES = [16, 24, 32, 48, 64, 96, 128, 256]


def flood_remove_black_bg(im: Image.Image, thresh: int = 24, feather: int = 18) -> Image.Image:
    """Remove only the exterior near-black background connected to image borders,
    preserving interior black ink linework inside Noah & Mio's hair and clothing."""
    rgba = im.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()
    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()

    def is_bg(r: int, g: int, b: int) -> bool:
        return max(r, g, b) <= thresh

    # Seed from all 4 borders
    for x in range(w):
        for y in (0, h - 1):
            r, g, b, _ = px[x, y]
            if is_bg(r, g, b):
                visited[y * w + x] = 1
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            r, g, b, _ = px[x, y]
            if is_bg(r, g, b) and not visited[y * w + x]:
                visited[y * w + x] = 1
                q.append((x, y))

    while q:
        cx, cy = q.popleft()
        px[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not visited[idx]:
                    r, g, b, _ = px[nx, ny]
                    if is_bg(r, g, b):
                        visited[idx] = 1
                        q.append((nx, ny))

    # Soft anti-alias pass on 1-pixel fringe bordering transparent pixels
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            if visited[y * w + x]:
                continue
            r, g, b, a = px[x, y]
            mx = max(r, g, b)
            if mx < thresh + feather:
                if (visited[y * w + (x - 1)] or visited[y * w + (x + 1)] or
                        visited[(y - 1) * w + x] or visited[(y + 1) * w + x]):
                    new_a = int(255 * max(0, mx - thresh) / max(1, feather))
                    px[x, y] = (r, g, b, min(a, new_a))
    return rgba


def make_medallion_base(size: int, rim_width: float) -> Image.Image:
    """Create a dark obsidian rounded-squircle medallion with a subtle
    crimson-to-Ouroboros-blue gradient border and transparent outer corners."""
    # Render at 4x supersampling for silky anti-aliased edges
    ss = max(256, size * 4)
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    px = img.load()
    half = ss / 2.0
    radius = ss * 0.22
    inset = ss * 0.03
    inner_half = half - inset
    rw = rim_width * (ss / size)

    # Signed distance to rounded rectangle
    rx = inner_half - radius
    ry = inner_half - radius

    for y in range(ss):
        dy = abs(y + 0.5 - half) - ry
        for x in range(ss):
            dx = abs(x + 0.5 - half) - rx
            qx = max(dx, 0.0)
            qy = max(dy, 0.0)
            dist = math.hypot(qx, qy) + min(max(dx, dy), 0.0) - radius
            if dist > 1.5:
                continue
            alpha = 1.0 if dist <= -0.5 else max(0.0, min(1.0, (1.5 - dist) / 2.0))
            # Diagonal blend factor: top-left crimson -> bottom-right Ouroboros blue
            t = ((x / ss) * 0.55 + (y / ss) * 0.45)
            # Radial center glow
            cd = math.hypot(x - half, y - half) / half
            if dist >= -rw:
                # Metallic crimson -> violet -> blue Ouroboros rim
                if t < 0.52:
                    u = t / 0.52
                    rr = int(218 * (1 - u) + 178 * u)
                    gg = int(42 * (1 - u) + 64 * u)
                    bb = int(84 * (1 - u) + 160 * u)
                else:
                    u = (t - 0.52) / 0.48
                    rr = int(178 * (1 - u) + 67 * u)
                    gg = int(64 * (1 - u) + 137 * u)
                    bb = int(160 * (1 - u) + 232 * u)
                px[x, y] = (rr, gg, bb, int(alpha * 255))
            else:
                # Deep obsidian interior with subtle dual-tone ambient sheen
                base_r = 10 + int(max(0.0, 1.0 - cd * 1.1) * 14) + int(max(0.0, (1.0 - t) - 0.35) * 18)
                base_g = 12 + int(max(0.0, 1.0 - cd * 1.1) * 14)
                base_b = 19 + int(max(0.0, 1.0 - cd * 1.1) * 20) + int(max(0.0, t - 0.45) * 26)
                px[x, y] = (min(255, base_r), min(255, base_g), min(255, base_b), int(alpha * 255))

    return img.resize((size, size), Image.Resampling.LANCZOS)


def make_squircle_mask(size: int, margin_frac: float = 0.065) -> Image.Image:
    ss = max(256, size * 4)
    mask = Image.new("L", (ss, ss), 0)
    draw = ImageDraw.Draw(mask)
    m = int(ss * margin_frac)
    r = int(ss * 0.19)
    draw.rounded_rectangle([m, m, ss - m - 1, ss - m - 1], radius=r, fill=255)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def extract_red_blue_ring_and_three(clean_art: Image.Image) -> Image.Image:
    """Extract strictly the crimson '3' + red/blue Ouroboros dragon ring from the
    right half of ouroboros-logo.png, removing the overlapping white 'Chronicles'
    and 'OUROBOROS'/'NS2 Edition' text fragments so the icon has zero stray letters."""
    # Crop the right side containing the dragon arc, blue tail, and crimson '3'
    crop = clean_art.crop((1150, 50, 1755, 870)).copy()
    w, h = crop.size
    px = crop.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            # Remove stray white/gray lettering ("Chronicles", "e", "s", "TM") on the left
            # where saturation is low (r,g,b are close)
            sat = max(r, g, b) - min(r, g, b)
            if sat < 48:
                px[x, y] = (0, 0, 0, 0)
                continue
            # Remove small red "OUROBOROS" letters in upper-left (x < 245, y < 220)
            if x < 245 and y < 220:
                px[x, y] = (0, 0, 0, 0)
                continue
            # Remove red "NS2 Edition" right chevron tip (x < 285, y between 555..710)
            if x < 285 and 555 <= y <= 710:
                px[x, y] = (0, 0, 0, 0)
                continue
    return crop


def extract_clean_characters(clean_art: Image.Image) -> Image.Image:
    """Extract Noah & Mio monochrome silhouettes cleanly without stray right-side text."""
    crop = clean_art.crop((75, 35, 700, 815)).copy()
    w, h = crop.size
    px = crop.load()
    # Clean any tiny sliver of the 'X' serif that enters the top-right corner of this box
    for y in range(250, 440):
        for x in range(w - 50, w):
            r, g, b, a = px[x, y]
            if a > 0 and x > 590 and y < 370:
                px[x, y] = (0, 0, 0, 0)
    return crop


def compose_large_icon(clean_art: Image.Image, size: int) -> Image.Image:
    """For 64..256px: showcase Noah & Mio monochrome silhouettes cleanly paired
    with the iconic crimson '3' + red/blue Ouroboros dragon ring from the
    exact approved artwork inside a sleek dark obsidian medallion."""
    canvas_sz = 512
    base = make_medallion_base(canvas_sz, rim_width=10.0)
    layer = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))

    # 1. Clean crimson '3' + red/blue Ouroboros dragon ring (zero stray letters)
    ring_crop = extract_red_blue_ring_and_three(clean_art)
    ring_h = int(canvas_sz * 0.82)
    ring_w = int(ring_crop.width * ring_h / ring_crop.height)
    ring_rs = ring_crop.resize((ring_w, ring_h), Image.Resampling.LANCZOS)
    layer.alpha_composite(ring_rs, (canvas_sz - ring_w - 18, (canvas_sz - ring_h) // 2 + 4))

    # 2. Left Noah & Mio silhouettes cleanly framed without colliding with the '3'
    chars_crop = extract_clean_characters(clean_art)
    chars_h = int(canvas_sz * 0.74)
    chars_w = int(chars_crop.width * chars_h / chars_crop.height)
    chars_rs = chars_crop.resize((chars_w, chars_h), Image.Resampling.LANCZOS)
    shadow = Image.new("RGBA", chars_rs.size, (5, 7, 11, 225))
    shadow.putalpha(chars_rs.getchannel("A").filter(ImageFilter.GaussianBlur(8)))
    cx, cy = 20, canvas_sz - chars_h - 18
    layer.alpha_composite(shadow, (cx + 8, cy + 4))
    layer.alpha_composite(chars_rs, (cx, cy))

    # 3. Project Ouroboros hexagon emblem from top-center of artwork
    hex_crop = clean_art.crop((795, 145, 922, 275))
    hex_sz = int(canvas_sz * 0.145)
    hex_rs = hex_crop.resize((hex_sz, hex_sz), Image.Resampling.LANCZOS)
    layer.alpha_composite(hex_rs, (canvas_sz // 2 - hex_sz // 2 + 26, 30))

    clip = make_squircle_mask(canvas_sz, margin_frac=0.055)
    clipped = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
    clipped.paste(layer, (0, 0), clip)
    base.alpha_composite(clipped)

    return base.resize((size, size), Image.Resampling.LANCZOS)


def compose_small_icon(clean_art: Image.Image, size: int) -> Image.Image:
    """For 16..48px: crisp high-contrast crop prioritizing Noah & Mio silhouettes
    and the unmistakable bold crimson '3' + red/blue arc."""
    canvas_sz = 256
    rim = 14.0 if size <= 24 else 11.0
    base = make_medallion_base(canvas_sz, rim_width=rim)
    layer = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))

    ring_clean = extract_red_blue_ring_and_three(clean_art)
    # Focus tightly on the crimson '3' and dragon arc
    three_crop = ring_clean.crop((215, 140, ring_clean.width, 750))
    th = int(canvas_sz * 0.78)
    tw = int(three_crop.width * th / three_crop.height)
    three_rs = three_crop.resize((tw, th), Image.Resampling.LANCZOS)
    layer.alpha_composite(three_rs, (canvas_sz - tw - 10, (canvas_sz - th) // 2 + 2))

    head_crop = extract_clean_characters(clean_art).crop((55, 25, 610, 620))
    hh = int(canvas_sz * 0.72)
    hw = int(head_crop.width * hh / head_crop.height)
    head_rs = head_crop.resize((hw, hh), Image.Resampling.LANCZOS)
    shadow = Image.new("RGBA", head_rs.size, (5, 7, 11, 230))
    shadow.putalpha(head_rs.getchannel("A").filter(ImageFilter.GaussianBlur(5)))
    layer.alpha_composite(shadow, (12, canvas_sz - hh - 8))
    layer.alpha_composite(head_rs, (8, canvas_sz - hh - 10))

    clip = make_squircle_mask(canvas_sz, margin_frac=0.075)
    clipped = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
    clipped.paste(layer, (0, 0), clip)
    base.alpha_composite(clipped)

    return base.resize((size, size), Image.Resampling.LANCZOS)


def write_png_ico(frames: list[Image.Image], path: Path) -> None:
    """Write a standards-compliant multi-resolution Windows ICO with embedded
    RGBA PNG payloads (full alpha support on Windows Vista/7/10/11)."""
    png_blobs: list[tuple[int, int, bytes]] = []
    for im in frames:
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        png_blobs.append((im.width, im.height, buf.getvalue()))

    count = len(png_blobs)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = bytearray()
    payload = bytearray()
    for w, h, blob in png_blobs:
        bw = 0 if w >= 256 else w
        bh = 0 if h >= 256 else h
        entries += struct.pack("<BBBBHHII", bw, bh, 0, 0, 1, 32, len(blob), offset)
        payload += blob
        offset += len(blob)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(entries) + bytes(payload))


def make_preview(frames: list[Image.Image], out_path: Path) -> None:
    """Render all 8 icon sizes side-by-side on dark and light strips."""
    w, h = 980, 620
    sheet = Image.new("RGBA", (w, h), (11, 13, 19, 255))
    draw = ImageDraw.Draw(sheet)
    # Bottom half light strip (Windows Explorer light mode simulation)
    draw.rectangle([0, h // 2, w, h], fill=(242, 244, 248, 255))

    x = 24
    for im in frames:
        sz = im.width
        sheet.alpha_composite(im, (x, 260 - sz))
        sheet.alpha_composite(im, (x, 570 - sz))
        x += sz + 26
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")


def main() -> int:
    if not MASTER_PNG.is_file():
        raise FileNotFoundError(f"Missing approved artwork: {MASTER_PNG}")
    master = Image.open(MASTER_PNG)
    clean_art = flood_remove_black_bg(master)

    frames: list[Image.Image] = []
    for sz in SIZES:
        if sz <= 48:
            frames.append(compose_small_icon(clean_art, sz))
        else:
            frames.append(compose_large_icon(clean_art, sz))

    write_png_ico(frames, OUT_ICO)
    make_preview(frames, PREVIEW_PNG)

    raw_png = MASTER_PNG.read_bytes()
    raw_ico = OUT_ICO.read_bytes()
    print(f"MASTER_PNG: {MASTER_PNG} ({len(raw_png)} bytes) SHA256={sha256(raw_png).hexdigest()}")
    print(f"OUT_ICO:    {OUT_ICO} ({len(raw_ico)} bytes) SHA256={sha256(raw_ico).hexdigest()}")
    print(f"SIZES:      {SIZES}")
    print(f"PREVIEW:    {PREVIEW_PNG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
