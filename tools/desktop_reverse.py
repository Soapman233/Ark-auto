"""Opt-in solo formation and one-action-at-a-time income transactions.

The original model owns combat. No coordinates, native inputs or match starts
are generated in this module. Every economic recommendation is decoded and
executed through the existing ArkHarness command and receipt paths.
"""
from contextlib import contextmanager
from copy import deepcopy
import re

INV, MIR, VIS = "investShip", "miraShip", "visiShip"
SWIRE, LOGOS, SHU = "chess_char_3_27_a", "chess_char_6_08_a", "chess_char_5_05_a"
COINS = {"chess_item_1_03_e_a": 1, "chess_item_1_03_e_b": 2}
LABEL = {SWIRE:"诗怀雅", LOGOS:"逻各斯", SHU:"黍"}
MEMBERS = {INV:3, MIR:2, VIS:2}
SOURCE = "reverse"
PRIORITY = ("可露希尔", "锡人", "山", "老鲤", "凛御银灰", "云迹", "安洁莉娜",
            "星源", "遥", "维娜·维多利亚", "复奏", "空弦", "渡桥", "寒檀")


def requested(req):
    if req.get("reverse", False) is False:
        return False
    if (req.get("reverse") is not True or req.get("mode")!="solo" or req.get("device") not in ("pc","adb")
            or req.get("start") not in (None,"attach")
            or not re.fullmatch(r"mode_single_(1[0-9]|20)", req.get("modeId") or "")
            or any(req.get(k) for k in ("allowPivot","preferReward","squad10","alliance13","replay","source","dryRun"))):
        raise ValueError("自动搭阵倒转仅支持独立模拟 N10–N20，不能与其他改选开关同时启用")
    return True


@contextmanager
def fresh_price(reader, *, click=None):
    """The normal price shortcut can infer 0 or 1 from tactic history alone."""
    from harness.screen.read import shop_refresh_price
    had = "control_price" in vars(reader)
    original = reader.control_price
    seen = []
    def price(frame, action, level, round_no, *args, **kw):
        if action != "refresh":
            return original(frame,action,level,round_no,*args,**kw)
        value = shop_refresh_price(frame)
        marker = frame.hit("Shop.FreeRefresh")
        free = type(value) is int and value == 0 and marker
        paid = type(value) is int and value == 1 and not marker
        if click is not None:
            from harness.screen.shop import shop_status
            live, expected, cost = click
            if (seen or not (free if cost==0 else paid) or (round_no,level)!=expected[:2]
                    or shop_status(frame,level)!=expected or frame.hit("Recovery.Notice")):
                seen.append(None)
                return None
            live.guard.check()
        seen.append(0 if free else 1 if paid else None)
        return value
    reader.control_price = price
    try:
        yield seen
    finally:
        if had:
            reader.control_price = original
        else:
            del reader.control_price


def roster(gd, own):
    """Count actual distinct operators. Tokens and repeated copies add no seats."""
    members = {k:set() for k in MEMBERS}
    for p in own["board"] + own["hand"]:
        if not p or p.get("kind") != "chess":
            continue
        rec = gd.chess(p["id"])
        if not rec:
            raise RuntimeError("倒转阵容干员身份不完整")
        for b in rec["bonds"]:
            if b in members:
                members[b].add(gd.base_id_of(p["id"]))
    return members


def layers(own, visible, members):
    values = {}
    for key,minimum in MEMBERS.items():
        a,b = ([s for s in view.get("bonds") or [] if s and s.get("bondId")==key] for view in (own,visible))
        if (len(a)==len(b)==1 and len(members[key])>=minimum and a[0].get("active") is True
                and b[0].get("active") is not False and not any(x.get("layerReadFailed") for x in (a[0],b[0]))
                and all(type(x.get("layers")) is int for x in (a[0],b[0]))
                and a[0]["layers"]==b[0]["layers"] and 0<=a[0]["layers"]<=999):
            values[key] = a[0]["layers"]
    return values


def quoted(own, visible):
    result = {}
    a,b = own["shop"]["slots"],visible["shop"].get("slots") or []
    if len(a)!=len(b) or not 1<=len(a)<=10:
        return result
    for i,(p,q) in enumerate(zip(a,b)):
        if (p and q and p.get("kind")=="chess" and p.get("sold") is q.get("sold") is False
                and p.get("id") and type(p.get("price")) is int and type(q.get("price")) is int
                and 0<p["price"]<=own["funds"] and all(p[k]==q.get(k) for k in ("id","price","kind"))):
            result[i] = p
    return result


