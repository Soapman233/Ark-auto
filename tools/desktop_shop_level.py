"""Two distinct upgrade frames, one native order and a new observed balance."""
import json
from math import isfinite
from time import perf_counter

from desktop_shop_debit import _obj, _same, _turn, current_epoch

VERIFIED = "shop level verified"
ERROR = "升本的等级、余额、确认或时限未核实，已阻止继续操作，请手动核对商店"
_FIRST, _CONFIRM, _REJECT = "Desktop.LevelQuote", "Desktop.LevelConfirm", "Desktop.LevelRejected"
_HIT = (0,0,1,1)


def _check(ok):
    if not ok:
        raise RuntimeError(ERROR)


def _shop(view,turn,*,quote=False):
    rnd,mode,stage,band = turn[1:5]
    own = _obj(view.get("self"))
    shop = _obj(own.get("shop"))
    unread = view.get("unread",[])
    price = shop.get("upgradePrice")
    funds,level = own.get("funds"),shop.get("level")
    _check(_same(_obj(view.get("match")),dict(round=rnd,stageId=stage))
           and _obj(view.get("config")).get("modeId")==mode and own.get("bandId") in (None,band)
           and type(funds) is int and funds>=0 and type(level) is int and 1<=level<=6
           and shop.get("rewardPhase") is False and shop.get("slots")
           and not any(shop.get(k) for k in ("levelPreview","rewardOffer","rewardPending"))
           and isinstance(unread,list) and not {"self.funds","self.shop.level","match.round"}.intersection(unread))
    if quote:
        _check(level==turn[5]<6 and type(price) is int and 0<=price<=funds
               and "self.shop.upgradePrice" not in unread)
        return funds,price
    return dict(round=rnd,level=level,funds=funds)


def _visible(frame,ticket,confirm):
    from harness.screen.read import shop_upgrade_price, shop_reward_phase
    from harness.screen.shop import shop_status
    rnd,level = ticket.expected_round,ticket.turn[5]
    labels = frame.rows("Shop.ConfirmLevelText")
    if confirm:
        if len(labels)!=1:
            return False
        x,y,w,h = labels[0].box
        center = (182+146*ticket.index if ticket.device=="pc" else 63+162*ticket.index)
        if not (w>0 and h>0 and abs(x+w/2-center)<=42 and 630<=y+h/2<=704):
            return False
    elif labels or shop_reward_phase(frame) is not False:
        return False
    # During the preview the tier may already display the destination.
    # Always read the old button's actual cost, never a cached tactic price.
    return (shop_status(frame,level if confirm else None)==(rnd,level,ticket.funds)
            and shop_upgrade_price(frame,level=level)==ticket.price)


