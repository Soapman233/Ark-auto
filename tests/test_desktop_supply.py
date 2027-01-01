"""Replay a PC interruption. Only the initial screen, model and prior ledger are historical.
Both gestures are consumed by an in-memory controller. The confirmation, HUD, scan and
surrounding battle markers are fixtures and are never stored under a live session root.
"""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from time import perf_counter, process_time, time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"),str(ROOT/"tests"),str(KIT)]
import desktop_supply as supply


class GuardTests(unittest.TestCase):
    def test_focus_loss_during_pick_or_confirm_stops_before_input(self):
        from desktop_worker import Guard
        for stage in (supply.PICK, supply.CONFIRM):
            guard = Guard({"device": "pc", "token": "offline"}, ROOT)
            guard.markers = ()  # No filesystem polling in this synthetic test.
            guard.foreground = Mock(side_effect=[None, RuntimeError("失焦"), None])
            step = supply.Selection.__new__(supply.Selection)
            step.live = NS(guard=guard, reader=None,
                           _supply_attempt=None if stage == supply.PICK else (1, 11))
            step.page, step.names, step.unclear_since = ["item"]*6, [], None
            step.verify = lambda pending: guard.check()
            step.next, step.slot, step.attempt = stage, 0, (1, 11)
            step.window = Mock()
            box = (10, 10, 20, 20)
            with patch.object(supply,"observe",return_value=(step.page,[box]*6,box)), \
                    patch.object(supply,"read_seconds",return_value=25):
                with self.assertRaisesRegex(RuntimeError,"失焦"):
                    step.inspect(None, stage)
            self.assertEqual(step.next, stage)
            step.window.check.assert_not_called()
            with self.assertRaisesRegex(RuntimeError,"失焦"):
                guard.check()
            self.assertEqual(guard.foreground.call_count, 2)
        guard = Guard({"device":"adb", "token":"offline"}, ROOT)
        guard.markers = ()
        guard.foreground = Mock()
        guard.check()
        guard.foreground.assert_not_called()

    def test_unknown_grid_only_allows_one_short_passive_reread(self):
        step = supply.Selection.__new__(supply.Selection)
        step.live, step.names, step.unclear_since = NS(reader=None), [], None
        step.next, step.slot, step.verify = supply.READ, None, Mock()
        with patch.object(supply,"observe",return_value=(None,(),None)), \
                patch.object(supply,"wait_for_teammate") as waiting, \
                patch.object(supply,"read_seconds") as timer:
            waiting.return_value = True
            for _ in range(3):
                self.assertIsNone(step.inspect(None, supply.READ))
            timer.assert_not_called()
            waiting.return_value = False
            timer.return_value = 8
            with self.assertRaisesRegex(RuntimeError,"请接手"):
                step.inspect(None, supply.READ)
            timer.return_value = 20
            self.assertIsNone(step.inspect(None, supply.READ))
            with self.assertRaisesRegex(RuntimeError,"请接手"):
                step.inspect(None, supply.READ)
            self.assertEqual(step.next, supply.READ)

    def test_never_route_six_slots_through_solo_flow(self):
        class Fallback:
            def flow(self,*a,**kw):
                return "solo"
        class Replay(supply.JointSupply,Fallback):
            pass
        live=Replay()
        live.a,live.guard=NS(multi=True),NS(pc=True)
        with self.assertRaises(RuntimeError):
            live.flow("select-equipment",slot=4)
        with self.assertRaises(RuntimeError):
            live.io_supply_submit("Supply.Submit")
        live.a.multi=False
        self.assertEqual(live.flow("select-equipment"),"solo")

    def test_no_decisions_before_rack_receipt(self):
        live=supply.JointSupply()
        live._supply_pending=NS()
        with self.assertRaises(RuntimeError):
            live.decide({},"prep")
        with self.assertRaises(RuntimeError):
            live.io_supply_encode()
        with self.assertRaises(RuntimeError):
            live.flow("ready-battle")
        with self.assertRaises(RuntimeError):
            live.io_battle()
        with self.assertRaises(RuntimeError):
            live.io_snapshot()

    def test_lost_preparation_cannot_resume_pending_selection(self):
        class Left:
            def io_shop_entry(self,entry):
                self.facts["phaseNode"]="Scene.LeftPreparation"
        class Replay(supply.JointSupply,Left):
            pass
        live=Replay()
        live._supply_pending=NS(same_round=Mock(),next="preparation")
        live.facts={"previous":"Draft.Next"}
        live._desktop_first_prep=(2,"mode_multi_abyss",11,60)
        with self.assertRaisesRegex(RuntimeError,"装备栏未打开"):
            live.io_shop_entry("Shop.EnterExpanded")

    def test_pre_scan_ready_cannot_bypass_a_pending_receipt(self):
        class Early:
            def io_ledger(self):
                self.facts["readyBeforeScan"]=True
        class Replay(supply.JointSupply,Early):
            pass
        live=Replay()
        live.facts={}
        live._supply_pending=NS(same_round=Mock())
        with self.assertRaisesRegex(RuntimeError,"跳过本轮盘点"):
            live.io_ledger()

    def test_no_late_phase_resume(self):
        live=supply.JointSupply()
        live._supply_pending=NS(same_round=Mock(),next="preparation")
        live.facts={"previous":"Draft.Next"}
        with self.assertRaises(RuntimeError):
            live.io_draft_phase("Draft.MultiPhase")

    def test_reject_reconnect_and_other_devices(self):
        live=NS(a=NS(multi=True),guard=NS(pc=True),req={"mode":"joint","device":"pc"},
                state=NS(mode_id="M",round=10,game=4,stage_id="map",reconnecting=False),
                facts={"multi":True},multi_modes={"M"},clock=object())
        self.assertEqual(supply._identity(live),(4,"M","map",10))
        live.state.reconnecting=True
        with self.assertRaises(RuntimeError):
            supply._identity(live)
        live.state.reconnecting=False
        live.req["device"]="adb"
        with self.assertRaises(RuntimeError):
            supply._identity(live)


