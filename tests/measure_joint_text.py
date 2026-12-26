"""Compare native, v0.4.8 and candidate readers in isolated processes."""
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
RUNTIME=APP/".runtime/ark-full/ArkHarness/runtime/python.exe"
SCENES=6


def run(variant):
    cmd=[str(RUNTIME),"-B","-X","utf8",str(ROOT/"tests/test_desktop_bond_text.py"),"--"+variant]
    data=json.loads(subprocess.check_output(cmd,cwd=ROOT,timeout=180))
    assert data.get("offline") and not data["deviceInputs"] and len(data["states"])==SCENES
    assert len(data["samples"])==3*SCENES and data["variant"]==variant
    return data


def summary(rows):
    samples=[s for r in rows for s in r["samples"]]
    wall=[s["wallMs"] for s in samples]
    cpu=sum(s["cpuMs"] for s in samples)
    return dict(reads=len(samples),medianMs=round(median(wall),2),
                p95Ms=round(sorted(wall)[ceil(.95*len(wall))-1],2),
                wallSec=round(sum(wall)/1000,3),cpuSec=round(cpu/1000,3),
                meanBusyCores=round(cpu/sum(wall),2),threads=[r["threads"]for r in rows],
                privateMiB=[r["privateMiB"]for r in rows],
                sampledPeakPrivateMiB=[r["sampledPeakPrivateMiB"]for r in rows],
                warmMs=[r["warmMs"]for r in rows])


if __name__=="__main__":
    runs=[]
    labels=("native3","lean","native4") if "--workers" in sys.argv else ("reference","tuned","native3","native4")
    for label in labels+labels[::-1]:
        runs.append(run(label))
        assert runs[0]["states"]==runs[-1]["states"]
        assert [(r["name"],r["captures"]) for r in runs[0]["samples"]]==[
            (r["name"],r["captures"]) for r in runs[-1]["samples"]]
        print(label,summary(runs[-1:]),flush=True)
    result=dict(offline=True,deviceInputs=0,gameSessions=0,
                reference="Maa default shop classifier and native bond names",
                tuned="Maa one-thread shop classifier warm-up and current-frame bond-name cross-check",
                lean="Maa one-thread shop classifier warm-up only; native bond names",
                native3="As lean, plus three-thread native OCR warm-up",
                native4="As lean, plus four-thread native OCR warm-up",
                scope="1920x1080 PNG archives in memory. Native Maa scaling then complete read_screen. "
                      "No calibration dumps on either side. Warm-up, game and device latency excluded.",
                matchingFrameStates=SCENES,replications=6,runs=runs,
                summary={k:summary([r for r in runs if r["variant"]==k])for k in labels})
    dest=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment050"))/"joint-cpu"
    dest.mkdir(exist_ok=True,parents=True)
    out=dest/("source.json" if ROOT==APP else "bundle.json")
    out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print(out,result["summary"])
