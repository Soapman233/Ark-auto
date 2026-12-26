"""Offline comparison of M01 board inspections, placements and facing reads.

The historical position is a hypothesis. Even a matching detail ID does
not verify the direction. No module here can issue a controller command.
"""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(BUNDLE/"tools"), str(ROOT/"tools")]
from desktop_joint_latency import RUNS, OUTPUT, ZONE, positive, milliseconds

FOLDER = RUNS/"joint034-live-01-c"
BASE = FOLDER/"live/alpha-ark"
STAGE = "act3autochess_m01"
MODE = "mode_multi_funny"
DIRS = ("UP","DOWN","LEFT","RIGHT")
PICK, READ = "BoardRead.Pick", "BoardRead.ReadDetails"
MOTION = ("Board.MoveToTile", "Board.ReleaseTarget", "Board.ChooseFacing")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def load(path):
    return json.loads(path.read_text("utf-8-sig"))


def points(view):
    cfg = load(KIT/"calib/board.m01.json")
    require(cfg["stageId"] == STAGE and cfg["groundGeometry"] == "board.json"
            and cfg["views"][view]["heightCorrection"] == [],"uncalibrated stage")
    geometry = load(KIT/"calib/board.json")["views"][view]["groundCenters"]
    mapped = {(round(x), round(y)):(r,c) for r,c,x,y in geometry}
    require(len(mapped) == len(geometry) == len(set(mapped.values())), "ambiguous grid")
    return mapped


def trace(path, process):
    """Bind successful detail nodes to the underlying native actions."""
    actions, nodes, moves = {}, [], []
    tag = f"[Px{process}]".encode("ascii")
    with path.open("rb") as stream:
        for line in stream:
            if tag not in line or b"Board" not in line:
                continue
            if b"::run_action]" in line and b"[result=" in line:
                action = json.loads(line.split(b"[result=",1)[1].rstrip()[:-1])
                if action["name"] not in (PICK,READ,*MOTION):
                    continue
                timestamp = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=ZONE).timestamp()
                index = action["action_id"]
                require(index not in actions and action["success"] is True,"ambiguous action")
                actions[index] = (timestamp,action)
                if action["name"] in MOTION:
                    moves.append((timestamp,action))
            elif b"Node.PipelineNode.Succeeded" in line and b"BoardRead." in line:
                data = json.loads(line.split(b"[details=",1)[1].rstrip()[:-1])
                node = data["node_details"]
                if node["name"] not in (PICK,READ):
                    continue
                stamp,act = actions[node["action_id"]]
                reco = data["reco_details"]
                require(act == data["action_details"] and node["completed"] is True and act["action"]=="Click"
                        and node["name"] == act["name"] == reco["name"] and reco["algorithm"]=="Custom"
                        and node["reco_id"] == reco["reco_id"] and act["box"] == reco["box"],"node mismatch")
                detail = reco["detail"]
                require(detail["filtered"] == [detail["best"]],"multiple recognized candidates")
                nodes.append((stamp,data["task_id"],act,detail["best"]["detail"],
                              reco.get("image_status") == "not_captured"))
    require(sum(act["name"] in (PICK,READ) for _,act in actions.values()) == len(nodes),"missing action record")
    return nodes, moves


def inspections(nodes, normal):
    observed = {}
    require(len(nodes) % 2 == 0,"unpaired detail")
    for pick,read in zip(nodes[::2],nodes[1::2]):
        t1,k1,a,_,unavailable = pick
        t2,k2,b,identity,_ = read
        require(k1==k2 and 0 < t2-t1 < 3 and a["name"]==PICK and b["name"]==READ
                and b["action_id"] == a["action_id"]+1,"different inspection")
        pixel = tuple(a["detail"]["point"])
        require(a["box"]==[*pixel,1,1] and pixel in normal,"unknown selected location")
        tile=normal[pixel]
        require(tile not in observed and identity.get("id")
                and identity.get("candidateIds")==[identity["id"]],"unresolved inspected identity")
        observed[tile] = dict(id=identity["id"], elapsedMs=milliseconds(t1,t2), noPickImage=unavailable)
    return observed


