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


def build(exefs,backend,out,clang,workers,manifest=None):
    source=plan(exefs, manifest or REPO/"reports/08_MODULE_MAP.csv")
    if tool_commit(backend)!=LIFTER:
        raise ValueError("Unsupported XC2 lifter checkout.")
    if not (backend/"nxrecomp/__main__.py").is_file():
        raise ValueError("Select the pinned nxrecomp Python package parent.")
    source.update(nxrecomp_commit=LIFTER,generator_sha256=hash_file(Path(__file__)))
    out.mkdir(parents=True,exist_ok=True)
    marker=out/"profile.json"
    if marker.is_file() and json.loads(marker.read_text(encoding="utf-8"))!=source:
        raise ValueError("Build output was initialized with different tool or source identities.")
    marker.write_text(json.dumps(source,indent=2)+"\n",encoding="utf-8")
    generated=out/"generated"
    generated.mkdir(exist_ok=True)
    for entry in source["modules"]:
        generate(generated,entry,exefs,backend,workers)
    table=out/"module_table.inc"
    table.write_text("".join(
        f'MODULE({module["name"]}, {module["index"]}, 0x{module["base"]:x}ULL, "{module["sha256"]}")\n'
        for module in source["modules"]),encoding="ascii")
    if clang:
        subprocess.run([sys.executable,"-B",str(REPO/"scripts/build_lifted_r3.py"),
                        "--clang-cl",str(clang),"--recomp-include",str(backend/"include"),
                        "--lift-root",str(generated),"--out",str(out/"objects"),
                        "--jobs",str(workers),"--all","--opt","/O1","--march","x86-64-v3"],check=True)
    print(json.dumps({"modules":len(source["modules"]),"compile_requested":bool(clang),
                      "module_table":str(table),"status":"native_build_inputs_only"}),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("exefs","backend","out"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--clang-cl",type=Path)
    parser.add_argument("--manifest",type=Path)
    parser.add_argument("--jobs",type=int,choices=[1,2],default=2)
    args=parser.parse_args()
    build(args.exefs,args.backend,args.out,args.clang_cl,args.jobs,args.manifest)


if __name__=="__main__":
    main()
