#!/usr/bin/env python3
"""Patch the pinned local Ampere translator for the observed XC3 SURED form."""
import argparse
from hashlib import sha256
from pathlib import Path

DECODER = """
        // SM86 nvdisasm identifies the XC3 form as SURED.D.2D.ADD.STRONG.GPU.IGN.
        Op12(0x59f, c =>
        {
            c.Op = "SURED";
            c.Mod(ImgDim[c.I(61, 3)]);
            c.Dst = 0;
            c.Add(MemOp(c, c.I(24, 8), null, -1, 0), c.R(32));
            TexHandle(c, false);
        });
"""

EMITTER = """        static void EmitSuredAmpere(EmitterContext ctx, SassInst i)
        {
            // Bound 2D U32 ADD, no returned register. The low dword contains Ra and the
            // input register, the next contains the cbuf handle and dimension. The two
            // observed machine words agree on every non-operand bit outside scheduling.
            IReadOnlyList<Op> o = i.Operands;
            if (!Has(i, "2D") || (i.Lo & 0xf800000000ff0ffful) != 0x600000000000059ful ||
                (i.Hi & 0x000001fffffffffful) != 0x10e000ul ||
                o.Count != 4 || o[0].Kind != OperandKind.Mem || o[1].Kind != OperandKind.Reg ||
                o[0].Reg >= 254 || o[0].IndexReg >= 0 || o[0].Offset != 0)
                throw Unsup("SURED form");

            int bank = (int)o[2].ImmBits;
            int handle = (int)o[3].ImmBits;
            // The decoded U32 operation specifies the atomic image component type.
            const TextureFormat format = TextureFormat.R32Uint;
            const TextureFlags flags = TextureFlags.Add;
            const SamplerType type = SamplerType.Texture2D;
            SetBindingPair binding = ctx.ResourceManager.GetTextureOrImageBinding(
                Instruction.ImageAtomic, type, format, flags, CbufSlotOf(ctx, bank), handle);
            IrOperand[] sources = [ctx.Copy(Gpr(o[0].Reg)), ctx.Copy(Gpr(o[0].Reg + 1)),
                o[1].Reg == 255 ? Const(0) : ctx.Copy(Gpr(o[1].Reg))];
            ctx.ImageAtomic(type, format, flags, binding, sources);
        }

"""


def insert(text, anchor, replacement):
    if text.count(anchor) != 1:
        raise ValueError(f"Expected one pinned source anchor: {anchor!r}")
    return text.replace(anchor, replacement)


def patch(root):
    dec = root / "ampere/decoder/SassDecoder.Tex.cs"
    emit = root / "ampere/frontend/AmpereEmit.cs"
    source = (
        (dec, "377f7918ceaa692c65a5db82cff8765b00df1b3ab359b859fed9324b9f641871"),
        (emit, "6990855633bb55fbdb1fa06f48076004bf91989863ab96e92c16d7df3b20b57c"),
    )
    for path, digest in source:
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected pinned source digest: {path}")
    decoder = dec.read_text(encoding="utf-8")
    emitter = emit.read_text(encoding="utf-8")
    if "Op12(0x59f" in decoder or "EmitSuredAmpere" in emitter:
        raise ValueError("Use a fresh copy of the pinned translator")
    anchor = "        Op12(0x595, c => Suatom(c, true));"
    decoder = insert(decoder, anchor, anchor + DECODER)
    anchor = '            case "SUATOM": EmitSuatomAmpere(ctx, i, false); return;'
    emitter = insert(emitter, anchor, anchor + '\n            case "SURED": EmitSuredAmpere(ctx, i); return;')
    anchor = "        static void EmitSuatomAmpere(EmitterContext ctx, SassInst i, bool cas)"
    emitter = insert(emitter, anchor, EMITTER + anchor)
    dec.write_text(decoder, encoding="utf-8")
    emit.write_text(emitter, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging", type=Path, help="Separate copy of the shader tool source")
    args = parser.parse_args()
    if not (args.staging / ".ouroboros-r4-staging").is_file():
        parser.error("staging directory marker is missing")
    patch(args.staging)


if __name__ == "__main__":
    main()
