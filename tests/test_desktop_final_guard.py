"""Real desktop predictions, generated end/ready evidence. No controller."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment055")).resolve()
ARCHIVE = ROOT/"runs/desktop/assessment055/cores/fixtures"
sys.path.insert(0,str(ROOT/"tests"))
from test_desktop_alliance import DesktopSidecar,KIT,make_worker,request,RULES
import desktop_final_guard as final
from desktop_core_guard import observe_core_guard
from desktop_joint_audit import _core_evidence
from harness.catalog import load,NEWSIM_CATALOG,NEWSIM_VERSION


def pair(file):
    t=json.loads(file.read_bytes())
    before=[s for s in t["log"] if s["round"]==14][-1]
    after=next(s for s in t["log"] if s["step"]==t["interventionStep"])
    assert before["original"]==dict(kind="end") and after["original"]["kind"]=="sell"
    return t["style"],before,after


def result(state,command):
    rnd=state["match"]["round"]
    proof=dict(round=rnd,modeId=final.MODE,signal="Battle.LeaderActive",confirmedPrompt=False,
               clicks=1,hudSeconds=[31,30],clickBudgetMs=29800)
    ready=dict(submitted=True,startedRound=rnd,readyProof=proof)
    if command=="ready":
        return ready
    assert command=="end"
    ids=[p["uid"] for p in state["self"]["board"]]
    return dict(ready=ready,rosterSource="alpha-ark",rosterUids=ids,sidecar=dict(ops=[]),
                layout=dict(stageId=state["match"]["stageId"],round=rnd,board=[dict(uid=i) for i in ids],actions=[]))


def prep(view):
    stage=view["match"]["stageId"]
    return NS(state=NS(mode_id=final.MODE,game=7,round=14,band_id=final.BAND,dirty_areas=[],
                       reconnecting=False,stage_id=stage),a=NS(multi=True))


def prior(before):
    view=before["fixture"]["state"]
    return dict(decision="prep",round=14,commandId="offline-14",command=dict(name="end"),
                state=view,result=result(view,"end"))


class GuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gd=load(NEWSIM_CATALOG).for_mode(final.MODE)

    def setUp(self):
        self.sid,old,cur=pair(ARCHIVE/"449027500.json")
        self.p=prior(old)
        self.live=live=prep(self.p["state"])
        live.style=RULES[self.sid]
        live.gd=self.gd
        self.view=cur["fixture"]["state"]
        self.uid=cur["original"]["uid"]

    def test_bound_only_after_confirmed_ready(self):
        live=self.live
        final.observe(live,self.p)
        self.assertEqual(live._formed_last,(7,self.sid,live.state.stage_id,"offline-14"))
        for fault in ("duplicate","noClock","late","expired","foreign","wrongRound","changedRoster","tail",
                      "inactive","wrongCount","dirty","reconnect","missingCommand","noProof","failedLayer"):
            with self.subTest(fault=fault):
                live.state.dirty_areas=[]
                live.state.reconnecting=False
                p=deepcopy(self.p)
                r=p["result"]; proof=r["ready"]["readyProof"]
                bonds=p["state"]["self"]["bonds"]
                b=next(x for x in bonds if x["bondId"]=="sargonShip")
                if fault=="duplicate": proof["clicks"]=2
                if fault=="noClock": proof.pop("hudSeconds")
                if fault=="late": proof["clickBudgetMs"]=2999
                if fault=="expired": proof["hudSeconds"]=[4,1]
                if fault=="foreign": proof["modeId"]="mode_multi_funny"
                if fault=="wrongRound": proof["round"]=13
                if fault=="changedRoster": r["rosterUids"].pop()
                if fault=="tail": r["tail"]=[1]
                if fault=="inactive": b["active"]=False
                if fault=="wrongCount": b["count"]+=1
                if fault=="dirty": live.state.dirty_areas=["hand"]
                if fault=="reconnect": live.state.reconnecting=True
                if fault=="missingCommand": p.pop("commandId")
                if fault=="noProof": r["ready"].pop("readyProof")
                if fault=="failedLayer": b["layerReadFailed"]=True
                final.observe(live,p)
                self.assertIsNone(live._formed_last)

    def test_break_clears_evidence(self):
        for name in final.BREAKS:
            final.observe(self.live,self.p)
            final.observe(self.live,dict(decision=name))
            self.assertIsNone(self.live._formed_last)

    def test_only_unique_sale_that_breaks_formation(self):
        for file in ARCHIVE.glob("4*.json"):
            sid,_,step=pair(file)
            view=step["fixture"]["state"]
            uid=step["original"]["uid"]
            style=RULES[sid]
            self.assertTrue(final._formed(view,style,self.gd,15,uid))
            self.assertIsNone(final._formed(view,style,self.gd,15,-1))
            for k,v in (("lp",7),("bandId","band_amiya"),("deployCount",7),("canReady",False)):
                damaged=deepcopy(view); damaged["self"][k]=v
                self.assertIsNone(final._formed(damaged,style,self.gd,15,uid))
        board=self.view["self"]["board"]
        self.assertIsNone(final._formed(self.view,self.live.style,self.gd,15,board[4]["uid"]))
        self.view["self"]["hand"][0]=dict(board[1],uid=999)
        self.assertIsNone(final._formed(self.view,self.live.style,self.gd,15,self.uid))


def replay():
    sys.argv=sys.argv[:1]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness.decision import checkpoint_backend
    model=KIT/"models/alpha-ark/econ-v0.3.0"
    catalog=load(NEWSIM_CATALOG)
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=NEWSIM_VERSION,**checkpoint_backend(model).engine_options)
    rows=[]
    try:
        worker=make_worker(model,catalog,sc)
        for file in sorted(ARCHIVE.glob("4*.json")):
            sid,old,cur=pair(file)
            for device in ("adb","pc"):
                req=request(dict(style=sid,first=cur),device,False)
                data=cur["fixture"]
                def setup():
                    w=worker(data,RULES[sid],req,seconds=data["left"],prior=False)
                    # Native track omits the simulator's null ownerUid on unowned pieces.
                    own=w.observed["self"]
                    for k,values in w.track.to_screen(include_overflow=True)["self"].items():
                        if k not in ("board","hand","temp"):
                            continue
                        assert len(values)==len(own[k])
                        for a,b in zip(values,own[k]):
                            assert (a==b or a and b and dict(a,ownerUid=None)==b and "ownerUid" not in a),(a,b)
                        own[k]=values
                    return w
                plain=setup()
                plain.io_decide()
                assert plain.row["alphaArk"]["action"]==cur["original"] and plain.command["name"]=="sell"
                live=setup()
                p=prior(old)
                s=live.state
                s.round=14
                final.observe(live,p)
                assert live._formed_last is not None
                s.round=15
                live.io_decide()
                row=live.row
                print(file.stem,device,cur["original"],live.command,row.get("coreGuard"),flush=True)
                assert row["alphaArk"]["action"]==cur["original"] and row["proposedCommand"]==plain.command
                assert live.command["name"] in ("end","ready") and live.backend.counts["sells"]==plain.backend.counts["sells"]-1
                assert row["coreGuard"]["reason"]=="finalFormationLoss" and row["coreGuard"]["status"]=="pending"
                row["result"]=result(row["state"],live.command["name"])
                assert observe_core_guard(live,row) and row["coreGuard"]["status"]=="confirmed"
                assert _core_evidence(row,[p,row],sid,final.MODE)
                assert not _core_evidence(row,[row],sid,final.MODE)
                assert not _core_evidence(row,[p,dict(decision="prep cutoff"),row],sid,final.MODE)
                assert not _core_evidence(row,[p,row],"court",final.MODE)
                forged=deepcopy(row); forged["priorFormationId"]="another"
                assert not _core_evidence(forged,[p,forged],sid,final.MODE)
                for fault in ("game","mismatch","conflict","short","other","stale","dirty"):
                    altered=setup()
                    altered._formed_last=live._formed_last
                    if fault=="game": altered._formed_last=(8,*live._formed_last[1:])
                    if fault=="conflict": altered.core_conflicts={999999:"unverified"}
                    if fault=="other": altered._formed_last=(7,"court",*live._formed_last[2:])
                    if fault=="stale": altered.state.holdings_round=14
                    if fault=="dirty": altered.state.dirty_areas=["board"]
                    def check_sale():
                        v=deepcopy(row["state"])
                        altered.model_state=v
                        altered.row=dict(row,state=v,commandId="alternate")
                        altered.command=plain.command
                        if fault=="short": altered.row["timeLeftSec"]=altered.row["reserveSec"]+2
                        if fault=="mismatch": altered.observed["self"]["bonds"]=[]
                        return final.loss(altered,v,row["coreGuard"]["uid"],row["coreGuard"]["name"],
                                          getattr(altered,"core_conflicts",None))
                    if fault!="dirty":
                        assert not check_sale(),fault
                    else:
                        altered.io_decide()
                        assert altered.command==plain.command
                rows.append(dict(file=file.name,sha256=sha256(file.read_bytes()).hexdigest(),style=sid,device=device,
                         name=row["coreGuard"]["name"],original=plain.command,protected=live.command,
                         leftSec=row["timeLeftSec"],reserveSec=row["reserveSec"],verifiedByAudit=True))
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()
    assert len(rows)==8
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/"final-guard.json").write_text(json.dumps(dict(offline=True,verifiedLive=False,deviceInputs=0,
        notice="R14 ready, R15 execution and both receipts simulated. R15 decision uses desktop AlphaArk 0.3.0.",
        rejectedPerPair=11,rows=rows),ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    if sys.argv[1:]==["--policy"]:
        replay()
    else:
        unittest.main()
