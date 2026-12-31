"""Synthetic, input-free guards for end proposals, including an already protected END."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path.insert(0,str(APP/"tools"))
from desktop_end_guard import _loss, protect, skip_unknown_facing, skip_unplaceable, keep_full_tail

STYLE = dict(id="leithanien", main="main", core=["A","B","C","D"], status="rules")
CHESS = {key+rank:dict(name=key, baseId=key+"0", goldenId=key+"1", isGolden=rank=="1")
         for key in "ABCDE" for rank in "01"}


def pieces(*ids):
    return [dict(uid=i+1, id=key, kind="chess", dir="RIGHT") for i,key in enumerate(ids)]


def bond(tier=1,count=2):
    return dict(bondId="main", active=True, count=count, tier=tier)


def session():
    a,b,c = pieces("A0","B0","E0")
    own = dict(board=[a,b], hand=[c], deployCap=2, deployCount=2, bonds=[bond()])
    st = dict(self=own, config=dict(modeId="mode_multi_abyss"), match=dict(stageId="M1",round=13))
    meta = dict(source="alpha-ark", native040={"mode":"coop"}, links=[[1,3]], swaps=[[3,2]], retained=False)
    plan = dict(ops=[],board=[a,c],adapterLayout=meta)
    row = dict(commandId="abc", decisionSource="core-guard")
    state = NS(mode_id="mode_multi_abyss",round=13,game=1,stage_id="M1")
    guard = dict(status="pending",action="end",id="abc",mode=state.mode_id,round=13,
                 stage="M1", board=[1,2],game=1)
    return NS(end=NS(row=row, st=st, rnd=13, stage="M1", plan=plan, projected=[], receipts={}),
              style=STYLE, gd=NS(raw=dict(chess=CHESS)),state=state, req=dict(mode="joint"),
              backend=NS(policy=NS(preparation=NS(links=meta["links"]))), a=NS(multi=True),
              _core_guard=guard, guard=NS(check=Mock()), track=NS(to_screen=lambda **kw:st))


def packed():
    live = session()
    live.state.reconnecting = live.income_rules = False
    live.track.deployed_chess_count = lambda:2
    live.choose_end_layout = Mock(side_effect=ValueError(
        "The layout needs a compatible empty board tile or a free hand slot"))
    e = live.end
    e.equipment,e.tokens,e.queue,e.board = [],[],[],{}
    e.final = e.plan["board"]
    own = e.st["self"]
    own["hand"] += [dict(uid=i,kind="chess",id="E0") for i in range(4,13)]
    own.update(canReady=True,temp=[None]*5)
    own["board"].append(dict(uid=20,kind="token",ownerUid=1))
    return live


class EndGuardTests(unittest.TestCase):
    def test_no_free_slot_keeps_roster_and_does_not_create_tail_sale(self):
        live=packed()
        self.assertFalse(keep_full_tail(live))
        self.assertTrue(skip_unplaceable(live))
        self.assertEqual(live.end.receipts["rosterUids"],[1,2])
        self.assertEqual(live.end.receipts["layout"],dict(actions=[],skipped="noFreeSlot"))
        self.assertEqual(live.backend.policy.preparation.links,[])
        self.assertTrue(keep_full_tail(live))
        self.assertFalse(live.end.queue)
        self.assertNotIn("ready",live.end.receipts)
        live.end.st["self"]["hand"][4]["uid"] = 72
        with self.assertRaises(ValueError):
            keep_full_tail(live)

    def test_only_a_precise_planning_failure_can_bypass_the_layout(self):
        live=packed()
        live.choose_end_layout.side_effect = ValueError("Unknown map")
        with self.assertRaisesRegex(ValueError,"Unknown map"):
            skip_unplaceable(live)
        live.choose_end_layout.side_effect=None
        self.assertFalse(skip_unplaceable(live))
        for problem in ("short","empty","pending","reconnecting","old","solo","overflow"):
            live=packed()
            own=live.end.st["self"]
            if problem=="short": own["deployCap"]=3
            if problem=="empty": own["hand"][1]=None
            if problem=="pending": live.end.projected=[4]
            if problem=="reconnecting": live.state.reconnecting=True
            if problem=="old": live.state.round+=1
            if problem=="solo": live.a.multi=False
            if problem=="overflow": own["temp"].append(dict(uid=87))
            self.assertFalse(skip_unplaceable(live))
            live.choose_end_layout.assert_not_called()

    def test_last_pair_complete_and_elite(self):
        for before,after,expected in (
                (["A0","B0"],["A0","E0"],"lastPair"),
                (["A0","B0","C0","D0"],["A0","B0","C0","E0"],"completeCore"),
                (["A1","B0","C0"],["A0","B0","C0"],"eliteCore"),
                (["A0","B0","C0"],["A1","B0","E0"],None),
                (["A1","A0","B0"],["A1","E0","B0"],None)):
            self.assertEqual(_loss(STYLE,CHESS,pieces(*before),pieces(*after),[],[],[bond()],
                                   lambda board,hand:[bond()]),expected)

    def test_main_bond_requires_matching_observation(self):
        for prior,after,expected in (
                (bond(),[],None),(bond(2),[],"mainBond"),(bond(2),[bond(1)],"mainTier"),
                (dict(bond(2),layerReadFailed=True),[],None)):
            with self.subTest(prior=prior):
                derive = Mock(side_effect=[[bond(2)],after])
                self.assertEqual(_loss(STYLE,CHESS,pieces("A0","B0"),pieces("A0","B0"),
                                       [],[],[prior],derive),expected)

    def test_a_protected_end_cannot_remove_or_relink_core(self):
        live = session()
        protect(live)
        plan = live.end.plan
        self.assertEqual([p["uid"] for p in plan["board"]],[1,2])
        self.assertEqual(plan["adapterLayout"]["endGuard"],"pendingCore")
        self.assertEqual(plan["adapterLayout"]["proposedSwaps"],[[3,2]])
        self.assertEqual(plan["adapterLayout"]["swaps"],[])
        self.assertEqual(live.backend.policy.preparation.links,[])
        self.assertEqual(live._core_guard["status"],"pending")
        self.assertNotIn("ready",live.end.receipts)
        live.end.final=plan["board"]
        self.assertFalse(skip_unknown_facing(live))

    def test_normal_end_checks_projected_hand_and_field(self):
        live = session()
        live._core_guard = None
        live.end.row.pop("decisionSource")
        derive = Mock(return_value=[bond()])
        module = NS(can_derive_bonds=lambda *args:True,derive_bonds=derive)
        with patch.dict(sys.modules,{"harness.core.bond_derive":module}):
            protect(live)
        self.assertEqual(live.end.plan["adapterLayout"]["endGuard"],"lastPair")
        before,after=derive.call_args_list
        self.assertEqual(before.args[2][0]["uid"],3)
        self.assertEqual(after.args[2][0]["uid"],2)
        self.assertEqual(live.end.st["self"]["hand"][0]["uid"],3)

    def test_stale_protection_or_track_never_authorizes_moves(self):
        for problem in ("round","command","identity","ops","hand"):
            live = session()
            if problem=="round": live.state.round+=1
            if problem=="command": live._core_guard["id"]="old"
            if problem=="identity": live._core_guard["board"]=[1,3]
            if problem=="ops": live.end.plan["ops"]=[dict(op="sell")]
            if problem=="hand":
                live.track.to_screen=lambda **kw:dict(self=dict(live.end.st["self"],hand=[]))
            with self.assertRaises(ValueError):
                protect(live)
            self.assertFalse(live.end.plan["adapterLayout"]["retained"])

    def test_no_direction_is_invented_when_current_roster_is_retained(self):
        live = session()
        meta=live.end.plan["adapterLayout"]
        meta.update(swaps=[],retained=True,links=[])
        live.backend.policy.preparation.links=[]
        live.end.final=live.end.plan["board"]=live.end.st["self"]["board"]
        live.end.final[0]["dir"]=None
        self.assertTrue(skip_unknown_facing(live))
        self.assertEqual(live.end.receipts["layout"],dict(skipped="retainedUnknownFacing",actions=[]))
        self.assertNotIn("ready",live.end.receipts)
        self.assertIsNone(live.end.final[0]["dir"])
        live.end.projected=[3]
        with self.assertRaises(ValueError):
            skip_unknown_facing(live)

    def test_no_swap_and_early_round_are_unchanged(self):
        live=session()
        live.end.plan["adapterLayout"]["swaps"]=[]
        protect(live)
        self.assertFalse(live.end.plan["adapterLayout"]["retained"])
        live=session()
        live._core_guard=None
        live.end.row.pop("decisionSource")
        live.end.rnd=live.state.round=live.end.st["match"]["round"]=4
        protect(live)
        self.assertFalse(live.end.plan["adapterLayout"]["retained"])


if __name__=="__main__":
    unittest.main()
