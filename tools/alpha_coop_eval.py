"""Evaluate one policy change for the bonus commander in a local four-seat Rust simulation."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
HOME=ROOT/".runtime/upstream/alpha-ark-v0.3.2"
SOURCE=HOME/"alpha-ark-0.3.2"
ENGINE=HOME/"target/release/sh_env.exe"
BASE=ROOT/".runtime/ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0"
TEST=HOME/"econ-v0.3.2"
BANDS=["band_bonus","band_amiya","band_takecare","band_fund"]
OUT=ROOT/"runs/desktop/assessment054/alpha032"
MODE="mode_multi_abyss"
HASHES={BASE:"ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131",
        TEST:"2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c",
        HOME/"compiled.genrs":"122a2c8fe32da6128734538ce7b6a609c9363affe578b6ac44fa3d30bdf51f78",
        HOME/"placement-v0.2.0.genrs":"f97cef538b69e0e194a7924ef482cf2c3ec282c14700ec036704024c09bfa82a"}
META="b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6"

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def verify(p,expected):
    if not p.is_file() or digest(p)!=expected:
        raise ValueError("Wrong or missing asset "+str(p))

def config(gen):
    # No inherited flags that could select a remote service, exploration,
    # another version of the rules, or a different behaviour for a teammate.
    base=SOURCE/"training/econ/full"
    flags=dict(SP_REPO=ROOT/".runtime/engine",ECON_VERSION="act3autochess@V3_1_1",ECON_MODE=MODE,
        ECON_REAL=1,ECON_REAL_PICK="all",ECON_PHI=0,ECON_SALT=0,ECON_NOHUNT=1,ECON_PICK_METRIC="mean",
        ECON_REAL_RW=1,ECON_COMP=0,ECON_REAL_TB_MODE="linear",ECON_REAL_TB_FA="0.5",ECON_REAL_TB_HC="0.5",
        ECON_DIY=1,ECON_DIY_POOL=SOURCE/"data/pool/diy_pool.json",SH_DIY=SOURCE/"engine/diy_v3_1_1.json",
        ECON_DIY_TIERS=5,ECON_MORPHFEAT=1,ECON_LINEUP14=1,SH_TABLES=SOURCE/"engine/tables_v3_1_1.json",
        SH_LOADOUT=SOURCE/"data/loadout_v3_1_1.json",ECON_POTENTIAL=1,ECON_CULTIVATE="6=3,*=0",
        SH_SIMDATA=SOURCE/"data/simdata_v3_1_1_diy_p1.json",ECON_GEN_RS=gen,ECON_GEN_MODE="b",
        SH_BOSSRULES=SOURCE/"data/bossrules_mode_multi_abyss.json",SH_ENEMY_BUFFS=base/"enemy_buffs_multi_abyss.json",
        SH_EQUIP_BAN="chess_item_5_06:chess_",SH_MAP_FEAT=1,ECON_OFFER_WAIT=1,SH_ITEM_ROW=1,ECON_ITEM_DESTROY=0,
        ECON_OFFER_FEAT=1,ECON_MERGE_FEAT=1,SH_NO_AUTOSELL=1,SH_OFFER_LOCK=1,ECON_NO_ITEM_SELL=1,SH_BOSSES=1,
        SH_LITE=1,ECON_EVAL_GREEDY=0,OMP_NUM_THREADS=1,MKL_NUM_THREADS=1,CUDA_VISIBLE_DEVICES="",
        ECON_COOP_BANDS=",".join(BANDS),SH_COOP_POOLCHECK=1,SH_COOP_TEAMCARD=1,SH_COOP_BEACON=1,SH_COOP_ITEMPOOL=1)
    return {k:str(v) for k,v in flags.items()}

def read_matches(data,n,seed):
    games=data["games"]
    if len(games)!=n*4 or any(r.get("err") or not r.get("n") for r in games):
        raise ValueError("Invalid seats "+str([(r.get("seed"),r.get("err")) for r in games if r.get("err")][:3]))
    rows={}
    for j in range(n):
        group=games[4*j:4*j+4]
        if [r["band"] for r in group]!=BANDS:raise ValueError("Commander selection changed")
        a=group[0]["real"]
        for i,g in enumerate(group):
            real=g["real"]
            info=real["coop"]
            if (g["seed"]!=seed+j or info["seat"]!=i or info["seats"]!=4 or info["mode"]!=MODE or
                any(type(real[k]) is not bool or real[k]!=a[k] for k in ("win","hid","hcl")) or
                info["draft"]!=a["coop"]["draft"] or real["hcl"] and not(real["win"] and real["hid"])):
                raise ValueError("Unmatched seat, mode, deal or outcome")
        c=a["coop"]
        rows[seed+j]=dict(seed=seed+j,win=a["win"],hidden=a["hcl"],access=a["hid"],draft=c["draft"],
            teamLp=c["teamLp"],lpSaved=c["lpSaved"],beforeBossDeath=a["dead"],decisionCount=group[0]["n"],
            layers=max([0]+[b[2] for b in a["bonds"]]),bonds=a["bonds"],faDmg=c["faDmg"],hcDmg=c["hcDmg"])
    return rows

def run(folder,flags,policy,n,seed,jobs,engine,*,teammate=None,greedy=True):
    folder.mkdir(parents=True,exist_ok=False)
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("SH_","ECON_","SP_","UPEVAL_"))}
    env.update(flags,ECON_COOP_NETS="band_bonus="+str(policy))
    t=time.monotonic()
    with (folder/"engine.log").open("wb") as stream:
        proc=subprocess.run([str(engine),str(folder),"policy",str(n),str(seed),
                             str(teammate or BASE),"1" if greedy else "0",str(jobs)],
            cwd=SOURCE,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=max(300,40*n))
    elapsed=time.monotonic()-t
    if proc.returncode:
        raise RuntimeError((folder/"engine.log").read_text("utf8",errors="replace")[-1050:])
    stats=json.loads((folder/"engine.log").read_text("utf8").splitlines()[-1])
    if (stats["games"]!=4*n or stats["errors"] or stats["gen"]["errors"] or
            stats["gen"]["fallback"] or stats["gen"]["applied"]<1):
        raise RuntimeError("Engine error or unverified placement generator")
    pairs=read_matches(json.loads((folder/"games.json").read_bytes()),n,seed)
    print(policy.name, len(pairs),"teams",round(elapsed,2),"s",flush=True)
    return pairs,elapsed

def describe(rows):
    n=len(rows)
    return dict(n=n,main=sum(r["win"] for r in rows),hidden=sum(r["hidden"] for r in rows),
        access=sum(r["access"] for r in rows),beforeBossDeath=sum(r["beforeBossDeath"] for r in rows),
        over500=sum(r["layers"]>500 and r["win"] for r in rows),
        **{k:round(statistics.mean(r[k] for r in rows),4) for k in ("teamLp","lpSaved","layers","faDmg","hcDmg","decisionCount")})

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--games",type=int,default=32)
    ap.add_argument("--seed",type=int,default=542600000)
    ap.add_argument("--jobs",type=int,default=3)
    ap.add_argument("--local-export",action="store_true")
    ap.add_argument("--debug-build",action="store_true",help="Run the separately compiled Rust build with debug checks.")
    opt=ap.parse_args()
    n,seed=opt.games,opt.seed
    if not (1<=n<=2048 and 1<=opt.jobs<=8 and 0<=seed<2**32-n):ap.error("Invalid batch size, job count or seed")
    gen=HOME/("compiled.genrs" if opt.local_export else "placement-v0.2.0.genrs")
    for p in (BASE,TEST,gen):verify(p,HASHES[p])
    for p in (BASE,TEST):verify(Path(str(p)+".json"),META)
    flags=config(gen)
    engine=HOME/"target/debug/sh_env.exe" if opt.debug_build else ENGINE
    if not engine.is_file():raise FileNotFoundError(engine)
    suffix=("-export" if opt.local_export else "")+("-debug" if opt.debug_build else "")
    folder=OUT/f"four-seat-{seed}-{n}{suffix}"
    if folder.exists():folder=folder.with_name(folder.name+"-"+str(time.time_ns()))
    print("Output",folder,flush=True)
    a,t0=run(folder/"base",flags,BASE,n,seed,opt.jobs,engine)
    b,t1=run(folder/"candidate",flags,TEST,n,seed,opt.jobs,engine)
    if a.keys()!=b.keys() or any(a[s]["draft"]!=b[s]["draft"] for s in a):raise ValueError("Different drafts")
    def paired(k):
        gain=[s for s in a if not a[s][k] and b[s][k]]
        loss=[s for s in a if a[s][k] and not b[s][k]]
        # Two-sided exact sign test on discordant pairs, descriptive only.
        m=len(gain)+len(loss)
        p=min(1,2*sum(math.comb(m,i) for i in range(min(len(gain),len(loss))+1))/2**m)
        return dict(gain=gain,loss=loss,delta=len(gain)-len(loss),signP=round(p,6))
    result=dict(offline=True,deviceInputs=0,verifiedLive=False,engine="AlphaArk v0.3.2 sh_env",engineSha=digest(engine),
        build=engine.parent.name,
        main=paired("win"),hidden=paired("hidden"),old=describe(list(a.values())),new=describe(list(b.values())),
        mode=MODE,soloCommanderWeights=True,onlyChangedCommander="band_bonus",otherSeats=BASE.name,seed=seed,n=n,
        files={p.name:digest(p) for p in (BASE,TEST,gen,Path(flags["SH_ENEMY_BUFFS"]),Path(flags["SH_BOSSRULES"]))},
        seconds=[round(t0,2),round(t1,2)],rules={k:Path(v).name if Path(v).is_absolute() else v for k,v in flags.items()},
        outcomes=[dict(seed=s,old=a[s],new=b[s]) for s in a])
    (folder/"report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    lines=["AlphaArk 本地四席对照",f"终极模拟 · 相同的 {n} 个开局 · 仅替换复奏席的经济模型",
           "其余三席固定用 0.3.0。所有结果来自模拟，不含识图、操作和真实队友。",""]
    for label,key in (("0.3.0","old"),("0.3.2","new")):
        d=result[key]
        lines.append(f"{label}  主线 {d['main']}/{n}  隐藏 {d['hidden']}/{n}  复奏席最高盟约平均 {d['layers']:.1f} 层")
    lines.extend(["",f"新模型挽回 {len(result['main']['gain'])} 局主线，失去 {len(result['main']['loss'])} 局。",
                  "这里统计每局终局最高的生效盟约，未指定流派。完整记录见同目录 report.json。"])
    report="\n".join(lines)+"\n"
    (folder/"结果.txt").write_text(report,encoding="utf-8-sig")
    print(report)
if __name__=="__main__":main()
