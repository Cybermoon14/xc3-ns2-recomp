"""Read XC3 LAHD/LAGP texture tables and edit bounded Tegra tiled surfaces."""
from dataclasses import dataclass
import struct

from PIL import Image

@dataclass(frozen=True)
class Texture:
    index: int
    start: int
    end: int
    width: int
    height: int
    format: int
    mips: int

def read_textures(data):
    if len(data) < 0x70 or data[:4] not in (b"LAHD", b"LAGP") or data[4:8] != b"\x13\x27\0\0":
        raise ValueError("Unsupported WILAY header")
    at, = struct.unpack_from("<I", data, 0x24)
    if not 0x70 <= at <= len(data) - 24:
        raise ValueError("WILAY texture directory outside the container")
    relative, count = struct.unpack_from("<2I", data, at)
    table = at + relative
    if not 0 < count <= 1024 or relative < 24 or table + count * 12 > len(data):
        raise ValueError("WILAY texture table outside the container")
    out = {}
    for i in range(count):
        key, offset, length = struct.unpack_from("<3I", data, table + i * 12)
        start, end = at + offset, at + offset + length
        if (key in out or start < table + count * 12 or end > len(data)
                or start % 4096 or end % 4096 or length < 40 or data[end-4:end] != b"LBIM"):
            raise ValueError("Invalid embedded LBIM extent or duplicate texture identifier")
        _, _, width, height, depth, kind, fmt, mips, version = struct.unpack_from("<9I", data, end-40)
        if not 0 < width <= 4096 or not 0 < height <= 4096 or not 0 < mips <= 13 or depth != 1 or kind != 1 or version != 10001:
            raise ValueError("Unsupported embedded LBIM surface")
        out[key] = Texture(key, start, end, width, height, fmt, mips)
    ordered = sorted(out.values(), key=lambda tex: tex.start)
    if any(a.end > b.start for a,b in zip(ordered, ordered[1:])):
        raise ValueError("Overlapping LBIM extents")
    return out

def mip_layout(tex):
    if tex.format not in (37, 77):
        raise ValueError("Unsupported texture format")
    block, size = (4, 16) if tex.format == 77 else (1, 4)
    at = tex.start
    for i in range(tex.mips):
        w, h = max(1, tex.width>>i), max(1, tex.height>>i)
        x, y = (w+block-1)//block, (h+block-1)//block
        gobs = (x*size+63)//64
        gy = min(16, 1 << max(0, ((y+7)//8 - 1).bit_length()))
        span = gobs*gy*512*((y+gy*8-1)//(gy*8))
        if at + span > tex.end - 40:
            raise ValueError("Mipmap extent crosses LBIM footer")
        yield at,w,h,x,y,gobs,gy,size
        at += span

def address(x, y, gobs, gy, size):
    bx = x*size
    gob = ((y//(8*gy))*gobs*gy + (bx//64)*gy + ((y//8)%gy))*512
    within = ((bx%64)//32)*256 + ((y%8)//2)*64 + ((bx%32)//16)*32 + (y%2)*16 + bx%16
    return gob + within

def linear(data, mip):
    at,_,_,x,y,gobs,gy,size = mip
    offsets = [at + address(col,row,gobs,gy,size) for row in range(y) for col in range(x)]
    return b"".join(data[pos:pos+size] for pos in offsets)

def image(data, tex, mip=None):
    if mip is None:
        mip = next(mip_layout(tex))
    packed = linear(data,mip)
    shape = mip[1:3]
    if tex.format == 77:
        return Image.frombytes("RGBA",shape,packed,"bcn",(7,"BC7"))
    return Image.frombytes("RGBA",shape,packed)


class BC7Encoder:
    def __init__(self, library):
        import ctypes
        self.library = ctypes.CDLL(str(library.resolve(strict=True)))
        self.call = self.library.r6_encode_bc7
        self.call.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        self.call.restype = None

    def encode(self, pixels):
        import ctypes
        if not pixels:
            return b""
        if len(pixels) % 64:
            raise ValueError("BC7 input must contain complete 4x4 blocks")
        result = ctypes.create_string_buffer(len(pixels)//4)
        self.call(len(pixels)//64, result, pixels)
        return result.raw


def replace_image(data, tex, changed, areas, encoder):
    """Replace only blocks touched by the requested rectangles, including each mip."""
    from PIL import Image

    for level, mip in enumerate(mip_layout(tex)):
        at,w,h,cols,rows,gobs,gy,size = mip
        block = 4 if tex.format == 77 else 1
        factor = 1 << level
        frame = changed.resize((w,h), Image.Resampling.LANCZOS)
        selected = set()
        for x0,y0,x1,y1 in areas:
            left, top = x0//(factor*block), y0//(factor*block)
            right, bottom = min(cols,(x1+factor*block-1)//(factor*block)),min(rows,(y1+factor*block-1)//(factor*block))
            selected.update((x,y) for y in range(top,bottom) for x in range(left,right))
        blocks = sorted(selected, key=lambda b: (b[1],b[0]))
        if tex.format == 77:
            if len(blocks) == cols*rows:
                padded = frame.crop((0,0,cols*4,rows*4))
                rgba = padded.tobytes()
                stride = cols*16
                pixels = b"".join(rgba[(y*4+i)*stride+x*16:(y*4+i)*stride+x*16+16]
                                  for x,y in blocks for i in range(4))
            else:
                pixels = b"".join(frame.crop((x*4,y*4,x*4+4,y*4+4)).tobytes() for x,y in blocks)
            encoded = encoder.encode(pixels)
        else:
            rgba = frame.tobytes()
            encoded = b"".join(rgba[(y*w+x)*4:(y*w+x)*4+4] for x,y in blocks)
        for i,(x,y) in enumerate(blocks):
            p = at + address(x,y,gobs,gy,size)
            data[p:p+size] = encoded[i*size:(i+1)*size]
