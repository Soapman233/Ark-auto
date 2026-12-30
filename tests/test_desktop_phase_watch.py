"""Outer Live.Step through a blank R4 HUD. Only archived frames, no game input."""
from pathlib import Path
import json
import os
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_phase_watch as watch

MODE = "mode_multi_funny"


def request():
    return dict(device="adb", token="127.0.0.1:16384", mode="joint", modeId=MODE)


def waiting(rnd):
    return dict(screen="readyWaiting", round=rnd, canReady=False)


def prep(seconds=73, rnd=4):
    return dict(screen="preparation", round=rnd, canReady=True, prepSeconds=seconds)


def owner():
    state = NS(game=7, mode_id=MODE, stage_id="act3autochess_m01", round=3, clock_round=None,
               pending_action=None, reconnecting=False, end_round=None, _deadline=None, check_prep_time=Mock())

    def timer(rnd, started, seconds):
        state.clock_round = rnd
        state._deadline = min(state._deadline or float("inf"), started + seconds)

    return NS(req=request(), facts=dict(screen="readyWaiting", start="current", multi=True),
              _ready_attempt=(7,3), _desktop_verified_ready=(7,MODE,3),
              state=state, a=NS(multi=True), guard=NS(pc=False, check=Mock()), clock=object(),
              gd=NS(mode={"rounds":{"4":{"prepTime":95}}}), start_prep_timer=Mock(side_effect=timer),
              _snapshot_at=perf_counter(), _observation=waiting(4))


