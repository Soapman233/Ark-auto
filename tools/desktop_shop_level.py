"""Two distinct upgrade frames, one native order and a new observed balance."""
import json
from copy import deepcopy
from math import isfinite
from time import perf_counter

from desktop_shop_debit import _obj, _same, _turn, current_epoch

VERIFIED = "shop level verified"
ERROR = "升本的等级、余额、确认或时限未核实，已阻止继续操作，请手动核对商店"
_FIRST, _CONFIRM, _REJECT = "Desktop.LevelQuote", "Desktop.LevelConfirm", "Desktop.LevelRejected"
_HIT = (0,0,1,1)
_BLUE = "pc-blue-level-v1"
_TIER = "pc-blue-tier-II-v1"
_ZERO = "pc-blue-free-I-v1"
_FREE = "Desktop.FreeLevelObserved"
_WAIT, _RECHECK = "Desktop.FreeLevelWait", "Desktop.FreeLevelRecheck"
_PAID_WAIT = "Desktop.PaidLevelWait"


def _flash(frame):
    """Only a washed-out tier-I badge warrants another observation."""
    image = frame.image
    return (image.shape==(720,1280,3) and image.dtype.name=="uint8"
            and (image[585:614,448:502].min(axis=2)>=200).mean()>=.95)


def _check(ok):
    if not ok:
        raise RuntimeError(ERROR)


def _blue_hud(frame,expected):
    """A missing native II can use the printed strokes. Never replace a conflicting reading."""
    from harness.screen.shop import shop_status
    hud = shop_status(frame,None)
    if expected!=2 or hud is not None:
        return hud,False
    from desktop_pc_shop_tier import tier
    if tier(frame)!=2:
        return None,False
    return shop_status(frame,2),True


def observe(live,entry,native):
    """Associate an optional PC phase check with this one read, without changing the policy view."""
    live._pc_level_view = None
    req = getattr(live,"req",None) or {}
    if (entry!="Screen.ReadPreparation" or req.get("device")!="pc" or req.get("mode")!="joint"
            or getattr(getattr(live,"state",None),"mode_id",None)!="mode_multi_abyss"
            or not callable(getattr(getattr(live,"reader",None),"read_shop",None))):
        return native(entry)
    from desktop_pc_shop_phase import confirmed
    reader = live.reader
    original = reader.read_shop
    local = "read_shop" in vars(reader)
    frames = []
    epoch = getattr(live,"_desktop_ready_epoch",0)
    def capture(frame,shop,*args,**kw):
        pending = getattr(live,"_level_ticket",None)
        proof = None
        # Only the unsettled I -> II transaction can need a tier before the reader
        # knows which shelf to parse. No other shop read inherits this override.
        if (isinstance(pending,Upgrade) and pending.phase==4 and pending.turn[5]==1
                and pending.blue and reader.shop_level_hint is None and kw.get("verified_level") is None):
            from harness.screen.read import shop_reward_phase
            if shop_reward_phase(frame) is None:
                fresh,extra = _blue_hud(frame,2)
                if extra and fresh==(pending.expected_round,2,pending.after["funds"]) and confirmed(live,frame):
                    kw["verified_level"] = 2
                    proof = fresh,True
        ok = original(frame,shop,*args,**kw)
        frames.append(None)
        if (ok and "rewardPhase" in shop and shop["rewardPhase"] is None and shop.get("slots")
                and (getattr(live,"_level_ticket",None) is not None or
                     (type(shop.get("level")) is int and 1<=shop["level"]<6
                      and type(shop.get("upgradePrice")) is int and shop["upgradePrice"]>=0))
                and not any(shop.get(k) for k in ("levelPreview","rewardPending","rewardOffer"))):
            hud,extra = proof or _blue_hud(frame,shop.get("level"))
            if (hud is not None and all(type(v) is int for v in hud)
                    and hud[:2]==(live.state.round,shop.get("level"))
                    and (getattr(live,"_level_ticket",None) is not None or hud[2]>=shop["upgradePrice"])
                    and (proof is not None or confirmed(live,frame))):
                frames[-1] = (hud,deepcopy(shop),extra)
        return ok
    reader.read_shop = capture
    try:
        result = native(entry)
    finally:
        if local:
            reader.read_shop = original
        else:
            del reader.read_shop
    if len(frames)==1 and frames[0] and reader is live.reader and epoch==getattr(live,"_desktop_ready_epoch",0):
        view = live.observed
        own = view["self"]
        hud,shop,extra = frames[0]
        if (hud is not None and hud==(view["match"]["round"],shop["level"],own["funds"])
                and all(type(v) is int for v in hud) and shop==own["shop"]):
            live._pc_level_view = (view,reader,live.state.actions,epoch,hud,shop,extra)
    return result


