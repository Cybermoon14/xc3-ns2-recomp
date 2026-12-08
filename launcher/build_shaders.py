"""Generate a preload pack from translated local XC3 resources, without a seed pack."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from extract_xc3_shader_containers import scan
from translate_r4_incremental import tool_digest, translate
from shader_parity import (reference, required_reference, reconcile, validated_rows,
                           EXCLUSIONS_SHA256, REFERENCE_SHA256)
from stage_r4_candidate import HEADER, MAGIC, VALID_STATUS, read_rows, sha256, verify_pack, write_pack


def build(content,exefs,output,translator,validator,nso_only=False,extract_only=False,reuse=None,cancel=None):
    def check():
        if cancel is not None and cancel.is_file():
            raise InterruptedError("Shader preparation canceled between checkpoints.")

    check()
    output.mkdir(parents=True,exist_ok=True)
    expected = {} if nso_only else reference()
    extracted=output/"extracted"
    compiled=output/"compiled"
    scan(content, exefs, extracted, None, None, only_nso=nso_only, resume=True, allow_empty_baseline=True,
         reference=expected, reference_digest=REFERENCE_SHA256 if expected else None, check=check)
    check()
    if expected:
        parity = reconcile(extracted, expected)
        report = output / "SHADER_PARITY.json"
        pending = report.with_suffix(".tmp")
        pending.write_text(json.dumps(parity, indent=2) + "\n", encoding="utf-8")
        pending.replace(report)
        print(json.dumps({key: len(value) if isinstance(value, list) else value
                          for key, value in parity.items()}), flush=True)
        if not extract_only and (parity["missing"] or parity["mismatched"]):
            raise ValueError("Offline inputs have not passed exact shader reconciliation. See SHADER_PARITY.json.")
    if extract_only:
        return
    required = required_reference(expected) if expected else {}
    receipt = output / "SHADER_BUILD.json"
    pack = output / "shaders.preload.pack"
    if required and receipt.is_file() and pack.is_file():
        prior = json.loads(receipt.read_text(encoding="utf-8"))
        previous_tools = json.loads((compiled / "TRANSLATOR_IDENTITY.json").read_text(encoding="utf-8"))
        current_tools = {"translator": tool_digest(translator), "validator": sha256(validator)}
        if (previous_tools == current_tools and prior.get("scope") == "offline-corpus"
                and prior.get("reference_sha256") == REFERENCE_SHA256
                and prior.get("reference_exclusions_sha256") == EXCLUSIONS_SHA256
                and prior.get("pack_sha256") == sha256(pack)):
            header, rows = read_rows(compiled)
            verified = validated_rows(header, rows, compiled, required)
            if verify_pack(pack, compiled, verified) != prior.get("validated"):
                raise ValueError("The shader pack checkpoint reports a different validated count.")
            print(json.dumps(prior), flush=True)
            return
    translate(extracted,compiled,translator,validator,required=set(expected) if expected else None,reuse=reuse,check=check)
    header,rows=read_rows(compiled)
    if required:
        good = validated_rows(header, rows, compiled, required)
    else:
        status = header.split("\t").index("status")
        good = {key:row for key,row in rows.items() if row.split("\t")[status] in VALID_STATUS}
    if not good:
        raise ValueError("No validated shader translations to package.")
    seed=output/"empty.preload.pack"
    seed.write_bytes(HEADER.pack(MAGIC,1,0,HEADER.size))
    pending=pack.with_suffix(".tmp")
    try:
        write_pack(seed,pending,compiled,good,compression_level=9)
        verified=verify_pack(pending,compiled,good)
        pending.replace(pack)
    finally:
        pending.unlink(missing_ok=True)
    record = {
        "validated": verified,
        "scope": "nso" if nso_only else "offline-corpus",
        "pack_sha256": sha256(pack),
        "reference_sha256": REFERENCE_SHA256 if expected else None,
        "reference_exclusions_sha256": EXCLUSIONS_SHA256 if expected else None,
        "exact_reference_keys": bool(expected),
        "indexed_reference_keys": len(expected),
        "historical_invalid_entries": sorted(expected.keys() - required.keys()),
        "unexplained_translation_failures": len(rows) - verified - (len(expected) - len(required)),
        "acceptance": "installation and gameplay validation are separate",
    }
    unpublished = receipt.with_suffix(".json.tmp")
    unpublished.write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    unpublished.replace(receipt)
    print(json.dumps(record),flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("content","exefs","output","translator","validator"):
        cli.add_argument("--"+key,required=True,type=Path)
    cli.add_argument("--nso-only",action="store_true")
    cli.add_argument("--extract-only",action="store_true")
    cli.add_argument("--reuse",type=Path,help="Optional existing batch root. Read-only and verified against current inputs and tools.")
    cli.add_argument("--cancel",type=Path)
    args=cli.parse_args()
    build(args.content,args.exefs,args.output,args.translator,args.validator,args.nso_only,args.extract_only,args.reuse,args.cancel)
