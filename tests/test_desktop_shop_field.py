"""Offline paid-shop rescan replay. The physical move boundary is always mocked."""
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest
import os,sys,json
ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path[:0]=[str(APP/"tools"),str(KIT)]
os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
import desktop_shop_field
import desktop_squad
import desktop_candidates as dc
from harness.catalog import load, NEWSIM_VERSION
from harness.config import settings
from harness.decision import checkpoint_backend
from harness.core.checkpoint import GameState
from harness.core.track import Track
from harness.live import Live
from desktop_worker import DesktopLive,JointClock
from desktop_shop_recovery import ShopRecovery
from desktop_move_guard import MoveGuard,_request
from desktop_facing import FacingGuard

archive=ROOT/"runs/desktop/joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"

model=KIT/"models/alpha-ark/econ-v0.3.0"

def make(case):
    view=deepcopy(source)
    own=view["self"]
    if case=="empty":own["hand"]=[None]*10
    if case=="no_tile":own["deployTiles"]={}
    if case=="squad":own["bandId"]="band_jesica"
    return view

from desktop_recovery import ready_context

class Scan:
    def refresh_holdings(self,s,board,**kw):
        assert kw["force"] and set(self.state.dirty_areas)=={"board","hand","temp"}
        self.state.dirty_areas=[]
        self.facts["holdingsApplied"]=True
        self.state._deadline=perf_counter()+({"tight":9,"not_enough":14}.get(self.case,55))
        return dict(applied=True,boardSource="screen",reads=["board","temp","hand"])

class Worker(DesktopLive,ShopRecovery,FacingGuard,MoveGuard,Scan,Live):
    stop_event=None
    multi_modes=("mode_multi_funny","mode_multi_abyss")
    style={}
    def __init__(self,sc,case):
        view=make(case)
        mode=view["config"]["modeId"]
        if case=="abyss":
            mode="mode_multi_abyss"
            g=catalog.for_mode(mode)
            view["config"].update(modeId=mode,difficulty=g.mode["difficulty"],bossRound=g.boss_round,
                                  hiddenRound=g.hidden_round,lastRound=g.mode["lastRound"])
        m,s=view["match"],view["self"]
        self.state=GameState(game=0,round=7,mode_id=mode,stage_id=m["stageId"],band_id=s["bandId"],
            shop_level=3,clock_round=7,holdings_round=7,prep_round=7,actions=2)
        self.a,self.req=NS(multi=True,start="attach"),dict(mode="joint",modeId=mode,device="adb",
            commander=s["bandId"],stageId=m["stageId"])
        self.reader=NS(mode_id_hint=mode)
        self.observed,self._shop_open=deepcopy(view),True
        self.gd,self.clock=catalog.for_mode(mode),JointClock()
        self.stages=self.gd.raw["stages"]
        self.track=Track(self.gd,legacy_equip_snapshot=False)
        self.track.calibrate(view)
        for k in ("hand","temp"):
            for p,q in zip(getattr(self.track,k),s[k]):
                if p:p.uid=q["uid"]
        for p in s["board"]:self.track.board[f'{p["row"]},{p["col"]}'].uid=p["uid"]
        self.state.start_uids=sorted(self._uids())
        self.backend,self.sc=checkpoint_backend(model),sc
        self.backend.turn=(0,7)
        self.backend.counts=dict(buys=0,sells=0,refreshes=0)
        self.backend.fielded,self.backend.benched=set(),({6} if case=="benched" else set())
        self.guard,self.events,self.save,self.choice_source=NS(pc=False,check=Mock()),Mock(),Mock(),None
        self.facts=dict(multi=True,start="current",screen="preparation",holdingsApplied=True)
        self.case=case
        self.state._deadline=perf_counter()+60
        self._unconfirmed_card=(0,7,3,0,s["shop"]["slots"][0]["id"],2)
        self._shop_copies={}
        self._recovery_attempts={(0,7,"shop_confirmation")}
        if case in ("withdrawn","squad"):
            if case=="squad":
                styles=json.loads((APP/"client/data/styles.json").read_bytes())
                self.style=next(x for x in styles if x["id"]=="leithanien")
                self.req.update(squad10=True,style=self.style["id"],round=7)
                self.report=NS(doc={})
                self.squad10=desktop_squad.load(self.req,self.style,self.report)
            self.backend.benched={6}
            self.row=deepcopy(withdraw)
            self.row["state"]["self"]["bandId"]=s["bandId"]
            receipt=self.row.pop("result")
            self.command=self.row["command"]
            self.state.actions=1
            with patch.object(self,"log"):
                self._receipt(receipt)
            assert self._shop_withdraw.uid==6
            self.backend.counts["buys"]=1
        if case=="different":self._unconfirmed_card=(0,7,3,1,s["shop"]["slots"][1]["id"],2)
        self.command=dict(name="buy",slot=self._unconfirmed_card[3])
        self.row=dict(round=7,decision="prep",command=self.command,state=deepcopy(view),
                      commandId=interrupted_id)
        if case!="missing_rescan":
            self.state.dirty_areas=["board","temp","hand"]
            self._shop_rescan=((0,7),ready_context(self,self.observed),3)
            report=self.refresh_holdings(self.observed,dict(stageId=m["stageId"],deployField="normal"))
            assert self._shop_rescan is None and report["shopReconciled"] is True
        if case=="core":self.core_conflicts={6:"sample"}
        if case=="stop":self.stop_event=NS(is_set=lambda:True)
        if case=="quantity":self.state.actions+=1
        if case=="pending":self.state.pending_action=dict(action="sell")
        if case=="consumed":
            with desktop_shop_field.decision(self): pass
        if case=="reconnect":self._desktop_ready_epoch=1

    def preparation_view(self,**kwargs):return deepcopy(self.observed)