def _blue(live):
    proof = getattr(live,"_pc_level_view",None)
    if not proof:
        return False
    view,reader,actions,epoch,hud,shop,extra = proof
    return (live.req.get("device")=="pc" and live.req.get("mode")=="joint"
            and live.state.mode_id=="mode_multi_abyss" and view is live.observed and reader is live.reader
            and epoch==getattr(live,"_desktop_ready_epoch",0) and actions==live.state.actions
            and hud==(live.state.round,live.state.shop_level,view["self"]["funds"]) and shop==view["self"]["shop"])


def _shop(view,turn,*,quote=False,blue=False):
    rnd,mode,stage,band = turn[1:5]
    own = _obj(view.get("self"))
    shop = _obj(own.get("shop"))
    unread = view.get("unread",[])
    price = shop.get("upgradePrice")
    funds,level = own.get("funds"),shop.get("level")
    _check(_same(_obj(view.get("match")),dict(round=rnd,stageId=stage))
           and _obj(view.get("config")).get("modeId")==mode and own.get("bandId") in (None,band)
           and type(funds) is int and funds>=0 and type(level) is int and 1<=level<=6
           and "rewardPhase" in shop and shop["rewardPhase"] is (None if blue else False) and shop.get("slots")
           and not any(shop.get(k) for k in ("levelPreview","rewardOffer","rewardPending"))
           and isinstance(unread,list) and not {"self.funds","self.shop.level","match.round"}.intersection(unread))
    if quote:
        _check(level==turn[5]<6 and type(price) is int and 0<=price<=funds
               and "self.shop.upgradePrice" not in unread)
        return funds,price
    return dict(round=rnd,level=level,funds=funds)