class PhaseWatch(unittest.TestCase):
    def test_direct_battle_cannot_advance_or_skip_an_unconfirmed_round(self):
        live = owner()
        live.facts["screen"] = "battle"
        live._observation = dict(screen="battle", round=3, canReady=False)
        watch.before_phase(live)
        for rnd in (None, True, 1, 4, 7, 3.0):
            with self.subTest(rnd=rnd), self.assertRaises(RuntimeError):
                live._observation.update(round=rnd)
                watch.before_phase(live)
            self.assertEqual(live.state.round,3)
        live._observation.update(round=3)
        live.state.pending_mimic_recruit = {"round":3}
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)
        live.state.pending_mimic_recruit = None
        live._desktop_verified_ready = None
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)

    def test_unknown_map_does_not_bypass_phase_check(self):
        for stage in (None, "", "act3autochess_m02"):
            live = owner()
            live.state.stage_id = stage
            live.facts["screen"] = "battle"
            live._observation = dict(screen="battle",round=7,canReady=False)
            with self.subTest(stage=stage), self.assertRaisesRegex(RuntimeError,"地图"):
                watch.before_phase(live)
            self.assertEqual(live.state.round,3)

    def test_break_drops_credit_without_resetting_the_attempt(self):
        for decision in sorted(watch.BREAKS):
            live = owner()
            origin = watch.segment(live)
            watch.interrupt(live,dict(decision=decision))
            self.assertIsNone(live._scan_check)
            self.assertFalse(live.facts["readyBeforeScan"])
            self.assertNotEqual(watch.segment(live),origin)
            self.assertEqual(live._ready_attempt,(7,3))
            for rnd in (3,4):
                live._observation = waiting(rnd)
                with self.subTest(decision=decision,rnd=rnd), self.assertRaises(RuntimeError):
                    watch.verify_waiting(live)
        live = owner()
        watch.interrupt(live,dict(decision="reconnect",round=3,result=dict(after=dict(screen="battle",round=3))))
        live.facts["screen"] = "battle"
        live._observation = dict(screen="battle",round=3,canReady=False)
        watch.before_phase(live)
        self.assertIsNone(live._desktop_verified_ready)
        live.facts["screen"] = "readyWaiting"
        live._observation = waiting(3)
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)

    def test_leader_and_original_settlement_are_still_observable(self):
        live = owner()
        live.state.round = live.gd.boss_round = 14
        live._ready_attempt = (7,14)
        live._desktop_verified_ready = (7,MODE,14)
        live.facts["screen"] = "battle"
        live._observation = dict(screen="battle",round=None,leaderBattle=True,canReady=False)
        watch.before_phase(live)
        live._desktop_verified_ready = None
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)
        live.facts["screen"] = "settlement"
        live._observation = dict(screen="settlement")
        watch.before_phase(live)

    def test_outside_scope(self):
        for change in (lambda o:o.req.update(device="pc"), lambda o:o.req.update(mode="solo"),
                       lambda o:o.req.update(token="other"), lambda o:o.facts.update(start="attach"),
                       lambda o:o.facts.update(screen="battle"), lambda o:setattr(o.guard,"pc",True),
                       lambda o:setattr(o.state,"mode_id","mode_multi_abyss")):
            live = owner()
            change(live)
            with patch.object(watch, "_fresh") as fresh:
                watch.verify_waiting(live)
                fresh.assert_not_called()
            live.start_prep_timer.assert_not_called()

    def test_two_huds_keep_earliest_bound(self):
        for frames in ([prep(), prep(72)], [None, prep(), prep(72)]):
            live = owner()
            live.state.clock_round, live.state._deadline = 4, live._snapshot_at + 35
            with patch.object(watch, "_fresh", side_effect=frames) as fresh:
                watch.verify_waiting(live)
                self.assertEqual(fresh.call_count, len(frames))
            self.assertEqual(live.state.round, 3)
            self.assertEqual(live.state._deadline, live._snapshot_at + 35)
            self.assertEqual(live._desktop_first_prep, (7, MODE, 4, 72))
            self.assertEqual(live._observation, prep(72))

    def test_bad_observations_never_advance(self):
        for frames in ([None,None], [prep(),None], [prep(),prep(74)], [prep(96)], [prep(3)],
                       [prep(None)], [prep(True)], [prep(rnd=5)], [waiting(4)],
                       [dict(prep(),canReady=False)], [dict(waiting(4),screen="battle")]):
            live = owner()
            with patch.object(watch, "_fresh", side_effect=frames), self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            self.assertEqual(live._observation, waiting(4))
            live.start_prep_timer.assert_not_called()

    def test_current_round_requires_its_own_receipt_and_fresh_signal(self):
        for verified in (None, (7, MODE, 2), (7, MODE, 3)):
            live = owner()
            live._observation = waiting(3)
            live._ready_attempt, live._desktop_verified_ready = (7,3), verified
            with patch.object(watch, "_fresh", return_value=waiting(3)):
                if verified == (7, MODE, 3):
                    watch.verify_waiting(live)
                else:
                    with self.assertRaises(RuntimeError):
                        watch.verify_waiting(live)
            with patch.object(watch, "_fresh", return_value=prep(rnd=3)), self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            live.start_prep_timer.assert_not_called()

    def test_block_pending_unverified_and_discontinuous(self):
        for change in (lambda o:setattr(o.state,"pending_action",{}), lambda o:setattr(o.state,"round",2),
                       lambda o:setattr(o,"_snapshot_at",o._snapshot_at-6),
                       lambda o:setattr(o,"_ready_attempt",(7,4)), lambda o:setattr(o,"_ready_attempt",None),
                       lambda o:setattr(o,"_desktop_verified_ready",None),
                       lambda o:setattr(o,"_desktop_verified_ready",(6,MODE,3)),
                       lambda o:setattr(o,"_desktop_after_battle",object()),
                       lambda o:setattr(o.state,"reconnecting",True)):
            live = owner()
            change(live)
            with patch.object(watch, "_fresh") as fresh, self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            fresh.assert_not_called()

    def test_stop_or_switched_match_between_reads(self):
        for stop in (True, False):
            live = owner()
            def read(*_):
                if stop:
                    live.guard.check.side_effect = RuntimeError("STOP")
                else:
                    live.state.game = 8
                return prep()
            with patch.object(watch, "_fresh", side_effect=read), self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            live.start_prep_timer.assert_not_called()