class Upgrade:
    def __init__(self,live):
        from harness.screen.read import upgrade_index
        self._shop_owner, self.reader, self.tasker = live,live.reader,live.tasker
        self.state,self.row,self.clock = live.state,live.row,live.clock
        self.observed,self.model = live.observed,live.model_state
        self.turn,self.expected_round = _turn(live.state),live.state.round
        self.epoch,self.actions = getattr(live,"_desktop_ready_epoch",0),live.state.actions
        self.device,self.cid = live.req["device"],self.row["commandId"]
        self.command,self.reserve = dict(live.command),self.row["reserveSec"]
        self.deadline = live.prep_deadline()
        self.funds,self.price = _shop(self.observed,self.turn,quote=True)
        self.before = dict(round=self.expected_round,level=self.turn[5],funds=self.funds)
        self.after = dict(self.before,level=self.turn[5]+1,funds=self.funds-self.price)
        self.index = upgrade_index(self.turn[5])
        self.phase,self.failed,self.invalidated = 0,False,False
        self.check()

    def check(self,posted=False):
        from desktop_shop_recovery import _standard_refresh
        live = self._shop_owner
        live.guard.check()
        now = live.prep_deadline()
        _check(_standard_refresh(live) and not self.failed and live.req["device"]==self.device
               and live.tasker is self.tasker and self.tasker.screen_recognizers.desktop_wait_owner is live
               and self.state is live.state and self.turn[:5]==_turn(live.state)[:5]
               and self.reader is live.reader and self.reader.mode_id_hint==self.turn[2]
               and not self.state.reconnecting and self.state.clock_round==self.expected_round
               and self.clock is live.clock and current_epoch(live,self)
               and live.row is self.row and self.row.get("commandId")==self.cid
               and self.cid in live._desktop_shop_submitted and self.row.get("reserveSec")==self.reserve
               and self.command==live.command==self.row.get("command") and self.command["name"] in ("level","g.levelUp")
               and self.actions+int(posted)==self.state.actions and type(now) in (int,float) and isfinite(now)
               and perf_counter()<now<=self.deadline and (not live.stop_event or not live.stop_event.is_set()))
        if self.phase:
            _check(getattr(live,"_level_ticket",None) is self)
        if not posted:
            _check(self.turn==_turn(live.state) and not self.state.shop_level_uncertain
                   and self.observed is live.observed and self.model is live.model_state
                   and all(_shop(view,self.turn,quote=True)==(self.funds,self.price)
                           for view in (self.observed,self.model,self.row["state"])))

    def analyze(self,context,argv):
        from desktop_shop import _shop_window
        from harness.screen.native import Frame
        kind = json.loads(argv.custom_recognition_param)
        if kind==_REJECT:
            return _HIT if self.failed else None
        if self.failed or self.phase>=2 or kind!=(_FIRST,_CONFIRM)[self.phase]:
            self.failed = True
            return None
        self._shop_started = perf_counter()
        live = self._shop_owner
        confirm = self.phase==1
        try:
            self.check()
            _check(argv.image.shape==(720,1280,3))
            frame = Frame(context,argv.image)
            _check(_shop_window(self,frame,confirm) and _visible(frame,self,confirm))
            self.check()
            _check(min(self._shop_clock[2],live.prep_deadline())-perf_counter()>max(5,self.reserve))
            if not confirm:
                _check(getattr(live,"_level_ticket",None) is None)
                # Even a native timeout may have sent the first input.
                live._level_ticket = self
            self.phase += 1
            return _HIT
        except Exception:
            self.failed = True
            return None


def dispatch(live,native):
    from desktop_shop_recovery import _standard_refresh
    if not _standard_refresh(live):
        return native()
    gate = live._level_order = Upgrade(live)
    try:
        result = native()
        _check(gate.phase==3 and live._level_ticket is gate)
        return result
    finally:
        live._level_order = None


def level_task(live,task,tasker,entry,override):
    from desktop_shop_recovery import _standard_refresh
    if not _standard_refresh(live):
        return task(tasker,entry,override)
    from harness.screen.session import task_recognition
    gate = getattr(live,"_level_order",None)
    _check(isinstance(gate,Upgrade) and gate.phase==0 and not override
           and tasker is gate.tasker and entry==f"Shop.RequestUpgrade.{gate.index}")
    gate.check()
    links = tasker.screen_recognizers.resource.get_node_data("Scene.RackAccess")["next"]
    _check(links and links[0].get("name")=="Scene.Command" and links[0].get("anchor"))
    first,second = f"Shop.UpgradeKnown.{gate.index}",f"Shop.UpgradeKnownConfirm.{gate.index}"
    def custom(kind):
        return dict(recognition="Custom",custom_recognition="ArkShopControl",custom_recognition_param=kind)
    options = {
        first:dict(recognition="And",all_of=["Shop.FreezeEnabledColor","Scene.RackVisible",_FIRST],
                   next=[second,_REJECT]),
        second:custom(_CONFIRM),
        "Scene.RackAccess":dict(next=[links[0],_REJECT,*links[1:]]),
        _FIRST:custom(_FIRST),
        _REJECT:dict(**custom(_REJECT),action="StopTask",pre_delay=0,post_delay=0,max_hit=1),
    }
    if gate.device=="pc" and gate.index==2:
        # The PC level-I button is centered at 474, beyond the ADB crop.
        options["Shop.ConfirmLevelText"] = dict(roi=[0,630,540,71])
    with task_recognition(tasker,"ArkShopControl",gate):
        result = task(tasker,entry,options)
    _check(gate.phase==2)
    gate.check()
    now = perf_counter()
    live.start_prep_timer(gate.expected_round,now,max(0,gate._shop_clock[2]-now))
    gate.deadline = min(gate.deadline,live.prep_deadline())
    return result


def _receipt(result,before,after):
    return (_same(_obj(result),dict(action="level",clicked=True,estimated=True))
            and _same(_obj(result.get("before")),before) and _same(_obj(result.get("after")),after))


