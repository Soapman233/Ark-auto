"""Deployment obstruction checks with synthetic Maa trees. Standard library only."""
from itertools import product
import os
from pathlib import Path
import sys
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
from desktop_obstruction import obstruction, gate

BOARD = "Scene.BoardVisible"
PICKER = "Scene.DirectionPicker"
ICON = "Board.FacingCancelIcon"
REST = "Rest.Text"


def leaf(name, text=""):
    rows = [dict(text=text, score=.98)] if text else []
    best = rows[0] if rows else None
    return Obj(name=name, hit=bool(rows), box=[5, 1, 4, 3] if rows else None, reco_id=1,
               filtered_results=rows, best_result=best, algorithm="TemplateMatch" if name==ICON else "OCR",
               raw_detail=dict(all=rows, filtered=rows, best=best))


def branch(name, kind, *children):
    hit = children[-1].hit
    raw = [dict(name=x.name, reco_id=x.reco_id, box=x.box, algorithm=x.algorithm) for x in children]
    return Obj(name=name, hit=hit, box=[2, 4, 5, 6] if hit else None, reco_id=2,
               algorithm=kind, best_result=Obj(sub_results=children), raw_detail=raw)


def obstruction_tree(*direction):
    children = [leaf(k) for k in gate.PREFIX]
    children[4] = branch(PICKER, "And", *(direction or (leaf(ICON),)))
    return branch(gate.O, "Or", *children, branch("And", "And", leaf(gate.C)))


