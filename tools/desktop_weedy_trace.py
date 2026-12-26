"""Audit the 034 Weedy incidents from archived Maa events and separate images.

The archive has no paired pick/detail pixels. Neither the ledger nor the
independent image replay is ever substituted for that missing observation.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace as NS


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
RUNS = ROOT / "runs/desktop"
OUT = RUNS / "assessment046/weedy"
ZONE = timezone(timedelta(hours=8))
MODE, STAGE = "mode_multi_funny", "act3autochess_m01"
PICK, READ = "BoardRead.Pick", "BoardRead.ReadDetails"
DETAILS, NAME, LEVEL = "Screen.OperatorDetailsVisible", "Board.CarriedName", "Board.OperatorLevel"
HUD = ("Round.Number", "Screen.Funds")
TILE, POINT = (9, 8), [904, 439]
NORMAL, GOLD = "chess_char_4_05_a", "chess_char_4_05_b"
CANNON = "token_10009_weedy_cannon"
DRAG = ["Board.PickHand", "Board.LiftHand", "Board.MoveToTile", "Board.ReleaseTarget", "Board.ChooseFacing"]


def require(condition, label):
    if not condition:
        raise ValueError("Unverified 034 evidence: " + label)


def one(matches, label):
    found = list(matches)
    require(len(found) == 1, label)
    return found[0]


def observed_hp(raw):
    """Strict reading of the unfiltered, single OCR box. Never correct digits."""
    if not isinstance(raw, list) or not raw:
        return None
    panel = raw[0]
    children = panel.get("detail") or []
    if (panel.get("name") != "Screen.OperatorDetails" or panel.get("algorithm") != "And"
            or len(children) != 2 or any(e.get("algorithm") != "OCR" for e in children)):
        return None
    label = children[0]["detail"].get("best") or {}
    rows = children[1]["detail"].get("all") or []
    if label.get("text") != "攻击范围" or len(rows) != 1:
        return None
    row = rows[0]
    x, y, w, h = row["box"]
    if not (316 <= x < x+w <= 468 and 318 <= y < y+h <= 351 and .98 <= row["score"] <= 1):
        return None
    digits = re.fullmatch(r"生命([1-9][0-9]{2,4})/\1", row["text"])
    return int(digits[1]) if digits else None


def hp_values(card):
    values = {(card.get(key) or {}).get("maxHp") for key in ("stats", "statsBase")}
    for change in (card.get("potDown") or {}).values():
        values.update(change.get(key) for key in ("stats.maxHp", "statsBase.maxHp"))
    return sorted(x for x in values if type(x) is int and x > 0)


def catalogue():
    sys.path.insert(0, str(KIT))
    from harness.catalog import load, NEWSIM_CATALOG
    data = load(NEWSIM_CATALOG).for_mode(MODE)
    cards = [data.chess(cid) for cid in (NORMAL, GOLD)]
    owners = sorted(data.token(CANNON)["owners"])
    require(owners == [NORMAL, GOLD] and all(c["tokens"] == [CANNON] and c["name"] == "温蒂"
            and c["baseId"] == NORMAL and c["tier"] == 4 for c in cards), "variant/token pair")
    variants = {c["chessId"]: dict(level=c["status"]["level"], gold=c["isGolden"],
                                  hp=hp_values(c)) for c in cards}
    require(all(v["hp"] for v in variants.values()) and
            set(variants[NORMAL]["hp"]).isdisjoint(variants[GOLD]["hp"]), "HP overlap")
    return data, dict(variants=variants, tokenOwners=owners, tokenDistinguishesRank=False,
                      sourceSha256=sha256(NEWSIM_CATALOG.read_bytes()).hexdigest())


def session(suffix):
    folder = RUNS / ("joint034-live-01-" + suffix)
    root = folder / "live/alpha-ark"
    status = json.loads((folder / "status.json").read_text("utf-8-sig"))
    require(status["session"] == folder.name and status["mode"] == "joint", "session")
    history = [json.loads(line) for line in (root / "game00/decisions.jsonl").read_bytes().splitlines() if line]
    return root, status["pid"], history


def events(root, pid, names):
    """Keep only named events, with native process and line provenance."""
    tag = f"[Px{pid}]".encode()
    folder = root / "maa"
    for path in sorted([*folder.glob("maafw*.log"), *folder.glob("maafw*.log.gz")]):
        with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as file:
            for number, line in enumerate(file, 1):
                if tag not in line[:55]:
                    continue
                if b"[msg=Node.Recognition.Succeeded]" in line:
                    kind, key = "recognition", b"[details="
                elif b"[msg=Node.PipelineNode.Succeeded]" in line:
                    kind, key = "node", b"[details="
                elif b"::run_action]" in line and b"[result=" in line:
                    kind, key = "action", b"[result="
                else:
                    continue
                obj = json.loads(line.split(key, 1)[1].rstrip()[:-1])
                name = (obj["node_details"] if kind == "node" else obj)["name"]
                if name in names:
                    t = datetime.fromisoformat(line[1:24].decode()).replace(tzinfo=ZONE)
                    yield NS(name=name, kind=kind, t=t, data=obj, line=number, path=path.name)


def linked(node, action):
    data, receipt = node.data, action.data
    n, r = data["node_details"], data["reco_details"]
    require(n["completed"] is True and n["action_id"] == receipt["action_id"]
            and data["action_details"] == receipt and receipt["success"] is True
            and receipt["name"] == n["name"] == r["name"] and n["reco_id"] == r["reco_id"]
            and action.t <= node.t, "native action link")
    return receipt


def prior():
    root, pid, rows = session("c")
    reward, refresh, move, buy, stop = rows[-5:]
    r, m = reward["result"]["receipt"], move["result"]
    require(reward["decision"] == "recruitment reward" and r["submitted"] and r["id"] == NORMAL
            and r["round"] == m["round"] == 7 and m["stageId"] == STAGE and m["submitted"]
            and (m["row"], m["col"], m["facing"]) == (*TILE, "RIGHT") and m["name"] == "温蒂"
            and refresh["result"]["boardSource"] == "screen" and stop.get("error"), "R7 records")
    uid = move["command"]["uid"]
    card = move["state"]["self"]["hand"][m["handSlot"]]
    me = buy["state"]["self"]
    placed = one((c for c in me["board"] if c and c["uid"] == uid), "R7 UID")
    token = one((c for c in me["hand"] if c and c["id"] == CANNON), "R7 token")
    saved = json.loads((root / "game00/state.json").read_text("utf8"))
    require(card["uid"] == token["ownerUid"] == uid and card["id"] == placed["id"] == NORMAL
            and (placed["row"], placed["col"], placed["dir"]) == (*TILE, "RIGHT")
            and saved["track"]["board"]["9,8"]["uid"] == uid and "board" in saved["state"]["dirty_areas"],
            "dirty R7 ledger")
    window = sorted((e for e in events(root, pid, DRAG)
                     if refresh["t"] < e.t.timestamp() <= move["t"]), key=lambda e: e.t)
    nodes = [e for e in window if e.kind == "node"]
    require([e.name for e in nodes] == DRAG and len({e.data["task_id"] for e in nodes}) == 1, "R7 drag")
    actions = [linked(n, one((a for a in window if a.kind == "action" and a.name == n.name),
                             "drag action")) for n in nodes]
    ids = [a["action_id"] for a in actions]
    swipe = actions[-1]["detail"]
    x, y = swipe["begin"]
    require(ids == list(range(ids[0], ids[0]+5)) and actions[2]["detail"]["point"] == POINT
            and swipe["end"][0][0] > x+100 and swipe["end"][0][1] == y, "drag target or facing")
    return dict(round=7, reward=r, uid=uid, move=m, actionIds=ids, actionLines=[e.line for e in nodes],
                ownerUid=token["ownerUid"], dirtyAreas=saved["state"]["dirty_areas"], reusable=False)


def inspection(pair, children, receipts):
    pick, read = pair
    signals = []
    for event in pair:
        d = event.data
        node, action = receipts[d["reco_id"]]
        receipt = linked(node, action)
        require(d["reco_details"] == node.data["reco_details"] and event.t <= action.t
                and d["task_id"] == node.data["task_id"] and receipt["action"] == "Click",
                "inspection result")
        signals.append(receipt)
    point = signals[0]["detail"]["point"]
    require(pick.data["task_id"] == read.data["task_id"] and signals[0]["box"] == [*point, 1, 1]
            and pick.data["reco_details"]["box"] == signals[0]["box"]
            and signals[1]["action_id"] == signals[0]["action_id"]+1
            and signals[1]["detail"]["point"] == [1030, 70], "paired selection")

    def child(parent, key):
        e = one(children[parent.data["reco_id"]][key], "child " + key)
        require(e.data["parent_task_id"] == parent.data["task_id"] and e.t <= parent.t,
                "recognition parent")
        return e

    def best(parent, key):
        ocr = child(parent, key).data["reco_details"]
        require(ocr["algorithm"] == "OCR" and ocr["detail"]["best"] in ocr["detail"]["filtered"], key)
        return ocr["detail"]["best"]

    hud = [tuple(best(p, k)["text"] for k in HUD) for p in pair]
    require(hud[0] == hud[1] and re.fullmatch(r"回合[0-9]+", hud[0][0]), "changed HUD")
    name, level = best(read, NAME), best(read, LEVEL)
    result = read.data["reco_details"]["detail"]["best"]["detail"]
    require(name["text"] == result["name"] and level["box"] == [110, 216, 50, 32], "name or level ROI")
    panel = child(read, DETAILS)
    raw = panel.data["reco_details"]["detail"]
    elapsed = round((read.t-pick.t).total_seconds()*1000)
    require(0 < elapsed <= 2000 and pick.t < panel.t <= read.t, "pick/read time")
    return dict(round=int(hud[0][0][2:]), funds=int(hud[0][1]), point=point, task=read.data["task_id"],
                recognitionIds=[p.data["reco_id"] for p in pair],
                actionIds=[a["action_id"] for a in signals], log=panel.path,
                lines=dict(pick=pick.line, panel=panel.line, read=read.line),
                recognitionIntervalMs=elapsed, name=name, level=level, identity=result,
                imageStatus=[p.data["reco_details"]["image_status"] for p in pair],
                hp=observed_hp(raw), raw_detail=raw)


def scans(suffix):
    root, pid, rows = session(suffix)
    attach, calibration = rows[:2]
    result = calibration["result"]
    require(attach["decision"] == "match attached" and calibration["decision"] == "calibration"
            and attach["round"] == calibration["round"] and attach["t"] < calibration["t"]
            and attach["result"]["mode"] == MODE and attach["result"]["stage"] == STAGE
            and result["applied"] is False and result["issues"] == ["board:9,8: exact identity unresolved"]
            and one((c for c in result["hand"] if c["id"] == CANNON), "cannon")["screenSlot"] == 9,
            "calibration")
    children = defaultdict(lambda: defaultdict(list))
    actions, nodes, pairs = {}, {}, defaultdict(dict)
    kinds = {PICK, READ, NAME, LEVEL, DETAILS, *HUD}
    for e in events(root, pid, kinds):
        d = e.data
        if e.kind == "recognition":
            if e.name in (PICK, READ):
                pair = pairs[d["task_id"]]
                require(e.name not in pair, "repeated child task")
                pair[e.name] = e
            elif (d["task_parent"] or {}).get("kind") == "recognition":
                children[d["task_parent"]["id"]][e.name].append(e)
        elif e.kind == "action":
            require(d["action_id"] not in actions, "duplicate action")
            actions[d["action_id"]] = e
        elif e.kind == "node":
            nodes[d["node_details"]["reco_id"]] = e
    receipts = {k: (n, actions[n.data["node_details"]["action_id"]]) for k, n in nodes.items()}
    for pair in pairs.values():
        if READ not in pair:
            # E ended on another tile. Do not infer its identity.
            require(pair[PICK].data["reco_details"]["box"][:2] != POINT, "unfinished Weedy selection")
            continue
        row = inspection((pair[PICK], pair[READ]), children, receipts)
        calibrated = row["round"] == calibration["round"]
        if calibrated:
            require(attach["t"] <= pair[PICK].t.timestamp() < pair[READ].t.timestamp() < calibration["t"],
                    "outside calibration")
        row.update(session=suffix, calibrationRound=calibration["round"] if calibrated else None,
                   attachToCalibrationMs=round((calibration["t"]-attach["t"])*1000) if calibrated else None)
        yield row


def trace():
    data, info = catalogue()
    found, controls = [], []
    for suffix in "deg":
        for row in scans(suffix):
            identity = row["identity"]
            if row["point"] == POINT:
                require(identity == dict(name="温蒂", baseId=NORMAL, id=None, candidateIds=[NORMAL, GOLD])
                        and row["imageStatus"] == ["not_captured", "not_captured"], "unresolved target")
                row["catalogueMatches"] = [cid for cid, v in info["variants"].items() if row["hp"] in v["hp"]]
                found.append(row)
            else:
                card = data.chess(identity["id"])
                require(card and card["status"]["level"] == int(row["level"]["text"]), "control level")
                hp = row["hp"]
                boxes = row["raw_detail"][0]["detail"][1]["detail"]["all"]
                controls.append(dict(session=suffix, round=row["round"], line=row["lines"]["panel"],
                                     id=identity["id"], name=identity["name"], hp=hp,
                                     rawText=[b["text"] for b in boxes],
                                     matchesKnownCard=(hp in hp_values(card)) if hp else None))
    found.sort(key=lambda r: (r["round"], r["session"]))
    require([r["round"] for r in found] == [8, 9, 10, 10], "expected R8/R9/R10 scans")
    return dict(offline=True, deviceInputs=0, mode=MODE, stage=STAGE, tile=list(TILE), prior=prior(),
                catalogue=info, incidents=found, otherTileControls=controls, pairedFrameCount=0,
                uniqueRounds=len({r["round"] for r in found}),
                completedCalibrations=sum(r["calibrationRound"] is not None for r in found),
                appliedCalibrations=0, originalRankProofReproduced=False, runtimeAcceptance=False,
                limitations=["HP is an independent static catalogue comparison. Buffs and items may change HP.",
                             "Repeated reads in this match are correlated. No Weedy detail frame was saved.",
                             "R10 in E stopped before the final operator read, without a new calibration receipt."])


def save(filename, report):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / filename).write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf8")


def frames():
    """Run real OCR on separate controls and compare field-only vs cold attachment."""
    if Path(sys.executable).resolve().parent != KIT / "runtime":
        raise SystemExit("Use the selected ArkHarness portable Python with --frames")
    sys.path[:0] = [str(BUNDLE/"tools"), str(KIT)]
    os.environ["PATH"] = str(KIT/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    import desktop_rank as rank
    import numpy as np
    from PIL import Image
    from maa.custom_recognition import CustomRecognition
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.board import field
    from harness.screen.board_read import board_points
    from harness.screen.deploy import deployment_tiles, read_board
    from harness.screen.device.hud import read_json
    from harness.screen.native import Frame, OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import run

    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    reader.mode_id_hint = MODE
    board = read_board(KIT/"calib/board.m01.json")
    params = read_json(KIT/"resource/pipeline/BOARD_READ.json")["BoardRead.Anchor"]["custom_recognition_param"]
    model = field.recognizer()
    require(board["stageId"] == STAGE and STAGE in reader.mode_records[MODE]["stages"], "stage")

    class Probe(CustomRecognition):
        def analyze(self, context, argv):
            frame = Frame(context, argv.image)
            if self.board:
                self.result = dict(round=frame.text(HUD[0]), funds=frame.text(HUD[1]),
                                   expanded=frame.hit("Shop.Expanded"), detailOpen=frame.hit(DETAILS))
            else:
                panel = frame.node(DETAILS)
                group = panel.best_result.sub_results[0]
                hp = group.best_result.sub_results[1]
                self.result = dict(name=frame.text(NAME, expected=reader.chess_detail_expected),
                                   visible=panel.hit, groupHit=group.hit, hpHit=hp.hit,
                                   allText=[r.text for r in hp.all_results], strictHp=observed_hp(panel.raw_detail),
                                   maskedLevel=rank._level(frame))
            return self.AnalyzeResult((0, 0, 1, 1), {})

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource, probe = Resource(), Probe()
    require(resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
            and resource.register_custom_recognition("ArkReadScreen", probe), "offline resource")
    ctl = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
    tasker = Tasker()
    require(ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
            and tasker.bind(resource, ctl), "offline controller")

    def read(name, is_board):
        path = ROOT / f".runtime/trial10/joint034-{name}.png"
        with Image.open(path) as image:
            rgb = image.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
            ctl.image = np.asarray(rgb)[:, :, ::-1].copy()
        probe.board, probe.result = is_board, None
        run(tasker, "ReadScreen")
        require(probe.result is not None, "offline observation")
        return dict(image=path.name, sha256=sha256(path.read_bytes()).hexdigest(), **probe.result)

    boards, controls = [], []
    for name, rnd in (("err7", 8), ("9mid", 9), ("r9late", 10), ("clear", 10)):
        info = read(name, True)
        require(info["round"] == f"回合{rnd}" and info["funds"] == "11" and not info["detailOpen"], name)
        view = "shopExpanded" if info["expanded"] else "normal"
        points = board_points(board, deployment_tiles(reader.stages[STAGE], "normal"), view=view)
        rows = field.deployment_rows(model, reader, ctl.image, STAGE, points, params, view=view)
        count = field.deployment_count(rows, points, 8, (), params["occupancy"])
        require(count == 7, "field count")
        uncertain = set()
        facings, pieces = field.field_observation(model, reader, ctl.image, STAGE, points, {}, count, params,
                                                view=view, board=board, rows=rows, uncertain_tiles=uncertain)
        row = one((r for r in rows if (r["row"], r["col"]) == TILE), "field cell")
        detail = dict(name="温蒂", id=None, baseId=NORMAL, candidateIds=[NORMAL, GOLD])
        variant = rank._variant(reader, detail, row, TILE, facings[TILE])
        require(variant == (NORMAL, {1: NORMAL, 60: GOLD}) and TILE not in uncertain, "field candidate")
        boards.append(dict(**info, view=view, count=count, observedPoint=points[TILE], fieldOnly=row,
                           coldScanResolved=TILE in pieces, pickViewEligible=not info["expanded"],
                           variantCandidate=variant[0], matchedOriginalSelection=False))
    for name, level, strict in (("game5", 1, None), ("buy", 55, None), ("f", 50, 2493)):
        info = read(name, False)
        require(info["visible"] and info["name"] not in ("", "温蒂") and info["maskedLevel"] == level
                and info["strictHp"] == strict, "separate detail control")
        controls.append(info)
    return dict(offline=True, deviceInputs=0, validatedStage=model.is_validated(STAGE),
                pairedFrameCount=0, fieldPictures=boards, separateOtherOperators=controls)


if __name__ == "__main__":
    include_images = sys.argv[1:] == ["--frames"]
    if sys.argv[1:] and not include_images:
        raise SystemExit("usage: desktop_weedy_trace.py [--frames]")
    sys.argv = sys.argv[:1]
    report = trace()
    save("trace.json", report)
    save("sample.json", report["incidents"][0]["raw_detail"])
    print("Native observations", [(r["session"], r["round"], r["level"]["text"], r["hp"])
                                  for r in report["incidents"]])
    if include_images:
        replay = frames()
        save("frames.json", replay)
        print("Field-only evidence", len(replay["fieldPictures"]), "paired images", replay["pairedFrameCount"])