def _visible(frame,ticket,confirm):
    """True to act, False to stop, None for one missing paid preview tier."""
    from harness.screen.read import shop_upgrade_price, shop_reward_phase
    from harness.screen.shop import shop_status
    rnd,level = ticket.expected_round,ticket.turn[5]
    labels = frame.rows("Shop.ConfirmLevelText")
    # Preserve the original crop and check for an additional PC prompt at
    # x=474. The level-I task already runs with the expanded crop. The blue
    # first-frame proof checks it independently in confirmed().
    if ticket.device=="pc" and ticket.index!=2 and (confirm or not ticket.blue):
        extended = frame.rows("Shop.ConfirmLevelText",roi=[0,630,540,71])
        if len(extended)!=len(labels):
            return False
    else:
        extended = labels
    if confirm:
        if len(labels)!=1:
            return False
        center = (182+146*ticket.index if ticket.device=="pc" else 63+162*ticket.index)
        for label in (labels[0],extended[0]):
            x,y,w,h = label.box
            if not (w>0 and h>0 and abs(x+w/2-center)<=42 and 630<=y+h/2<=704):
                return False
    else:
        if labels:
            return False
        phase = shop_reward_phase(frame)
        if ticket.blue:
            from desktop_pc_shop_phase import confirmed
            if phase is not None or not confirmed(ticket._shop_owner,frame):
                return False
        elif phase is not False:
            return False
    # During the preview the tier may already display the destination.
    # Always read the old button's actual cost, never a cached tactic price.
    missing = False
    if confirm and ticket.device=="pc":
        # Passing a known tier suppresses actual tier recognition. A preview
        # can show either side of this transaction, never a third tier.
        hud = shop_status(frame,None)
        missing = hud is None
        if missing:
            if ticket.index==2 or ticket.price<=0 or ticket.paid_retry:
                return False
            # This hint authorizes no key. It permits checking only the
            # current round and wallet before making a new capture.
            hud = shop_status(frame,level)
            if hud!=(rnd,level,ticket.funds):
                return False
        if (not all(type(v) is int for v in hud)
                or hud not in ((rnd,level,ticket.funds),(rnd,level+1,ticket.funds))):
            return False
    elif ticket.blue and not confirm:
        hud,extra = _blue_hud(frame,level)
        if extra:
            ticket.visual["quoteTierSource"] = _TIER
    else:
        hud = shop_status(frame,level if confirm else None)
    if not (confirm and ticket.device=="pc") and hud!=(rnd,level,ticket.funds):
        return False
    price = shop_upgrade_price(frame,level=level)
    if price is None and not confirm and ticket.blue and level==1 and ticket.price==0:
        from desktop_pc_shop_zero import free_price
        if free_price(frame) is True:
            ticket.visual["priceSource"] = _ZERO
            return True
    if type(price) is not int or price!=ticket.price:
        return False
    if missing:
        return None
    if confirm and ticket.device=="pc":
        ticket.visual["pcConfirmTier"] = hud[1]
    return True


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
        self.blue,self.free = _blue(live),False
        self.waiting = False
        self.paid_waiting = self.paid_retry = False
        self.visual = dict(beforeTierSource=_TIER) if self.blue and live._pc_level_view[-1] else {}
        self.funds,self.price = _shop(self.observed,self.turn,quote=True,blue=self.blue)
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
                   and self.blue==_blue(live)
                   and all(_shop(view,self.turn,quote=True,blue=self.blue)==(self.funds,self.price)
                           for view in (self.observed,self.model,self.row["state"])))

    def analyze(self,context,argv):
        from desktop_shop import _shop_window
        from harness.screen.native import Frame
        kind = json.loads(argv.custom_recognition_param)
        if kind==_REJECT:
            return _HIT if self.failed else None
        if kind==_FREE:
            if self.free and self.phase==2 and not self.failed:
                self.check()
                return _HIT
            return None
        if kind==_WAIT:
            if self.waiting and self.phase==1 and not self.failed:
                self.check()
                self.waiting = False
                self.visual["freeRetry"] = True
                return _HIT
            return None
        if kind==_PAID_WAIT:
            if (self.paid_waiting and not self.paid_retry and not self.failed and self.phase==1
                    and self.device=="pc" and self.price>0 and self.index!=2):
                self.check()
                self.paid_waiting,self.paid_retry = False,True
                return _HIT
            return None
        retry = self.visual.get("freeRetry") is True
        expected = _RECHECK if retry else (_FIRST if self.phase==0 else _CONFIRM)
        if self.failed or self.waiting or self.paid_waiting or self.phase>=2 or kind!=expected:
            self.failed = True
            return None
        self._shop_started = perf_counter()
        live = self._shop_owner
        confirm = self.phase==1
        try:
            self.check()
            _check(argv.image.shape==(720,1280,3))
            frame = Frame(context,argv.image)
            _check(_shop_window(self,frame,confirm))
            if retry:
                _check(confirm and self.blue and self.turn[5]==1 and self.price==0
                       and not frame.rows("Shop.ConfirmLevelText"))
            if (confirm and self.device=="pc" and self.turn[5]==1 and self.price==0
                    and not frame.rows("Shop.ConfirmLevelText")):
                # A free upgrade can settle immediately. Do not send a second
                # key to a newly displayed paid upgrade. A further read is mandatory.
                from harness.screen.shop import shop_status
                from harness.screen.read import shop_reward_phase
                from desktop_pc_shop_phase import confirmed
                phase = shop_reward_phase(frame)
                if phase is None and self.blue:
                    hud,extra = _blue_hud(frame,2)
                    if hud is None and not retry and not extra and _flash(frame):
                        # The hint only lets us verify the round and money.
                        # No level or receipt can be inferred from this image.
                        _check(shop_status(frame,1)==(self.expected_round,1,self.funds)
                               and confirmed(live,frame))
                        self.check()
                        _check(min(self._shop_clock[2],live.prep_deadline())-perf_counter()>max(5,self.reserve)+2)
                        self.waiting = True
                        return None
                    if extra:
                        self.visual["freeTierSource"] = _TIER
                else:
                    _check(not retry)
                    hud = shop_status(frame,None)
                _check(hud==(self.expected_round,2,self.funds)
                       and (phase is False or phase is None and confirmed(live,frame)))
                self.check()
                _check(min(self._shop_clock[2],live.prep_deadline())-perf_counter()>(max(5,self.reserve) if retry else 5))
                self.phase,self.free = 2,True
                return _HIT if retry else None
            _check(not retry)
            visible = _visible(frame,self,confirm)
            if visible is None:
                self.check()
                _check(confirm and not self.paid_retry and self.price>0 and self.device=="pc"
                       and min(self._shop_clock[2],live.prep_deadline())-perf_counter()>max(5,self.reserve)+2)
                self.paid_waiting = True
                return None
            _check(visible)
            self.check()
            _check(min(self._shop_clock[2],live.prep_deadline())-perf_counter()>max(5,self.reserve))
            if not confirm:
                _check(getattr(live,"_level_ticket",None) is None)
                # Even a native timeout may have sent the first input.
                live._level_ticket = self
            elif self.device=="pc":
                if self.paid_retry:
                    self.visual["pcConfirmRetry"] = True
                    self.row["pcConfirmRetry"] = True
                self.row["pcConfirmTier"] = self.visual["pcConfirmTier"]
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
        if gate.blue:
            gate.row["levelSource"] = _BLUE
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
        if gate.price==0:
            options[first]["next"] = [second,_FREE,_REJECT]
            options[_FREE] = dict(**custom(_FREE),next=["Shop.Submitted"],pre_delay=0,post_delay=0,max_hit=1)
            if gate.blue:
                # A separate task node forces a new frame. Neither node has
                # an input action or a path back to the confirmation key.
                options[first]["next"] = [second,_FREE,_WAIT,_REJECT]
                options[_WAIT] = dict(**custom(_WAIT),next=[_RECHECK,_REJECT],
                                      pre_delay=0,post_delay=540,max_hit=1)
                options[_RECHECK] = dict(**custom(_RECHECK),next=["Shop.Submitted"],
                                         pre_delay=0,post_delay=0,max_hit=1)
    elif gate.device=="pc" and gate.price>0:
        # The first preview did not approve a confirmation. Only the original
        # second node may send it, after a fresh complete check. Never retry G.
        options[first]["next"] = [second,_PAID_WAIT,_REJECT]
        options[_PAID_WAIT] = dict(**custom(_PAID_WAIT),next=[second,_REJECT],
                                   pre_delay=0,post_delay=200,max_hit=1)
    if gate.blue:
        # The custom quote checks both native colors and the PC supplement.
        # Only this task may use the additional visual proof.
        options[first]["all_of"] = ["Scene.RackVisible",_FIRST]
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
        result = observe(live,entry,native)
        gate.check(True)
        view = live.observed
        _check(view is not prior and view is not gate.observed)
        blue = _blue(live)
        seen = _shop(view,gate.turn,blue=blue)
        left = _remaining(live,live.guard.check)
        _check(left>0 and not state.shop_level_uncertain and state.pending_upgrade_round is None
               and state.shop_level==live.reader.shop_level_hint==seen["level"])
        if seen==gate.after and state.shop_level_round==gate.expected_round:
            proof = dict(sourceCommandId=gate.cid,actions=state.actions,reads=n,price=gate.price,after=seen,
                         modeId=gate.turn[2],stageId=gate.turn[3])
            if gate.blue:
                proof["levelSource"] = _BLUE
            if blue:
                proof["afterSource"] = _BLUE
                if live._pc_level_view[-1]:
                    proof["afterTierSource"] = _TIER
            if gate.free:
                proof["freeObserved"] = True
            proof.update(gate.visual)
            live.log(dict(screen="preparation",round=gate.expected_round,decision=VERIFIED,result=proof))
            gate.check(True)
            live._level_ticket = None
            return result
        _check(n==1 and seen==gate.before and left>_ready_reserve(live)+max(4.5,perf_counter()-start+1))
        state.shop_level_uncertain,state.pending_upgrade_round = True,gate.expected_round
        live.reader.shop_level_hint = None
    raise RuntimeError(ERROR)


