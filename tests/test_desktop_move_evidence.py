"""Synthetic single-frame move observations. No controller or game resources."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
import desktop_move_guard as guard


CARD = "chess_char_2_01_a"
OTHER = "chess_char_2_02_a"
MODE = "mode_multi_abyss"
STAGE = "act3autochess_m01"
CID = "a" * 32


class Frame:
    def __init__(self, before=True, seconds=30, rnd=13):
        self.image = object()
        self.results = {}
        self.values = {"Round.Number":("回合"+str(rnd), .991),
                       "Screen.PrepSeconds":(str(seconds), .982 if before else .967),
                       "Screen.DeployCollapsed":("1" if before else "0", .913)}
        self.calls = []

    def hit(self, name):
        return name == "Scene.BoardVisible"

    def text(self, name, **options):
        self.calls.append(name)
        text, score = self.values[name]
        self.results[name] = NS(name=name, hit=True, algorithm="OCR",
                                filtered_results=[NS(text=text, score=score)])
        return text


class Sink:
    def io_move(self):
        return self.run(self.row["moveProof"])

    def _receipt(self, result):
        self.log(dict(self.row, result=result))


class Live(guard.MoveGuard, Sink):
    pass


class MoveEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.live = a = Live()
        a.state = NS(game=7, round=13, mode_id=MODE, stage_id=STAGE, actions=5, band_id=1, dirty_areas=[])
        a.a, a.clock, a.guard = NS(multi=True), object(), NS(check=Mock())
        a.gd = NS(mode={"rounds":{"13":{"prepTime":90}}})
        a.reader, a.model_state = NS(mode_id_hint=MODE), dict(config=dict(modeId=MODE))
        a.command = dict(name="move",uid=4,to=dict(area="board",row=6,col=7),dir="UP")
        a.row = dict(command=a.command, commandId=CID, decision="prep", round=13, timeLeftSec=31.2, reserveSec=8)
        a.track = NS(board={"6,7":NS(uid=4,id=CARD)}, hand=[None]*10, deployed_chess_count=lambda:8)
        a.tasker = NS(screen_recognizers=NS())
        a.board_calibration = lambda stage: {}
        a.log, a.save = Mock(), Mock()
        self.p = dict(round=13,modeId=MODE,sourceIndex=3,uid=4,id=CARD,stage=STAGE,row=6,col=7,
                      dir="UP",count=7,cap=8,guarded=False,gesture=False)
        self.pre, self.post = Frame(), Frame(False,28)
        self.slot = Mock(side_effect=[dict(screenSlot=3, status="occupied",source="bench",id=CARD,
                                           candidateIds=[CARD],confidence=.879),
                                      dict(screenSlot=3, status="empty",confidence=1)])
        self.tiles = Mock(side_effect=[[dict(row=6,col=7,p_empty=.998)],
                                       [dict(row=6,col=7,p_empty=.003,confidence=.932,tier_confidence=.952)]])
        field = NS(recognizer=object, field_rows=self.tiles, FIELD_CONFIDENCE=.8,
                   confident_operator=lambda row:True, field_identity=lambda *args:dict(id=CARD))
        deploy = NS(run_task=NS(_desktop_deployment=True),tile_point=lambda *args,**kw:(100,100))
        modules = {"harness.screen":NS(deploy=deploy),"harness.screen.deploy":deploy,
                   "harness.screen.board":NS(field=field),
                   "harness.screen.read":NS(integer=lambda value,*args:int(re.search("[0-9]+",value)[0])),
                   "desktop_bench":NS(source_slot=self.slot),"desktop_recovery":NS(_joint_mode=lambda *a:None)}
        for hook in (patch.dict(sys.modules,modules),patch.object(guard,"obstruction",return_value=False),
                     patch.object(guard,"_request",return_value=self.p)):
            hook.start()
            self.addCleanup(hook.stop)
        a.run = self.both

    def both(self,p):
        self.assertTrue(guard._read(self.live,self.pre,p,True))
        p.update(guarded=True,gesture=True,beforeModeId=MODE,beforeHudSec=30)
        self.assertTrue(guard._read(self.live,self.post,p,False))
        p.update(afterRound=13,afterModeId=MODE,afterHudSec=28,observedAfterCount=8,targetId=CARD)
        self.live._receipt(dict(submitted=True,handSlot=3,round=13,facingSwipes=1,facing="UP"))

    def test_separate_frames_scores_and_native_calls(self):
        a = self.live
        a.io_move()
        row = a.log.call_args.args[0]
        data = row["moveEvidence"]
        self.assertEqual((data["game"],data["round"],data["commandId"],data["uid"],data["id"]),
                         (7,13,CID,4,CARD))
        first,last = data["preflight"][0],data["postflight"][0]
        self.assertEqual((first["roundScore"],first["hudSec"],first["timerScore"],first["remainingScore"]),
                         (.991,30,.982,.913))
        self.assertEqual((first["sourceId"],first["sourceScore"],first["targetEmptyScore"]),(CARD,.879,.998))
        self.assertIsNone(first["targetScore"])
        self.assertEqual((last["source"],last["sourceScore"],last["hudSec"],last["timerScore"]),("empty",None,28,.967))
        self.assertEqual((last["targetId"],last["targetScore"],last["targetTierScore"]),(CARD,.932,.952))
        self.assertNotIn("moveEvidence",self.p)
        self.assertIsNone(a._move_observer)
        self.assertEqual(self.slot.call_count,self.tiles.call_count)
        self.assertEqual(self.slot.call_count,2)
        for i,frame in enumerate((self.pre,self.post)):
            self.assertEqual(frame.calls,list(frame.values))
            self.assertIs(self.slot.call_args_list[i].args[1],frame.image)
            self.assertIs(self.tiles.call_args_list[i].args[1],frame.image)
        json.dumps(data,allow_nan=False)

    def test_failed_after_rollback_does_not_reuse_preflight(self):
        self.post = Frame(False,31)
        with self.assertRaisesRegex(RuntimeError,"回退"):
            self.live.io_move()
        event = self.live.log.call_args.args[0]
        self.assertEqual(event["commandId"],CID)
        self.assertNotIn("result",event)
        last = event["moveEvidence"]["postflight"][0]
        self.assertEqual(last["hudSec"],31)
        self.assertIsNone(last["targetScore"])
        self.assertIsNone(last["sourceId"])
        self.assertEqual(self.slot.call_count,1)

    def test_wrong_source_is_reported_and_no_target_read(self):
        self.slot.side_effect = [dict(screenSlot=3,status="occupied",source="bench",id=OTHER,
                                      confidence=.99,candidateIds=[OTHER])]
        def reject(p):
            self.assertIsNone(guard._read(self.live,self.pre,p,True))
            raise RuntimeError("refused")
        self.live.run = reject
        with self.assertRaisesRegex(RuntimeError,"refused"):
            self.live.io_move()
        data = self.live.log.call_args.args[0]["moveEvidence"]
        self.assertEqual(data["preflight"][0]["sourceId"],OTHER)
        self.assertFalse(data["postflight"])
        self.tiles.assert_not_called()

    def test_no_score_synthesis_and_bounded_polls(self):
        self.slot.side_effect = [None,None,dict(screenSlot=3,status="occupied",source="bench",id=CARD,
                                                candidateIds=[CARD],confidence=float("nan"))]
        self.pre.values["Round.Number"] = ("回合13",True)
        def polls(p):
            for frame in (Frame(seconds=32),Frame(seconds=31),self.pre):
                guard._read(self.live,frame,p,True)
            raise RuntimeError("timeout")
        self.live.run = polls
        with self.assertRaisesRegex(RuntimeError,"timeout"):
            self.live.io_move()
        polls = self.live.log.call_args.args[0]["moveEvidence"]["preflight"]
        self.assertEqual([(x["read"],x["hudSec"]) for x in polls],[(2,31),(3,30)])
        self.assertIsNone(polls[1]["sourceScore"])
        self.assertIsNone(polls[1]["roundScore"])

    def test_command_or_session_change_drops_observation(self):
        for who,attr,value in ((self.live.row,"commandId","c"*32),(vars(self.live.state),"game",8)):
            with patch.dict(who):
                def changed(p):
                    who[attr] = value
                    raise RuntimeError("changed")
                self.live.run = changed
                with self.assertRaisesRegex(RuntimeError,"changed"):
                    self.live.io_move()
                self.assertNotIn("moveEvidence", self.live.log.call_args.args[0])

    def test_ledger_rejection_preserves_partial_read_only(self):
        self.live.track.board["6,7"].uid = 99
        with self.assertRaisesRegex(RuntimeError,"账本"):
            self.live.io_move()
        row = self.live.log.call_args.args[0]
        self.assertEqual(row["moveEvidence"]["postflight"][0]["targetId"],CARD)
        self.assertNotIn("result",row)
        self.assertEqual(self.live.state.dirty_areas,["board","hand"])

    def test_recovery_has_no_top_level_receipt_id(self):
        a,p = self.live,self.p
        a.row["moveProof"] = p
        data = guard._begin_evidence(a,p)[-1]
        a.row["moveEvidence"] = data
        p["noInput"] = dict(round=13, count=7, cap=8, stage=STAGE,modeId=MODE,uid=4,game=7,
                            seconds=21,commandId=CID,reason="target_unresolved",nodes=guard._PASSIVE)
        event = dict(decision="prep recovery",round=13,result=dict(commandId=CID,reason="deployment_not_sent",
                     game=7,moveProof=deepcopy(p),command=deepcopy(a.command)))
        wrong = deepcopy(event)
        wrong["result"]["commandId"] = "b"*32
        guard.observe_move_log(a,wrong)
        self.assertNotIn("moveEvidence",wrong)
        guard.observe_move_log(a,event)
        self.assertEqual(event["moveEvidence"],data)
        self.assertNotIn("commandId",event)
        self.assertTrue(guard.valid_no_input(p,a.command))

    def test_only_adjacent_verified_withdrawal_can_be_referenced(self):
        a = self.live
        a.backend = NS(benched={8})
        a.track.hand[9] = NS(uid=8)
        a.track.to_screen = lambda **kw: {"self":{"deployed":7}}
        a._shop_withdraw = NS(command="b"*32, turn=(7,13,MODE,STAGE,1),track=a.track,actions=5,
                              ledger={"deployed":7},epoch=0,uid=8,index=9)
        guard.observe_move_log(a,dict(commandId="b"*32,decision="prep",round=13,
               command=dict(name="move",to=dict(area="hand",idx=0)),result=dict(submitted=True),
               removalClock=dict(node="Withdraw.Click",round=13)))
        self.assertEqual(guard._previous_withdrawal(a,self.p,CID),dict(commandId="b"*32,uid=8,handSlot=9))
        guard.observe_move_log(a,dict(decision="stop"))
        self.assertIsNone(guard._previous_withdrawal(a,self.p,CID))


if __name__ == "__main__":
    unittest.main()