class SameFrameObstruction(unittest.TestCase):
    """Synthetic recognition records. Keep the real completeness and HUD checks."""

    def setUp(self):
        import desktop_shop_gate as gate
        self.gate = gate

        def leaf(name, text=None, kind="OCR"):
            best = dict(text=text, score=1.) if text else None
            matches = [best] if best else []
            return NS(name=name, algorithm=kind, reco_id=1, hit=bool(best), box=(1,2,3,4) if best else None,
                      filtered_results=matches, best_result=best,
                      raw_detail={"all": matches, "filtered": matches, "best": best})

        def branch(name, kind, hit, *items):
            raw = [dict(name=c.name, algorithm=c.algorithm, reco_id=c.reco_id,
                        box=list(c.box) if c.box else None) for c in items]
            return NS(name=name, algorithm=kind, reco_id=2, hit=hit, box=(1,2,3,4) if hit else None,
                      best_result=NS(sub_results=list(items)), raw_detail=raw)

        def node(kind="OCR", **kw):
            return {"recognition": {"type":kind, "param":kw}}

        self.leaf, self.branch = leaf, branch
        self.tail = [n for n in gate.PREFIX if n not in (watch._BOND, watch._DETAIL, watch._DIRECTION)]
        panel = ["Screen.OperatorDetails", "HandSale.Button", "Withdraw.Icon"]
        self.profile = {k:node() for k in self.tail + panel + [gate.E, gate.C]}
        self.profile[watch._BOND] = node("TemplateMatch")
        self.profile[watch._DETAIL] = node("Or", any_of=panel)
        self.profile[watch._DIRECTION] = node("And", all_of=["Rest.Text", watch._ICON])
        self.profile[watch._ICON] = node("TemplateMatch", template=["one","two"], threshold=[.72])
        self.profile[gate.O] = node("Or", any_of=[*gate.PREFIX,node("And", all_of=[gate.E,gate.C])])
        self.bond = leaf(watch._BOND, kind="TemplateMatch")
        self.detail = branch(watch._DETAIL, "Or", False, *map(leaf,panel))
        ready = branch("Or", "Or", True, leaf("Prep.ReadyText","准备就绪"))
        hud = branch("Screen.PrepHud", "And", True, leaf("Rest.Text","休息一下"), ready)
        self.scene = branch(watch._SCENE, "Or", True, self.bond, hud)
        self.icon = leaf(watch._ICON, kind="TemplateMatch")
        self.icon.all_results = [NS(score=s,box=[i,i,38,27]) for i,s in enumerate((.4,.5))]
        self.icon.raw_detail["all"] = [dict(vars(r)) for r in self.icon.all_results]
        self.witnesses = self.scene, self.bond, self.detail, self.icon
        self.result = branch(gate.O,"Or",False,*map(leaf,self.tail),branch("And","And",False,leaf(gate.E)))
        self.recognize = Mock(return_value=self.result)
        self.job = NS(job_id=31)
        self.resource = NS(hash="active")
        self.clone = NS(run_recognition=self.recognize, get_task_job=lambda:self.job, tasker=NS(resource=self.resource))
        self.ctx = NS(clone=Mock(return_value=self.clone), get_task_job=lambda:self.job, tasker=NS(resource=self.resource))
        self.memo = NS(matches=Mock(return_value=True))
        self.hook = NS(cache=Mock(return_value=self.memo))
        self.frame = NS(context=self.ctx, node=NS(_ladder_hook=self.hook), results={}, hit=Mock(return_value=True),
                        image=NS(shape=(720,1280,3), dtype=NS(name="uint8"), flags=NS(c_contiguous=True)))
        active = patch.object(gate,"active",return_value=self.profile)
        self.active = active.start()
        self.addCleanup(active.stop)

    def bind(self):
        self.binding = watch._bind_probe(self.frame,4)
        self.assertIsNotNone(self.binding)
        self.frame._ladder_vision = self.memo
        self.frame.results.update({item.name:item for item in self.witnesses})

    def read(self):
        return watch._probe_obstruction(self.frame,self.binding,self.witnesses)

    def test_complete_negative_uses_only_the_remaining_native_checks(self):
        self.bind()
        self.assertFalse(self.read())
        gate = self.gate
        tail = [*self.tail, dict(recognition="And", all_of=[gate.E,gate.C])]
        self.recognize.assert_called_once_with(gate.O,self.frame.image,{gate.O:dict(any_of=tail)})
        self.frame.hit.assert_not_called()
        self.assertNotIn(gate.O,self.frame.results)

    def test_any_positive_blocks_without_another_attempt(self):
        self.bind()
        self.result.hit = True
        self.frame.hit.return_value = False
        self.assertTrue(self.read())
        self.frame.hit.assert_not_called()

    def variant(self, *, blank):
        self.bind()
        gate = self.gate
        drag = self.leaf("Screen.Drag")
        hud = self.leaf("Screen.PrepHud") if blank else gate.children(self.scene)[1]
        self.scene = self.branch(watch._SCENE if blank else "recognition/Or/full",
                                 "Or", not blank, self.bond, drag, hud)
        self.frame.results[watch._SCENE] = self.scene
        if blank:
            self.frame.results.pop(watch._DETAIL)
            names = [watch._BOND, "Screen.Drag", "Screen.PrepHud"]
            self.frame.data = Mock(return_value={"recognition":{"param":{"any_of":names}}})
        self.witnesses = watch._witnesses(self.frame, self.binding, waiting(4) if blank else prep())
        self.assertIsNotNone(self.witnesses)
        keep = [name for name in gate.PREFIX if name != watch._DIRECTION and (blank or name != watch._DETAIL)]
        misses = {watch._BOND: self.bond, watch._DETAIL: self.detail}
        rest = [misses[name] if name in misses else self.leaf(name) for name in keep]
        tail = self.branch("And", "And", False, self.leaf(gate.E))
        self.result = self.branch(gate.O, "Or", False, *rest, tail)
        self.recognize.return_value = self.result
        return [*keep, dict(recognition="And", all_of=[gate.E,gate.C])]

    def test_blank_wait_skips_only_proven_picker_miss(self):
        plan = self.variant(blank=True)
        self.assertFalse(self.read())
        self.recognize.assert_called_once_with(self.gate.O, self.frame.image, {self.gate.O:dict(any_of=plan)})
        self.assertIn(watch._DETAIL, plan)
        self.assertIn(watch._BOND, plan)
        self.assertIsNone(watch._witnesses(self.frame, self.binding, {**waiting(4), "canReady":0}))
        self.assertIsNone(watch._witnesses(self.frame, (*self.binding[:-1], True), waiting(4)))
        self.frame.hit.assert_not_called()

    def test_compact_scene_rechecks_bond_and_blocks_on_positive(self):
        plan = self.variant(blank=False)
        self.assertFalse(self.read())
        self.recognize.assert_called_once_with(self.gate.O, self.frame.image, {self.gate.O:dict(any_of=plan)})
        self.assertIn(watch._BOND, plan)
        self.result.hit = True
        self.assertTrue(self.read())
        self.frame.hit.assert_not_called()

    def test_blank_partial_scene_or_icon_uses_native(self):
        self.variant(blank=True)
        for change in (patch.object(self.scene, "raw_detail", self.scene.raw_detail[:-1]),
                       patch.dict(self.scene.raw_detail[1], {"reco_id":19}),
                       patch.object(self.icon, "all_results", self.icon.all_results[:1])):
            with change:
                self.assertTrue(self.read())
                self.frame.hit.assert_called_once_with(self.gate.O)
                self.frame.hit.reset_mock()
                self.recognize.assert_not_called()

    def test_compact_scene_inconsistent_or_changed_during_clone_uses_native(self):
        self.variant(blank=False)
        with patch.dict(self.scene.raw_detail[1], {"name":"Other"}):
            self.assertTrue(self.read())
            self.recognize.assert_not_called()
        self.frame.hit.reset_mock()
        def mutate(*args):
            self.detail.hit = True
            return self.result
        self.recognize.side_effect = mutate
        self.assertTrue(self.read())
        self.frame.hit.assert_called_once_with(self.gate.O)

    def test_nonfresh_or_unverified_frame_uses_native(self):
        for rnd in (True, 1, 4.0, 15):
            self.assertIsNone(watch._bind_probe(self.frame, rnd))
        for field, value in (("results", {"old":object()}), ("node", None), ("image",None)):
            with patch.object(self.frame,field,value):
                self.assertIsNone(watch._bind_probe(self.frame,4))
        self.active.return_value = None
        self.assertIsNone(watch._bind_probe(self.frame,4))
        self.hook.cache.assert_not_called()
        self.assertTrue(watch._probe_obstruction(self.frame,None,None))
        self.frame.hit.assert_called_once_with(self.gate.O)

    def test_partial_misses_or_reordered_scene_never_skip_nodes(self):
        self.bind()
        for obj, attr, value in (
                (self.scene,"name","recognition/Or/alternate"), (self.scene,"raw_detail",[]),
                (self.scene,"hit",False), (self.bond,"hit",True), (self.bond,"reco_id",22),
                (self.bond,"raw_detail",{}), (self.detail,"hit",True), (self.detail,"raw_detail",[]),
                (self.ctx.clone,"return_value",self.ctx), (self.ctx.clone,"side_effect",RuntimeError())):
            with self.subTest(attr=attr), patch.object(obj,attr,value):
                self.assertTrue(self.read())
                self.frame.hit.assert_called_once_with(self.gate.O)
                self.frame.hit.reset_mock()
                self.recognize.assert_not_called()

    def test_no_picker_requires_both_templates_below_threshold_and_bound_and_node(self):
        self.bind()
        raw = self.icon.raw_detail["all"]
        cfg = self.profile[watch._DIRECTION]["recognition"]["param"]
        for change in (
                patch.object(self.icon,"hit",True), patch.object(self.icon,"reco_id",0),
                patch.object(self.icon,"all_results",self.icon.all_results[:1]),
                patch.dict(self.icon.raw_detail,{"all":raw[:1]}),
                patch.dict(raw[1],{"score":.51}), patch.dict(raw[1],{"box":[9,9,1,1]}),
                patch.dict(cfg,{"all_of":["Rest.Text","Other.Icon"]}),
                patch.object(self.clone,"get_task_job",return_value=NS(job_id=32))):
            with change:
                self.assertTrue(self.read())
                self.frame.hit.assert_called_once_with(self.gate.O)
                self.frame.hit.reset_mock()
                self.recognize.assert_not_called()
        for score in (.72,.99,float("nan"),False):
            with patch.dict(raw[0],{"score":score}),patch.object(self.icon.all_results[0],"score",score):
                self.assertTrue(self.read())
                self.frame.hit.assert_called_once_with(self.gate.O)
                self.frame.hit.reset_mock()
                self.recognize.assert_not_called()

    def test_unbound_jobs_and_malformed_snapshots_cannot_authorize_reuse(self):
        for number in (0,True,None,-1):
            with patch.object(self.job,"job_id",number):
                self.assertIsNone(watch._bind_probe(self.frame,4))
        for version in (None,False,""):
            with patch.object(self.resource,"hash",version):
                self.assertIsNone(watch._bind_probe(self.frame,4))
        self.bind()
        self.assertEqual(watch._witnesses(self.frame,self.binding,prep()),self.witnesses)
        for snap in (waiting(4),dict(prep(),canReady=1),{}):
            self.assertIsNone(watch._witnesses(self.frame,self.binding,snap))

    def test_changed_task_or_resource_during_clone_aborts(self):
        self.bind()
        for target,key,value in ((self.job,"job_id",32),(self.resource,"hash","changed")):
            with patch.object(target,key,getattr(target,key)):
                def run(*args):
                    setattr(target,key,value)
                    return self.result
                self.recognize.side_effect = run
                with self.assertRaisesRegex(RuntimeError,watch.UNKNOWN):
                    self.read()
                self.frame.hit.assert_not_called()

    def test_unsent_keeps_bond_in_both_full_and_dynamic_scenes(self):
        self.binding = watch._bind_probe(self.frame,1,unsent=True)
        self.assertIsNotNone(self.binding)
        self.frame._ladder_vision = self.memo
        self.frame.results.update({item.name:item for item in self.witnesses})
        gate = self.gate
        full = [name for name in gate.PREFIX if name not in (watch._DETAIL,watch._DIRECTION)]
        at = full.index(watch._BOND)
        self.result.best_result.sub_results.insert(at,self.bond)
        self.result.raw_detail.insert(at,dict(name=watch._BOND,algorithm="TemplateMatch",
                                              reco_id=self.bond.reco_id,box=None))
        for name in (watch._SCENE,"recognition/Or/test"):
            with patch.object(self.scene,"name",name):
                self.recognize.reset_mock()
                self.assertFalse(self.read())
                plan = [*full,dict(recognition="And",all_of=[gate.E,gate.C])]
                self.recognize.assert_called_once_with(gate.O,self.frame.image,{gate.O:dict(any_of=plan)})
                self.frame.hit.assert_not_called()
                self.assertNotIn(gate.O,self.frame.results)

    def test_incomplete_clone_or_changed_profile_rechecks_native(self):
        self.bind()
        for scenario in ("stale", "unverified", "incomplete", "empty", "error"):
            with self.subTest(scenario=scenario):
                self.active.side_effect = {"stale":[self.profile,None],"unverified":[None]}.get(scenario)
                self.recognize.side_effect = RuntimeError() if scenario == "error" else None
                self.recognize.return_value = None if scenario == "empty" else self.result
                raw = [] if scenario == "incomplete" else self.result.raw_detail
                with patch.object(self.result,"raw_detail",raw):
                    self.assertTrue(self.read())
                    self.frame.hit.assert_called_once_with(self.gate.O)
                    self.frame.hit.reset_mock()

    def test_changed_binding_or_replaced_witness_aborts(self):
        self.bind()
        for field, value in (("results",dict(self.frame.results)), ("context",object()),
                             ("image",object()), ("_ladder_vision",object())):
            with patch.object(self.frame,field,value), self.assertRaisesRegex(RuntimeError,watch.UNKNOWN):
                self.read()
        for witness in self.witnesses:
            with patch.dict(self.frame.results,{witness.name:NS(**vars(witness))}), \
                 self.assertRaisesRegex(RuntimeError,watch.UNKNOWN):
                self.read()
        self.recognize.assert_not_called()
        self.memo.matches.side_effect = [True,False]
        with self.assertRaisesRegex(RuntimeError,watch.UNKNOWN):
            self.read()
        self.recognize.assert_called_once()
        self.frame.hit.assert_not_called()