def swipes(moves, drag):
    verified = defaultdict(list)
    for i,(_,act) in enumerate(moves):
        if act["name"] != MOTION[-1]:
            continue
        require(i>=2,"missing deployment")
        triplet = moves[i-2:i+1]
        require(tuple(a["name"] for _,a in triplet)==MOTION and
                [a["action"] for _,a in triplet]==["TouchMove","TouchUp","Swipe"] and
                [a["action_id"] for _,a in triplet]==list(range(act["action_id"]-2,act["action_id"]+1)) and
                0 < triplet[-1][0]-triplet[0][0] < 3,"unmatched motion")
        pos = tuple(triplet[0][1]["detail"]["point"])
        require(pos in drag,"unexpected target")
        end = act["detail"]["end"]
        x,y = act["detail"]["begin"]
        require(len(end) == 1 and abs(x-pos[0])<30 and abs(y-pos[1])<34,"uncertain facing origin")
        dx,dy = end[0][0]-x,end[0][1]-y
        require(bool(dx) != bool(dy) and max(abs(dx),abs(dy))>=100,"invalid swipe")
        verified[drag[pos]].append(("RIGHT" if dx>0 else "LEFT") if dx else ("DOWN" if dy>0 else "UP"))
    return verified


def own(row,rnd):
    state = row["state"]
    me = state["self"]
    require(row["decision"]=="prep" and row["round"]==rnd==state["match"]["round"]
            and state["config"]["modeId"]==MODE and state["match"]["stageId"]==STAGE
            and me["deployField"]=="normal" and me["bandId"]=="band_amiya", "mismatched board")
    return me


def prior_layout(row,rnd):
    me = own(row,rnd)
    items = [p for p in me["hand"]+me["board"] if p]
    known = {p["uid"]:p["id"] for p in items if p["kind"]=="chess" and positive(p["uid"])}
    require(len(items)==len(known),"ambiguous inventory")
    layout,receipt = row["result"]["layout"],row["result"]["ready"]
    require(layout["stageId"]==STAGE and layout["round"]==rnd==receipt["startedRound"]
            and receipt["submitted"] is True,"unverified prior round")
    planned = {tuple(p["to"]):(known[p["uid"]],p["dir"]) for p in layout["board"]}
    require(len(planned)==len(layout["board"])==len({p["uid"] for p in layout["board"]}),"duplicate assignments")
    return planned


def compare(planned, fresh, details, directions):
    cells = []
    require(set(planned)==set(fresh)==set(details) and planned,"different coordinates")
    for tile,(prior,facing) in sorted(planned.items()):
        cid,now = fresh[tile]
        require(cid == details[tile]["id"],"new ledger disagrees with explicit details")
        issues = []
        if cid != prior:
            issues.append("identityChanged")
        if facing not in DIRS or now not in DIRS:
            issues.append("unknownFacing")
        elif facing != now:
            issues.append("facingDiffersFromPriorLayout")
        commands = directions.get(tile,[])
        if commands and commands[-1]!=facing:
            issues.append("priorSwipeMismatch")
        cells.append(dict(tile=list(tile), priorFacing=facing, currentRead=now,
                          priorRoundSwipes=commands, explicitIdMatches=(cid==prior),
                          elapsedBetweenDetailActionsMs=details[tile]["elapsedMs"],
                          sourceImageMissing=details[tile]["noPickImage"],
                          issues=issues, directReadRequired=True))
    return cells