def shop_signature(shop):
    return tuple((p.get("id"), p.get("sold"), p.get("price")) if p else None for p in shop.get("slots") or ())


def holding(own):
    return {p["uid"]:p["id"] for p in own["hand"]+own["board"] if p and p["kind"]=="chess"}


class Reverse:
    def __init__(self):
        self.turn = self.pending = self.trade = None
        self.trades = self.profit = 0
        self.attempts = self.rolls = self.setup = 0
        self.free_view = None
        self.paid_view = None
        self.primed = False
        self.last_observation = None
        self.spent_slots = {}
        self.note = "等待整备画面"

    def _order(self, live, choice, reason, *, paid=False):
        from harness.adapters.alpha import decode
        from desktop_shop_recovery import repeats_paid
        live.guard.check()
        own = live.model_state["self"]
        cmd_id = live.row.get("commandId")
        if not cmd_id or self.pending or self.last_observation is live.observed:
            raise RuntimeError("倒转操作缺少新画面或上一笔回执")
        op = choice["kind"]
        if op=="buy" and (choice["idx"] in self.spent_slots or repeats_paid(live, live.model_state, choice["idx"])):
            raise RuntimeError("倒转购入记录存在冲突，已停止")
        action, command = decode(choice,own)
        self.note = reason
        live.row.update(reverse=dict(phase=reason, before=own["funds"], trade=bool(self.trade),
                                     choice=choice, level=own["shop"]["level"]))
        if op!="end":
            self.pending = dict(command=command.copy(), id=cmd_id, before=own["funds"], level=own["shop"]["level"],
                                signature=shop_signature(own["shop"]), owned=holding(own),
                                paid=paid, ack=False)
            if op=="buy":
                self.pending["slot"] = deepcopy(own["shop"]["slots"][choice["idx"]])
                # Record which other slots already offered the same card.
                # Vision may discount those copies without moving them.
                cid = self.pending["slot"]["id"]
                copies = {i for i,card in quoted(own,live.observed["self"]).items() if card["id"]==cid}
                self.spent_slots[choice["idx"]] = (cid, copies)
            if op=="level":
                self.pending["price"]=own["shop"]["upgradePrice"]
            if op=="refresh":
                self.pending["price"]=own["shop"]["refreshPrice"]
            if op=="equip":
                self.pending["value"]=COINS[next(p["id"] for p in own["temp"] if p and p["uid"]==choice["item"])]
        self.last_observation = live.observed
        # AlphaBackend accounts for its original proposal as soon as it decodes
        # it. Make the next turn's counters describe the issued action instead.
        backend = live.backend
        old = live.row["alphaArk"]["action"]
        counter = {"buy":"buys","sell":"sells","refresh":"refreshes"}
        if old["kind"] in counter:
            key=counter[old["kind"]]
            backend.counts[key] = max(0,backend.counts[key]-1)
        if op in counter:
            backend.counts[counter[op]] += 1
        live.replace_command(SOURCE, command, action, live.policy_action_name(action))
        self.attempts += 1

    def receipt(self, live, row):
        p = self.pending
        if not p or row.get("decision")!="prep":
            return
        r = row.get("result")
        c = p["command"]
        op = c["name"]
        if (p["ack"] or row.get("decisionSource")!=p.get("source",SOURCE) or row.get("commandId")!=p["id"]
                or row.get("command")!=c or not isinstance(r,dict) or row.get("round")!=self.turn[1]
                or not self._matches(op,c,p,r)):
            raise RuntimeError("倒转回执与待核实操作不符，未重试")
        p["ack"] = True
        if op=="buy" and p["paid"]:
            # Prove the new hand slot and rack contents from a fresh scan.
            live.mark_holdings_dirty("hand","temp")
            live.save()

    def _matches(self, op, cmd, p, r):
        if op=="buy":
            return (r.get("submitted") is True and not r.get("alreadyTracked") and not r.get("pendingConfirmation")
                    and all(type(r.get(k)) is int for k in ("slot","price","fundsBefore","round"))
                    and r.get("shopLevel",p["level"])==p["level"] and r.get("kind","chess")=="chess"
                    and r.get("slot")==cmd["slot"] and r.get("id")==p["slot"]["id"]
                    and r.get("price")==p["slot"]["price"] and r.get("fundsBefore")==p["before"]
                    and r.get("round")==self.turn[1])
        if op=="equip":
            return r.get("consumed") is True and (r.get("item"),r.get("target"))==(cmd["itemUid"],cmd["targetUid"])
        if op=="sell":
            return r.get("name")==LABEL[self.trade["id"]] and r.get("price")==1 and r.get("handSlot")==self.trade["pos"]
        before = r.get("before")
        return (op in ("level","refresh") and r.get("clicked") is True and r.get("action")==op
                and isinstance(before,dict) and before.get("level",p["level"])==p["level"]
                and before.get("round")==self.turn[1] and type(before.get("funds")) is int
                and before["funds"]==p["before"])

    def _verify(self, own, seen=None):
        p = self.pending
        if p and not p["ack"]:
            raise RuntimeError("倒转缺少指令回执")
        # An upgrade or a discount changes prices, not the identity of a spent
        # slot. A sold marker can legitimately have neither an ID nor a price.
        if self.spent_slots and (not p or p["command"]["name"]!="refresh"):
            for view in (own, seen) if seen is not None else (own,):
                slots = view["shop"].get("slots") or []
                for i,(cid,copies) in self.spent_slots.items():
                    if i>=len(slots) or not isinstance(slots[i],dict) or slots[i].get("sold") is not True:
                        raise RuntimeError("倒转已购卡位未核实为已售，未重复购买")
                    if any(j not in copies and card and card.get("id")==cid and card.get("sold") is False
                           for j,card in enumerate(slots)):
                        raise RuntimeError("倒转同名卡出现在未经核实的卡位，未重复购买")
        if not p:
            return
        command = p["command"]
        op, funds, shop = command["name"],own["funds"],own["shop"]
        if type(funds) is not int or funds<0 or (op!="level" and shop["level"]!=p["level"]):
            raise RuntimeError("倒转操作后余额或商店等级未核实")
        delta, held = funds-p["before"], holding(own)
        if op=="buy":
            slot = p["slot"]
            candidates = [(i,v) for i,v in enumerate(own["hand"]) if v and v["id"]==slot["id"]]
            if p["paid"]:
                t=self.trade
                # Vision pays on acquisition. Swire's coins arrive separately.
                expected = -slot["price"] if t["id"]==SWIRE else t["gain"]-1
                if (len(candidates)!=1 or any(p and p["id"]==slot["id"] for p in own["board"])
                        or delta!=expected):
                    raise RuntimeError("倒转购入后新卡或资金不符")
                pos,piece = candidates[0]
                if piece["items"] or piece["uid"] in p["owned"]:
                    raise RuntimeError("倒转购入未能唯一定位新手牌")
                t.update(pos=pos, uid=piece["uid"])
                if t["id"]==SWIRE:
                    coins=[v for v in own["temp"] if v and v["id"] in COINS]
                    if sum(COINS[v["id"]] for v in coins)!=3:
                        raise RuntimeError("诗怀雅三份收益未核实，未使用装备")
                    t["coins"]={v["uid"]:v["id"] for v in coins}
                    t["rack"]={v["uid"]:i for i,v in enumerate(own["temp"]) if v and v["id"] in COINS}
            elif (delta!=-slot["price"] or
                  sum(cid==slot["id"] and uid not in p["owned"] for uid,cid in held.items())!=1):
                raise RuntimeError("倒转搭阵购入后新卡或扣款未核实")
        elif op=="equip":
            if delta!=p["value"] or any(v and v["uid"]==command["itemUid"] for v in own["temp"]):
                raise RuntimeError("盟约之币未按面值到账")
            del self.trade["coins"][command["itemUid"]]
        elif op=="sell":
            if (delta!=1 or command["uid"] in held or self.trade["id"] in held.values()):
                raise RuntimeError("倒转出售后资金或卡片未核实")
            net=funds-self.trade["before"]
            if net!=self.trade["gain"]:
                raise RuntimeError("倒转净收益不符，已停止")
            self.trades+=1
            self.profit+=net
            self.trade=None
        elif op=="refresh":
            signature=shop_signature(shop)
            if (delta!=-p["price"] or signature==p["signature"] or len(signature)!=len(p["signature"])
                    or seen is not None and signature!=shop_signature(seen["shop"])
                    or any(not card or not card[0] or card[1] is not False for card in signature)):
                raise RuntimeError("刷新后的资金或货架不符，未再刷新")
            self.spent_slots.clear()
        elif op=="level" and (shop["level"]!=p["level"]+1 or delta!=-p["price"]):
            raise RuntimeError("调度中心升级或扣款未核实")
        self.pending=None

    def _trade_step(self, live, own):
        t=self.trade
        p=own["hand"][t["pos"]]
        if (not p or p["uid"]!=t["uid"] or p["id"]!=t["id"] or p["kind"]!="chess"
                or p["items"] or any(other and other["uid"]!=p["uid"] and other["id"]==p["id"]
                                      for other in own["hand"]+own["board"])):
            raise RuntimeError("倒转工作位身份变化，未出售")
        if t["coins"]:
            coins={v["uid"]:v["id"] for v in own["temp"] if v and v["id"] in COINS}
            if coins!=t["coins"] or any(own["temp"][t["rack"][uid]] is None or
                                         own["temp"][t["rack"][uid]]["uid"]!=uid for uid in coins):
                raise RuntimeError("倒转币种或位置发生变化，未使用")
            uid=max(coins, key=lambda k:COINS[coins[k]])
            self._order(live,dict(kind="equip",item=uid,target=p["uid"]),f"兑现盟约之币 +{COINS[coins[uid]]}")
        else:
            if own["funds"]+1!=t["before"]+t["gain"]:
                raise RuntimeError("倒转入账不符，已保留手牌")
            self._order(live,dict(kind="sell",uid=p["uid"]),"出售本次购入的"+LABEL[p["id"]])

    def _decide(self, live):
        gd,s,v,obs = live.gd,live.state,live.model_state,live.observed
        own,seen = v["self"],obs["self"]
        shop=own["shop"]
        rnd=s.round
        key=(s.game,rnd,s.mode_id,s.stage_id)
        active = self.pending is not None or self.trade is not None
        if key!=self.turn and (active or self.spent_slots and key[:2]==self.turn[:2]):
            raise RuntimeError("倒转交易未闭环或本轮局面变化，禁止续发")
        guarded = active or bool(self.spent_slots) and live.command.get("name") in ("buy","g.buy","level","refresh")
        if (live.a.multi or live.clock is not None or not requested(live.req)
                or live.req["modeId"]!=s.mode_id or v["config"]["modeId"]!=s.mode_id
                or v["match"]["stageId"]!=s.stage_id or v["match"]["round"]!=rnd
                or obs["match"].get("round")!=rnd or obs["config"].get("modeId")!=s.mode_id
                or obs["match"].get("stageId") not in (None, s.stage_id)
                or s.shop_level not in (None,shop.get("level"))
                or s.reconnecting or s.pending_action or s.dirty_areas or s.shop_level_uncertain
                or s.holdings_round!=rnd or s.prep_round!=rnd or s.pending_equipment_reward
                or s.pending_mimic_recruit or getattr(live,"facing_pending",False)
                or live.row.get("decision")!="prep" or any(s.tactic_upgrades.values())
                or not live._shop_open or self.last_observation is obs
                or any(x.get(k) for x in (shop,seen["shop"]) for k in ("rewardOffer","rewardPhase","rewardPending"))
                or type(own.get("funds")) is not int or type(seen.get("funds")) is not int or own["funds"]!=seen["funds"]
                or type(shop.get("level")) is not int or shop["level"]!=seen["shop"].get("level")
                or len(own["hand"])!=10 or len(own["temp"])!=5):
            if guarded:
                raise RuntimeError("倒转交易后局面未能核实，未继续操作")
            self.note="等待完整整备画面"
            return
        all_pieces=[p for p in own["hand"]+own["board"]+own["temp"] if p]
        ids={p.get("uid") for p in all_pieces}
        if (len(ids)!=len(all_pieces) or not all(type(uid) is int and uid>0 for uid in ids)
                or any(p and p.get("kind")!="item" for p in own["temp"])):
            if guarded:
                raise RuntimeError("倒转出现临时区占用或身份冲突")
            self.note="等待处理临时区"
            return
        if key!=self.turn:
            self.turn = key
            self.spent_slots.clear()
            self.rolls=self.attempts=self.setup=0
            self.primed=False
        self._verify(own,seen)
        if self.trade is not None:
            if self.trade["id"]!=SWIRE:
                progress=layers(own,seen,roster(gd,own)).get(VIS)
                if progress!=self.trade["visionAfter"]:
                    raise RuntimeError("远见层数变化未核实，已保留手牌")
            return self._trade_step(live,own)
        held=holding(own)
        have={gd.base_id_of(cid) for cid in held.values()}
        members=roster(gd,own)
        counts={k:len(ids) for k,ids in members.items()}
        layers_now=layers(own,seen,members)
        blocked=set(gd.mode_inactive_bonds)|set(v["match"].get("disabledBonds") or [])|set(s.addon_disabled_bonds or [])
        # An add-on being drawn as disabled does not remove operators
        # with another playable bond. Static mode exclusions still apply.
        if {INV,MIR}&set(gd.mode_inactive_bonds):
            self.note="投资人或奇迹不可用，沿用原流派"
            return
        ban="yanShip" in blocked
        level=shop["level"]
        money=own["funds"]
        free=(obs is self.free_view and shop.get("refreshPrice")==0 and seen["shop"].get("refreshPrice")==0)
        inv,mir,vis=[layers_now.get(k) for k in (INV,MIR,VIS)]
        ready=inv is not None and inv>=100 and mir is not None and mir>=328
        status=" · ".join(f"{label} {counts[k]}/{MEMBERS[k]}人 {layers_now.get(k,'?')}层"
                          for k,label in ((INV,"投资人"),(MIR,"奇迹")))
        self.note=status
        required=[INV,MIR]+([VIS] if ban else [])
        hand_space=own["hand"].count(None)
        deployed=own["deployCount"]
        if (not deployed or deployed!=live.track.deployed_chess_count() or self.attempts>=60
                or s.actions>=70 or own.get("canReady") is not True):
            return
        sale=live.command.get("uid") if live.command.get("name")=="sell" else None
        protect=(sale in held and (any(gd.base_id_of(held[sale]) in members[k] and counts[k]<=MEMBERS[k]
                                     for k in required) or not ready and gd.chess(held[sale])["name"] in
                                      ("淬羽赫默","可露希尔","星源","云迹")))
        # Finish fielding first. A full board may be rearranged after trading:
        # benching now can take away the last free working slot.
        defer_layout=ready and (self.primed or self.rolls or deployed==own.get("deployCap"))
        if (live.command["name"]=="reward" or not 1<=level<=6
                or not defer_layout and live.command["name"] in ("move","g.move","equip")):
            if protect:
                return self._order(live,dict(kind="end"),"保留倒转组件，结束整备")
            return
        offers=quoted(own,seen)
        if not ready or ban and vis is None:
            # Fill missing distinct members only. Leave fielding, combat and
            # deployment to the selected formation and the position model.
            picks=[]
            for i,p in offers.items():
                rec=gd.chess(p["id"])
                if not rec or rec.get("isGolden") or rec.get("baseId") in have:
                    continue
                if gd.base_id_of(p["id"]) in s.sold_bases or p["id"] in LABEL:
                    continue
                if hand_space>=3 and money-p["price"]>=1:
                    if ((rec["name"] in ("淬羽赫默","星源","云迹") and (mir or 0)<328)
                            or rec["name"]=="可露希尔" and (inv or 0)<100):
                        picks.append((0,-1,("可露希尔","淬羽赫默","星源","云迹").index(rec["name"]),p["price"],i))
                for group,k in enumerate(required):
                    if (k in rec["bonds"] and counts[k]<MEMBERS[k]
                            and money-p["price"]>=1 and hand_space>=2):
                        preference=PRIORITY.index(rec["name"]) if rec["name"] in PRIORITY else 99
                        picks.append((int(counts[k]+1!=MEMBERS[k]), group, preference, p["price"],i))
            if picks and self.setup<3:
                i=min(picks)[-1]
                self.setup+=1
                return self._order(live,dict(kind="buy",idx=i),"搭阵 · "+gd.chess(offers[i]["id"])["name"])
        target=6 if ban else 5
        cost=shop.get("upgradePrice")
        on_schedule=level in (1,2,3,4) and rnd>=(2,5,7,9)[level-1]
        if (level<target and type(cost) is int and cost==seen["shop"].get("upgradePrice")
                and 0<=cost and money-cost>=(1 if on_schedule and not ready else 6 if ban else 4)
                and (on_schedule or ready or counts[INV]+counts[MIR]>=3)):
            return self._order(live,dict(kind="level"),f"倒转搭阵 · 升至 {level+1} 本")
        if ready and level>=target:
            self.note="等待 FREE 和工作空位"
            # At 0 vision the first Logos nets -1. The second crosses two
            # tens, so the 5 remaining gold must be allowed to fund it.
            minimum=3 if not ban else (2 if (vis or 0)>=150 else 3 if (vis or 0)>=80 else 5 if (vis or 0)>=15 else 6)
            window=(hand_space>=3 and minimum<=money<=95 and self.attempts<=56 and s.actions<=65
                    and (not ban or vis is not None and vis<990))
            rack=(own["temp"].count(None)>=3 and not any(p and p["id"] in COINS for p in own["temp"]))
            vision=(vis is not None and vis<990)
            viable=((not ban and rack and SWIRE not in have) or
                    (vision and level==6 and LOGOS not in have) or (vision and not ban and SHU not in have))
            can_roll=(not shop.get("frozen") and not seen["shop"].get("frozen")
                      and shop_signature(shop)==shop_signature(seen["shop"])
                      and 1<=len(shop.get("slots") or [])<=10 and all(
                      p and (p.get("sold") is True or (p.get("id") and p.get("sold") is False))
                      for p in shop["slots"]))
            if (window and viable and can_roll and not free and not self.primed and not self.rolls and
                    obs is self.paid_view and money>=minimum+1 and shop.get("refreshPrice")==1
                    and seen["shop"].get("refreshPrice")==1):
                self.primed=True
                return self._order(live,dict(kind="refresh"),"点火 · 首刷 1 金")
            if window and viable and free:
                for cid in ((LOGOS,) if ban else (SWIRE,LOGOS,SHU)):
                    if cid in have or cid==SWIRE and not rack:
                        continue
                    if cid!=SWIRE and (not vision or level<gd.chess(cid)["tier"]):
                        continue
                    for i,p in offers.items():
                        if p["id"]!=cid:
                            continue
                        if cid==SWIRE:
                            if p["price"]!=3:
                                continue
                            gain=1
                        else:
                            step=15 if cid==LOGOS else 12
                            credit=2*(min(999,vis+step)//10-vis//10)
                            gain=credit+1-p["price"]
                            if p["price"]!=4-int(vis>=80)-int(vis>=150) or gain<0 and not (ban and vis<150):
                                continue
                        self.trade=dict(id=cid,before=money,gain=gain,coins={})
                        if cid!=SWIRE:
                            self.trade["visionAfter"]=min(999,vis+step)
                        return self._order(live,dict(kind="buy",idx=i),"倒转购入 · "+LABEL[cid],paid=True)
                if self.rolls<40 and can_roll:
                    self.rolls+=1
                    return self._order(live,dict(kind="refresh"),"倒转 · 免费刷新")
            if money>95:
                self.note="资金接近上限，停止倒转"
            elif ban and vis is not None and vis>=990:
                self.note="远见已无法再获资金，停止倒转"
        if protect:
            return self._order(live,dict(kind="end"),"保留倒转组件，结束整备")

    def decide(self, live):
        live.guard.check()
        try:
            self._decide(live)
            # A base-policy refresh can also replace the rack. Bind it to its
            # own receipt and verify the next observation before unlocking.
            if self.spent_slots and not self.pending and live.command.get("name")=="refresh":
                own=live.model_state["self"]
                shop=own["shop"]
                price=shop.get("refreshPrice")
                visible=live.observed["self"]["shop"]
                if (not live.row.get("commandId") or type(price) is not int or price not in (0,1)
                        or live.observed is not (self.free_view if price==0 else self.paid_view)
                        or visible.get("refreshPrice")!=price or own["funds"]<price
                        or shop_signature(shop)!=shop_signature(visible)):
                    raise RuntimeError("倒转已购卡位等待核实刷新价格及货架")
                self.pending=dict(command=live.command.copy(), id=live.row["commandId"],
                                  source=live.row.get("decisionSource"), before=own["funds"],
                                  level=shop["level"], price=price, signature=shop_signature(shop), ack=False)
                self.last_observation=live.observed
        finally:
            live.report.doc.update(reverseSummary=self.note,reverseTrades=self.trades,reverseNet=self.profit,
                                   reverseRefreshes=self.rolls)