def compare_reads(tasker, ctl, hook, output):
    """Keep the chosen package's runtime, input frames and recognizers, swap only the reader."""
    from hashlib import sha256
    import importlib.util
    from time import process_time
    import desktop_shop_gate as gate
    import ladder_vision
    from harness.screen import state

    def digest(path):
        return sha256(path.read_bytes()).hexdigest()

    assert APP != ROOT and Path(sys.executable).samefile(KIT / "runtime/python.exe")
    current = ROOT / "tools/desktop_phase_watch.py"
    spec = importlib.util.spec_from_file_location("current_watch", current)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    hashes = {"A": digest(Path(watch.__file__)), "B": digest(current)}
    assert hashes["A"] != hashes["B"], "Use an earlier desktop package as ARK_DESKTOP_REPLAY_ROOT"
    for name in ("desktop_shop_gate", "ladder_vision", "desktop_recovery"):
        path = Path("tools") / (name + ".py")
        hashes[name] = digest(APP/path)
        assert hashes[name] == digest(ROOT/path)
    samples = {"r4c": 4, "clear": 10, "r9late": 10, "mid3": 3, "r4mid": 5, "r4b": 4, "game5": 6, "9go": 9}
    images = {k: digest(ROOT/".runtime/trial10"/f"joint034-{k}.png") for k in samples}
    live = NS(tasker=tasker)
    rows = []

    def one(label, tag, rnd, step):
        module = watch if label == "A" else candidate
        read = module._read
        snapshot = state.screen_snapshot
        trace = dict(hits=[], texts=[])
        row = dict(label=label, tag=tag, step=step, round=rnd, trace=trace)

        def capture(frame):
            result = snapshot(frame)
            trace["snapshot"] = dict(result)
            row["scene"] = getattr(frame.results.get("Screen.Scene"), "name", None)
            return result

        def measured(frame, number):
            original_hit, original_text = frame.hit, frame.text

            def hit(name, **opts):
                value = original_hit(name, **opts)
                trace["hits"].append([name, value])
                return value

            def text(name, **opts):
                value = original_text(name, **opts)
                trace["texts"].append([name, value])
                return value

            def check(*args):
                value = obstruction(*args)
                if gate.O not in frame.results:
                    row["reduced"] = True
                    trace["hits"].append([gate.O, value])
                return value

            frame.hit, frame.text = hit, text
            obstruction = getattr(module, "_probe_obstruction", None)
            if obstruction:
                module._probe_obstruction = check
            start, cpu = perf_counter(), process_time()
            try:
                return read(frame, number)
            finally:
                row.update(wallMs=round((perf_counter()-start)*1000, 3),
                           cpuMs=round((process_time()-cpu)*1000, 3))
                if obstruction:
                    module._probe_obstruction = obstruction

        ctl.queue, ctl.captures = [tag], []
        with patch.object(module, "_read", measured), patch.object(state, "screen_snapshot", capture):
            try:
                trace["result"] = module._fresh(live, rnd)
            except RuntimeError as exc:
                trace["rejected"] = str(exc)
        assert ctl.inputs == 0 and ctl.captures == [tag] and "wallMs" in row
        rows.append(row)
        return row

    for step, order in enumerate(("AB", "BA")):
        for tag, rnd in samples.items():
            pair = {}
            for label in order:
                hook.scenes = ladder_vision._SceneMisses()
                pair[label] = [one(label, tag, rnd, step)]
                if tag == "r4c":
                    pair[label].append(one(label, tag, rnd, step))
            for idx, (a, b) in enumerate(zip(pair["A"], pair["B"])):
                assert a["trace"] == b["trace"], (a, b)
                expected = tag in ("r4c", "clear", "r9late", "mid3", "r4mid", "r4b", "9go")
                assert bool(b.get("reduced")) == expected, b
    data = dict(offline=True, verifiedLive=False, deviceInputs=0, virtualInputs=ctl.inputs,
                package=APP.name, sourceSha256=hashes, frameSha256=images, rows=rows)
    (output/"comparison.json").write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf8")