class ObstructionTests(unittest.TestCase):
    def setUp(self):
        mode, stage = "mode_multi_funny", "act3autochess_m01"
        self.p = dict(modeId=mode, stage=stage, round=10, uid=17)
        self.live = Obj(a=Obj(multi=True), clock=object(), req=dict(mode="joint", device="adb"),
                        state=Obj(mode_id=mode, stage_id=stage, game=3, round=10, reconnecting=False),
                        guard=Obj(pc=False, check=Mock()), reader=Obj(mode_id_hint=mode),
                        row=dict(commandId="a"*32, moveProof=self.p), command=dict(uid=17))
        self.run = Mock(return_value=obstruction_tree())
        self.ctx = Obj(clone=Mock(return_value=Obj(run_recognition=self.run)),
                       get_task_job=Mock(return_value=Obj(job_id=12)), tasker=Obj(resource=Obj(hash="v")))
        self.rest = leaf(REST, "休息一下")
        hud = branch("Screen.PrepHud", "And", self.rest, branch("Or", "Or", leaf("Prep.ReadyText", "准备就绪")))
        board = branch(BOARD, "And", leaf("Shop.ExpandText", "展开"), hud)
        self.frame = Obj(image=Obj(shape=(720,1280,3), dtype=Obj(name="uint8"), flags=Obj(c_contiguous=True)),
                         context=self.ctx, results={BOARD:board}, hit=Mock(return_value=True),
                         _ladder_vision=Obj(matches=Mock(return_value=True)))
        self.config = {k:dict(recognition=dict(type=leaf(k).algorithm, param={}))
                       for k in [*gate.PREFIX, ICON, REST, gate.C, gate.E]}

    def read(self):
        with patch.object(gate, "active", return_value=self.config):
            return obstruction(self.live, self.frame, self.p)

    def test_rule_order_truth_table_and_original_boxes(self):
        self.assertFalse(self.read())
        self.frame.hit.assert_not_called()
        name, image, rules = self.run.call_args.args
        self.assertIs(image, self.frame.image)
        self.assertEqual(name, gate.O)
        self.assertEqual(set(rules), {PICKER, gate.O})
        heads = rules[gate.O]["any_of"]
        self.assertEqual(heads[:-1], gate.PREFIX)
        self.assertEqual(heads[-1]["recognition"], "And")
        groups = (rules[PICKER], heads[-1])
        for group, original in zip(groups, ([REST,ICON], [gate.E,gate.C])):
            self.assertEqual(group["all_of"], original[::-1])
            self.assertEqual(group["all_of"][group["box_index"]], original[0])
        for bits in product((False,True), repeat=10):
            shared = any(bits[:6])
            values = dict(zip((REST,ICON,gate.E,gate.C), bits[6:]))
            result = shared or any(all(values[k] for k in group["all_of"]) for group in groups)
            self.assertEqual(result, shared or (bits[6] and bits[7]) or (bits[8] and bits[9]))

    def test_no_frame_cache_or_modified_original_pipeline(self):
        self.assertFalse(self.read())
        self.run.return_value = Obj(hit=True)
        self.assertTrue(self.read())
        self.assertEqual(self.ctx.clone.call_count, 2)
        self.assertEqual(set(self.frame.results), {BOARD})
        self.frame.hit.assert_not_called()

    def test_unsupported_scope_and_existing_results_stay_native(self):
        for owner, key, value in [(self.live.a,"multi",False), (self.live.guard,"pc",True),
                                  (self.live,"clock",None), (self.live.state,"mode_id","mode_multi_normal"),
                                  (self.live.state,"reconnecting",True), (self.live.state,"stage_id","other"),
                                  (self.live.state,"round",11), (self.frame.image.flags,"c_contiguous",False)]:
            with self.subTest(key=key), patch.object(owner,key,value):
                self.assertTrue(self.read())
        with patch.dict(self.live.row,moveProof=self.p.copy()):
            self.assertTrue(self.read())
        with patch.dict(self.frame.results,{gate.O:Obj()}):
            self.assertTrue(self.read())
        self.run.assert_not_called()

    def test_original_failure_is_not_suppressed_or_retried(self):
        self.live.guard.pc = True
        self.frame.hit.side_effect = RuntimeError("cancelled")
        with self.assertRaisesRegex(RuntimeError,"cancelled"):
            self.read()
        self.frame.hit.assert_called_once_with(gate.O)

    def test_no_clone_if_hud_or_task_is_unverified(self):
        with patch.dict(self.rest.raw_detail["best"], text="休息"):
            self.assertTrue(self.read())
        self.ctx.get_task_job.return_value.job_id = 0
        self.assertTrue(self.read())
        self.ctx.clone.assert_not_called()

    def test_missing_clone_unpinned_configuration_and_changed_configuration(self):
        self.ctx.clone.return_value = self.ctx
        self.assertTrue(self.read())
        self.ctx.clone.return_value = Obj(run_recognition=self.run)
        self.ctx.get_node_data = lambda name: None
        self.assertTrue(obstruction(self.live,self.frame,self.p))
        self.run.assert_not_called()
        with patch.object(gate, "active", side_effect=[self.config,self.config,None]):
            self.assertTrue(obstruction(self.live,self.frame,self.p))
        self.frame.hit.assert_called_with(gate.O)

    def test_truncation_template_and_ocr_conflicts_fall_back(self):
        truncated = obstruction_tree()
        truncated.raw_detail.pop()
        conflict = obstruction_tree(leaf(ICON,"hit"),leaf(REST))
        confirm = obstruction_tree()
        gate.children(gate.children(confirm)[-1])[0].raw_detail["all"] = [dict(text="确认升级",score=.99)]
        for value in (None, Obj(hit=False), truncated, conflict, confirm):
            self.run.return_value = value
            self.frame.hit.reset_mock()
            self.assertTrue(self.read())
            self.frame.hit.assert_called_once_with(gate.O)

    def test_inflight_mutation_aborts_without_second_recognition(self):
        for owner, key, value in [(self.live.state,"round",11), (self.live.state,"game",4),
                                  (self.live,"command",dict(uid=17)), (self.ctx.tasker.resource,"hash","w"),
                                  (self.frame,"results",self.frame.results.copy()), (self.frame,"image",object()),
                                  (self.ctx.get_task_job.return_value,"job_id",13)]:
            with self.subTest(key=key), patch.object(owner,key,getattr(owner,key)):
                self.run.side_effect = lambda *args: setattr(owner,key,value) or obstruction_tree()
                with self.assertRaises(RuntimeError):
                    self.read()
        self.frame.hit.assert_not_called()

    def test_pixel_change_and_stop_during_clone_abort(self):
        self.frame._ladder_vision.matches.side_effect = [True, False, True]
        with self.assertRaises(RuntimeError):
            self.read()
        self.live.guard.check.side_effect = [None, RuntimeError("停止")]
        with self.assertRaisesRegex(RuntimeError,"停止"):
            self.read()
        self.frame.hit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
