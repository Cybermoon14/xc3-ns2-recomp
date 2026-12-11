"""Generate XC3 native build inputs from verified game modules and a pinned lifter."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from preflight import plan
from lift_profile import generate, tool_commit, hash_file

REPO=Path(__file__).resolve().parents[1]
LIFTER="80620fe41f735471f03b67b99972a6233fe43557"


PUBLIC_SHARD_FLAGS = ("--opt", "/O1", "--hot-opt", "/O2", "--march", "auto")


def build(exefs,backend,out,clang,workers,manifest=None,march=None):
    source=plan(exefs, manifest or REPO/"reports/08_MODULE_MAP.csv")
    if tool_commit(backend)!=LIFTER:
        raise ValueError("Unsupported XC2 lifter checkout.")
    if not (backend/"nxrecomp/__main__.py").is_file():
        raise ValueError("Select the pinned nxrecomp Python package parent.")
    source.update(nxrecomp_commit=LIFTER,generator_sha256=hash_file(Path(__file__)))
    out.mkdir(parents=True,exist_ok=True)
    marker=out/"profile.json"
    if marker.is_file():
        try:
            previous=json.loads(marker.read_text(encoding="utf-8"))
        except (OSError,ValueError):
            previous=None
        if previous!=source:
            same_modules=(isinstance(previous,dict) and previous.get("modules")==source.get("modules")
                          and previous.get("nxrecomp_commit")==LIFTER)
            reason=("launcher generator updated; preserving compatible lifted sources and verified objects."
                    if same_modules else
                    "game module or lifter identity changed; invalidating affected lifted artifacts cleanly.")
            print(f"[build-inputs] Updating profile.json: {reason}",flush=True)
    generated=out/"generated"
    generated.mkdir(exist_ok=True)
    for entry in source["modules"]:
        generate(generated,entry,exefs,backend,workers)
    tmp_marker=out/".profile.json.tmp"
    tmp_marker.write_text(json.dumps(source,indent=2)+"\n",encoding="utf-8")
    tmp_marker.replace(marker)
    table=out/"module_table.inc"
    table.write_text("".join(
        f'MODULE({module["name"]}, {module["index"]}, 0x{module["base"]:x}ULL, "{module["sha256"]}")\n'
        for module in source["modules"]),encoding="ascii")
    if clang:
        shard_flags = list(PUBLIC_SHARD_FLAGS)
        if march:
            idx = shard_flags.index("--march")
            shard_flags[idx + 1] = march
        result = subprocess.run([sys.executable,"-B",str(REPO/"scripts/build_lifted_r3.py"),
                        "--clang-cl",str(clang),"--recomp-include",str(backend/"include"),
                        "--lift-root",str(generated),"--out",str(out/"objects"),
                        "--jobs",str(workers),"--all",*shard_flags,
                        "--lifter-revision",LIFTER])
        if result.returncode:
            raise SystemExit(result.returncode)
        manifest_path=out/"objects/build_manifest.json"
        if not manifest_path.is_file():
            raise ValueError("CPU object builder did not publish build_manifest.json.")
        build_meta=json.loads(manifest_path.read_text(encoding="utf-8"))
        if build_meta.get("verified_objects")!=153 or build_meta.get("failed_shards")!=0:
            raise ValueError("CPU object build_manifest.json does not report 153 verified objects.")
    print(json.dumps({"modules":len(source["modules"]),"compile_requested":bool(clang),
                      "module_table":str(table),"status":"native_build_inputs_only"}),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("exefs","backend","out"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--clang-cl",type=Path)
    parser.add_argument("--manifest",type=Path)
    parser.add_argument("--march",default=None)
    parser.add_argument("--jobs",type=int,choices=range(1,9),default=2)
    args=parser.parse_args()
    build(args.exefs,args.backend,args.out,args.clang_cl,args.jobs,args.manifest,args.march)


if __name__=="__main__":
    main()