def frames(compare=False):
    if not __debug__:
        raise RuntimeError("Run without -O")
    output = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment059")).resolve()/"mumu-phase"
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    from harness.catalog import load
    from harness.core.checkpoint import GameState
    from harness.live import Live
    from harness.screen import live_bridge
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from desktop_draft import JointDraftMixin
    from desktop_supply import JointSupply
    from desktop_worker import DesktopLive
    from desktop_probe import decode_frame
    import desktop_recovery
    import ladder_vision

    assert Path(watch.__file__).resolve().is_relative_to(APP)
    samples = ("r3end", "r4b", "r4c", "r4mid", "mid3")
    if compare:
        samples += ("clear", "r9late", "game5", "9go")
    images = {k:decode_frame(ROOT/".runtime/trial10"/f"joint034-{k}.png") for k in samples}
    slots, gd = read_json(KIT/"calib/slots.json"), load().for_mode(MODE)

    class Replay(OfflineController):
        def screencap(self):
            label = self.queue[0]
            self.captures.append(label)
            if len(self.queue) > 1:
                self.queue.pop(0)
            return images[label]

        def click(self,*_):
            self.inputs += 1
            return False

        click_key = press_key = swipe = touch_down = touch_move = touch_up = click
        key_down = key_up = scroll = relative_move = start_app = stop_app = input_text = shell = click

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    hook = ladder_vision.install()
    desktop_recovery.install(lambda:None)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    # Stop at the preparation route before the engine could open a shop.
    assert resource.override_pipeline({"Live.Preparation":dict(next=["Live.Yield"])})
    ctl = Replay(images["r3end"])
    ctl.inputs = 0
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource,ctl)
    tasker.screen_recognizers = SessionRecognizers(resource)

    class Worker(DesktopLive,JointDraftMixin,JointSupply,Live):
        def __init__(self, rnd):
            self.state = GameState(game=7, round=rnd, mode_id=MODE, stage_id=watch.STAGE)
            self.slots,self.catalog_dir,self.gd = slots,CATALOG,gd
            self.save,self.log,self.publish = Mock(),Mock(),Mock()
            self.reader = Reader(CATALOG,slots)
            self.tasker,self.guard,self.clock = tasker,NS(check=Mock(),pc=False),object()
            self.req,self.a = request(),NS(multi=True)
            self.facts = dict(screen="unknown", start="current", hasCheckpoint=False, loop=False,
                              multi=True, confirm=False, previous="Live.Yield", limit=False,
                              collected=False, fullScan=False, rewardKind=None, rewardEffect=None)
            # Observe the exact entry to battle wait without waiting out a game.
            self.io_battle = Mock()

    cases = {}
    def replay(name, sequence, *, rnd=3, previous=False):
        live = Worker(rnd)
        live._ready_attempt = (7,rnd)
        live._desktop_verified_ready = (7,MODE,rnd)
        ctl.queue, ctl.captures = list(sequence), []
        reads = []
        original = watch._read

        def record(frame, number):
            result = original(frame, number)
            scene = frame.results.get("Screen.Scene")
            reads.append(dict(frame=ctl.captures[-1], round=number, result=result,
                              fullScene=getattr(scene,"name",None)=="Screen.Scene",
                              fullObstruction="Scene.Obstruction" in frame.results))
            return result

        # The historical control predates both waiting and pre-mutation checks.
        with patch.object(watch, "before_phase", wraps=None if previous else watch.before_phase), \
             patch.object(watch, "_read", record), \
             patch.object(watch, "verify_waiting", wraps=None if previous else watch.verify_waiting) as probe:
            assert live_bridge.dispatch(live,"Live.Step",live.facts) == "Live.Yield"
            probe.assert_called_once_with(live)
        assert ctl.inputs == 0
        row = cases[name] = dict(before=rnd, after=live.state.round, captures=ctl.captures, reads=reads,
                                 snapshot=live._observation, waitCalls=live.io_battle.call_count)
        if live.state._deadline is not None:
            row["budgetSec"] = round(live.state._deadline - perf_counter(),3)
        return live

    old = replay("previous", ["r4b","r4c"], previous=True)
    assert old.io_battle.called and old.state.round==4 and old._observation==waiting(4)
    for case, sequence in (("next", ["r4b","r4c"]), ("delayed", ["r4b","r4b","r4c"])):
        live = replay(case,sequence)
        assert not live.io_battle.called and live.state.round==3 and live.state.clock_round==4
        assert live._observation == prep() and live._desktop_first_prep == (7,MODE,4,73)
        assert 3 < cases[case]["budgetSec"] <= 73
        assert ctl.captures == [*sequence, "r4c"]
    true_wait = replay("verified", ["r4mid"], rnd=5)
    assert true_wait.io_battle.called and true_wait._observation == waiting(5)
    direct = replay("direct", ["r4c"])
    assert direct._observation == prep() and not direct.io_battle.called
    battle = replay("battle", ["r3end"])
    assert battle.io_battle.called and battle.state.round == 3
    output.mkdir(parents=True,exist_ok=True)
    summary = dict(offline=True,verifiedLive=False,deviceInputs=0,virtualInputs=ctl.inputs,
                   simulated=["frame order","prior ready receipt","battle wait entry","shop boundary"], cases=cases)
    target = output/("source.json" if APP==ROOT else "bundle.json")
    target.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(target, "6 cases", cases["next"])
    if compare:
        compare_reads(tasker, ctl, hook, output)


if __name__ == "__main__":
    if sys.argv[1:] in (["--frames"], ["--compare"]):
        frames(compare=sys.argv[1:] == ["--compare"])
    else:
        unittest.main()
