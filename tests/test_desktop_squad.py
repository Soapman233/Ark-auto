"""Use the packaged economy network and the production command decoder. No controller."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
OUT=ROOT/"runs/desktop/assessment052-squad"
sys.path[:0]=[str(APP/"tools"),str(KIT)]
import desktop_squad as squad
from desktop_candidates import DesktopSidecar
from desktop_worker import DesktopLive,JointClock

styles=json.loads((APP/"client/data/styles.json").read_bytes())
def sample(name="court-buy-yes"):
    data=json.loads((OUT/"fixtures"/(name+".json")).read_bytes())
    style=next(s for s in styles if s["id"]==data["style"])
    st=data["state"]
    req=dict(style=style["id"],mode="joint",device="adb",modeId=st["config"]["modeId"],
        stageId=st["match"]["stageId"],round=st["match"]["round"],commander=st["self"]["bandId"],squad10=True)
    return data,style,req

def check_command(live, data, decoded):
    """Keep model output separate from a verified desktop override."""
    own = data["state"]["self"]
    if decoded["name"] == "equip" and own["deployField"] in ("bossLeft", "bossRight"):
        from desktop_joint_audit import _rack_ready
        assert live.row["proposedCommand"] == decoded
        assert _rack_ready(live.row), (live.row.get("rackGuard"), live.row.get("decisionSource"))
        assert live.command == {"name":"ready"} and live.action is None
    else:
        assert "rackGuard" not in live.row and live.command == decoded


class Validation(unittest.TestCase):
    def test_wrong_match(self):
        _,s,req=sample()
        for k,v in (("device","remote"),("commander","band_amiya"),("mode","solo"),("modeId","mode_multi_funny"),
                    ("stageId",""),("round",True),("squad10",1),("replay",True),("start","jointBriefing")):
            with self.subTest(k=k), self.assertRaises(ValueError):
                squad.load(dict(req,**{k:v}),s,NS(doc={}))
        self.assertIsNone(squad.load(dict(req,squad10=False),s,NS(doc={})))
    def test_changed_weights(self):
        with self.assertRaises(ValueError):
            squad.Specialist(Path(__file__),{},{})

def make_worker(model,catalog,sc,*,backend_factory=None):
    """Shared offline decision path. Never connects an emulator or a game window."""
    from harness.live import Live
    from harness.core.checkpoint import GameState
    from harness.core.track import Track
    from harness.decision import checkpoint_backend
    class SimulatedReady:
        def flow(self,action,*,screen_tasks=None,**kw):
            assert action=="ready-battle"
            r=kw["expected_round"]
            self.tasker.screen_recognizers.desktop_ready_proof=dict(round=r,clicks=1,
                confirmedPrompt=False,signal="Battle.LeaderActive" if r==14 else "Battle.Active")
            return dict(submitted=True,startedRound=r)
    class Worker(DesktopLive,SimulatedReady,Live):
        def __init__(self,data,style,req,seconds=100,prior=True):
            self.style=style
            self.req=req
            self.report=NS(doc={})
            self.squad10=squad.load(req,style,self.report)
            view=deepcopy(data["state"])
            self.observed,self._shop_open=view,True
            rnd=req["round"]
            kw=data["kw"]
            stats=kw["stats"]
            self.state=GameState(game=7,round=rnd,prep_round=rnd,clock_round=rnd,holdings_round=rnd,
                        stage_id=req["stageId"],mode_id=req["modeId"],band_id=req["commander"])
            self.state.actions=stats["steps"]
            self.state.freezes=int(kw["frozen"])
            self.state.sold_bases=list(data.get("sold",[]))
            self._biased_round=rnd if data.get("biased",False) else None
            self.a=NS(multi=True)
            self.clock=JointClock(pc=req["device"]=="pc")
            self.gd=catalog.for_mode(req["modeId"])
            self.track=Track(self.gd,legacy_equip_snapshot=False)
            self.track.calibrate(view)
            # Preserve the simulation's UID namespace and any recorded purchase
            # rounds. Track.calibrate alone treats all acquisition times as unknown.
            own=view["self"]
            def restore(tracked,p):
                tracked.uid=p["uid"]
                if "boughtRound" in p:
                    tracked.bought=p["boughtRound"]
            for area in ("hand","temp"):
                for tracked,p in zip(getattr(self.track,area),own[area]):
                    if p:restore(tracked,p)
            for p in own["board"]:
                restore(self.track.board[f"{p['row']},{p['col']}"],p)
            self.state.start_uids=sorted(self._uids())
            factory=backend_factory if backend_factory is not None else checkpoint_backend
            self.backend,self.sc=factory(model),sc
            self.backend.turn=(7,rnd)
            self.backend.counts={k:stats[k] for k in ("buys","sells","refreshes")}
            self.backend.fielded=set(kw["fielded"])
            self.backend.benched=set(kw["benched"])
            self.guard,self.events,self.save,self.choice_source=Mock(),Mock(),Mock(),None
            self.facts=dict(multi=True,screen="preparation")
            self.state._deadline=perf_counter()+seconds
            if self.squad10 and prior:
                # Reconstruct only the previous HP and ready input required by
                # the real session hooks. No input controller exists here.
                previous=deepcopy(view)
                previous["match"]["round"]=rnd-1
                previous["self"]["lp"]=data["priorLp"]
                self.state.round=self.state.prep_round=self.state.holdings_round=self.state.clock_round=rnd-1
                self.tasker=NS(screen_recognizers=NS())
                with squad.decision(self):
                    squad.prepare(sc,previous,"econ")
                self.flow("ready-battle",expected_round=rnd-1)
                assert self.squad10.previous==(7,rnd-1,data["priorLp"])
                self.state.round=self.state.prep_round=self.state.holdings_round=self.state.clock_round=rnd
            if kw["phase"]=="offer":
                shop=self.observed["self"]["shop"]
                shop.update(slots=shop.pop("rewardOffer")["slots"],rewardPending=True)
                self.facts.update(rewardKind="chess",rewardVisible=True)
        def screen_state(self,observation,**kwargs):
            return deepcopy(observation)
        def preparation_view(self,**kwargs):
            return deepcopy(self.observed)
    return Worker

def replay():
    sys.argv=sys.argv[:1]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness.catalog import load, NEWSIM_VERSION
    from harness.decision import checkpoint_backend
    from harness.adapters.alpha import decode
    model=KIT/"models/alpha-ark/econ-v0.3.0"
    catalog=load()
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=NEWSIM_VERSION,
                      **checkpoint_backend(model).engine_options)
    out=dict(offline=True,deviceInputs=0,verifiedLive=False,model=squad.HASH,
             previousReady="simulated",records=[])
    try:
        Worker=make_worker(model,catalog,sc)
        for device in ["adb","pc"]:
            for name in ("court-buy-yes","leithanien-buy-no","adapted-leithanien-buy-yes","adapted-court-protect-yes","court-protect-yes",
                         "adapted-court-offer-yes","adapted-court-offer-no"):
                data,style,req=sample(name)
                req["device"]=device
                expected=data["expected"]
                for condition in (["on","off","noPrevious","short","unconfirmed","dirty"] if name=="court-buy-yes" else ["on","off"]):
                    active=condition!="off"
                    live=Worker(data,style,dict(req,squad10=active),seconds=32 if condition=="short" else 100,
                                prior=condition!="noPrevious")
                    if condition=="dirty":live.state.dirty_areas=["hand"]
                    if condition=="unconfirmed":
                        card=live.observed["self"]["shop"]["slots"][0]
                        live._unconfirmed_card=(7,req["round"],live.observed["self"]["shop"]["level"],0,card["id"],card["price"])
                    if data["kw"]["phase"]=="offer":
                        live.io_reward_decide()
                        assert live.reward_slot==live.command["slot"] and live.offer==live.observed["self"]["shop"]["slots"][live.reward_slot]
                    else:
                        live.io_decide()
                    prediction=live.row["alphaArk"]
                    detail=prediction.get("squad10")
                    action=prediction["action"]
                    print(device,name,condition,action,live.command,live.report.doc.get("squad10Summary"),flush=True)
                    scored=condition in ("on","short","unconfirmed")
                    assert bool(detail)==scored,(live.report.doc,expected)
                    if scored:
                        assert detail["original"]==expected["original"] and detail["alternative"]==expected["proposed"]
                        assert detail["features"]==expected["x"] and abs(detail["score"]-expected["score"])<1e-8
                        assert detail["accepted"]==(condition=="on" and expected["accept"])
                    taken=condition=="on" and expected["accept"]
                    assert action==expected["proposed" if taken else "original"]
                    assert abs(prediction["probability"]-expected["chosenProbability" if taken else "probability"])<1e-8
                    assert prediction["count"]==expected["count"] and abs(prediction["value"]-expected["value"])<1e-8
                    if condition!="short":check_command(live, data, decode(action,data["state"]["self"])[1])
                    for op,k in (("buy","buys"),("sell","sells"),("refresh","refreshes")):
                        assert live.backend.counts[k]==data["kw"]["stats"][k]+int(action["kind"]==op)
                    out["records"].append(dict(name=name,condition=condition,device=device,command=live.command,
                        inferMs=live.row["inferMs"],summary=live.report.doc.get("squad10Summary"),decision=detail))
        assert not squad._current.get()
        replay_dir=Path(os.environ.get("ARK_REPLAY_OUTPUT",OUT))
        replay_dir.mkdir(exist_ok=True,parents=True)
        (replay_dir/("source.json" if APP==ROOT else "bundle.json")).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()

if __name__=="__main__":
    if "--policy" in sys.argv: replay()
    else: unittest.main()
