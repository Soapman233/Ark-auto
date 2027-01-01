"""Validate full deployment costs for historical training/development proposals.

Run with the local harness interpreter. Never creates a controller or invokes
an input method. No data from the independent challenge is eligible.
"""
from argparse import ArgumentParser
from collections import Counter
from dataclasses import asdict, replace
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_route_cost as cost
from ark_route_cost import require
import ark_own_experiment as samples
import ark_rescue_speed as speed
import ark_rescue_window as window
from desktop_facing import pc_blind_tiles


def read(path):
    return json.loads(path.read_bytes())


def resolve(st,table):
    records = {}
    for _,p in st["board"]:
        if "_diy" not in p["id"]:
            continue
        cid = p["id"]
        tier,char,skill,equip,_ = next(x for x in st["diy"] if x[4]==cid[:-1]+"a")
        choices = table["tiers"][str(tier)]["cands"]
        pick, = [x for x in choices if (x["charId"],x["skillIndex"],x["uniEquipId"])==(char,skill,equip)]
        rec = pick["forms"][int(cid.endswith("_b"))]["rec"]
        require(rec["chessId"]==cid,"unmapped custom slot")
        records[p["u"]] = rec
    return records


def reconstruct(gd,st):
    from harness.core.track import Track,Piece
    def card(x):
        if x is None:
            return None
        return Piece(x["u"],x["k"],x["id"],[card(p) for p in x.get("it",[])],
                     x.get("o"),x.get("n",1),x.get("d"),x.get("br",0))
    t = Track(gd)
    t.hand,t.temp = [card(p) for p in st["hand"]],[card(p) for p in st["temp"]]
    t.board = {pos:card(p) for pos,p in st["board"]}
    require(len(t.temp)==5 and len(t.hand)==10 and len(t.board)==len(st["board"])
            and all(p is None or p.kind=="item" for p in t.temp),"untracked inventory")
    t._uid = st["uidSeq"]
    return t


def board(t):
    return [[p.uid,k,p.dir,p.kind,p.id,p.owner] for k,p in t.board.items()]


def token_tiles(placements,tiles,tables):
    roster = {p[0]:p for p in placements if p[3]=="chess"}
    for _,key,_,kind,cid,owner in placements:
        if kind!="token":
            continue
        rule = tables["tokens"][cid]
        place = rule["place"]
        require(place in ("all","ranged","melee","high") and key in tiles
                and not (place=="high" and tiles[key]=="melee" or place=="melee" and tiles[key]=="ranged"),
                "summon terrain")
        if not rule["ownerRange"] and not rule["ownerRangeOutside"]:
            continue
        _,origin,d,_,name,_ = roster[owner]
        r,c = cost._tile(origin)
        i,j = cost._tile(key)
        dr,dc = i-r,j-c
        # Inverse of the engine's rotate_offset. ownerGrid faces RIGHT.
        point = dict(RIGHT=[dr,dc],LEFT=[-dr,-dc],UP=[-dc,dr],DOWN=[dc,-dr])[d]
        inside = point in tables["chess"][name]["ownerGrid"]
        require(inside==rule["ownerRange"] and inside!=rule["ownerRangeOutside"], "owner range")


def calculate(gd,kit,st,side,goal,custom,tables):
    from harness.planning.layout import build_layout_state,calibrated_layout_tiles,plan_layout
    from harness.screen.deploy import deployment_tiles,read_board
    stage = st["stage"]
    view = read_board(kit/"calib"/f"board.{stage.split('_')[-1]}.{side}.json")
    require(view["stageId"]==stage and view["deployField"]==side,"wrong map")
    allowed = calibrated_layout_tiles(view) & deployment_tiles(gd.stage(stage),side,include_changed=False)
    t = reconstruct(gd,st)
    require(all(p.count==1 for p in t.board.values()),"bad board stack")
    total = cost.stacks(board(t))
    for p in t.hand:
        if p and p.kind=="token":
            total[p.owner,p.id] += p.count
    for (owner,tid),n in total.items():
        cid = cost.operators(goal)[owner]
        require(t._token_count(owner,tid)==n==dict(t._placeable_tokens(cid)).get(tid),"stack limit")
    match = dict(stageId=stage,round=15,bossTemplate=gd.mode["rounds"]["15"]["bossTemplates"][st["hiddenBossId"]])
    screen = dict(config=dict(modeId=gd.mode_id),match=match,
                  self=dict(deployCap=st["cap"],lp=int(st["lp"]),deployField=side))
    state = build_layout_state(t,screen,list(cost.operators(goal)),side="L" if side=="bossLeft" else "R",
                               resolved_records=custom,require_bonds=False)
    dest = [dict(uid=p[0],to=list(cost._tile(p[1])),dir=p[2]) for p in goal if p[3]=="chess"]
    moves = plan_layout(t,state,dict(board=dest),allowed)
    estimate = cost.estimate(board(t),goal,st["hand"],moves,allowed)
    token_tiles(goal,state["map"],tables)
    # The token move may split a stack and allocate a fresh local UID.
    for step in moves:
        ok = t.bench(step.uid) if step.target is None else t.move(step.uid,step.target,step.direction)
        require(ok,"failed move")
    for _,key,d,kind,cid,owner in goal:
        if kind!="token":
            continue
        pile, = [p for p in t.hand if p and p.kind=="token" and (p.owner,p.id)==(owner,cid)]
        require(key not in t.board and t.move(pile.uid,cost._tile(key),d),"failed placement")
    def signature(rows):
        return sorted((key,d,kind,cid,uid if kind=="chess" else owner) for uid,key,d,kind,cid,owner in rows)
    require(signature(board(t))==signature(goal),
            "incomplete placement")
    # Confirm the exact slot, UID and owner of every undeployed stack.
    leftover = total-cost.stacks(goal)
    for before,after in zip(st["hand"],t.hand,strict=True):
        if before and before["k"]=="token" and (before["o"],before["id"]) not in leftover:
            before = None
        if before is None:
            require(after is None,"unexpected reserve")
        else:
            require(after and (after.uid,after.kind,after.id,after.owner,after.count)==(
                before["u"],before["k"],before["id"],before.get("o"),before.get("n",1)),"changed reserve")
    blind = set(pc_blind_tiles(screen))
    destinations = {m.target for m in moves}|{cost._tile(p[1]) for p in goal if p[3]=="token"}
    sources = {m.source for m in moves}
    return dict(**asdict(estimate),pcConflict=bool(blind & (sources|destinations)),
                pcSource=bool(blind & sources),pcTarget=bool(blind & destinations))


