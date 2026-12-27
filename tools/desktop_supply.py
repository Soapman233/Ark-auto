"""PC joint supply. Use a fresh recognition box for each gesture, never solo targets."""
from copy import deepcopy
import json
from time import perf_counter

from desktop_supply_clock import READ, PICK, CONFIRM, FLOORS, MAX_FRAME_MS, Window, valid_clock
from desktop_supply_confirm import observe
from desktop_supply_view import read_seconds, wait_for_teammate
import desktop_supply_rack as rack
import desktop_mumu_supply_view as mumu


WAIT, SUBMIT, DONE = "Desktop.SupplyWait", "Desktop.SupplySubmit", "Draft.Submitted"
SCREEN = "equipmentSelection"


def _mumu_handoff_needed(live):
    """Do not let a lost multi flag or changed mode enable a solo gesture."""
    req = getattr(live, "req", {})
    if not live.a.multi and req.get("mode") != "joint" and getattr(live,"facts",{}).get("multi") is not True:
        return False
    if live.guard.pc and req.get("device", "pc") == "pc":
        return False
    mode = getattr(getattr(live, "state", None), "mode_id", None)
    # Other established modes keep their existing handling. Conflicting
    # identifiers cannot downgrade a standard draft to a three-column one.
    return (not live.a.multi or live.guard.pc or req.get("device") != "adb"
            or req.get("mode") != "joint" or req.get("modeId") not in (None, "", mode)
            or mode not in ("mode_multi_normal","mode_multi_hard","mode_multi_abyss"))


def _identity(live):
    s = live.state
    if (not live.a.multi or not live.guard.pc or live.req.get("mode") != "joint"
            or live.req.get("device") != "pc" or live.facts.get("multi") is not True
            or not getattr(live, "clock", None) or s.mode_id not in live.multi_modes
            or not s.stage_id or s.reconnecting or type(s.round) is not int):
        raise RuntimeError("机密商店的设备、模式或对局已变化")
    return s.game, s.mode_id, s.stage_id, s.round


