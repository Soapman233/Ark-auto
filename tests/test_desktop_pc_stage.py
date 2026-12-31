"""PC ultimate takeover. Private --frames replays use a passive controller."""
from copy import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_pc_stage as stage


class StageTests(unittest.TestCase):
    def setUp(self):
        class Reader:
            slots = {"buttons":{"refresh":{"roi":[1135,463,130,44]}}}
            mode_id_hint = stage_hint = None

            def resolve_stage(self, frame, mode=None):
                return self.stage_hint or frame.stage_id()

        self.reader = Reader()
        self.frame = NS(scene=lambda:"preparation", stage_id=Mock(return_value=None))
        self.mode = dict(modeId=stage.MODE, name="终极模拟", stages=sorted(stage.MAPS))
        self.request = dict(modeId=stage.MODE, stageId=stage.M02, commander="band_bonus")
        self.assertTrue(stage.install(self.reader))

    def test_only_pc_reader_with_no_hint_or_prior_hit(self):
        r = self.reader
        self.assertFalse(stage.install(r))
        with patch.object(stage, "supplement", return_value=stage.M02) as extra:
            self.assertIsNone(type(r)().resolve_stage(self.frame, self.mode))
            self.assertIsNone(r.resolve_stage(self.frame))
            self.frame.stage_id.return_value = stage.M06
            self.assertEqual(r.resolve_stage(self.frame, self.mode), stage.M06)
            self.frame.stage_id.return_value = None
            r.stage_hint = stage.M06
            cloned = copy(r)
            cloned.stage_hint = None
            self.assertIsNone(cloned.resolve_stage(self.frame, self.mode))
            self.assertEqual(r.resolve_stage(self.frame, self.mode), stage.M06)
            cloned.slots = {}
            self.assertFalse(stage.install(cloned))
            r.stage_hint, r.mode_id_hint = None, stage.MODE
            self.assertIsNone(r.resolve_stage(self.frame, self.mode))
            extra.assert_not_called()
            r.mode_id_hint = None
            self.assertEqual(r.resolve_stage(self.frame, self.mode), stage.M02)
            extra.side_effect = KeyError
            self.assertIsNone(r.resolve_stage(self.frame, self.mode))

    def test_every_native_miss_must_be_explicit(self):
        markers = [(s, "Screen.Stage"+s[-3:].upper()) for s in sorted(stage.MAPS)]
        nodes = {k:NS(name=k, reco_id=3, hit=False, box=None) for _,k in markers}
        f = NS(node=nodes.get)
        self.assertTrue(stage._misses(f, markers))
        self.assertFalse(stage._misses(f, markers[:-1]))
        self.assertFalse(stage._misses(f, markers[:-1]+markers[:1]))
        node = nodes[markers[0][1]]
        for attr, val in (("hit",True), ("hit",None), ("box",[1]*4), ("reco_id",0), ("name","X")):
            with patch.object(node, attr, val):
                self.assertFalse(stage._misses(f, markers))

    def test_no_fallback_for_boss_or_unknown_direction(self):
        for boss, right in ((True,True), (True,False), (False,True), (False,None), (None,False)):
            self.assertIsNone(stage.landmarks(None, boss, right))

    def test_command_requires_unique_complete_native_evidence(self):
        names = ["Command.Hud.band_"+str(i) for i in range(54)]
        nodes = {k:NS(name=k, hit=False, reco_id=7, algorithm="TemplateMatch", box=None) for k in names}
        f = NS(node=nodes.get)
        from desktop_portrait import ENTRY
        with patch("desktop_portrait._pipeline", return_value={ENTRY:{"next":names}}):
            self.assertIsNone(stage.commander(f))
            for k in names[:2]:
                nodes[k].hit = True
                nodes[k].box = [1,2,3,4]
                self.assertEqual(stage.commander(f), "band_0" if k == names[0] else None)
            nodes[names[1]].hit = False
            nodes[names[-1]].reco_id = 0
            self.assertIsNone(stage.commander(f))
            names.pop()
            self.assertIsNone(stage.commander(f))

    def test_attached_map_is_reread_even_with_persistent_hint(self):
        r, f = self.reader, self.frame
        r.stage_hint, r.mode_id_hint = stage.M02, stage.MODE
        with patch("desktop_pc_timer._label", return_value=True) as label, \
                patch.object(stage, "commander", return_value="band_bonus") as band, \
                patch.object(stage, "supplement", return_value=stage.M02):
            with stage.verify_identity(r, self.request):
                self.assertEqual(r.resolve_stage(f, self.mode), stage.M02)
            for native, actual, match in ((stage.M06,"band_bonus",True), (stage.M02,None,True),
                                         (stage.M02,"band_amiya",True), (stage.M02,"band_bonus",False)):
                f.stage_id.return_value, band.return_value, label.return_value = native, actual, match
                with self.assertRaises(ValueError), stage.verify_identity(r, self.request):
                    r.resolve_stage(f, self.mode)
                self.assertEqual(r.resolve_stage(f, self.mode), stage.M02)
                self.assertFalse(hasattr(r, "_desktop_pc_stage_check"))

    def test_missing_double_or_unbound_observations_stop(self):
        r = self.reader
        for reader in (copy(r), r):
            with self.assertRaises(ValueError), stage.verify_identity(reader, self.request):
                pass
        with patch("desktop_pc_timer._label", return_value=True), \
                patch.object(stage, "commander", return_value="band_bonus"), \
                patch.object(stage, "supplement", return_value=stage.M02):
            with self.assertRaises(ValueError), stage.verify_identity(r, self.request):
                r.resolve_stage(self.frame, self.mode)
                with self.assertRaises(ValueError):
                    r.resolve_stage(self.frame, self.mode)