def budgets(obs,rep,model,confirm,paths,j):
    require(paths[j]["index"]==j and j>0,"missing selected route")
    goal = obs["options"][j]["board"]
    out = {}
    for side in ("bossLeft","bossRight"):
        path = paths[j][side]
        if path.get("pcConflict"):
            out[side] = dict(error="PC facing conflict")
            continue
        if "error" in path:
            out[side] = dict(error=path["error"])
            continue
        route = window.Route(goal,path["steps"],path["drops"],0,True)
        seen = window.Observation(150000,ceil(rep["wallUs"]/1000)+200,145000,100,
            True,True,True,True,True,False,False,False,dict.fromkeys(window.SCORES,1.))
        def decide(**kw):
            return window.review(model,confirm,rep,route,replace(seen,**kw))
        out[side] = {str(ms):decide(hud_ms=ms) for ms in (60000,70000,90000,145000)}
        out[side].update(low=decide(scores=dict.fromkeys(window.SCORES,.95)),
                         sale=decide(pending_sale=True),uncertain=decide(scores={}),
                         limit=decide(hud_ms=path["milliseconds"]+100))
        require(all(out[side][k]!="review" for k in ("sale","uncertain","limit")),"risk bypass")
    return out


def run(kit,root,prior,report,save):
    sys.path.insert(0,str(kit))
    from harness.catalog import load,NEWSIM_CATALOG
    gd = load(NEWSIM_CATALOG).for_mode("mode_multi_abyss")
    assets = kit/"engines/alpha040/engine"
    tables = read(assets/"tables_v3_1_1.json")
    diy = read(assets/"diy_v3_1_1.json")
    model = samples.read(prior/"rescue/model.json",speed.MODEL)["model"]
    confirm = samples.read(root/"model.json",speed.trial.WEIGHTS)
    results = []
    for split in ("train","development"):
        rows,_ = samples.samples(root,split=="train")
        for r in rows:
            obs = r.get("observation")
            if not obs or len(obs["options"])<2:
                continue
            seed = r["seed"]
            p = root/split/str(seed)/"boards.jsonl"
            raw = p.read_bytes()
            record, = [json.loads(line) for line in raw.splitlines() if b'"round":15,"band":"band_bonus"' in line[:110]]
            st = record["q"]["st"]
            require(st["seed"]==seed and st["hidden"] is True and st["round"]==15 and st["band"]=="band_bonus"
                    and record["a"]["sw"]==[] and record["a"]["board"]==obs["options"][0]["board"],"wrong source")
            custom = resolve(st,diy)
            hints = cost.active_links(board(reconstruct(gd,st)),st["econLinks"])
            routes = []
            for i,opt in enumerate(obs["options"]):
                if opt["kind"] not in ("keep","single"):
                    continue
                require(i==len(routes) and opt["moved"]==int(i!=0),"wrong proposal order")
                path = dict(index=i)
                for side in ("bossLeft","bossRight"):
                    try:
                        path[side] = calculate(gd,kit,st,side,opt["board"],custom,tables)
                    except ValueError as exc:
                        path[side] = dict(error=str(exc))
                routes.append(path)
            entry = dict(seed=seed,split=split,source=sha256(raw).hexdigest(),paths=routes,
                         activeLinks=hints,originalHints=len(st["econLinks"]))
            if split=="development":
                recorded = read(prior/"speed4"/f"development-{seed}-3000.json")
                req,rep = recorded["request"],recorded["response"]
                require(req["workers"]==4 and req["budgetMs"]==3000,"wrong budget")
                check = speed.check(rep,req,obs,model,confirm)
                entry["selected"] = check.get("index")
                if entry["selected"]:
                    entry["budgets"] = budgets(obs,rep,model,confirm,routes,entry["selected"])
            results.append(entry)
        batch = [e for e in results if e["split"]==split]
        for side in ("bossLeft","bossRight"):
            records = [p[side] for e in batch for p in e["paths"]]
            print(split,side,len(batch),Counter(v.get("error","conflict" if v.get("pcConflict") else "ok")
                                                for v in records))
    samples.seal(report,dict(offline=True,deployed=False,deviceInputs=0,verifiedLive=False,rows=results,
                              syntheticClock=True,calibrationOnly=True),save)


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    for k in ("kit","archive134","archive136","output"):
        parser.add_argument(k,type=Path)
    parser.add_argument("--save",action="store_true")
    args = parser.parse_args()
    run(args.kit.resolve(),args.archive134,args.archive136,args.output,args.save)