@unittest.skipUnless(archive.is_file(),"local replay is unavailable")
class ShopFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global source,catalog,withdraw,interrupted_id
        previous=Path.cwd()
        os.chdir(KIT)
        cls.addClassCleanup(os.chdir,previous)
        row=json.loads(archive.read_text("utf8").splitlines()[56])
        interrupted_id=row["commandId"]
        withdraw=json.loads(archive.read_text("utf8").splitlines()[55])
        source=row["state"]
        assert source["self"]["deployCount"]==7 and row["command"]==dict(name="buy",slot=0)
        catalog=load()
        cls.sc=dc.DesktopSidecar(str(settings("paths").newsim_engine),version=NEWSIM_VERSION,
                                **checkpoint_backend(model).engine_options)
        cls.addClassCleanup(cls.sc.close)
        # A prior paid purchase in this round necessarily warmed the model.
        checkpoint_backend(model).policy.predict(cls.sc,source,"econ",
                stats=dict(buys=0,sells=0,refreshes=0,steps=2),frozen=False,fielded=[],benched=[6])

    def test_field(self):
        for case in ("available","abyss"):
            with self.subTest(case=case):
                w=Worker(self.sc,case)
                seq=self.sc.seq
                w.io_decide()
                self.assertEqual(w.command,dict(name="move",uid=6,dir="RIGHT",to=dict(area="board",row=9,col=8)))
                self.assertEqual(w.backend.counts["buys"],0)
                self.assertEqual(w.backend.fielded,{6})
                self.assertEqual(self.sc.seq-seq,1)
                self.assertEqual(w.row["alphaArk"]["shopField"]["original"],dict(kind="buy",idx=0))
                self.assertEqual(_request(w)["sourceIndex"],9)
                with patch.object(MoveGuard,"io_move",return_value="native") as move:
                    self.assertEqual(w.io_move(),"native")
                    with self.assertRaises(RuntimeError):w.io_move()
                    move.assert_called_once()

    def test_no_field(self):
        from desktop_joint_audit import _paid_guard_evidence
        for case in ("withdrawn","squad"):
            with self.subTest(case=case):
                w=Worker(self.sc,case)
                seq=self.sc.seq
                w.io_decide()
                self.assertEqual(w.command,dict(name="ready"))
                self.assertEqual(w.row["decisionSource"],"shop-guard")
                self.assertEqual(w.backend.counts["buys"],1)
                self.assertEqual(w.backend.benched,{6})
                self.assertEqual(self.sc.seq,seq+1)
                self.assertEqual(w.row["shopNoField"]["fields"],0)
                self.assertEqual(w.row["shopNoField"]["action"],{"kind":"end"})
                self.assertEqual(w.row["shopNoField"]["withdrawnCommandId"],withdraw["commandId"])
                paid=dict(id=w._unconfirmed_card[4],price=2,slot=0,kind="chess",shopLevel=3)
                recovery=dict(decision="prep recovery",result=dict(reason="shop_confirmation",
                              selected=paid,command=dict(name="buy",slot=0)))
                rescan=dict(decision="holdings refresh",result=dict(shopReconciled=True))
                self.assertTrue(_paid_guard_evidence([recovery,rescan,w.row]))
                with patch.object(Live,"ready_battle",return_value="guarded") as send, patch.object(w,"log"):
                    w.io_ready()
                    with self.assertRaises(RuntimeError):w.io_ready()
                    send.assert_called_once_with(w.model_state,screen_tasks=None)

    def test_stale_no_field(self):
        for case in ("pending","clock","ledger","epoch","receipt","counter","cooldown","receipt_uid",
                     "proof","transaction","stop","offer","command","expired","core"):
            with self.subTest(case=case):
                w=Worker(self.sc,"withdrawn")
                if case=="counter":w.backend.counts["buys"]+=1
                if case=="receipt":w._shop_withdraw=None
                if case=="receipt_uid":w._shop_withdraw.uid=42
                if case in ("counter","receipt","receipt_uid"):
                    with self.assertRaises(RuntimeError):w.io_decide()
                    continue
                w.io_decide()
                if case=="pending":w.state.pending_action={"action":"buy"}
                if case=="clock":w.state._deadline=perf_counter()+10
                if case=="ledger":w.track.hand[9]=None
                if case=="epoch":w._desktop_ready_epoch=2
                if case=="cooldown":w.backend.benched.clear()
                if case=="proof":del w.row["shopNoField"]
                if case=="transaction":w.state.pending_equipment_reward={"kind":"command"}
                if case=="stop":w.stop_event=NS(is_set=lambda:True)
                if case=="offer":w.observed["self"]["shop"]["slots"][0]["price"]+=1
                if case=="command":w.command["name"]="end"
                if case=="expired":w._shop_field_end.plan.ticket.started-=6
                if case=="core":w.core_conflicts={6:"sample"}
                with patch.object(Live,"io_ready") as send:
                    with self.assertRaises(RuntimeError):w.io_ready()
                    send.assert_not_called()

    def test_counterexamples(self):
        for case in "benched empty no_tile consumed missing_rescan reconnect not_enough stop pending quantity core".split():
            with self.subTest(case=case):
                w=Worker(self.sc,case)
                with self.assertRaises(RuntimeError):w.io_decide()
                self.assertIsNone(getattr(w,"_shop_field_move",None))

    def test_rescan_transaction_binding(self):
        for case in ("lost_cooldown","last_paid","refresh","prior","attempts","repeated","rack","extend",
                     "shorter","next_game","sold","withdraw_round"):
            with self.subTest(case=case):
                w=Worker(self.sc,"withdrawn")
                if case=="lost_cooldown":w.backend.benched.clear()
                if case=="last_paid":w._last_purchase=(2,(0,7,0,w._unconfirmed_card[4],6))
                if case=="refresh":w._shop_refresh=("pending",)
                if case=="prior":w.command={"name":"sell","uid":6}
                if case=="attempts":w._recovery_attempts.clear()
                if case=="rack":w.state.dirty_rack_slot=1
                if case=="extend":w.state._deadline+=1
                if case=="next_game":w.state.game+=1
                if case=="sold":w.backend.counts["sells"]+=1
                if case=="withdraw_round":w._shop_withdraw.turn=(0,6,*w._shop_withdraw.turn[2:])
                if case=="shorter":
                    w.state._deadline=perf_counter()+10
                    w.io_decide()
                    self.assertEqual(w.command,{"name":"ready"})
                    self.assertNotIn("shopNoField",w.row)
                    continue
                if case=="repeated":
                    w.io_decide()
                    w.state.dirty_areas=["board","temp","hand"]
                    w._shop_rescan=((0,7),ready_context(w,w.observed),3)
                    with self.assertRaises(RuntimeError):
                        w.refresh_holdings(w.observed,dict(stageId=w.state.stage_id,deployField="normal"))
                    continue
                with self.assertRaises(RuntimeError):w.io_decide()

    def test_recheck_native_boundary(self):
        for branch in ("available","withdrawn"):
            for case in ("command_id","counts","reply","read"):
                with self.subTest(branch=branch,case=case):
                    w=Worker(self.sc,branch)
                    w.io_decide()
                    if case=="command_id":w.row["commandId"]="0"*32
                    if case=="counts":w.backend.counts["buys"]+=1
                    if case=="reply":w.row["alphaArk"]["probability"]=0
                    if case=="read":
                        before=w.state._deadline
                        w.state.dirty_areas=["board","temp","hand"]
                        w.refresh_holdings(w.observed,dict(stageId=w.state.stage_id,deployField="normal"),force=True)
                        w.state._deadline=before
                    with patch.object(MoveGuard,"io_move") as move, patch.object(Live,"io_ready") as ready:
                        with self.assertRaises(RuntimeError):
                            (w.io_move if branch=="available" else w.io_ready)()
                        move.assert_not_called()
                        ready.assert_not_called()

    def test_clock_and_distinct_offer(self):
        for case,expected in [("tight","ready"),("different","buy")]:
            with self.subTest(case=case):
                w=Worker(self.sc,case)
                w.io_decide()
                self.assertEqual(w.command["name"],expected)
                self.assertNotIn("shopField",w.row["alphaArk"])

    def test_invalid_reply(self):
        original=dc.Sidecar.request
        for case in "wrong_uid occupied foreign bad_score spoof dirty shift deadline".split():
            with self.subTest(case=case):
                w=Worker(self.sc,case)
                def intercept(sc,op,state,**kw):
                    result=original(sc,op,state,**kw)
                    a=result["shopBackup"]
                    if case=="wrong_uid": a["action"]["uid"]=99
                    if case=="occupied": a["action"]["to"].update(row=9,col=3)
                    if case=="foreign": a["action"]["to"].update(row=33,col=0)
                    if case=="bad_score":a["probability"]=1
                    if case=="spoof":result["id"]-=1
                    if case=="dirty":w.state.dirty_areas=["hand"]
                    if case=="shift":w.observed["self"]["funds"]-=1
                    if case=="deadline":w.state._deadline=perf_counter()+15
                    return result
                with patch.object(dc.Sidecar,"request",intercept), self.assertRaises(RuntimeError):
                    w.io_decide()
                self.assertEqual(w.backend.fielded,set())
                self.assertEqual(w.backend.counts["buys"],0)

    def test_changed_before_move(self):
        for case in "stale occupied removed direction".split():
            with self.subTest(case=case):
                w=Worker(self.sc,case)
                w.io_decide()
                if case=="stale": w.state._deadline=perf_counter()+10
                if case=="occupied": w.track.board["9,8"]=w.track.hand[9]
                if case=="removed": w.track.hand[9]=None
                if case=="direction": w.command["dir"]="LEFT"
                with patch.object(MoveGuard,"io_move") as move:
                    with self.assertRaises(RuntimeError):w.io_move()
                    move.assert_not_called()


if __name__=="__main__":
    unittest.main()