def replay():
    kit = APP / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    os.environ["PATH"] = str(kit/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(kit)
    sys.argv = sys.argv[:1]
    from ladder_performance import install_field_budget
    install_field_budget(2)
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import native
    from harness.screen.device.hud import merge, read_json
    from harness.screen.read import Reader, CATALOG
    from harness.screen.session import SessionRecognizers, run_sequence
    import desktop_probe
    import desktop_terrain
    import desktop_pc_timer
    import desktop_pc_continuity as continuity
    import desktop_recovery
    from harness.screen import flow
    from desktop_round_read import pc_joint
    import desktop_joint
    from desktop_text import warm_joint

    class Passive(native.OfflineController):
        calls = 0

        def deny(self, *args, **kwargs):
            Passive.calls += 1
            return False

        click = click_key = press_key = swipe = touch_down = touch_move = touch_up = deny
        key_down = key_up = scroll = relative_move = start_app = stop_app = input_text = shell = deny

    corpus = ROOT/"runs/vision/joint077"
    sources = json.loads((corpus.parent/"joint081"/"recipe.json").read_bytes())["sources"]

    def load(prefix, t):
        cid, = [k for k in sources if k.startswith(prefix)]
        if t in (418600, 2358200):
            source = ROOT/"runs/desktop/assessment098/coverage"/cid/f"{t}.jpg"
            digest = {418600:"f268a95ca8b45e264bfdfe30a0ef2bb70d685f0045ee36ab190725664cae1d73",
                      2358200:"56a4b7899a979369f5b2f7ef2735d9bd32192f5eff99c386bc3029eb48d2d8aa"}[t]
        else:
            index = (corpus/cid/"index.jsonl").read_bytes()
            assert sha256(index).hexdigest() == sources[cid]["indexSha"]
            source = corpus/cid/f"{t:05}.jpg"
            digest = json.loads(index.splitlines()[t])["sha256"]
        assert sha256(source.read_bytes()).hexdigest() == digest
        with Image.open(source) as im:
            return np.asarray(im.convert("RGB"))[:,:,::-1].copy()

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    desktop_terrain.install()
    slots = merge(read_json(kit/"calib/slots.json"), read_json(kit/"calib/pc/slots.json"))
    reader = Reader(CATALOG, slots)
    assert stage.install(reader)

    def run(check):
        res = Resource()
        assert res.use_cpu()
        for layer in ("resource", "resource_pc", "resource_pc_keys"):
            assert res.post_bundle(kit/layer).wait().succeeded
        ctrl = Passive(np.zeros((720,1280,3), np.uint8))
        assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
        port = Tasker()
        assert port.bind(res, ctrl)
        port.screen_recognizers = SessionRecognizers(res)
        assert desktop_pc_timer.install(res) and desktop_joint.install(res)
        assert all(warm_joint(port, pc=True).values())
        run_sequence(port, [check], name="ArkAuto.PcStageReplay")
        replay_return(port, ctrl)

    def replay_return(port, ctrl):
        # Run the real navigation callbacks on two captures. The late R12
        # response must survive the gap before Live.io_phase updates R4.
        state = NS(game=1,stage_id=stage.M02,mode_id=stage.MODE,round=4,
                   band_id="band_bonus",clock_round=None,_deadline=None,prep_expires_at=None)
        owner = NS(req=dict(mode="joint",device="pc"),reader=reader,
                   state=state,facts=dict(start="current"),report=NS(doc={}))
        session = port.screen_recognizers
        session.desktop_wait_owner = owner
        reader.mode_id_hint, reader.stage_hint = stage.MODE, stage.M02
        try:
            with pc_joint(enabled=True), patch.object(flow, "run_task", flow.run_task):
                desktop_recovery._install_ready(flow, lambda:None)
                ctrl.image = load("444",1814)
                nav = flow.NavigationRecognition({}, "recover-match", None, None, 4)
                flow.run_navigation(port, nav)
                pending = owner._desktop_pc_rejoin
                assert pending.floor == 12 and state.round == 4
                for prefix,t,error in (("444",418600,"回合"), ("442",430,"回合")):
                    ctrl.image = load(prefix,t)
                    try:
                        flow.observe_snapshot(port)
                    except ValueError as exc:
                        assert error in str(exc), str(exc)
                    else:
                        raise AssertionError((prefix,t,"accepted an older round"))
                    assert owner._desktop_pc_rejoin is pending
                ctrl.image = load("444",1814)
                assert flow.observe_snapshot(port)["round"] == 12
                assert owner._desktop_pc_rejoin is None
                ctrl.image = load("442",430)
                try:
                    flow.observe_snapshot(port)
                except ValueError as exc:
                    assert "地图" in str(exc), str(exc)
                else:
                    raise AssertionError("wrong board after rejoin")
                print("navigation: R12 return, stale R4 blocked twice, R12 resumed, M06 blocked")
        finally:
            session.desktop_wait_owner = None
            reader.mode_id_hint = reader.stage_hint = None

    cases = (("444",418600,stage.M02,4,76), ("444",1814,stage.M02,12,108),
             ("442",430,stage.M06,4,14), ("442",588,stage.M06,5,27),
             ("442",1223,stage.M06,9,66))

    def check(task):
        mode = reader.mode_records[stage.MODE]
        def current(image, expected, rnd, *, reconnect=False, reject=False):
            owner = NS(req=dict(mode="joint",device="pc",modeId=stage.MODE,stageId=expected),
                       facts=dict(start="current"), reader=reader, report=NS(doc={}),
                       state=NS(game=1,stage_id=expected,mode_id=stage.MODE,
                                round=rnd,band_id="band_bonus"))
            reader.mode_id_hint, reader.stage_hint = stage.MODE, expected
            phase = "reconnect" if reconnect else "prep"
            try:
                with pc_joint(enabled=True):
                    continuity.check(owner, native.Frame(task.context,image), phase,
                                     resume=dict(round=rnd,screen="preparation") if reconnect else None)
            except ValueError as exc:
                if not reject or ("地图" not in str(exc) and "重连" not in str(exc)):
                    raise
            else:
                assert not reject, (expected, rnd, phase)
            finally:
                assert reader.stage_hint == owner.state.stage_id == expected
                reader.mode_id_hint = reader.stage_hint = None
            return owner.report.doc["pcMapChecks"][phase]

        for prefix,t,expected,rnd,_ in (*cases, ("444",128,stage.M02,1,0), ("442",185,stage.M06,2,0)):
            shot = load(prefix,t)
            opposite = stage.M06 if expected == stage.M02 else stage.M02
            current(shot, expected, rnd)
            assert current(shot, opposite, rnd, reject=True)["conflict"] == 1
            current(shot, expected, rnd, reconnect=True, reject=t == 1223)
            current(shot, opposite, rnd, reconnect=True, reject=True)
            print("continuity", prefix, t, expected, "rejoin", t != 1223)
        ambiguous = load("442",570)
        assert current(ambiguous, stage.M02, 5)["unconfirmed"] == 1
        current(ambiguous, stage.M02, 5, reconnect=True, reject=True)

        for prefix,t,expected,rnd,seconds in cases:
            image = load(prefix,t)
            f = native.Frame(task.context, image)
            before = f.stage_id()
            assert before == (stage.M06 if t == 430 else None)
            assert reader.resolve_stage(f, reader.read_mode(f)) == expected
            assert f.stage_id() == before
            other = stage.M06 if expected == stage.M02 else stage.M02

            def verify(shot, hint):
                request = dict(modeId=stage.MODE, stageId=hint, commander="band_bonus")
                reader.mode_id_hint, reader.stage_hint = stage.MODE, hint
                try:
                    fresh = native.Frame(task.context, shot)
                    assert reader.resolve_stage(fresh, mode) == hint
                    with stage.verify_identity(reader, request):
                        return reader.resolve_stage(fresh, mode)
                finally:
                    reader.mode_id_hint = reader.stage_hint = None

            if t != 1223:
                assert verify(image, expected) == expected
            swapped = image.copy()
            swapped[170:255,1185:] = 0
            rejected = [(image, other), (swapped, expected)]
            if t == 1223:
                rejected.append((image, expected))
            if t == 418600:
                # A different real R4 with the same commander, plus a
                # control with one of the required terrain regions covered.
                rejected.append((load("442",430), expected))
                covered = image.copy()
                covered[137:265,408:496] = 0
                rejected.append((covered, expected))
            for shot,hint in rejected:
                try:
                    verify(shot, hint)
                except ValueError as exc:
                    assert "地图" in str(exc) or "指挥官" in str(exc), str(exc)
                else:
                    raise AssertionError((prefix,t,hint))
            print("worker",prefix,t,expected,"rejections",len(rejected))
        for prefix,t in (("442",2358200),("442",2332),("442",2360),
                         ("444",446),("444",991),("444",1613)):
            frame = native.Frame(task.context, load(prefix,t))
            assert stage.supplement(frame, mode) is None, (prefix,t)
    run(check)
    with patch.object(native, "OfflineController", Passive):
        for prefix,t,expected,rnd,seconds in cases:
            row = desktop_probe.recognize(load(prefix,t), True, check_clock=True)
            assert (row["stageId"],row["round"],row["clockSeconds"]) == (expected,rnd,seconds), row
            assert row["commander"] == (None if t == 1223 else "band_bonus"), row
            assert row["ready"] is (t != 1223), row
            print("probe",prefix,t,expected,rnd,seconds,row["ready"])
        row = desktop_probe.recognize(load("442",2358200), True, check_clock=True)
        assert row["stageId"] is None and row["ready"] is False
    assert not Passive.calls
    print("Offline only, inputs", Passive.calls)


if __name__ == "__main__":
    replay() if "--frames" in sys.argv else unittest.main()