def scan_fixture(live):
    own = live.track.to_screen(include_overflow=True)["self"]
    def one(p,i):
        if p is None:
            return dict(screenSlot=i,status="empty")
        return dict(screenSlot=i,status="occupied",id=p["id"],kind=p["kind"],candidateIds=[p["id"]])
    hand = [one(p,i) for i,p in enumerate(own["hand"])]
    board = [dict(one(p,i),row=p["row"],col=p["col"],facing=p["dir"]) for i,p in enumerate(own["board"])]
    temp = [one(p,i) for i,p in enumerate(own["temp"])]
    assert temp[3]["status"]=="empty"
    temp[3]=one(live.offer,3)
    return dict(round=11,stageId=live.state.stage_id,funds=11,hand=hand,board=board,temp=temp,
                unreadTiles=[],boardSource="screen",facingSource="field",remaining=0,totalMs=1)


def replay(*, cold=False):
    if not __debug__:
        raise RuntimeError("Run with assertions")
    output = Path(os.environ.get("ARK_EVIDENCE_OUTPUT",ROOT/"runs/desktop/assessment058")).resolve()/"supply-flow"
    logdir = output/f"fixture-{os.getpid()}-{int(time())}"
    logdir.mkdir(parents=True)
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="2",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness import live as native
    from harness.screen.native import OfflineController
    from harness.screen.read import Reader,CATALOG
    from harness.screen.device.hud import merge,read_json
    from harness.screen.session import SessionRecognizers
    from harness.adapters.alpha import AlphaBackend,AlphaPolicy
    from maa.tasker import Tasker
    from maa.resource import Resource
    from maa.define import LoggingLevelEnum
    from test_desktop_supply_model import FRAME,GAME,EXPECTED,archived
    from test_desktop_supply_confirm import synthetic
    from desktop_probe import decode_frame
    from desktop_fastview import FastView
    from desktop_candidates import DesktopSidecar
    from desktop_draft import JointDraftMixin
    from desktop_prep_link import PrepLink
    from desktop_supply_audit import supply_errors
    from desktop_supply_native import valid_supply
    from desktop_joint_audit import native_events
    from desktop_worker import DesktopLive

    ready = archived()
    doc = native.load_checkpoint(GAME/"state.json")
    first = decode_frame(FRAME,True)
    selected = synthetic(first,2)

    class Local(OfflineController):
        def click(self,x,y,*_):
            self.taps.append((x,y))
            if len(self.taps)==1:
                self.image=selected
            return True

        def touch_down(self,contact,x,y,*_):
            return self.click(x,y)

        def touch_up(self,*_):
            return True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir(str(logdir))
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    ctl = Local(first)
    ctl.taps=[]
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    resources = Resource()
    resources.use_cpu()
    for name in ("resource","resource_pc","resource_pc_keys"):
        assert resources.post_bundle(KIT/name).wait().succeeded
    tasker=Tasker()
    assert tasker.bind(resources,ctl)
    tasker.screen_recognizers=SessionRecognizers(resources)
    # Match DesktopLive startup before any supply snapshot. The cold control
    # retains the original lazy model loading, with the same clock limits.
    startup = dict(cold=cold, warmMs=0, warmCpuMs=0, warmFlags={})
    if not cold:
        from desktop_text import warm_joint
        wall, cpu = perf_counter(), process_time()
        flags = warm_joint(tasker, pc=True)
        startup.update(warmMs=round((perf_counter()-wall)*1000, 2),
                       warmCpuMs=round((process_time()-cpu)*1000, 2), warmFlags=flags)
    (logdir/"startup.json").write_text(json.dumps(startup, indent=2)+"\n", encoding="utf8")
    assert not ctl.taps
    if not cold:
        assert flags == dict(shopWarm=True, nativeTextWarm=True, nativeDigitsWarm=True), startup
    slots=merge(read_json(KIT/"calib/slots.json"),read_json(KIT/"calib/pc/slots.json"))
    backend=AlphaBackend(AlphaPolicy(KIT/"models/alpha-ark/econ-v0.3.0"))
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=native.NEWSIM_VERSION,**backend.engine_options)

    class Replay(PrepLink,JointDraftMixin,supply.JointSupply,FastView,native.Live):
        multi_modes=native.MULTI_MODES
        _uncertain_attach_round=None
        prep_deadline=DesktopLive.prep_deadline

        def __init__(self):
            self.a=NS(multi=True,start="attach")
            self.facts=dict(screen="equipmentSelection",multi=True)
            self.req=dict(mode="joint",device="pc")
            self.guard,self.clock=NS(pc=True,check=lambda:None),NS(pc=True)
            self.events,self.choice_source=native.Events(),None
            self.state=native.GameState(**deepcopy(doc["state"]))
            self.state.prep_expires_at=None
            self._fresh_opening=self._shop_open=False
            self._ready_attempt=(self.state.game,10)
            self.tasker,self.slots,self.reader=tasker,slots,Reader(CATALOG,slots)
            self.reader.mode_id_hint=self.state.mode_id
            self.reader.stage_hint=self.state.stage_id
            self.reader.shop_level_hint=self.state.shop_level
            self.save=lambda:None
            self.logs=[]
            self.log=lambda row:self.logs.append(dict(deepcopy(row),t=time()))
            self.backend,self.sc=backend,sc
            squad=sc.request("squadCatalog",{},names=backend.capabilities.squad_picks)
            self.squad_records,self.squad_loadouts=squad["records"],squad["picks"]
            self.gd=native.load(native.NEWSIM_CATALOG).with_squad(self.squad_records).for_mode(self.state.mode_id)
            self.track=native.Track(self.gd,legacy_equip_snapshot=False)
            assert native.restore_track(self.track,doc)
            backend.bind_engine(sc)

        def io_phase_entry(self,entry,override):
            assert override=={"Draft.MultiPhase":{"next":["Scene.Preparation","Scene.LeftPreparation"]}}
            self.facts["phaseNode"]="Scene.Preparation"

        def board_calibration(self,stage):
            assert stage==self.state.stage_id
            return {}

    try:
        live=Replay()
        mode=live.state.mode_id
        assert live.track.to_screen(include_overflow=True)["self"]["temp"]==ready["self"]["temp"]
        start=time()
        native_timer=supply.read_seconds
        timer=[]
        def countdown(frame):
            # The one archived image is frozen. Require OCR on every frame and
            # simulate elapsed whole seconds only for testing the controller.
            assert native_timer(frame)==28
            now=perf_counter()
            timer.append(now)
            return 28-int(now-timer[0])
        with patch.object(supply,"read_seconds",countdown):
            live.io_supply_encode()
            assert live.command==dict(name="card",slot=2) and live.offer["id"]==EXPECTED[2] and not ctl.taps
            live.io_supply_submit("Supply.Submit")
        assert len(ctl.taps)==2 and len(timer)==3 and live.state.dirty_areas==["temp"]
        for op in (lambda:live.io_supply_submit("Supply.Submit"),live.io_supply_encode):
            try:
                op()
            except RuntimeError:
                continue
            raise AssertionError("Accepted duplicate input")
        assert len(ctl.taps)==2
        live.facts["previous"]="Draft.Next"
        live.io_draft_phase("Draft.MultiPhase")
        assert live._draft_binding is None and live._desktop_draft
        scan=scan_fixture(live)
        scene=dict(config=dict(modeId=mode),match=dict(stageId=live.state.stage_id,round=11),
                   self=dict(funds=11,shop={},deployCap=len(scan["board"]),deployCount=len(scan["board"])))
        live._desktop_first_prep=(live.state.game,mode,11,75)
        frame=NS(scene=lambda:"preparation",text=lambda *a,**kw:"74",
                 rows=lambda *a,**kw:[NS(text="终极模拟",score=.99)])
        with patch.object(live.reader,"read",return_value=scene), patch.object(
                native.Live,"read_observation",side_effect=lambda **kw: live.reader.read(frame)):
            live.io_read("Screen.ReadPreparation")
        live.io_ledger()
        live.io_read_plan()
        with patch("harness.screen.holdings.scan_holdings",return_value=scan):
            live.io_holdings()
        assert live._supply_pending is None and live.track.temp[3].id==EXPECTED[2]
        assert [r["decision"] for r in live.logs]==["supply draft","supply handoff"]
        assert not supply_errors(live.logs,"pc",mode)
        fake=[dict(round=10,decision="starting battle",t=start-1),*live.logs,
              dict(round=11,decision="starting battle",t=time()+1)]
        nodes, errors=[],set()
        native_events(logdir,os.getpid(),datetime.now().astimezone().tzinfo,"pc",errors,supply=nodes)
        assert not errors and valid_supply(fake,nodes,"pc",mode),(errors,len(nodes),logdir)
        assert not valid_supply(fake,[],"pc",mode)
        changed=deepcopy(fake)
        changed[2]["result"]["observedRack"][3]=EXPECTED[1]
        assert not valid_supply(changed,nodes,"pc",mode)
        result=live.logs[0]["result"]
        checks=result["supplyTiming"]["checks"]
        summary=dict(offline=True,verifiedLive=False,deviceInputs=0,actualFrames=1,**startup,
                     simulated=["confirmation","clock ticks","preparation","rack scan","battle markers"],
                     modelSlot=live.command["slot"],id=live.offer["id"],round=live.state.round,
                     virtualInputs=len(ctl.taps),duplicateInputs=0,receiptVerified=True,nativeNodes=len(nodes),
                     observedMs=[r["observedMs"] for r in checks],
                     checkedMs=[r["checkedMs"] for r in checks],remainingMs=[r["leftMs"] for r in checks])
        label="source" if APP==ROOT else "bundle"
        if cold:
            label="cold-"+label
        (output/(label+".json")).write_text(json.dumps(summary,indent=2)+"\n",encoding="utf8")
        print(json.dumps(summary))
    finally:
        sc.close()
        sc.p.wait(timeout=8)


if __name__=="__main__":
    if sys.argv[1:]==["--replay"]:
        replay()
    elif sys.argv[1:]==["--cold-replay"]:
        replay(cold=True)
    else:
        unittest.main()