class Selection:
    """One offer -> one policy command -> one submission -> one independent scan."""

    def __init__(self, live):
        self.live = live
        self.key = _identity(live)
        game, self.mode, stage, prior = self.key
        self.rnd = prior + 1
        self.after = game, self.mode, stage, self.rnd
        self.attempt = game, self.rnd
        self.window = Window()
        self.names = []
        self.unclear_since = None
        self.error = self.state = self.page = self.slot = self.source = self.card = None
        self.hud = None
        self.next = READ
        s = live.state
        if (self.rnd not in live.gd.mode["spRounds"] or live.facts.get("screen") != SCREEN
                or live.backend.capabilities.supply != "model" or s.pending_action is not None
                or s.holdings_round != prior or s.preview_round != prior or s.prep_round is not None
                or getattr(live, "_ready_attempt", None) != (game, prior)
                or live._supply_attempt == self.attempt or getattr(live,"_draft_binding",None) is not None):
            raise RuntimeError("机密商店未绑定上一轮盘点和就绪，未提交")
        self.prior = rack.before(live)

    def verify(self, pending):
        live = self.live
        live.guard.check()
        if (_identity(live) != self.key or live.facts.get("screen") != SCREEN
                or live._supply_selection is not self or getattr(live,"_draft_binding",None) is not None):
            raise RuntimeError("机密商店会话已过期")
        if self.source is None:
            if live.state.pending_action is not None or pending:
                raise RuntimeError("装备提交前已有未核实操作")
            return
        expected = {"action":"supply", "round":self.key[3], "areas":["temp"]} if pending else None
        card = dict(self.page[self.slot], kind="item", price=0)
        if (live.state.pending_action != expected or live.state.clock_round != self.rnd
                or live.row.get("commandId") != self.source or live.row.get("round") != self.rnd
                or live.command != {"name":"card","slot":self.slot} or type(live.command["slot"]) is not int
                or live.offer != card or card["id"] != self.card
                or live.row.get("command") != live.command or self.prior != _track_rack(live)):
            raise RuntimeError("装备提交指令、回合或原持有物变化")
        live.state.check_prep_time("supply")

    def bind(self):
        live = self.live
        row, command = live.row, live.command
        self.slot = command.get("slot")
        self.source = row.get("commandId")
        match = row["state"]["match"]
        cards = [dict(item, kind="item", price=0) for item in self.page]
        if (not isinstance(self.source,str) or not self.source or type(self.slot) is not int
                or not 0 <= self.slot < 6 or row.get("decision")!="supply draft" or row.get("screen")!=SCREEN
                or match.get("round") != self.rnd or match.get("stageId") != self.key[2]
                or match.get("spRound") is not True or match.get("sp") != {"cards":cards, "taken":{}}):
            raise RuntimeError("六格装备与模型候选不一致")
        self.card = cards[self.slot]["id"]
        self.verify(False)
        rack.expected(live,self.prior,self.card)

    def inspect(self, frame, step):
        started = perf_counter()
        if step != self.next:
            raise RuntimeError("机密商店操作顺序错误，未重复提交")
        self.verify(step != READ)
        page, boxes, button = observe(frame, self.live.reader, self.slot if step == CONFIRM else None,
                                      names=self.names, selected=self.slot)
        if not page:
            if step != READ:
                raise RuntimeError("机密商店六格未复核，停止提交")
            if self.unclear_since is None and wait_for_teammate(frame):
                return None
            seconds = read_seconds(frame)
            if (self.unclear_since is not None or (seconds is not None and seconds*1000 <= FLOORS[0])
                    or (perf_counter()-started)*1000 >= MAX_FRAME_MS):
                raise RuntimeError("机密商店无法核实本人选择，请接手")
            self.unclear_since = started
            return None  # Only one passive re-read, never another input.
        if self.unclear_since is not None and step == READ:
            started = self.unclear_since
        if step == READ:
            if not button:
                raise RuntimeError("进入商店时已有未处理的选择")
            state = self.live.reader.read(frame)
            match = state["match"]
            if (state["config"].get("modeId") != self.mode or match.get("stageId") not in (None,self.key[2])
                    or match.get("round") not in (None,self.rnd) or state.get("equipmentOffers") != []):
                raise RuntimeError("机密商店回合、卡槽或地图冲突")
            self.page = deepcopy(page)
            self.state = dict(state,equipmentOffers=page)
            box = 0, 0, 1, 1
        elif page != self.page:
            raise RuntimeError("装备位置或内容已变化")
        elif step == PICK:
            if not button or self.live._supply_attempt == self.attempt:
                raise RuntimeError("装备已选中或已尝试，不再点击")
            box = boxes[self.slot]
        else:
            if self.live._supply_attempt != self.attempt:
                raise RuntimeError("确认按钮无对应选择")
            box = button
            if not box:
                raise RuntimeError("未核实同格唯一确认按钮，未确认")
        seconds = read_seconds(frame)
        self.verify(step != READ)
        self.window.check(step,seconds,started,page=page)
        if step == PICK:
            self.pick_box = list(box)
            self.live._supply_attempt = self.attempt
        elif step == CONFIRM:
            self.confirm_box = list(box)
        self.next = {READ:PICK, PICK:CONFIRM, CONFIRM:DONE}[step]
        return box

    def analyze(self, context, argv):
        from harness.screen.native import Frame
        if self.error is not None:
            return
        try:
            return self.inspect(Frame(context,argv.image), json.loads(argv.custom_recognition_param))
        except Exception as exc:
            self.error = exc  # Maa can poll again after an exception. Never rearm an input.
            if self.next == READ:
                return 0, 0, 1, 1

    def run(self, submit):
        from harness.screen.session import run, task_recognition

        def node(name, action, **kw):
            return dict(recognition="Custom",custom_recognition="ArkNavigation",custom_recognition_param=name,
                        action=action,pre_delay=0,max_hit=1,**kw)
        if submit:
            entry = SUBMIT
            nodes = {
                SUBMIT:dict(next=[PICK],timeout=1200,pre_delay=0,post_delay=0),
                PICK:node(PICK,"Click",post_delay=325,next=[CONFIRM],timeout=2200),
                CONFIRM:node(CONFIRM,"LongPress",duration=200,post_delay=250,next=[DONE])}
        else:
            entry = WAIT
            nodes = {WAIT:dict(next=[READ],timeout=38000,rate_limit=300,pre_delay=0,post_delay=0),
                     READ:node(READ,"DoNothing",post_delay=0)}
        self.verify(submit)
        with task_recognition(self.live.tasker,"ArkNavigation",self):
            job = run(self.live.tasker,entry,nodes)
        self.live.guard.check()
        if self.error:
            raise self.error
        return job

    def submit(self, kw):
        if (self.next != PICK or self.source is None or kw.get("draft_entry")!="Supply.Submit"
                or kw.get("expected_id")!=self.card or kw.get("expected_round")!=self.rnd
                or kw.get("slot")!=self.slot or type(kw["slot"]) is not int
                or kw.get("draft_card")!=self.live.offer or kw.get("inspection_reader") is not self.live.reader):
            raise RuntimeError("装备提交参数变化，未点击")
        job = self.run(True)
        actions = [(n.name,n.action.action,n.action.success) for n in job.nodes
                   if n.action and n.action.action not in ("DoNothing",None)]
        self.verify(True)
        if (not job.finished(DONE) or self.next != DONE or job.names != [SUBMIT,PICK,CONFIRM,DONE]
                or actions != [(PICK,"Click",True),(CONFIRM,"LongPress",True)]):
            raise RuntimeError("装备两步提交未核实，不重发")
        proof = self.window.receipt(self.mode,self.rnd)
        if not valid_clock(proof,self.mode,self.rnd,page=self.page):
            raise RuntimeError("机密商店读秒回执无效")
        return dict(slot=self.slot,cardId=self.card,round=self.rnd,submitted=True,
                    steps=job.names,supplyTiming=proof,pickBox=self.pick_box,confirmBox=self.confirm_box)

    def same_round(self):
        live = self.live
        live.guard.check()
        if (self.after != _identity(live) or live._supply_attempt != self.attempt
                or live.state.pending_action is not None or live.state.clock_round != self.rnd):
            raise RuntimeError("机密商店后续整备与原局不符")
        live.state.check_prep_time("supply handoff")


