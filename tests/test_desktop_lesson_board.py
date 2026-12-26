"""Offline checks for the tutorial's hand-to-board handoff and battle boundary."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_lesson_board as lesson
import desktop_tutorial as tutorial


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((720,1280,3), dtype=np.uint8)
        self.obs = tutorial.Observation(sha256(self.image.tobytes()).hexdigest(), "trainingHud", "training", None, 1)
        self.answers = {140:"入门协议", 443:"回合1", 791:"25", 591:"休息一下",
                        1164:"准备就绪", 1185:"1", 1091:"剩余可放置角色：7", 1246:"7",
                        589:"炎", 653:"坚守", 669:"2"}
        self.scores = {}

    def read(self, roi, single):
        self.assertTrue(single)
        key = tuple(roi)
        text = "2" if key == (589, 95, 22, 22) else self.answers.get(roi[0])
        return [NS(text=text, score=self.scores.get(roi[0],1))] if text else []

    def inspect(self, **kw):
        return lesson.milestone(replace(self.obs,**kw), self.image, self.read)

    def test_competing_milestones(self):
        self.assertEqual(self.inspect(),"deployed_bonds")
        self.assertIsNone(self.inspect(phase="preparation",guide="deploy"))
        self.answers.update({1091:"剩余可放置角色：8",1246:"8"})
        self.assertEqual(self.inspect(phase="preparation",guide="deploy"),"deploy_prompt")
        self.assertIsNone(self.inspect())
        self.answers[591] = "开始作战"
        self.assertIsNone(self.inspect())
        del self.answers[1164]
        self.assertEqual(self.inspect(),"battle_transition")
        self.assertIsNone(self.inspect(phase="preparation",guide="deploy"))

    def test_joint_missing_and_stale(self):
        for obs in (None, replace(self.obs, kind="joint"), replace(self.obs, kind="trainingGuide"),
                    replace(self.obs,rnd=2),replace(self.obs,rnd=True),replace(self.obs,digest="other")):
            callback = Mock()
            self.assertIsNone(lesson.milestone(obs,self.image,callback))
            callback.assert_not_called()
        self.answers[140]="标准模拟"
        self.assertIsNone(self.inspect())

    def test_missing_hud_number_or_bond(self):
        for x in self.answers:
            with self.subTest(x=x):
                self.scores={x:.80}
                self.assertIsNone(self.inspect())
        self.scores={}
        self.answers[1246]="8"
        self.assertIsNone(self.inspect())

    def test_bond_pair_must_be_unique_across_catalog(self):
        bonds = {"yanShip":dict(name="炎", countMode="BOARD", countsHand=False),
                 "steadShip":dict(name="坚守", countMode="BOARD", countsHand=False)}
        chess = {"chess_char_1_14_"+k: dict(name="拜松", bonds=list(bonds)) for k in ("a","b")}
        raw = dict(bonds=bonds,chess=chess)
        self.assertTrue(lesson._bison_pair(raw))
        chess["another"] = dict(name="other",bonds=list(bonds))
        self.assertFalse(lesson._bison_pair(raw))
        del chess["another"]
        bonds["yanShip"]["countsHand"]=True
        self.assertFalse(lesson._bison_pair(raw))

    def test_battle_and_next_round_never_acknowledge_deployment(self):
        check=lesson.Review()
        event=dict(phase="battle_transition",frame=self.obs.digest,round=1)
        self.assertEqual(check.step(self.obs,event),"unmatched_battle")
        self.assertEqual(check.step(replace(self.obs,rnd=2),None),"closed")
        result=check.summary()
        self.assertFalse(result["receipt"])
        self.assertFalse(result["battleTransition"])
        self.assertEqual(result["sameRoundAfter"],0)

    def test_uniqueness_and_flat_patches(self):
        self.assertIsNone(lesson._chip(self.image,(923,482)))
        window=np.random.default_rng(50).normal(size=(38,44))
        ref=window[5:33,5:39]
        ref=(ref-ref.mean())/np.linalg.norm(ref-ref.mean())
        self.assertIsNone(lesson._appearance(ref,{}))
        same={i:window for i in range(19)}
        self.assertFalse(lesson._appearance(ref,same)["unique"])
        self.assertFalse(lesson._right_arrow(self.image,(532,292)))


def replay():
    sys.path.append(str(ROOT/"tools"))
    import desktop_training_replay as archive
    os.environ["PATH"]=str(archive.KIT/"runtime")+os.pathsep+os.environ["PATH"]
    sys.path.insert(0,str(archive.KIT))
    os.chdir(archive.KIT)
    reader=lesson.Reader(archive.KIT)

    def read(image,ocr):
        obs=tutorial.observe(image,ocr)
        proof=reader.inspect(obs,image,ocr)
        if proof:
            assert reader.inspect(replace(obs,digest="other"),image,ocr) is None
        return dict(obs=obs,proof=proof)

    with patch.object(archive,"inspect",read),patch.object(archive,"for_client",return_value=None):
        rows=archive.replay()
    assert len(rows)==113
    controls=[r for r in rows if r["frame"].startswith("joint034-")]
    assert len(controls)==59 and not any(r["proof"] for r in controls)
    positives={r["frame"].removeprefix("training034-"):(r["obs"],r["proof"]) for r in rows if r["proof"]}
    phases={k:v["phase"] for k,(_,v) in positives.items()}
    assert phases==dict(f40="deploy_prompt",f41="deploy_prompt",f42="deploy_prompt",
                        drag="deployed_bonds",f43="battle_transition"),phases

    def opening():
        check=lesson.Review()
        for k,status in (("f40","geometry_only"),("f41","marker_only"),("f42","geometry_only")):
            assert check.step(*positives[k])==status
        return check

    check=opening()
    obs,proof=positives["drag"]
    assert check.step(obs,proof)=="corroborated"
    assert check.step(*positives["f43"])=="battle_transition"
    result=check.summary()
    assert not result["receipt"] and result["sameRoundAfter"]==1 and result["corroboratedFrames"]==1
    assert result["candidate"]==(10,4) and result["sourceSlot"]==9
    assert result["battleTransition"] and result["crosschecks"][0]["facing"]=="RIGHT"
    assert "insufficient_same_round_after" in result["reasons"]
    repeated=opening()
    repeated.step(obs,proof)
    assert repeated.step(obs,proof)=="duplicate"
    assert repeated.step(replace(obs,rnd=2,digest="next"),None)=="round_boundary"
    assert repeated.summary()["sameRoundAfter"]==1 and not repeated.summary()["receipt"]
    windows=proof["_windows"].copy()
    windows[(10,3)] = windows[(10,4)]
    for change in (dict(facing=None),dict(normalTierOne=False),dict(corrected={"top":"陨星"}),
                   dict(_windows=windows)):
        negative=opening()
        assert negative.step(obs,dict(proof,**change))=="occupancy_only"
        assert negative.summary()["corroboratedFrames"]==0
    report=dict(offline=True,deviceInputs=0,frames=len(rows),jointControls=len(controls),falseControlHits=0,
                phases=phases,frameDigests={k:v["frame"] for k,(_,v) in positives.items()},
                evidence=result,repeatAndRoundCheck=repeated.summary()["reasons"],
                notes="实帧仅一张部署后整备画面。开始作战帧只佐证同回合羁绊，未核实部署操作和游戏回执。")
    folder=Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment043"))/"board"
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"evidence.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(report,ensure_ascii=False))


if __name__=="__main__":
    replay() if sys.argv[1:]==["--frames"] else unittest.main()
