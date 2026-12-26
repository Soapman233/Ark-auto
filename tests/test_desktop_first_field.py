"""R3 joint first-deployment policy. Recorded states only, no input adapter."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
ARCHIVE = ROOT/"runs/desktop/joint034-live-01-b/live/alpha-ark/game01/decisions.jsonl"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_first_field as field
from desktop_candidates import DesktopSidecar, Sidecar, SidecarError
from desktop_worker import DesktopLive, JointClock


def fixture():
    hand = [None]*9 + [dict(uid=2, kind="chess", id="A")]
    own = dict(bandId="amiya", deployField="normal", deployCount=0, deployCap=8,
               board=[], deployTiles={"9,3":"melee"}, hand=hand, canReady=True, funds=4,
               shop=dict(rewardPhase=False, slots=[dict(id="B", price=2, sold=False)]))
    view = dict(config=dict(modeId=field.STANDARD), match=dict(round=3, stageId="m01"), self=own)
    state = NS(mode_id=field.STANDARD, stage_id="m01", band_id="amiya", round=3,
               prep_round=3, holdings_round=3, clock_round=3, dirty_areas=[], pending_action=None,
               end_round=None, shop_level_uncertain=False, reconnecting=False)
    live = NS(sc=object.__new__(DesktopSidecar), state=state, clock=JointClock(), a=NS(multi=True),
              req=dict(mode="joint"), facts=dict(screen="preparation"), _shop_open=True,
              track=NS(hand=hand, deployed_chess_count=lambda:0), observed=deepcopy(view),
              prep_deadline=lambda:17)
    dst = dict(area="board", row=9, col=3)
    result = dict(ok=True, count=3, probability=.3, action=dict(kind="field", uid=2, to=dst),
                  openingGuard=dict(leftMs=17000, fieldCount=1, original=dict(kind="buy", idx=0),
                                    originalIndex=1, selectedIndex=0, originalProbability=.5))
    row = dict(state=view, alphaArk=result, decision="prep", timeLeftSec=16.97, round=3,
               commandId="abc", command=dict(name="move", uid=2, to=dst, dir="RIGHT"), actionId=200)
    return live, view, row


def opening_fixture(mode, pc):
    live, view, row = fixture()
    device = "pc" if pc else "adb"
    live.state.mode_id = mode
    live.clock, live.guard, live.gd = JointClock(pc=pc), NS(pc=pc), NS(mode_id=mode)
    live.req.update(modeId=mode, device=device, stageId="m01", commander="amiya")
    live.observed["config"]["modeId"] = view["config"]["modeId"] = mode
    row["alphaArk"]["openingGuard"].update(modeId=mode, device=device, budgetMs=29300 if pc else 28600)
    return live, view, row


class OpeningTests(unittest.TestCase):
    def setUp(self):
        self.live, self.view, self.row = fixture()
        now = patch.object(field, "perf_counter", return_value=0.)
        now.start()
        self.addCleanup(now.stop)

    def test_joint_modes_are_bound_to_device_observation_and_receipt(self):
        modes = ("mode_multi_funny","mode_multi_normal","mode_multi_hard","mode_multi_abyss")
        self.assertEqual(tuple(field.JOINT_MODES), modes)
        for mode in modes:
            for pc in (False,True):
                with self.subTest(mode=mode, pc=pc):
                    live, view, row = opening_fixture(mode,pc)
                    with field.decision(live):
                        self.assertEqual(field.remaining_ms(live.sc,view),17000)
                        plan = field.budget(view)
                        self.assertEqual(plan["modeId"],mode)
                        self.assertTrue(field.valid_result(view,row["alphaArk"],17000,plan))
                        self.assertTrue(field.valid_record(row))
                        for key,value in (("device","adb" if pc else "pc"),("modeId",next(k for k in modes if k!=mode))):
                            with patch.dict(row["alphaArk"]["openingGuard"],{key:value}):
                                self.assertFalse(field.valid_result(view,row["alphaArk"],17000,plan))
                                self.assertFalse(field.valid_record(row))
                        with patch.dict(view["config"],modeId=next(k for k in modes if k!=mode)):
                            with patch.object(Sidecar,"request") as send, self.assertRaisesRegex(RuntimeError,"不一致"):
                                live.sc.request("alphaArk",view,phase="econ")
                            send.assert_not_called()
                        with patch.object(live.guard,"pc",not pc), self.assertRaisesRegex(RuntimeError,"不一致"):
                            field.remaining_ms(live.sc,view)
                    del row["alphaArk"]["openingGuard"]["modeId"]
                    self.assertEqual(field.valid_record(row),mode==field.STANDARD)
                    self.assertFalse(field.valid_result(view,row["alphaArk"],17000,plan))

    def test_new_modes_need_an_attached_session_and_a_verified_timer(self):
        for mode in field.JOINT_MODES[1:]:
            for change in (lambda l:l.req.update(start="jointBriefing"), lambda l:l.req.pop("modeId"),
                           lambda l:l.req.update(modeId=field.STANDARD),lambda l:l.req.update(stageId="other"),
                           lambda l:l.req.pop("device"),lambda l:setattr(l.guard,"pc",None),
                           lambda l:l.observed["config"].update(modeId=field.STANDARD),
                           lambda l:setattr(l.gd,"mode_id",field.STANDARD),
                           lambda l:l.observed["self"].update(deployCount=False)):
                live, view, _ = opening_fixture(mode,False)
                change(live)
                with field.decision(live):
                    self.assertIsNone(field.remaining_ms(live.sc,view))
        for mode in ("mode_multi_other","mode_training_2","mode_single_17","",None):
            live, view, row = opening_fixture(mode,False)
            with field.decision(live):
                self.assertIsNone(field.remaining_ms(live.sc,view))
            self.assertFalse(field.valid_record(row))
        for mode in field.JOINT_MODES:
            live, view, _ = opening_fixture(mode,False)
            live._uncertain_attach_round = 3
            with self.assertRaisesRegex(RuntimeError,"倒计时未确认"),field.decision(live):
                self.fail("unverified timer")

    def test_incomplete_archives_do_not_enable_first_field(self):
        for name in ("pending_action", "end_round", "holdings_round", "dirty_areas", "shop_level_uncertain"):
            live, view, _ = fixture()
            delattr(live.state, name)
            with field.decision(live):
                self.assertIsNone(field.remaining_ms(live.sc, view))

    def test_window_boundaries_owner_and_cleanup(self):
        live = self.live
        for left, expected in ((17,17000), (24.1,24100), (28.6,28600), (28.601,None), (5.001,5001),
                               (float("nan"),None), (None,None)):
            live.prep_deadline = lambda:left
            with field.decision(live):
                self.assertEqual(field.remaining_ms(live.sc, self.view), expected)
                self.assertIsNone(field.remaining_ms(object(), self.view))
        live.prep_deadline = lambda:5
        with self.assertRaisesRegex(RuntimeError, "剩余时间"):
            with field.decision(live):
                field.remaining_ms(live.sc, self.view)
        self.assertIsNone(field.remaining_ms(live.sc, self.view))

    def test_adaptive_costs_are_local_to_the_action_and_do_not_advance_the_clock(self):
        for pc in (True,False):
            live, view, row = opening_fixture("mode_multi_hard",pc)
            view["self"]["shop"].update(refreshPrice=1,freeRefreshes=0,frozen=False)
            live.clock.reserve(dict(name="refresh"),27.,rnd=3,boss=False)
            live.prep_deadline=lambda:19
            with field.decision(live):
                plan=field.budget(view)
                self.assertEqual(set(plan["timings"]),{"refresh"})
                self.assertEqual(plan["timings"]["refresh"]["actionSamplesMs"],[8000])
                self.assertEqual(live.clock._pending,(3,"refresh",27.))
                self.assertFalse(live.clock._samples)
                target=25200 if pc else 24500
                self.assertFalse(field.valid_result(view,dict(action=dict(kind="refresh")),target,plan))
                self.assertTrue(field.valid_result(view,dict(action=dict(kind="refresh")),target+1,plan))
                self.assertEqual(field._limit(dict(kind="buy",idx=0),plan),29300 if pc else 28600)
            live.clock.clear_pending()
            live.clock._samples["move"].append(8.1)
            with field.decision(live):
                self.assertEqual(field.budget(view)["timings"]["refresh"]["moveMs"],8100)

    def test_closed_shop_dirty_or_already_deployed_does_not_open_window(self):
        for change in (lambda x:setattr(x, "_shop_open", False), lambda x:setattr(x.a, "multi", False),
                       lambda x:x.req.update(mode="solo"), lambda x:x.req.update(commander="other"),
                       lambda x:x.req.update(device="pc"), lambda x:setattr(x, "guard", NS(pc=True)),
                       lambda x:x.facts.update(ending=True), lambda x:x.facts.update(rewardVisible=True),
                       lambda x:setattr(x.state, "dirty_areas", ["board"]),
                       lambda x:setattr(x.state, "clock_round", 2),
                       lambda x:setattr(x.state, "holdings_round", 2),
                       lambda x:setattr(x.state, "pending_action", "move"),
                       lambda x:setattr(x.track, "hand", [None]*10),
                       lambda x:setattr(x.track, "deployed_chess_count", lambda:1),
                       lambda x:x.observed["self"].update(deployCount=1)):
            live, view, _ = fixture()
            change(live)
            with field.decision(live):
                self.assertIsNone(field.remaining_ms(live.sc, view))

    def test_different_round_stage_or_commander_aborts_before_call(self):
        for area, key, value in (("match","round",2), ("match","stageId","m02"), ("self","bandId","other")):
            view = deepcopy(self.view)
            view[area][key] = value
            with field.decision(self.live), patch.object(Sidecar, "request") as send:
                with self.assertRaisesRegex(RuntimeError, "不一致"):
                    self.live.sc.request("alphaArk", view, phase="econ")
                send.assert_not_called()

    def test_missing_candidate_or_forged_clock_cannot_authorize_purchase(self):
        raw = dict(ok=True, action=dict(kind="buy",idx=0))
        with patch.object(Sidecar,"request",return_value=raw) as send:
            with field.decision(self.live), self.assertRaises(SidecarError):
                self.live.sc.request("alphaArk",self.view,phase="econ",jointOpeningMs=4)
            self.assertEqual(send.call_args.kwargs["jointOpeningMs"],17000)
            self.assertIs(self.live.sc.request("alphaArk",self.view,phase="econ",jointOpeningMs=17000,
                                              jointOpeningBudget={"device":"pc"}),raw)
            self.assertNotIn("jointOpeningMs",send.call_args.kwargs)
            self.assertNotIn("jointOpeningBudget",send.call_args.kwargs)
        self.assertTrue(field.valid_result(self.view, dict(action=dict(kind="refresh")), 17000))

    def test_device_budget_requires_paid_refresh_and_ordinary_equipment(self):
        own = self.view["self"]
        own["shop"].update(refreshPrice=1, freeRefreshes=None, frozen=False)
        own["temp"] = [dict(kind="item", id="chess_item_3_12_e_a", uid=3)] + [None]*4
        for pc, device, expected in ((False, "adb", (28600,21000,22300)), (True, "pc", (29300,21700,23000))):
            self.live.clock = JointClock(pc=pc)
            self.live.req["device"] = device
            with field.decision(self.live):
                plan = field.budget(self.view)
                self.assertEqual(plan["device"], device)
                self.assertEqual(plan["itemUids"], [3])
                for act, t in zip((dict(kind="buy",idx=0), dict(kind="refresh"),dict(kind="equip",item=3,target=2)), expected):
                    self.assertEqual(plan["limits"][act["kind"]], t)
                    self.assertFalse(field.valid_result(self.view,dict(action=act),t,plan))
                    self.assertTrue(field.valid_result(self.view,dict(action=act),t+1,plan))
                    r = deepcopy(self.row)
                    r.update(state=deepcopy(self.view),timeLeftSec=t/1000-.02)
                    r["alphaArk"]["openingGuard"].update(original=act,leftMs=t,budgetMs=t,device=device)
                    self.assertTrue(field.valid_record(r))
                    for change in (dict(device="other"),dict(budgetMs=t+1),dict(leftMs=t+1)):
                        bad = deepcopy(r)
                        bad["alphaArk"]["openingGuard"].update(change)
                        self.assertFalse(field.valid_record(bad))
        with field.decision(self.live):
            for key, val in (("frozen", True), ("refreshPrice",0), ("refreshPrice", True),
                             ("freeRefreshes", 1), ("refreshPrice", 5)):
                with patch.dict(own["shop"], {key:val}):
                    self.assertNotIn("refresh",field.budget(self.view)["limits"])
            for item in ("chess_item_5_06_e_a","chess_item_2_06_e_a","chess_item_4_01_e_a",None):
                with patch.dict(own["temp"][0], id=item):
                    self.assertEqual(field.budget(self.view)["itemUids"],[])
            for change in ({"uid":2},{"kind":"chess"}):
                with patch.dict(own["temp"][0], change):
                    self.assertEqual(field.budget(self.view)["itemUids"],[])
            self.assertTrue(field.valid_result(self.view,dict(action={"kind":"level"}),17000,
                                               field.budget(self.view)))
            for flags in ({"rewardOffer":{"pending":True}},{"rewardPhase":True},{"rewardPending":True}):
                with patch.dict(own["shop"],flags):
                    self.assertIsNone(field.remaining_ms(self.live.sc,self.view))

    def test_legacy_proof_cannot_extend_the_historical_purchase_window(self):
        r = deepcopy(self.row)
        r["alphaArk"]["openingGuard"].update(original={"kind":"refresh"})
        self.assertFalse(field.valid_record(r))
        r["alphaArk"]["openingGuard"].update(original={"kind":"buy","idx":0},leftMs=24101)
        self.assertFalse(field.valid_record(r))
        # A new live call must never accept legacy proof, even for purchases.
        with field.decision(self.live):
            self.assertFalse(field.valid_result(self.view,self.row["alphaArk"],17000,field.budget(self.view)))

    def test_record_needs_real_hand_destination_purchase_and_probabilities(self):
        self.assertTrue(field.valid_record(self.row))
        for change in (lambda r:r.update(commandId=None), lambda r:r.update(timeLeftSec=19),
                       lambda r:r.update(round=2), lambda r:r.update(actionId=1),
                       lambda r:r.update(decisionSource="style"), lambda r:r["command"].update(uid=5),
                       lambda r:r["alphaArk"]["action"].update(uid=8),
                       lambda r:r["alphaArk"]["action"]["to"].update(row=-1),
                       lambda r:r["alphaArk"].update(probability=float("nan")),
                       lambda r:r["alphaArk"]["openingGuard"].update(fieldCount=0),
                       lambda r:r["alphaArk"]["openingGuard"].update(selectedIndex=1),
                       lambda r:r["alphaArk"]["openingGuard"].update(originalProbability=.05),
                       lambda r:r["alphaArk"]["openingGuard"].update(leftMs=25000),
                       lambda r:r["state"]["self"]["shop"]["slots"][0].update(sold=True),
                       lambda r:r["state"]["self"].update(deployCount=1),
                       lambda r:r["state"]["self"].update(board=[{"uid":1}]),
                       lambda r:r["state"]["self"].update(funds=0)):
            damaged = deepcopy(self.row)
            change(damaged)
            self.assertFalse(field.valid_record(damaged))


def replay():
    sys.argv = sys.argv[:1]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness.live import Live
    from harness.catalog import load, NEWSIM_VERSION
    from harness.config import settings
    from harness.core.checkpoint import GameState
    from harness.core.track import Track
    from harness.decision import checkpoint_backend

    rows = [json.loads(s) for s in ARCHIVE.read_text(encoding="utf-8").splitlines()]
    original = rows[6]
    assert original["round"] == 3 and original["alphaArk"]["action"] == dict(kind="buy",idx=2)
    assert original["state"]["self"]["deployCount"] == 0
    assert rows[12]["command"] == dict(name="move",uid=2,to=dict(area="board",row=9,col=3),dir="RIGHT")
    catalog = load()
    model = KIT/"models/alpha-ark/econ-v0.3.0"
    backend = checkpoint_backend(model)
    styles = json.loads((APP/"client/data/styles.json").read_text(encoding="utf8"))
    style = next(v for v in styles if v["id"]=="leithanien")

    class Worker(DesktopLive, Live):
        def __init__(self, view, seconds, sc):
            # No Live constructor, controller, tasker, command executor or persistent checkpoint.
            mode = view["config"]["modeId"]
            gd = catalog.for_mode(mode)
            self.state = GameState(game=7, round=3, prep_round=3, clock_round=3, holdings_round=3,
                                   stage_id=view["match"]["stageId"], band_id=view["self"]["bandId"],
                                   mode_id=mode)
            self.a, self.req = NS(multi=True), dict(mode="joint",modeId=mode,device="adb",
                                                    commander=self.state.band_id,stageId=self.state.stage_id)
            self.observed, self._shop_open = deepcopy(view), True
            self.style, self.gd, self.clock = style, gd, JointClock()
            self.track = Track(gd, legacy_equip_snapshot=False)
            self.track.calibrate(view)
            self.state.start_uids = sorted(self._uids())
            self.backend, self.sc = checkpoint_backend(model), sc
            self.guard, self.events, self.save, self.choice_source = NS(pc=False,check=Mock()), Mock(), Mock(), None
            self.facts = dict(multi=True, screen="preparation")
            self.state._deadline = perf_counter() + seconds

        def preparation_view(self, **kwargs):
            return deepcopy(self.observed)

    out, matrix, refusals, adaptive = {}, [], [], []
    sc = DesktopSidecar(str(settings("paths").newsim_engine), version=NEWSIM_VERSION, **backend.engine_options)
    try:
        sc.request("capabilities", {})
        for name, seconds in (("ample",34), ("short",17), ("restored",34)):
            live = Worker(original["state"], seconds, sc)
            before = sc.seq
            live.io_decide()
            assert sc.seq == before + 1 and live.model_state == original["state"]
            assert field.remaining_ms(sc, live.model_state) is None
            row = live.row
            data, historic = row["alphaArk"], original["alphaArk"]
            assert data["count"] == historic["count"] and data["value"] == historic["value"]
            assert live.backend.counts["sells"] == live.backend.counts["refreshes"] == 0
            assert not live.backend.benched and live.state.actions == 0
            if name == "short":
                g = data["openingGuard"]
                assert 16000 < g["leftMs"] <= 17000 and g["fieldCount"] == 2
                assert g["original"] == historic["action"] and g["originalProbability"] == historic["probability"]
                assert live.command == rows[12]["command"] and live.facts["command"] == "move"
                assert live._move_request["uid"] == 2 and live.facts["moveVisits"] == 0
                assert live.backend.counts["buys"] == 0 and live.backend.fielded == {2}
                assert field.valid_record(row)
            else:
                assert "openingGuard" not in data and data["action"] == historic["action"]
                assert data["probability"] == historic["probability"] and not live.backend.fielded
                assert live.backend.counts["buys"] == 1 and live.command == original["command"]
                assert not field.valid_record(row)
            out[name] = dict(seconds=seconds, alphaArk=data, command=live.command, counts=live.backend.counts,
                             fielded=sorted(live.backend.fielded), reserveSec=row["reserveSec"],
                             timeLeftSec=row["timeLeftSec"], validRecord=bool(field.valid_record(row)))
        # Each proposal is inferred from the original observation and original
        # action history. Decisions made on a shorter clock do not feed into the
        # next recorded state. Keep the same model and process across profiles.
        history = []
        for line, action, field_uid in ((7,"buy",2),(9,"refresh",2),(11,"buy",2),(12,"equip",5),(13,"field",2)):
            sample = rows[line-1]
            historic = sample["alphaArk"]
            assert historic["action"]["kind"] == action
            for device in ("adb","pc"):
                extra = .7 if device == "pc" else 0
                limit = dict(buy=28.6, refresh=21., equip=22.3, field=16.5)[action] + extra
                for suff,seconds in (("recorded", sample["timeLeftSec"]), ("tight",limit-.2), ("ample",limit+.3)):
                    live = Worker(sample["state"],seconds,sc)
                    live.clock, live.guard = JointClock(pc=device=="pc"), NS(pc=device=="pc", check=Mock())
                    live.req["device"] = device
                    live.state.actions = len(history)
                    live.backend.turn = (live.state.game,3)
                    counts = dict(buys=history.count("buy"), sells=0, refreshes=history.count("refresh"))
                    live.backend.counts = dict(counts)
                    live.backend.fielded, live.backend.benched = set(),set()
                    before = sc.seq
                    live.io_decide()
                    data = live.row["alphaArk"]
                    assert sc.seq == before+1 and live.model_state == sample["state"]
                    assert live.state.actions == len(history) and not live.backend.benched
                    assert data["count"] == historic["count"] and data["value"] == historic["value"], (line,data,historic)
                    changed = suff=="tight" and action!="field"
                    if changed:
                        proof = data["openingGuard"]
                        assert field.valid_record(live.row) and proof["original"] == historic["action"]
                        assert proof["device"] == device and proof["budgetMs"] == round(limit*1000)
                        assert proof["originalProbability"] == historic["probability"]
                        assert data["action"]["uid"] == field_uid and live._move_request["uid"] == field_uid
                        assert live.backend.fielded == {field_uid} and live.facts["moveVisits"] == 0
                    else:
                        assert "openingGuard" not in data and data["action"] == historic["action"]
                        assert data["probability"] == historic["probability"]
                        if action in ("buy","refresh"):
                            counts[{"buy":"buys","refresh":"refreshes"}[action]] += 1
                        assert live.backend.fielded == ({field_uid} if action=="field" else set())
                    assert live.backend.counts == counts
                    out[f"L{line}-{device}-{suff}"] = dict(seconds=seconds,alphaArk=data,command=live.command,
                        counts=live.backend.counts,fielded=sorted(live.backend.fielded),reserveSec=live.row["reserveSec"],
                        timeLeftSec=live.row["timeLeftSec"],validRecord=bool(field.valid_record(live.row)))
            history.append(action)
        # The archived frame is standard only. Replay a controlled projection of
        # its inventory into the other rulesets, never label these as game logs.
        for mode in field.JOINT_MODES:
            game = catalog.for_mode(mode)
            view = deepcopy(original["state"])
            if mode != field.STANDARD:
                view["config"].update(modeId=mode,difficulty=game.mode["difficulty"],bossRound=game.boss_round,
                                      hiddenRound=game.hidden_round,lastRound=game.mode["lastRound"])
            def worker(seconds):
                live = Worker(view,seconds,sc)
                live.guard.pc = device == "pc"
                live.clock = JointClock(pc=live.guard.pc)
                live.req["device"] = device
                return live
            for device in ("adb","pc"):
                baseline = worker(55)
                before = sc.seq
                baseline.io_decide()
                base = baseline.row["alphaArk"]
                assert sc.seq == before+1 and "openingGuard" not in base and base["action"]["kind"]=="buy"
                live = worker(17)
                live.io_decide()
                data = live.row["alphaArk"]
                proof = data["openingGuard"]
                assert sc.seq == before+2 and field.valid_record(live.row)
                assert proof["device"] == device and proof["modeId"] == mode
                assert proof["original"] == base["action"] and proof["originalProbability"] == base["probability"]
                assert data["count"] == base["count"] and data["value"] == base["value"]
                assert live.command["name"] == "move" and live.command["uid"] == data["action"]["uid"]
                assert live.backend.fielded == {live.command["uid"]} and live.backend.counts["buys"] == 0
                matrix.append(dict(mode=mode,device=device,projectedMode=mode!=field.STANDARD,
                                   baseline=base,selected=data,command=live.command,validRecord=True))
                for event,line,short,kind in (("merge",7,34,"buy"),("slowPrior",9,23,"refresh")):
                    tested=deepcopy(rows[line-1]["state"])
                    tested["config"].update(view["config"])
                    if event=="merge":
                        cid=tested["self"]["shop"]["slots"][2]["id"]
                        assert game.merge_count(cid)==3
                        for card in tested["self"]["hand"]:
                            if card:
                                card.update(id=cid)
                    history=[r["command"]["name"] for r in rows[:line-1] if r["decision"]=="prep"]
                    pair=[]
                    for seconds in (55,short):
                        simulated=Worker(tested,seconds,sc)
                        simulated.guard.pc = device=="pc"
                        simulated.clock=JointClock(pc=simulated.guard.pc)
                        simulated.req["device"]=device
                        simulated.state.actions=len(history)
                        simulated.backend.turn=(simulated.state.game,3)
                        simulated.backend.counts=dict(buys=history.count("buy"),sells=0,refreshes=history.count("refresh"))
                        simulated.backend.fielded,simulated.backend.benched=set(),set()
                        if event=="slowPrior":
                            simulated.clock.reserve(dict(name="refresh"),64.,rnd=3,boss=False)
                            simulated.clock.reserve(dict(name="ready"),56.,rnd=3,boss=False)
                        before=sc.seq
                        simulated.io_decide()
                        assert sc.seq==before+1
                        pair.append(simulated.row["alphaArk"])
                    reference,adapted=pair
                    assert reference["action"]["kind"]==kind and "openingGuard" not in reference, (mode,event,reference)
                    proof=adapted["openingGuard"]
                    assert field.valid_record(simulated.row) and proof["original"]==reference["action"]
                    assert proof["modeId"]==mode and proof["device"]==device
                    assert proof["budgetMs"]==(39000 if event=="merge" else 20000)+field.MOVE_MS[device]
                    assert proof["timing"]["category"]==("buy+merge" if event=="merge" else "refresh")
                    assert adapted["action"]["kind"]=="field" and simulated.command["name"]=="move"
                    for key,value in (("category","other"),("reserveMs",16000),("moveMs",8),("actionSamplesMs",[35000])):
                        with patch.dict(proof["timing"],{key:value}):
                            assert not field.valid_record(simulated.row)
                    adaptive.append(dict(mode=mode,device=device,event=event,archiveLine=line,simulatedSeconds=short,
                                         baseline=reference,selected=adapted,validRecord=True))
                for problem in ("unverified","expired","noLegalTile"):
                    bad = worker(4 if problem=="expired" else 17)
                    if problem=="unverified":
                        bad._uncertain_attach_round=3
                    if problem=="noLegalTile":
                        bad.observed["self"]["deployTiles"]={"0,0":"melee"}
                    before=sc.seq
                    try:
                        bad.io_decide()
                    except (RuntimeError,SidecarError) as ex:
                        reason=dict(unverified="倒计时未确认",expired="剩余时间",noLegalTile="No legal first deployment")
                        assert reason[problem] in str(ex), (mode,device,problem,str(ex))
                        assert sc.seq-before == int(problem=="noLegalTile")
                        refusals.append(dict(mode=mode,device=device,problem=problem,error=str(ex),calls=sc.seq-before))
                    else:
                        raise AssertionError((mode,device,problem,"accepted"))
        # Remove every legal destination while retaining a nonempty calibration map.
        broken = deepcopy(original["state"])
        broken["self"]["deployTiles"] = {"0,0":"melee"}
        live = Worker(broken, 17, sc)
        try:
            live.io_decide()
        except SidecarError as exc:
            assert "No legal first deployment" in str(exc)
            assert live.backend.counts["buys"] == 0 and not live.backend.fielded
            out["noLegalTile"] = dict(error=str(exc), counts=live.backend.counts)
        else:
            raise AssertionError("Purchase accepted after all legal deployment tiles were removed")
    finally:
        sc.close()
        sc.p.wait(timeout=5)
        sc.p.stdin.close()
        sc.p.stdout.close()
    report = dict(offline=True, deviceInputs=0, realLiveTest=False, realInference=True, simulatedTimers=True,
                  source=ARCHIVE.relative_to(ROOT).as_posix(), line=7, historicalFirstFieldLine=13,
                  archiveSha256=sha256(ARCHIVE.read_bytes()).hexdigest(),
                  modelSha256=sha256(model.read_bytes()).hexdigest(), cases=out, modeMatrix=matrix, refused=refusals,
                  adaptive=adaptive,
                  inputNote="Standard MuMu archive only. Other modes and PC are projections. No device or clock was read.")
    directory = Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment054/opening"))/"first-field"
    directory.mkdir(parents=True,exist_ok=True)
    dest = directory/("source.json" if APP == ROOT else "bundle.json")
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    print(dest, json.dumps(out,ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--policy"]:
        replay()
    else:
        unittest.main()
