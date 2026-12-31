"""Check joint paid merges against raw observations before the ledger consumes them."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from math import isfinite
from threading import Lock, get_ident
from time import perf_counter

import desktop_shop_gear as gear
import desktop_shop_cascade as cascade

ERROR = "合成或升级后未核实精锐数量与普通卡消耗，已暂停，请核对手牌和棋盘"
_lock = Lock()


def _counts(rows):
    return Counter(p["id"] for p in rows if p and p.get("kind","chess")=="chess" and p.get("id"))


@dataclass
class Gain:
    target: dict
    prior: dict
    proof: dict = None
    inspected: int = None
    collapsed: bool = False
    recover_slot: int = None
    seconds: int = None
    hud_deadline: float = None
    gear: object = None


def plan(live,own,order,operator,sources):
    if not sources and operator==order["id"]:
        return None
    if any(own["temp"][5:]) or any(loc["area"]=="temp" for loc in sources) or (
            operator!=order["id"] and all(own["hand"])):
        # The native scan keeps hidden inventory verbatim. A merge may pop
        # even an unrelated hidden unit into a freed cell and duplicate it.
        raise RuntimeError("隐藏队列或满手升级无法核实，未提交购买，请先整理手牌和装备")
    base = order["id"]
    golden = live.gd.golden_id_of(base)
    if (not base.endswith("_a") or golden!=base[:-2]+"_b" or operator not in (base,golden)
            or operator!=base and sources):
        raise ValueError("unverified elite variant")
    used = Counter(loc["area"] for loc in sources)
    if (sources and (len(sources)+1!=live.gd.merge_count(base)
                     or not used.keys()<={"board","hand","temp"}
                     or any(loc["piece"].id!=base for loc in sources))):
        raise ValueError("inconsistent merge sources")
    prior = {area:_counts(own[area]) for area in ("hand","board")}
    for area in prior:
        model = live.model_state["self"]
        recorded = live.row["state"]["self"]
        if any(_counts(v.get(area,[]))!=prior[area] for v in (model,recorded)):
            raise ValueError("inconsistent pre-merge roster")
    area = "board" if used["board"] else "hand"
    target = dict(id=golden,area=area,before=prior[area][golden],hand=used["hand"],
                  board=used["board"],hidden=used["temp"])
    return Gain(target,prior,gear=gear.plan(live,own,base,target,sources))


def _origin(row,area):
    source = row.get("source")
    if source=="details":
        return source
    if area=="board" and not source:
        source = "field"
    score = row.get("confidence")
    if (source==("field" if area=="board" else "bench")
            and type(score) in (float,int) and .8<=score<=1):
        return source


def _eligible(row,ident,area):
    return (row.get("id")==ident and row.get("kind","chess")=="chess"
            and row.get("candidateIds")==[ident] and _origin(row,area)
            and (area=="board" or row.get("status")=="occupied"))


def _keep(prior,after):
    return all(after[key]>=n for key,n in prior.items() if key.endswith("_b"))


def _evidence(ticket,scan):
    gain = ticket.hand.gain
    q = gain.target
    area, elite, base = q["area"],q["id"],ticket.order["id"]
    if (scan.get("round")!=ticket.turn[1] or scan.get("stageId")!=ticket.turn[3]
            or scan.get("funds")!=ticket.order["fundsBefore"]-ticket.order["price"]
            or not isinstance(scan.get("hand"),list)
            or area=="board" and (scan.get("boardSource")!="screen" or not isinstance(scan.get("board"),list))):
        raise RuntimeError(ERROR)
    checked = {}
    for key in ("hand","board"):
        rows = scan.get(key)
        if rows is None:
            continue
        counts = _counts(rows)
        before = gain.prior[key]
        if (not _keep(before,counts) or counts[base]!=before[base]-q[key]
                or counts[elite]!=before[elite]+int(area==key)):
            raise RuntimeError(ERROR)
        checked[key] = counts[base]
    found = []
    for row in scan[area]:
        if row.get("id")!=elite:
            continue
        if not _eligible(row,elite,area):
            raise RuntimeError(ERROR)
        hit = dict(source=_origin(row,area))
        if area=="board":
            hit.update(row=row["row"],col=row["col"])
        else:
            hit["slot"] = row["screenSlot"]
        found.append(hit)
    if len(found)!=q["before"]+1:
        raise RuntimeError(ERROR)
    if gain.recover_slot is not None and not any(
            hit.get("slot")==gain.recover_slot and (gain.inspected is None or hit["source"]=="details")
            for hit in found):
        raise RuntimeError(ERROR)
    return dict(id=elite,area=area,seen=found,ordinary=checked,detailSlot=gain.inspected)


def _single_conflict(ticket,rows):
    """One excess copy of the right base in the hand. Never guess a missing slot."""
    q = ticket.hand.gain.target
    if q["area"]!="hand" or not rows:
        return None
    base = ticket.order["id"]
    counts = _counts(rows)
    if (counts[q["id"]]!=q["before"] or counts[base]!=1
            or ticket.hand.gain.prior["hand"][base]!=q["hand"]):
        return None
    matches = [r["screenSlot"] for r in rows if _eligible(r,base,"hand") and r.get("source")=="bench"]
    if len(matches)==1 and type(matches[0]) is int and 0<=matches[0]<10:
        return matches[0]


def _window(live,p,seconds):
    from desktop_recovery import _remaining, _ready_reserve
    from desktop_shop_debit import _turn
    left = _remaining(live,live.guard.check)
    if p.hand.gain and p.hand.gain.hud_deadline is not None:
        left = min(left,p.hand.gain.hud_deadline-perf_counter())
    deadline = live.prep_deadline()
    if (live._debit_scan is not p or live.track is not p.hand.track or live.reader is not p.hand.reader
            or live.observed is not p.observed or _turn(live.state)!=p.turn or live.clock is not p.clock
            or live.state.actions!=p.actions or not isfinite(left) or left<=_ready_reserve(live)+seconds
            or not isfinite(deadline) or deadline>p.deadline):
        raise RuntimeError(ERROR)
    p.deadline = deadline


def _hud(live,p,frame,margin):
    from desktop_recovery import _joint_mode
    started = perf_counter()
    _joint_mode(frame,p.turn[2])
    text = frame.text("Screen.PrepSeconds",min_score=.95)
    gain = p.hand.gain
    cap = live.gd.mode["rounds"].get(str(p.turn[1]),{}).get("prepTime")
    if (not isinstance(text,str) or not text.isascii() or not text.isdecimal() or len(text)>3
            or type(cap) is not int or not 3<int(text)<=cap
            or gain.seconds is not None and int(text)>gain.seconds):
        raise RuntimeError(ERROR)
    gain.seconds = int(text)
    gain.hud_deadline = min(gain.hud_deadline or p.deadline,started+gain.seconds)
    _window(live,p,margin)


def _view(live,p,tasker,expanded):
    """Only switch on a matching owner, balance and clock. No generic UI dismissal."""
    from harness.screen import shop
    class View(shop.ShopViewRecognition):
        error = None

        def analyze(self,context,argv):
            if self.error is not None:
                return None
            try:
                result = super().analyze(context,argv)
                if result is not None:
                    row = result.detail.get("receipt",result.detail)["before"]
                    if (row["round"]!=p.turn[1] or row["funds"]!=p.order["fundsBefore"]-p.order["price"]):
                        raise RuntimeError(ERROR)
                    _hud(live,p,shop.Frame(context,argv.image),2 if expanded else 9)
                return result
            except Exception as exc:
                self.error = exc
                return None

    view = View(expanded)
    with shop.task_recognition(tasker,"ArkShopView",view):
        run = shop.run_task(tasker,"Shop.SetView",{"Shop.SetView":{
            "next":["Shop.ViewAlreadySet","Shop.SwitchView","Scene.ActionBoundary"]}})
    if view.error is not None:
        raise RuntimeError(ERROR) from view.error
    if run.finished("Shop.SwitchView"):
        before = shop.completed_data(run.nodes,"Shop.SwitchView")["before"]
        return dict(before=before,after=dict(before,expanded=expanded),clicked=True)
    result = shop.completed_data(run.nodes,"Shop.ViewAlreadySet")
    if not run.succeeded or not result:
        raise RuntimeError(ERROR)
    return result["receipt"]


def _sold_and_present(live,p,frame):
    from desktop_bench import source_slot
    from harness.screen import shop
    q = p.order
    reader = live.reader
    mode = reader.mode_records[p.turn[2]]
    rows = [c for c in reader.shop_positions(mode,q["shopLevel"])
            if c["engineIndex"]==q["slot"] and c["screenIndex"]==q["screenSlot"]]
    if (len(rows)!=1 or not rows[0].get("soldROI") or not frame.hit("Shop.Expanded")
            or not frame.hit("Screen.ShopSold",roi=rows[0]["soldROI"])
            or shop.shop_reward_phase(frame) is not False or frame.hit("Shop.ConfirmLevelText")):
        return False
    _hud(live,p,frame,0)
    gain = p.hand.gain
    i = gain.recover_slot
    row = source_slot(reader,frame.image,i,view="shopExpanded")
    # The expanded view can mistake the elite for its base. This last
    # observation confirms presence only. It never establishes the upgrade.
    return bool(row and row.get("screenSlot")==i and row.get("id") in (q["id"],gain.target["id"])
                and _eligible(row,row["id"],"hand") and row.get("source")=="bench")


def _restored(live,p):
    # Shop.SwitchView returns a predicted state. Require an observed acknowledgement,
    # with no switch, dismiss or other action in this task.
    from harness.screen import shop
    _window(live,p,0)
    class Restored(shop.ShopViewRecognition):
        def analyze(self,context,argv):
            result = super().analyze(context,argv)
            if result is None or not _sold_and_present(live,p,shop.Frame(context,argv.image)):
                return None
            return result

    with shop.task_recognition(live.tasker,"ArkShopView",Restored(True)):
        entry = "Desktop.VerifyEliteShop"
        run = shop.run_task(live.tasker,entry,{
            entry:dict(pre_delay=0,post_delay=0,timeout=1600,next=["Shop.ViewAlreadySet","Scene.ActionBoundary"])
        })
    detail = shop.completed_data(run.nodes,"Shop.ViewAlreadySet") or {}
    r = detail.get("receipt",{})
    if (not run.succeeded or r.get("clicked") is not False or r.get("after")!=dict(
            round=p.turn[1],funds=p.order["fundsBefore"]-p.order["price"],expanded=True)):
        raise RuntimeError("精锐复核后未看见本轮商店恢复，已暂停")
    _window(live,p,0)


def _passive(live,p,entry,override):
    # An explicit transition already folded the shop. Repeated toggles during
    # its animation can select an unrelated control under the same point.
    _window(live,p,3 if entry=="Hand.Inspect" else 5)
    node = "Hand.Pick" if entry=="Hand.Inspect" else "Hand.BareSlots"
    params = dict(override or {})
    params[entry] = dict(params.get(entry,{}),next=[node,"Scene.ActionBoundary"])
    return params


@contextmanager
def monitor(live,p):
    """Scope native detail fallback and precommit checks to one reader and one track.

    Maa may call the two reader methods on a callback thread. Reconciliation
    itself runs synchronously on the owner thread after those callbacks.
    """
    if p is None or (p.hand.gain is None and p.hand.cascade is None):
        yield
        return
    from harness.screen import holdings, hand
    gain = p.hand.gain
    owner, reader, track = get_ident(),p.hand.reader,p.hand.track
    if not _lock.acquire(False):
        raise RuntimeError(ERROR)
    try:
        original = holdings.reconcile_holdings
        change = holdings.set_shop_open
        expanded = holdings.HoldingsRead.io_shop_frame
        consume = hand.HandRead.consume_hand
        run = hand.run_task
        calls = 0

        def shop(request,*args,**kwargs):
            result = expanded(request,*args,**kwargs)
            if request.reader is reader and request.facts.get("frameComplete") and request.hand:
                i = _single_conflict(p,request.hand["slots"])
                if i is not None:
                    _window(live,p,10)
                    if gain.collapsed:
                        raise RuntimeError(ERROR)
                    # Let HOLDINGS use its normal collapse, inspect and restore path.
                    gain.collapsed = True
                    gain.recover_slot = i
                    request.facts["frameComplete"] = False
            return result

        def bare(request,scan):
            if request.recognition.reader is reader:
                i = _single_conflict(p,scan.get("bench"))
                if i is not None:
                    _window(live,p,7)
                    hud = scan["hud"]
                    if (gain.inspected is not None or i not in request.selected or i in request.summons
                            or hud.get("round")!=p.turn[1] or hud.get("stageId")!=p.turn[3]
                            or hud.get("funds")!=p.order["fundsBefore"]-p.order["price"]):
                        raise RuntimeError(ERROR)
                    # Omit just this match. Bench.Slots must now obtain a unique
                    # native detail identity without a weak bench hint.
                    if gain.recover_slot not in (None,i):
                        raise RuntimeError(ERROR)
                    gain.inspected = gain.recover_slot = i
                    scan = dict(scan,empty=[j for j in scan["empty"] if j!=i],
                                bench=[r for r in scan["bench"] if r["screenSlot"]!=i],
                                variants=[r for r in scan.get("variants",()) if r["screenSlot"]!=i])
            return consume(request,scan)

        def change_view(tasker,expanded):
            if ((gain.collapsed or gain.inspected is not None)
                    and tasker.screen_recognizers is live.tasker.screen_recognizers):
                return _view(live,p,tasker,expanded)
            return change(tasker,expanded)

        def task(tasker,entry,override=None):
            if (entry in ("Hand.ScanBare","Hand.Inspect") and (gain.collapsed or gain.inspected is not None)
                    and tasker.screen_recognizers is live.tasker.screen_recognizers):
                override = _passive(live,p,entry,override)
            return run(tasker,entry,override)

        def commit(target,scan,**kwargs):
            nonlocal calls
            if target is not track and get_ident()!=owner:
                return original(target,scan,**kwargs)
            calls += 1
            if calls!=1 or target is not track or get_ident()!=owner:
                raise RuntimeError(ERROR)
            _window(live,p,0)
            proof = _evidence(p,scan) if gain else None
            if gain and (gain.collapsed or gain.inspected is not None):
                _restored(live,p)
                proof["restoredSlot"] = gain.recover_slot
                # Propagate a shorter HUD deadline only on the session thread.
                if gain.hud_deadline is not None and gain.hud_deadline<p.deadline:
                    now = perf_counter()
                    live.start_prep_timer(p.turn[1],now,max(0,gain.hud_deadline-now))
                    _window(live,p,0)
            if p.hand.cascade:
                returns = cascade.observe(p,scan,_eligible)
                _window(live,p,0)
                response = cascade.reconcile(original,target,scan,kwargs,p,returns)
                if response.get("applied") is True:
                    p.hand.cascade.proof = returns
            elif gain.gear:
                proof["rack"] = gear.observe(gain.gear,scan)
                _window(live,p,0)
                response = gear.reconcile(original,target,scan,kwargs,p,proof["rack"])
            else:
                response = original(target,scan,**kwargs)
            if gain and response.get("applied") is True:
                gain.proof = proof
            return response

        holdings.reconcile_holdings = commit
        if gain:
            holdings.set_shop_open = change_view
            holdings.HoldingsRead.io_shop_frame = shop
            hand.HandRead.consume_hand = bare
            hand.run_task = task
        try:
            yield
        finally:
            hand.run_task = run
            hand.HandRead.consume_hand = consume
            holdings.HoldingsRead.io_shop_frame = expanded
            holdings.reconcile_holdings = original
            holdings.set_shop_open = change
    finally:
        _lock.release()


def finish(live,p,result):
    gain = p.hand.gain
    if gain is None:
        return
    proof = gain.proof
    if (not proof or proof["area"] not in result["reads"]
            or proof["area"]=="board" and result.get("boardSource")!="screen"):
        raise RuntimeError(ERROR)
    own = live.track.to_screen(include_overflow=True)["self"]
    for area,normal in proof["ordinary"].items():
        counts = _counts(own[area])
        if (counts[p.order["id"]]!=normal or not _keep(gain.prior[area],counts)
                or counts[proof["id"]]!=gain.prior[area][proof["id"]]+int(area==proof["area"])):
            raise RuntimeError(ERROR)
    if gain.gear and not p.hand.cascade:
        if "temp" not in result["reads"] or result.get("rackSlots") is not None:
            raise RuntimeError(gear.ERROR)
        gear.check_after(gain.gear,proof["rack"],own)
    result["purchaseElite"] = proof


def valid_receipt(own,order,delivered,result,*,require_gear=False):
    """Reconstruct the expected delta from the original model input, not the post-buy track."""
    q = delivered.get("elite")
    proof = result.get("purchaseElite")
    route = delivered.get("route")
    if q is None:
        return route not in ("merge","upgrade") and "purchaseElite" not in result
    if (route not in ("merge","upgrade","queue","uncertain") or not isinstance(q,dict)
            or not isinstance(proof,dict) or not order["id"].endswith("_a")
            or q.get("id")!=order["id"][:-2]+"_b" or proof.get("id")!=q["id"]
            or any(type(q.get(k)) is not int or q[k]<0 for k in ("before","hand","board","hidden"))):
        return False
    used = q["hand"]+q["board"]+q["hidden"]
    area = "board" if q["board"] else "hand"
    before = _counts(own.get(area,[]))[q["id"]]
    if (route=="upgrade" and used or route=="merge" and not used
            or used and used!=(1 if order["id"]=="chess_char_2_18_a" else 2)
            or q["hidden"]!=0
            or q.get("area")!=area or q["before"]!=before or proof.get("area")!=area
            or not isinstance(proof.get("seen"),list) or len(proof["seen"])!=before+1
            or not isinstance(proof.get("ordinary"),dict) or "detailSlot" not in proof):
        return False
    reads = result["reads"]
    if area not in reads or "board" in reads and result.get("boardSource")!="screen":
        return False
    if set(proof["ordinary"])!=set(reads).intersection(("board","hand")):
        return False
    for key,n in proof["ordinary"].items():
        if type(n) is not int or n<0 or n!=_counts(own.get(key,[]))[order["id"]]-q[key]:
            return False
    locations = set()
    detail = proof["detailSlot"]
    if detail is not None and (area!="hand" or type(detail) is not int):
        return False
    for hit in proof["seen"]:
        if not isinstance(hit,dict) or hit.get("source") not in ("details","bench" if area=="hand" else "field"):
            return False
        if area=="board":
            spot = hit.get("row"),hit.get("col")
            if any(type(n) is not int or n<0 for n in spot):
                return False
        else:
            spot = hit.get("slot")
            if (type(spot) is not int or not 0<=spot<10 or detail==spot and hit["source"]!="details"):
                return False
        if spot in locations:
            return False
        locations.add(spot)
    restored = proof.get("restoredSlot")
    if "restoredSlot" in proof and (area!="hand" or type(restored) is not int or restored not in locations):
        return False
    if require_gear and not gear.valid(own,order["id"],q,proof,result):
        return False
    return detail is None or detail==restored and detail in locations