def _visual_proof(result,blue,price,after):
    if "freeRetry" in result and (result["freeRetry"] is not True or blue!=_BLUE
            or price!=0 or after["level"]!=2 or result.get("freeObserved") is not True):
        return False
    for name in ("beforeTierSource","quoteTierSource","priceSource","freeTierSource","afterTierSource"):
        if name not in result:
            continue
        if result[name]!=(_ZERO if name=="priceSource" else _TIER):
            return False
        if name=="afterTierSource":
            if result.get("afterSource")!=_BLUE or after["level"]!=2:
                return False
        elif blue!=_BLUE:
            return False
        elif name in ("beforeTierSource","quoteTierSource"):
            if after["level"]!=3:
                return False
        elif price!=0 or after["level"]!=2 or (name=="freeTierSource" and result.get("freeObserved") is not True):
            return False
    return True


def audit(rows,mode,end,device=None):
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
            cid,stage,price,after,blue,preview,retried = pending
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
                    or result.get("levelSource")!=blue
                    or result.get("pcConfirmTier")!=preview
                    or ("pcConfirmRetry" in result)!=retried
                    or ("pcConfirmRetry" in result and (result["pcConfirmRetry"] is not True
                        or preview is None or price<=0 or after["level"]<=2))
                    or ("pcConfirmTier" in result and (device!="pc" or "freeObserved" in result
                        or type(result["pcConfirmTier"]) is not int
                        or result["pcConfirmTier"] not in (after["level"]-1,after["level"])))
                    or not _visual_proof(result,blue,price,after)
                    or ("afterSource" in result and (device!="pc" or mode!="mode_multi_abyss"
                                                   or result["afterSource"]!=_BLUE))
                    or ("freeObserved" in result and (device!="pc" or result["freeObserved"] is not True
                                                    or price!=0 or after["level"]!=2))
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
        blue = row.get("levelSource")
        if "levelSource" in row and (blue!=_BLUE or device!="pc" or mode!="mode_multi_abyss"):
            return False
        try:
            funds,price = _shop(view,(None,rnd,mode,stage,own.get("bandId"),level),quote=True,blue=blue==_BLUE)
        except (RuntimeError,TypeError):
            return False
        before = dict(round=rnd,level=level,funds=funds)
        after = dict(before,level=level+1,funds=funds-price)
        if not _receipt(result,before,after):
            return False
        last = t
        used.add(cid)
        preview = row.get("pcConfirmTier")
        if "pcConfirmTier" in row and (device!="pc" or type(preview) is not int or preview not in (level,level+1)):
            return False
        retried = "pcConfirmRetry" in row
        if retried and (row["pcConfirmRetry"] is not True or preview is None or level<2 or price<=0):
            return False
        pending = cid,stage,price,after,blue,preview,retried
    return pending is None
