"""Compare verified pack indexes without copying either game-derived corpus."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools"))
from stage_r4_candidate import packed_index

def compare(current,previous):
    clean=set(packed_index(current))
    baseline=set(packed_index(previous))
    return {"clean_keys":len(clean),"reference_keys":len(baseline),"shared":len(clean&baseline),
            "missing_from_reference":len(baseline-clean),"new_keys":len(clean-baseline),
            "coverage_equivalent":baseline<=clean}

if __name__=="__main__":
    generated,reference,result=map(Path,sys.argv[1:])
    stats=compare(generated,reference)
    result.write_text(json.dumps(stats,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(stats))
