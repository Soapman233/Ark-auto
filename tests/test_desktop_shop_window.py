"""Check the real Prep.OpenForCommand -> Prep.Dispatch routing, with no device."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP/"tools"))
from desktop_prep_link import PrepLink
from desktop_shop_recovery import ShopRecovery
import desktop_shop_window as window


class Port:
    def io_shop_entry(self, entry):
        self.opened.append(entry)
        self.inside()
        self.facts["phaseNode"] = self.destination

    def io_buy(self):
        self.routes.append("buy")

    def io_refresh(self):
        self.routes.append("refresh")

    def io_freeze(self):
        self.routes.append("freeze")

    def io_level(self):
        self.routes.append("level")

    def io_equip(self):
        self.routes.append("equip")

    def io_destroy(self):
        self.routes.append("destroy")

    def io_ready(self):
        self.routes.append("ready")


class Worker(PrepLink, Port):
    def __init__(self, reserve=16.5, name="refresh"):
        self.a = NS(multi=True)
        self.gd = NS(mode={"rounds":{"7":{"prepTime":90}}})
        self.state = NS(game=2, mode_id="mode_multi_funny", stage_id="act3autochess_m01",
                        round=7, prep_round=7, clock_round=7, holdings_round=7,
                        dirty_areas=set(), _deadline=120, reconnecting=False)
        self.req = dict(mode="joint")
        self.guard, self.clock = Mock(), Mock()
        self.facts = dict(previous="Prep.BoardNext", screen="preparation", multi=True,
                          command=name, confirm=False)
        self.command = dict(name=name)
        if name == "buy":
            self.command.update(slot=1)
        self.row = dict(round=7, decision="prep", commandId="a"*32, command=self.command,
                        timeLeftSec=20, reserveSec=reserve, economyClock=dict(decision="continue"))
        self.model_state = dict(match=dict(round=7,stageId=self.state.stage_id),
                                config=dict(modeId=self.state.mode_id),
                                self=dict(canReady=True,deployCount=7,deployCap=8))
        if name == "buy":
            self.state.band_id, self.state.actions, self.state.shop_level = "band_amiya", 2, 5
            offer = dict(id="A", kind="chess", price=2, sold=False)
            self.model_state["self"].update(funds=5, shop=dict(level=5, rewardPhase=False, slots=[None,offer]))
        self.observed = deepcopy(self.model_state)
        self.row["state"] = self.model_state
        self.track = NS(deployed_chess_count=lambda:7)
        if name == "buy":
            pieces = [dict(kind="chess",id=f"unit{i}",uid=i+1,items=[],row=9,col=i)
                      for i in range(self.model_state["self"]["deployCount"])]
            self.model_state["self"].update(hand=[None]*10,temp=[None]*5,board=pieces)
            self.track.to_screen = lambda **kw:self.model_state
            self.track._handslot = lambda kind:9
            self.track.merge_chess_sources = lambda op:[]
            self.reader = NS()
            self.tactic_chess_purchase = lambda op:None
        self.routes, self.opened = [], []
        self.destination = "Scene.RackVisible"
        self.inside = lambda:None

    def prep_deadline(self):
        return self.state._deadline

    def replace_command(self, source, command, action, name):
        self.row.update(proposedCommand=self.command, command=command, decisionSource=source)
        self.command = command
        self.facts.update(command=name)


def enter(worker, start=100, end=104):
    with patch("desktop_shop_window.perf_counter", side_effect=[start,end]):
        worker.io_shop_entry("Shop.EnterExpanded")


class Guarded(ShopRecovery, Worker):
    pass


def proposal(opened=False):
    w = Guarded(name="equip", reserve=67)
    w._equip_ready_route = True
    w.state._deadline = 170
    w.state.band_id = "band_amiya"
    w.action = 201
    w.command.update(itemUid=3, targetUid=5)
    w.row.pop("economyClock")
    w.row.update(timeLeftSec=70, action="equip", actionId=w.action,
                 alphaArk=dict(action=dict(kind="equip", item=3, target=5)))
    w.model_state["self"].update(
        board=[dict(uid=i+5, kind="chess", id="unit") for i in range(7)],
        temp=[None]*4 + [dict(uid=3, kind="item", id="chess_item_4_15_e_b")], hand=[None]*10)
    w.observed = deepcopy(w.model_state)
    w.track.to_screen = lambda: w.model_state
    if not opened:
        w.facts["previous"] = "Prep.ShopNext"
    window.remember_equip(w)
    if opened:
        enter(w, end=101)
    w.state._deadline = 126
    return w


class EquipWindowTests(unittest.TestCase):
    def test_native_edges_checked_before_install(self):
        def node(label):
            name = label.split(".")[1].lower()
            following = "Prep.Exit" if name == "equip" else "Live.BattleWait"
            return dict(enabled=True, inverse=False, repeat=1,
                        next=[dict(name=following, anchor=False, jump_back=False)],
                        action=dict(type="Custom", param=dict(custom_action="ArkLive", custom_action_param=[name])),
                        recognition=dict(type="Custom", param=dict(custom_recognition="ArkLiveFact",
                            custom_recognition_param=dict(command=[name, "g."+name]))))
        resource = Mock()
        resource.get_node_data.side_effect = node
        resource.override_pipeline.return_value = True
        self.assertTrue(window.install(resource))
        resource.override_pipeline.assert_called_once_with({"Prep.Equip":{"next":["Prep.Ready","Prep.Exit"]}})
        for change in (dict(repeat=2), dict(next=[]), dict(inverse=True), dict(action={}), dict(recognition={})):
            resource.override_pipeline.reset_mock()
            resource.get_node_data.side_effect = lambda k: dict(node(k), **change) if k == "Prep.Ready" else node(k)
            self.assertFalse(window.install(resource))
            resource.override_pipeline.assert_not_called()

    def test_reroute_before_any_equipment_input(self):
        from desktop_joint_audit import _clock_evidence
        for opened in (False, True):
            w = proposal(opened)
            with patch.object(window,"perf_counter", return_value=102):
                w.io_equip()
                with self.assertRaises(RuntimeError):
                    w.io_equip()
            self.assertEqual(w.routes, [])
            self.assertEqual(w.facts["command"], "ready")
            w.clock.clear_pending.assert_called_once()
            # The test port stores only the command. Supply the action metadata
            # normally copied by DesktopLive.replace_command.
            w.row.update(proposedActionId=201, proposedAction="equip", action="ready", actionId=None)
            self.assertEqual(w.row["equipmentClock"]["afterSec"], 24)
            self.assertTrue(window.valid_equipment_window(w.row, 90))
            self.assertFalse(window.valid_equipment_window(dict(w.row, proposedActionId=200), 90))
            for key, value in (("beforeSec", 66), ("afterSec", 23), ("rackSlot", 2), ("targetUid", 7),
                               ("round", 8), ("commandId","wrong"), ("itemId","other"), ("reserveSec", 25)):
                row = deepcopy(w.row)
                row["equipmentClock"][key] = value
                self.assertFalse(window.valid_equipment_window(row, 90))
            for missing in (False, True):
                row = deepcopy(w.row)
                if missing:
                    row.pop("equipmentClock")
                errors = set()
                _clock_evidence([row], None, None, errors, True, 90)
                self.assertEqual(errors, {"clockMismatch"} if missing else set())

    def test_never_borrow_a_changed_or_expired_proposal(self):
        for change in (lambda w:setattr(w,"_equip_ready_route",False),
                       lambda w:setattr(w.state,"_deadline",107),
                       lambda w:setattr(w.state,"band_id","other"),
                       lambda w:setattr(w.state,"pending_equipment_reward",{}),
                       lambda w:setattr(w,"_desktop_equip_offer",{}),
                       lambda w:setattr(w,"_coupon_scan",{}),
                       lambda w:setattr(w,"_ready_attempt",(2,7)),
                       lambda w:setattr(w,"row",deepcopy(w.row)),
                       lambda w:w.row.update(timeLeftSec=69),
                       lambda w:w.row.update(reserveSec=66),
                       lambda w:w.row["alphaArk"]["action"].update(target=6),
                       lambda w:w.observed["self"].update(canReady=False),
                       lambda w:w.observed["self"]["board"][1].update(uid=5),
                       lambda w:w.model_state["self"]["temp"].reverse(),
                       lambda w:w.command.update(replaceSlot=1),
                       lambda w:w.state.dirty_areas.add("temp")):
            w = proposal()
            change(w)
            with patch.object(window,"perf_counter",return_value=102), self.assertRaises(RuntimeError):
                w.io_equip()
            self.assertEqual(w.routes, [])
            w.clock.clear_pending.assert_not_called()
            self.assertNotIn("equipmentClock", w.row)

    def test_time_remaining_and_reversed_clock(self):
        for deadline, instant, success in ((170,102,True), (171,146,False)):
            w = proposal()
            w.state._deadline = deadline
            with patch.object(window,"perf_counter",return_value=instant):
                if success:
                    w.io_equip()
                else:
                    self.assertRaises(RuntimeError, w.io_equip)
            self.assertEqual(w.routes, ["equip"] if success else [])
            self.assertNotIn("equipmentClock", w.row)


class ShopWindowTests(unittest.TestCase):
    def armed(self, empty=False):
        import desktop_shop
        w=Guarded(name="buy")
        w.facts["previous"]="Prep.ShopNext"
        if empty:
            w.track.deployed_chess_count=lambda:0
            for view in (w.model_state,w.observed):
                view["self"]["deployCount"]=0
        with patch("desktop_shop_window.perf_counter",return_value=102):
            window.dispatch(w,"buy")
        order=NS(_shop_owner=w,_paid_window=w._desktop_buy_budget,reward_kind=None)
        return w,order,desktop_shop

    def test_paid_rechecks_before_selection_and_confirmation(self):
        w,order,shop=self.armed()
        with patch.object(shop,"perf_counter",return_value=102):
            self.assertTrue(shop._time_available(order,120))
            self.assertFalse(shop._time_available(order,118.5))
            w.state._deadline=106.9
            self.assertFalse(shop._time_available(order,120))
        w,order,shop=self.armed()
        with patch.object(shop,"perf_counter",return_value=103.5):
            self.assertFalse(shop._time_available(order,120))

    def test_paid_no_order_revival(self):
        for change in (lambda o,w:setattr(o,"_paid_window",None),
                       lambda o,w:setattr(w,"clock",None),
                       lambda o,w:setattr(w.state,"_deadline",121),
                       lambda o,w:setattr(w.state,"_deadline",float("nan")),
                       lambda o,w:setattr(w.state,"stage_id","different"),
                       lambda o,w:setattr(w.state,"reconnecting",True),
                       lambda o,w:setattr(w,"row",dict(w.row)),
                       lambda o,w:w.row.update(commandId="changed"),
                       lambda o,w:w.command.update(slot=2),
                       lambda o,w:w.row.update(reserveSec=5),
                       lambda o,w:w._desktop_shop_submitted.clear()):
            w,order,shop=self.armed()
            change(order,w)
            with patch.object(shop,"perf_counter",return_value=102):
                self.assertFalse(shop._time_available(order,120))

    def test_empty_board_exception_only_until_five_seconds(self):
        w,order,shop=self.armed(empty=True)
        with patch.object(shop,"perf_counter",return_value=110):
            self.assertTrue(shop._time_available(order,120))
            self.assertFalse(shop._time_available(order,115))
            w.observed["self"]["deployCount"]=1
            self.assertFalse(shop._time_available(order,120))

    def test_normal_dispatch_is_single_use(self):
        for operation in ("buy","refresh","level","freeze","equip","destroy"):
            for opened in (False, True):
                with self.subTest(operation=operation,opened=opened):
                    worker=Guarded(name=operation)
                    if opened:
                        enter(worker,end=101)
                    else:
                        worker.facts["previous"]="Prep.ShopNext"
                    send=getattr(worker,"io_"+operation)
                    with patch("desktop_shop_window.perf_counter",return_value=102):
                        send()
                        with self.assertRaises(RuntimeError):send()
                    self.assertEqual(worker.routes,[operation])

    def test_unchanged_solo_and_equipment_target(self):
        worker=Guarded()
        worker.clock=None
        worker.io_refresh()
        self.assertEqual(worker.routes,["refresh"])
        worker=Guarded(name="equip")
        worker.row["decision"]="target"
        worker.io_equip()
        self.assertEqual(worker.routes,["equip"])

    def test_dispatch_after_open_and_direct_expiry(self):
        for opened in (True,False):
            for instant in (103.5,104,117):
                worker=Guarded()
                if opened:
                    enter(worker,end=101)
                else:
                    worker.facts["previous"]="Prep.ShopNext"
                with patch("desktop_shop_window.perf_counter",return_value=instant):
                    with self.assertRaises(RuntimeError):worker.io_refresh()
                self.assertEqual(worker.routes,[])
                self.assertNotIn("result",worker.row)
                self.assertEqual(worker.command,{"name":"refresh"})

    def test_incompatible_and_duplicate_open(self):
        for change in (lambda w:w.row.update(round=6),
                       lambda w:w.row.update(timeLeftSec=9),
                       lambda w:w.model_state["match"].update(round=6),
                       lambda w:w.observed["match"].update(round=6),
                       lambda w:setattr(w.state,"pending_action",{}),
                       lambda w:setattr(w,"_ready_attempt",(2,7))):
            worker=Guarded()
            change(worker)
            with self.assertRaises(RuntimeError):enter(worker,end=101)
            self.assertEqual(worker.opened,[])
        worker=Guarded()
        enter(worker,end=101)
        with self.assertRaises(RuntimeError):enter(worker,end=102)
        self.assertEqual(len(worker.opened),1)

    def test_open_changed_before_commit(self):
        for change in (lambda w:w.row.update(commandId="b"*32),
                       lambda w:w.row.update(round=6),
                       lambda w:w.command.update(slot=3),
                       lambda w:setattr(w.state,"_deadline",120.1),
                       lambda w:setattr(w.state,"pending_action",{}),
                       lambda w:setattr(w,"action",22),
                       lambda w:setattr(w,"_desktop_ready_epoch",1),
                       lambda w:w.row["shopOpenClock"].update(afterSec=20)):
            worker=Guarded(name="buy")
            enter(worker,end=101)
            change(worker)
            with patch("desktop_shop_window.perf_counter",return_value=102):
                with self.assertRaises(RuntimeError):worker.io_buy()
            self.assertEqual(worker.routes,[])

    def test_replay_rejects_changed_budget_or_route(self):
        from desktop_joint_audit import _clock_evidence
        def errors(row):
            out = set()
            _clock_evidence([row], None, None, out, True, 90)
            return out
        for end in (103.4998, 104):
            worker = Worker()
            enter(worker,end=end)
            row = worker.row
            self.assertFalse(errors(row))
            for k,v in (("beforeSec", 13), ("afterSec", 4.5), ("elapsedMs", 5500),
                        ("elapsedMs", True), ("reserveSec", 12.5), ("afterSec", float("nan"))):
                with self.subTest(route=end, field=k, value=v):
                    edited=deepcopy(row)
                    edited["shopOpenClock"][k]=v
                    self.assertIn("clockMismatch",errors(edited))
            edited = deepcopy(row)
            edited["command"]={"name":"sell"}
            self.assertIn("clockMismatch",errors(edited))

    def test_before_and_after(self):
        live = Worker()
        enter(live)
        self.assertEqual(live.facts["command"], "ready")
        self.assertEqual(live.row["decisionSource"], "clock")
        self.assertEqual(live.row["proposedCommand"], {"name":"refresh"})
        self.assertEqual(live.row["timeLeftSec"], 16)
        self.assertEqual(live.row["shopOpenClock"]["elapsedMs"], 4000)
        self.assertEqual(live.row["economyClock"]["decision"], "ready")
        live.clock.clear_pending.assert_called_once()
        self.assertEqual(live.routes, [])

    def test_no_reserve_regression_or_spurious_tick(self):
        live = Worker()
        enter(live, end=103.499)
        self.assertEqual(live.command["name"], "refresh")
        live.clock.clear_pending.assert_not_called()
        live = Worker()
        enter(live, end=103.5)
        self.assertEqual(live.command["name"], "ready")

    def test_shorter_clock_wins(self):
        live = Worker()
        live.inside = lambda:setattr(live.state,"_deadline",115)
        enter(live,end=101)
        self.assertEqual(live.row["timeLeftSec"],14)
        self.assertEqual(live.command["name"],"ready")

    def test_changed_clock_identity_and_intent(self):
        for change in (lambda w:setattr(w.state,"_deadline",130),lambda w:setattr(w.state,"game",3),
                       lambda w:setattr(w.state,"round",8),lambda w:setattr(w.state,"stage_id","other"),
                       lambda w:w.command.update(slot=2), lambda w:w.row.update(commandId="b"*32),
                       lambda w:w.facts.update(command="level"),lambda w:setattr(w,"destination","other")):
            worker=Worker(name="buy")
            worker.inside=lambda:change(worker)
            with self.assertRaises(RuntimeError):
                enter(worker)
            worker.clock.clear_pending.assert_not_called()

    def test_no_implicit_ready_with_unknown_board_or_pending_action(self):
        for change in (lambda w:w.observed["self"].update(deployCount=0),
                       lambda w:w.observed["self"].update(deployCap=9),
                       lambda w:w.model_state["self"].update(canReady=False),
                       lambda w:w.model_state["self"].update(commandDrafts=["x"]),
                       lambda w:w.facts.update(rewardVisible=True),
                       lambda w:w.state.dirty_areas.add("hand"),
                       lambda w:setattr(w.state,"pending_action",{}),
                       lambda w:setattr(w,"_ready_attempt",(2,7))):
            worker = Worker()
            change(worker)
            with self.assertRaises(RuntimeError):
                enter(worker)
            worker.clock.clear_pending.assert_not_called()

    def test_no_overshoot_at_five_seconds(self):
        for start,end in ((100,115),(115,116)):
            worker = Worker()
            with self.assertRaises(RuntimeError):
                enter(worker, start, end)
            self.assertEqual(len(worker.opened), int(start==100))
            worker.clock.clear_pending.assert_not_called()

    def test_stop_during_open(self):
        live = Worker()
        live.guard.check.side_effect = [None, RuntimeError("STOP")]
        with self.assertRaisesRegex(RuntimeError,"STOP"):
            enter(live)
        live.clock.clear_pending.assert_not_called()

    def test_scene_changed_yields_to_native(self):
        live = Worker()
        live.destination = "Scene.LeftPreparation"
        enter(live)
        self.assertNotIn("shopOpenClock",live.row)

    def test_others_unchanged(self):
        for flag in ("none","initial","target"):
            live = Worker()
            if flag=="none":
                live.clock=None
            elif flag=="initial":
                live.facts["previous"]="Live.Yield"
            else:
                live.row["decision"]="target"
            enter(live)
            self.assertEqual(live.opened,["Shop.EnterExpanded"])
            self.assertNotIn("shopOpenClock",live.row)


def native(prior):
    sys.path.insert(0,str(KIT))
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    os.chdir(KIT)
    sys.argv=sys.argv[:1]
    import numpy as np
    if not prior:
        from harness.adapters.alpha import EQUIP
        assert EQUIP == window._EQUIP_ACTION
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import live_bridge
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers
    from desktop_worker import DesktopLive

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource=Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    # Record which port would receive the command, without running any game action.
    assert resource.override_pipeline({k:dict(next=["Live.Yield"]) for k in (
        "Prep.Buy","Prep.Ready","Prep.Refresh")})
    ctrl=OfflineController(np.zeros((4,4,3),dtype=np.uint8))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port=Tasker()
    assert port.bind(resource,ctrl)
    port.screen_recognizers=SessionRecognizers(resource)
    results=[]
    for name,reserve,start,end,changed,expected in (
            ("buy",24.1,90,98,False,"ready"), ("buy",24.1,90,95,False,"buy"),
            ("refresh",16.5,100,104,False,"ready"), ("refresh",16.5,100,101,False,"refresh"),
            ("refresh",16.5,100,104,True,None)):
        w=Worker(reserve,name) if prior else Guarded(reserve,name)
        w.tasker=port
        w.action=5 if name=="buy" else 1
        w.row.update(action="proposed",actionId=w.action,timeLeftSec=120-start)
        w.replace_command=DesktopLive.replace_command.__get__(w)
        if changed:
            w.destination="Scene.LeftPreparation"
        with patch("desktop_prep_link.perf_counter" if prior else "desktop_shop_window.perf_counter",
                   side_effect=[start,end,end+.01]):
            assert live_bridge.dispatch(w, "Prep.OpenForCommand",w.facts)=="Live.Yield"
        assert w.opened==["Shop.EnterExpanded"]
        wanted=name if prior and not changed else expected
        assert w.routes==([] if wanted is None else [wanted]), (w.routes,wanted)
        results.append(dict(proposed=name,route=w.routes,clock=w.row.get("shopOpenClock")))
    print(json.dumps(dict(offline=True,deviceInputs=0,verifiedLive=False,prior=prior,results=results)))


if __name__=="__main__":
    if sys.argv[1:] in (["--native"],["--prior"]):
        native(sys.argv[1]=="--prior")
    else:
        unittest.main()