def check_archive():
    status=load(FOLDER/"status.json")
    require(status["device"]=="adb" and positive(status["pid"]),"unknown session")
    nodes,moves = trace(BASE/"maa/maafw.log",status["pid"])
    log=(BASE/"game00/decisions.jsonl").read_bytes()
    rows=[json.loads(x) for x in log.splitlines() if x.strip()]
    normal,drag=points("normal"),points("drag")
    reports=[]
    for rnd in (5,6,7):
        start,=[r for r in rows if r.get("round")==rnd and r["decision"]=="prep start"]
        last,=[r for r in rows if r.get("round")==rnd-1 and r["decision"]=="prep"
               and r["command"]["name"]=="end"]
        before,=[r for r in rows if r.get("round")==rnd-1 and r["decision"]=="prep start"]
        first=next(r for r in rows if r.get("round")==rnd and r["decision"]=="prep")
        me=own(first,rnd)
        since=start["t"]-start["result"]["prepMs"]/1000
        require(before["t"] < last["t"] < since < start["t"] < first["t"],"out-of-order round")
        require(start["result"]["reads"]["board"]=="round roster" and start["result"]["fieldIdentities"]==0,
                "not a full board detail scan")
        evidence=inspections([entry for entry in nodes if since<=entry[0]<=start["t"]],normal)
        directions=swipes([entry for entry in moves if before["t"]<=entry[0]<=last["t"]],drag)
        fresh={(p["row"],p["col"]):(p["id"],p["dir"]) for p in me["board"] if p["kind"]=="chess"}
        require(len(fresh)==len(me["board"])==me["deployCount"],"inconsistent operator count")
        cells=compare(prior_layout(last,rnd-1),fresh,evidence,directions)
        reports.append(dict(round=rnd, cells=cells))
    cells=[c for section in reports for c in section["cells"]]
    return dict(offline=True,deviceInputs=0,stage=STAGE,mode=MODE,hash=sha256(log).hexdigest(),
                count=len(cells),explicitIdMatches=sum(c["explicitIdMatches"] for c in cells),
                facingDisagreements=sum("facingDiffersFromPriorLayout" in c["issues"] for c in cells),
                scansElided=0,rounds=reports,
                cautions=["Native detail actions prove a read of the operator ID, not its facing.",
                          "A recorded swipe gives the requested direction, not the resulting in-game direction.",
                          "No prior state is used to skip scans. Fresh cell evidence on this map is missing."])


def adverse_frames():
    """Test the limits of saved frames. Neither is a clean opening observation."""
    sys.path.insert(0,str(KIT))
    import importlib.util
    from contextlib import ExitStack
    from PIL import Image
    import numpy as np
    from harness.screen.deploy import read_board, tile_point
    from harness.screen.board import field
    # A private reader avoids changing the worker's cached recognizer in tests.
    # The bundled reader leaves both JSON handles for GC. Close them explicitly.
    assets=KIT/"integrations/field-recognition"
    spec=importlib.util.spec_from_file_location("cell_field_reader",assets/"field_infer.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with ExitStack() as opened:
        module.open=lambda *a,**kwargs: opened.enter_context(open(*a,**kwargs))
        model=module.FieldRecognizer(str(assets/"field_model.onnx"),str(assets/"field_geom.json"),threads=1)
        del module.open
    stage=load(KIT/"data/catalog-newsim.json")["raw"]["stages"][STAGE]
    board=read_board(KIT/"calib/board.m01.json")
    samples=[]
    for rnd,view,path,reason in (
        (6,"normal",ROOT/".runtime/trial10/joint034-game5.png","detailOverlay"),
        (7,"shopExpanded",BASE/"maa/on_error/2026.12.23-00.09.19.995_Shop.BuySlot.png","laterShop")):
        tiles={tuple(t):tile_point(board,*t,view_name=view)
               for kind in ("melee","rangedOnly") for t in stage["deployTiles"]["normal"][kind]}
        with Image.open(path) as im:
            rgb=np.asarray(im.convert("RGB").resize((1280,720),Image.Resampling.BILINEAR))
        if view=="normal":
            result=field.field_rows(model,rgb[:,:,::-1],STAGE,tiles,{},all_points=True,include_empty=True)
        else:
            result=model.recognize(rgb,STAGE,include_empty=True,cells=list(tiles),view=view)
        row,=[e for e in result if (e["row"],e["col"])==(12,5)]
        samples.append(dict(round=rnd,reason=reason,occupied=row["occupied"],pEmpty=row["p_empty"],
                            predictedDirection=row.get("dir"),directionScore=row.get("dir_confidence"),
                            validOpening=False,sha256=sha256(path.read_bytes()).hexdigest()))
    return dict(offline=True, deviceInputs=0, stageValidated=model.is_validated(STAGE),
                cell=[12,5],samples=samples)


if __name__=="__main__":
    report=check_archive()
    report["negativeControls"]=adverse_frames()
    OUTPUT.mkdir(parents=True,exist_ok=True)
    (OUTPUT/"cells.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print(json.dumps({k:v for k,v in report.items() if k!="rounds"},indent=2))
