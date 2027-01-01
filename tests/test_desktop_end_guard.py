"""Synthetic, input-free guards for end proposals, including an already protected END."""
import os
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path.insert(0,str(APP/"tools"))
from desktop_end_guard import _loss, protect, skip_unknown_facing, skip_unplaceable, keep_full_tail, check_retained

STYLE = dict(id="leithanien", main="main", core=["A","B","C","D"], status="rules")
CHESS = {key+rank:dict(name=key, baseId=key+"0", goldenId=key+"1", isGolden=rank=="1")
         for key in "ABCDE" for rank in "01"}


def pieces(*ids):
    return [dict(uid=i+1, id=key, kind="chess", dir="RIGHT") for i,key in enumerate(ids)]


def bond(tier=1,count=2):
    return dict(bondId="main", active=True, count=count, tier=tier)


def session():
    a,b,c = pieces("A0","B0","E0")
    own = dict(board=[a,b], hand=[c], temp=[None]*5, deployCap=2, deployCount=2, bonds=[bond()])
    st = dict(self=own, config=dict(modeId="mode_multi_abyss"), match=dict(stageId="M1",round=13))
    meta = dict(source="alpha-ark", native040={"mode":"coop"}, links=[[1,3]], swaps=[[3,2]], retained=False)
    plan = dict(ops=[],board=[a,c],adapterLayout=meta)
    row = dict(commandId="abc", decisionSource="core-guard")
    state = NS(mode_id="mode_multi_abyss",round=13,game=1,stage_id="M1",
               clock_round=13, _deadline=100.0, check_prep_time=Mock())
    guard = dict(status="pending",action="end",id="abc",mode=state.mode_id,round=13,
                 stage="M1", board=[1,2],game=1)
    return NS(end=NS(row=row, st=st, rnd=13, stage="M1", plan=plan, projected=[], receipts={}),
              style=STYLE, gd=NS(raw=dict(chess=CHESS)),state=state, req=dict(mode="joint"),
              backend=NS(policy=NS(preparation=NS(links=meta["links"]))), a=NS(multi=True),
              _core_guard=guard, guard=NS(check=Mock()), track=NS(to_screen=lambda **kw:deepcopy(st)),
              mark_holdings_dirty=Mock(), save=Mock())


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


def summoned():
    live=packed()
    live.style={}
    live.end.row={}
    live._core_guard=None
    own=live.end.st["self"]
    own["board"][-1].update(id="bow",items=[],count=1)
    own["hand"][-1]=dict(uid=33,kind="token",id="bow",items=[],count=3,ownerUid=2)
    live.track._placeable_tokens=lambda cid:[("bow",3 if cid=="B0" else 1)]
    live.track._token_count=lambda uid,tid:3 if uid==2 else 1
    protect(live)
    live.end.final=deepcopy(live.end.plan["board"])
    return live