def _track_rack(live):
    return [item["id"] if item else None
            for item in live.track.to_screen(include_overflow=True)["self"]["temp"]]


class JointSupply:
    _supply_selection = _supply_attempt = _supply_pending = None

    def io_supply_encode(self):
        if self._supply_selection or self._supply_pending:
            raise RuntimeError("上一笔装备选择未核实，不重发")
        if _mumu_handoff_needed(self):
            # Even a non-empty native offer does not establish the local turn.
            mumu.handoff(self)
            raise RuntimeError(mumu.HANDOFF)
        if not (self.a.multi and self.guard.pc):
            return super().io_supply_encode()
        self._supply_selection = step = Selection(self)
        super().io_supply_encode()  # Keep native round inference, promotions and model invocation.
        step.bind()

    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        step = self._supply_selection
        if step is None:
            return super().read_observation(screen_tasks=screen_tasks,entry=entry)
        if step.next != READ or screen_tasks is not None or entry!="ReadScreen":
            raise RuntimeError("机密商店请求重复读牌")
        if not step.run(False).finished(READ) or not step.state:
            raise RuntimeError("未核实本人回合和六张装备，未点击")
        return step.state

    def io_supply_submit(self, entry):
        step = self._supply_selection
        if _mumu_handoff_needed(self):
            raise RuntimeError(mumu.HANDOFF)
        if step is None and self._supply_pending is None and not (self.a.multi and self.guard.pc):
            return super().io_supply_submit(entry)
        if (step is None or entry!="Supply.Submit" or step.next!=PICK or not step.source
                or self._supply_attempt==step.attempt or self._supply_pending):
            raise RuntimeError("装备选择不存在或已提交")
        step.verify(False)
        result = super().io_supply_submit(entry)
        step.same_round()
        self._supply_pending, self._supply_selection = step, None
        return result

    def flow(self, action, *, screen_tasks=None, **kw):
        if (action == "select-equipment" or kw.get("draft_entry") == "Supply.Submit") and _mumu_handoff_needed(self):
            raise RuntimeError(mumu.HANDOFF)
        if action == "ready-battle" and (self._supply_pending or self._supply_selection):
            raise RuntimeError("机密商店选择尚未核实，禁止跳过盘点就绪")
        if action != "select-equipment":
            return super().flow(action,screen_tasks=screen_tasks,**kw)
        if self._supply_selection is not None and screen_tasks is None:
            return self._supply_selection.submit(kw)
        if self._supply_pending or self._supply_selection or (self.a.multi and self.guard.pc):
            raise RuntimeError("禁止使用单人坐标提交联合机密商店")
        return super().flow(action,screen_tasks=screen_tasks,**kw)

    def io_draft_phase(self, entry):
        step = self._supply_pending
        binding = getattr(self, "_draft_binding", None)
        if (binding and (binding[0]=="Supply.Submit" or "select-equipment" in binding[:2])
                and _mumu_handoff_needed(self)):
            raise RuntimeError(mumu.HANDOFF)
        if step is None:
            if self._supply_selection or (self.a.multi and self.guard.pc and
                    (getattr(self,"_draft_binding",None) or (None,))[0]=="Supply.Submit"):
                raise RuntimeError("未找到六格选择记录")
            return super().io_draft_phase(entry)
        step.same_round()
        if (entry!="Draft.MultiPhase" or self.facts.get("previous")!="Draft.Next" or step.next!=DONE
                or self.row.get("commandId") != step.source
                or self._draft_binding != ("Supply.Submit","select-equipment",step.slot,step.card,step.rnd)):
            raise RuntimeError("装备回执与本次选择不一致")
        self._draft_binding = None
        step.next = "preparation"
        # No PendingSupply branch: it would press a second time at a solo target.
        self.io_phase_entry(entry,{entry:{"next":["Scene.Preparation","Scene.LeftPreparation"]}})
        if self.facts.get("phaseNode") != "Scene.Preparation":
            raise RuntimeError("装备选择后未进入整备，停止等待")

    def io_shop_entry(self, entry):
        step = self._supply_pending
        if step is not None:
            step.same_round()
            if (entry!="Shop.EnterExpanded" or step.next!="preparation"
                    or self._desktop_first_prep is None or self.facts.get("previous")!="Draft.Next"):
                raise RuntimeError("装备选择后未核实本轮 HUD，未打开装备栏")
        result = super().io_shop_entry(entry)
        if step is not None and self.facts.get("phaseNode") not in ("Scene.RackVisible","Scene.OpenRack"):
            raise RuntimeError("装备栏未打开，无法确认机密商店入库")
        return result

    def io_snapshot(self):
        if self._supply_pending or self._supply_selection:
            raise RuntimeError("机密商店处理未完成，不跨阶段重试")
        return super().io_snapshot()

    def io_battle(self):
        if self._supply_pending or self._supply_selection:
            raise RuntimeError("装备选择或入库未确认，不进入下一回合")
        return super().io_battle()

    def io_read(self, entry):
        result = super().io_read(entry)
        step = self._supply_pending
        if step is not None:
            step.same_round()
            if (entry!="Screen.ReadPreparation" or step.next!="holdings" or not step.hud
                    or self.state.prep_round is not None or self.state.end_round==step.rnd
                    or (self.facts.get("start")=="resume" and not self.facts.get("fullScan"))
                    or any(self.facts.get(k) for k in ("levelPreview","upgradePending","layout","mimic",
                            "collected","untracked","rewardVisible","rewardPending","equipmentReward"))):
                raise RuntimeError("机密商店后有待处理奖励或异常，未确认装备入库")
        return result

    def io_ledger(self):
        result = super().io_ledger()
        if self._supply_pending is not None:
            self._supply_pending.same_round()
            if any(self.facts.get(k) for k in ("readyBeforeScan","ending","started","noBand","noLp")):
                raise RuntimeError("未完成机密商店装备核验，无法跳过本轮盘点")
        return result

    def io_holdings(self):
        step = self._supply_pending
        if step is None:
            return super().io_holdings()
        step.same_round()
        if step.next!="holdings" or not step.hud:
            raise RuntimeError("未验证装备选择后的整备读秒")
        step.next = "verifying"
        result, observed = rack.reconcile(self,step.prior,step.card,step.rnd,super().io_holdings)
        step.same_round()
        self.log(dict(screen="preparation",round=step.rnd,decision="supply handoff",
                      result=dict(sourceCommandId=step.source,modeId=step.mode,slot=step.slot,cardId=step.card,
                                  entrySeconds=step.hud[0],readSeconds=step.hud[1],
                                  priorRack=step.prior,observedRack=observed)))
        self._supply_pending = None
        return result

    def decide(self,*args,**kwargs):
        if self._supply_pending:
            raise RuntimeError("未核实装备到账，停止后续决策")
        return super().decide(*args,**kwargs)