def submitted(live,result):
    gate = getattr(live,"_level_ticket",None)
    if gate is None:
        return
    _check(gate is getattr(live,"_level_order",None) and gate.phase==2
           and _receipt(result,gate.before,gate.after) and live.state.shop_level_uncertain
           and live.state.pending_upgrade_round==gate.expected_round and live.reader.shop_level_hint is None)
    gate.check(True)
    gate.phase = 3


def read(live,entry,native):
    """Retry one demonstrably stale ordinary shop. Never repeat a gesture."""
    from desktop_recovery import _remaining, _ready_reserve
    gate = live._level_ticket
    _check(entry=="Screen.ReadPreparation" and gate.phase==3 and not gate.failed)
    gate.phase = 4
    for n in (1,2):
        gate.check(True)
        state = live.state
        _check(state.shop_level_uncertain and state.shop_level==gate.turn[5]
               and state.pending_upgrade_round==gate.expected_round and live.reader.shop_level_hint is None)
        start,prior = perf_counter(),live.observed
        gate.deadline = live.prep_deadline()
        result = native(entry)
        gate.check(True)
        view = live.observed
        _check(view is not prior and view is not gate.observed)
        seen = _shop(view,gate.turn)
        left = _remaining(live,live.guard.check)
        _check(left>0 and not state.shop_level_uncertain and state.pending_upgrade_round is None
               and state.shop_level==live.reader.shop_level_hint==seen["level"])
        if seen==gate.after and state.shop_level_round==gate.expected_round:
            proof = dict(sourceCommandId=gate.cid,actions=state.actions,reads=n,price=gate.price,after=seen,
                         modeId=gate.turn[2],stageId=gate.turn[3])
            live.log(dict(screen="preparation",round=gate.expected_round,decision=VERIFIED,result=proof))
            gate.check(True)
            live._level_ticket = None
            return result
        _check(n==1 and seen==gate.before and left>_ready_reserve(live)+max(4.5,perf_counter()-start+1))
        state.shop_level_uncertain,state.pending_upgrade_round = True,gate.expected_round
        live.reader.shop_level_hint = None
    raise RuntimeError(ERROR)


def audit(rows,mode,end):
    """An estimated native receipt alone never verifies an upgrade."""
    from desktop_phase_watch import is_break
    from desktop_shop_debit import _time
    pending = None
    used = set()
    last = 0
    for row in rows:
        kind,t = row.get("decision"),row.get("t")
        result = _obj(row.get("result"))
        if kind=="shop level recovery":
            return False
        if pending is not None:
            cid,stage,price,after = pending
            if (is_break(row) or row.get("error") or not _time(t) or not _time(end) or not last<=t<=end
                    or not _same(row,dict(round=after["round"])) or "command" in row or "commandId" in row):
                return False
            last = t
            if kind!=VERIFIED:
                if kind in ("prep","target") or row.get("screen") not in ("prep","preparation"):
                    return False
                continue
            if (row.get("screen")!="preparation" or not _same(result,dict(sourceCommandId=cid,modeId=mode,
                    stageId=stage,price=price)) or not _same(_obj(result.get("after")),after)
                    or type(result.get("reads")) is not int or result["reads"] not in (1,2)
                    or type(result.get("actions")) is not int or result["actions"]<=0):
                return False
            pending = None
            continue
        if kind==VERIFIED:
            return False
        if kind!="prep" or _obj(row.get("command")).get("name") not in ("level","g.levelUp"):
            if result.get("action")=="level" and result.get("clicked") is True:
                return False
            continue
        view,cid = _obj(row.get("state")),row.get("commandId")
        own = _obj(view.get("self"))
        level = _obj(own.get("shop")).get("level")
        rnd,stage = row.get("round"),_obj(view.get("match")).get("stageId")
        if (is_break(row) or row.get("error") or not _time(t) or t<last or type(rnd) is not int
                or not isinstance(cid,str) or not cid or cid in used or not isinstance(stage,str) or not stage):
            return False
        try:
            funds,price = _shop(view,(None,rnd,mode,stage,own.get("bandId"),level),quote=True)
        except (RuntimeError,TypeError):
            return False
        before = dict(round=rnd,level=level,funds=funds)
        after = dict(before,level=level+1,funds=funds-price)
        if not _receipt(result,before,after):
            return False
        last = t
        used.add(cid)
        pending = cid,stage,price,after
    return pending is None