class SummonTests(unittest.TestCase):
    def test_summon_stacks_do_not_force_the_owner_to_be_sold(self):
        live=summoned()
        self.assertFalse(skip_unknown_facing(live))
        self.assertTrue(skip_unplaceable(live))
        self.assertTrue(check_retained(live))
        with self.assertRaises(ValueError):
            check_retained(live,ready=True)
        self.assertTrue(keep_full_tail(live))
        self.assertTrue(check_retained(live,ready=True))
        self.assertFalse(live.backend.policy.preparation.links)
        self.assertEqual(live.end.receipts["adapterLayout"]["swaps"],[])
        self.assertEqual(live.end.receipts["rosterUids"],[1,2])
        self.assertNotIn("ready",live.end.receipts)

    def test_only_if_normal_planner_rejects(self):
        live=summoned()
        live.choose_end_layout.side_effect=None
        self.assertFalse(skip_unplaceable(live))
        live.choose_end_layout.assert_called_once()
        self.assertFalse(check_retained(live))
        self.assertFalse(keep_full_tail(live))

    def test_detached_snapshot_or_changed_proof_can_never_resume_selling(self):
        for change in ("snapshot","marker","proof","ids","proposal","sidecar","command","dirty","pending","sale","ready"):
            for before_ready in (False,True):
                live=summoned()
                self.assertTrue(skip_unplaceable(live))
                e=live.end
                if before_ready:
                    self.assertTrue(keep_full_tail(live))
                if change=="snapshot": del e.retained_full
                if change=="marker": del e.receipts["layout"]
                if change=="proof": del e.retained_proof
                if change=="ids": e.receipts["rosterUids"]=[]
                if change=="proposal": e.receipts["adapterLayout"]["proposedSwaps"]=[[8,7]]
                if change=="sidecar": e.receipts["sidecar"]={"ops":[{"op":"sell","uid":1}]}
                if change=="command": e.row["commandId"]="changed"
                if change=="dirty": live.state.dirty_areas=["hand"]
                if change=="pending": live.state.pending_action={"action":"layout"}
                if change=="sale": e.receipts["temp"]=[{"op":"sell","uid":1}]
                if change=="ready": e.receipts["ready"]={"submitted":True}
                with self.assertRaises(ValueError,msg=(change,before_ready)):
                    if before_ready:
                        check_retained(live,ready=True)
                    else:
                        keep_full_tail(live)

    def test_reject_unproven_summons(self):
        for patch in (dict(ownerUid=None),dict(ownerUid=True),dict(ownerUid=3),dict(ownerUid=1),
                      dict(count=2),dict(count=True),dict(count=4),dict(items=["gear"]),
                      dict(id="foreign"),dict(uid=20),dict(uid=-1)):
            live=summoned()
            live.end.st["self"]["hand"][-1].update(patch)
            self.assertFalse(skip_unplaceable(live))
            live.choose_end_layout.assert_not_called()
        live=summoned()
        live.track._token_count=lambda uid,tid:1
        self.assertFalse(skip_unplaceable(live))

    def test_block_stale_queue_or_links_before_tail_and_ready(self):
        for name in ("overflow","equip","stale","clock","links","reconnect","queue","swaps"):
            live=summoned()
            self.assertTrue(skip_unplaceable(live))
            self.assertTrue(keep_full_tail(live))
            e=live.end
            if name=="overflow": e.st["self"]["temp"].append(dict(uid=62))
            if name=="equip": e.equipment.append({})
            if name=="stale": e.st["self"]["hand"][-1]["ownerUid"]=None
            if name=="clock": live.state._deadline+=1
            if name=="links": live.backend.policy.preparation.links=[[3,2]]
            if name=="reconnect": live.state.reconnecting=True
            if name=="queue": e.queue.append(("sell",2))
            if name=="swaps": e.receipts["adapterLayout"]["swaps"]=[[3,2]]
            with self.assertRaises(ValueError,msg=name):
                check_retained(live,ready=True)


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
        protect(live)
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
        live.end.plan["board"]=live.end.st["self"]["board"]
        protect(live)
        self.assertFalse(live.end.plan["adapterLayout"]["retained"])
        live=session()
        live._core_guard=None
        live.end.row.pop("decisionSource")
        live.end.rnd=live.state.round=live.state.clock_round=live.end.st["match"]["round"]=4
        protect(live)
        self.assertFalse(live.end.plan["adapterLayout"]["retained"])

    def test_unchanged_same_name_uses_instance_and_turns_over_in_order(self):
        live=session()
        live.end.row.clear()
        live._core_guard=None
        live.style={}
        live.end.st["self"]["hand"].append(dict(uid=4,id="E0",kind="chess"))
        live.end.plan["adapterLayout"]["swaps"]=[[4,2],[3,4]]
        protect(live)
        live.end.final=live.end.plan["board"]
        live.state._deadline-=10
        self.assertFalse(skip_unknown_facing(live))
        live.mark_holdings_dirty.assert_not_called()
        live.save.assert_not_called()

    def test_malformed_not_accepted_even_if_a_core_guard_could_retain(self):
        for problem in ("duplicate","missing","same_name","reversed","rank","bool_uid"):
            with self.subTest(problem=problem):
                live=session()
                plan=live.end.plan
                plan["board"]=deepcopy(plan["board"])
                if problem=="duplicate": live.end.st["self"]["hand"].append(dict(uid=1,kind="chess"))
                if problem=="missing": plan["board"].pop()
                if problem=="same_name":
                    live.end.st["self"]["hand"].append(dict(uid=4,id="E0",kind="chess"))
                    plan["board"][1]["uid"]=4
                if problem=="reversed": plan["adapterLayout"]["swaps"]=[[2,3]]
                if problem=="rank": plan["board"][1]["id"]="E1"
                if problem=="bool_uid": plan["board"][0]["uid"]=True
                with self.assertRaises(ValueError):
                    protect(live)
                self.assertFalse(plan["adapterLayout"]["retained"])

    def test_preflight_ledger_change_requires_refresh_and_preserves_clock(self):
        for problem in ("promote","merge","gear","shift","overflow","rack"):
            with self.subTest(problem=problem):
                live=session()
                live.end.plan["adapterLayout"]["swaps"]=[]
                live.end.final=live.end.plan["board"]=deepcopy(live.end.st["self"]["board"])
                protect(live)
                observed=live.track.to_screen()
                own=observed["self"]
                if problem=="promote": own["board"][0]["id"]="A1"
                if problem=="merge": own["board"][0].update(uid=23,id="A1")
                if problem=="gear": own["board"][0]["items"]=["new"]
                if problem=="shift": own["hand"].insert(0,None)
                if problem=="overflow": own["temp"].append(dict(uid=24,id="A0",kind="chess"))
                if problem=="rack": own["temp"][3]=dict(uid=25,id="gear",kind="item")
                live.track.to_screen=lambda **kw:observed
                with self.assertRaisesRegex(ValueError,"重新盘点"):
                    skip_unknown_facing(live)
                live.mark_holdings_dirty.assert_called_once_with("board","hand","temp")
                live.save.assert_called_once_with()
                self.assertEqual(live.state._deadline,100.0)
                self.assertFalse(live.end.receipts)

    def test_plan_mutation_or_timeout_never_reaches_layout(self):
        for problem in ("destination","swaps","game","extended","expired","detached","stop"):
            with self.subTest(problem=problem):
                live=session()
                protect(live)
                live.end.final=live.end.plan["board"]
                if problem=="destination": live.end.final[0]["row"]=11
                if problem=="swaps": live.end.plan["adapterLayout"]["swaps"]=[[3,2]]
                if problem=="game": live.state.game+=1
                if problem=="extended": live.state._deadline+=1
                if problem=="expired": live.state.check_prep_time.side_effect=RuntimeError("expired")
                if problem=="detached": live.end.plan.pop("adapterLayout")
                if problem=="stop": live.guard.check.side_effect=RuntimeError("stopped")
                with self.assertRaises((ValueError,RuntimeError)):
                    skip_unknown_facing(live)
                self.assertFalse(live.end.receipts)

    def test_unchanged_hidden_queue_is_never_a_candidate(self):
        live=session()
        seen=live.track.to_screen()
        seen["self"]["temp"].append(dict(uid=10,id="E0",kind="chess"))
        live.track.to_screen=lambda **kw:deepcopy(seen)
        protect(live)
        live.end.final=live.end.plan["board"]
        self.assertFalse(skip_unknown_facing(live))
        live.end.plan["adapterLayout"]["swaps"]=[[10,2]]
        with self.assertRaisesRegex(ValueError,"手牌"):
            protect(live)

    def test_non_joint_and_non_native_keep_previous_entry(self):
        for kind in ("solo","legacy"):
            live=session()
            if kind=="solo":
                live.req["mode"]="solo"
                live.a.multi=False
            else:
                live.end.plan["adapterLayout"].pop("native040")
            live.end.plan["adapterLayout"]["swaps"]=[]
            live.end.final=live.end.plan["board"]=live.end.st["self"]["board"]
            live.state._deadline=None
            protect(live)
            self.assertFalse(skip_unknown_facing(live))
            live.state.check_prep_time.assert_not_called()


if __name__=="__main__":
    unittest.main()
