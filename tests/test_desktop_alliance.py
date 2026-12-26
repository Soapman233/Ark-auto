"""Run real desktop decisions against fixed simulated states. No device or controller."""
from copy import deepcopy
from hashlib import sha256
import json
from math import isclose, isfinite
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment053")).resolve()
SAMPLES = ROOT/"runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus"
RECORDED = ROOT/"runs/desktop/assessment053/parity/corrected"
sys.path.insert(0,str(ROOT/"tests"))
from test_desktop_squad import KIT, make_worker, DesktopSidecar, squad, styles
import desktop_alliance as alliance

IDS = "court assist xiexu sargon leithanien vision siracusa kjerag ursus precision victoria iberia yan".split()
RULES = {s["id"]:s for s in styles if s["status"]=="rules"}
MODE, BAND = "mode_multi_abyss", "band_bonus"


def fixture(sid, batch=0, split="train"):
    """Pin the first batch, even when the adapter disagrees with training."""
    start = (446000000 if split=="train" else 449000000) + 500*(batch*len(IDS)+IDS.index(sid))
    path = SAMPLES/f"{start}.json"
    if not path.is_file():
        raise FileNotFoundError(f"缺少 {sid} 离线训练回放样本 {path}")
    row = json.loads(path.read_bytes())
    assert (row["style"], row["start"], row["split"], row["mode"], row["band"]) == (
        sid, start, split, MODE, BAND)
    first = row["first"]
    if not first or not first.get("fixture"):
        raise ValueError(f"{path} 缺少首个分歧的状态")
    data = first["fixture"]
    st = data["state"]
    assert st["config"]["modeId"] == MODE and st["self"]["bandId"] == BAND
    assert st["match"]["round"] == first["round"] and st["match"]["stageId"] == row["opening"]["stage"]
    assert isinstance(data["sold"], list) and type(data["biased"]) is bool and data["left"] > 0
    assert len(first["x"]) == len(alliance.FEATURES) and all(map(isfinite,first["x"]))
    assert first["x"][-len(IDS):] == [int(i==sid) for i in IDS]
    return row


def recaptured(sid,gd,batch=0,split="train"):
    """Verify only purchase rounds and visible pre-action loadouts were added."""
    original=fixture(sid,batch,split)
    path=RECORDED/f"{original['start']}.json"
    if not path.is_file():
        raise FileNotFoundError(f"缺少 {sid} 同种子复采，请检查 {path}")
    row=json.loads(path.read_bytes())
    stripped=deepcopy(row)
    provenance=stripped.pop("provenance")
    assert provenance["seed"]==original["seed"]
    assert provenance["originalSha256"]==sha256((SAMPLES/path.name).read_bytes()).hexdigest()
    assert provenance["source"]==(SAMPLES/path.name).relative_to(ROOT).as_posix()
    own=stripped["first"]["fixture"]["state"]["self"]
    additions=[]
    for area in ("hand","temp","board"):
        for p in own[area]:
            if p and "boughtRound" in p:
                rnd=p.pop("boughtRound")
                assert type(rnd) is int and 1<=rnd<=original["first"]["round"]
                additions.append(dict(area=area,uid=p["uid"],boughtRound=rnd))
    assert len(additions)==provenance["addedBoughtRounds"]
    diy=own.pop("diy",{})
    assert sorted(diy)==sorted(provenance.get("observedDiy",[]))
    if diy:
        shop=own["shop"]
        groups=[own["hand"],own["temp"],own["board"],shop["slots"],(shop.get("rewardOffer") or {}).get("slots",[])]
        visible={gd.base_id_of(p["id"]) for group in groups for p in group if p}
        assert diy.keys()<=visible and provenance["diySource"]
    assert stripped==original, f"{sid} 除购入回合和可见自编配置外，还有其他字段发生了变化"
    return row,dict(style=sid,sha256=sha256(path.read_bytes()).hexdigest(),
                    provenance=provenance,addedFields=additions,observedLoadouts=diy)


def request(row, device, enabled):
    st = row["first"]["fixture"]["state"]
    return dict(style=row["style"], device=device, mode="joint", modeId=st["config"]["modeId"],
                round=st["match"]["round"], stageId=st["match"]["stageId"],
                commander=st["self"]["bandId"], squad10=False, alliance13=enabled)


class Validation(unittest.TestCase):
    def test_fixed_fixtures_match_shipped_styles_and_model(self):
        model = alliance.weights()
        self.assertEqual(set(IDS),set(RULES))
        self.assertEqual(IDS,alliance.IDS)
        self.assertEqual(model["policy"],"score-only")
        self.assertEqual(len(alliance.FEATURES),37)
        self.assertEqual(alliance.INPUTS,[name for name in alliance.FEATURES if name!="gap"])
        self.assertEqual(model["schema"],alliance.INPUTS)
        self.assertEqual(len(model["weights"]),36)
        self.assertEqual(sha256((APP/"client/data/alliance-13.json").read_bytes()).hexdigest(),alliance.HASH)
        for sid in IDS:
            row = fixture(sid)
            self.assertEqual(row["probe"],model["probe"])
            self.assertGreater(model["counts"][sid],0)
            report = NS(doc={})
            scorer = squad.load(request(row,"adb",True),RULES[sid],report)
            self.assertIsNone(scorer.previous)
            self.assertEqual(report.doc["alliance13Scored"],0)
            self.assertTrue(report.doc["alliance13Enabled"])
            self.assertIsNone(squad.load(request(row,"pc",False),RULES[sid],NS(doc={})))

    def test_incompatible_inputs(self):
        req = request(fixture("court"),"adb",True)
        style = RULES["court"]
        for key,value in (("squad10", True), ("alliance13",1), ("device","remote"), ("mode","solo"),
                          ("modeId","mode_multi_funny"), ("commander","band_sargon"), ("style","assist"),
                          ("replay",True), ("round",True), ("stageId",""), ("finishLayoutOnly",True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                squad.load(dict(req,**{key:value}),style,NS(doc={}))
        with self.assertRaises(ValueError):
            squad.load(req,dict(style,core=[]),NS(doc={}))


def run_one(worker,sc,row,device,enabled):
    """Observe the exact request to the real sidecar, including preparation counters."""
    sid = row["style"]
    data = row["first"]["fixture"]
    live = worker(data,RULES[sid],request(row,device,enabled),seconds=data["left"],prior=False)
    assert (live.squad10 is not None)==enabled
    assert live.state.sold_bases == data["sold"]
    assert (live._biased_round == live.state.round) == data["biased"]
    def acquired(own):
        return {p["uid"]:p["boughtRound"] for area in ("hand","temp","board")
                for p in own[area] if p and "boughtRound" in p}
    assert acquired(live.track.to_screen(include_overflow=True)["self"])==acquired(data["state"]["self"])
    original = sc.request
    captured = []
    def trace(op,state,**kw):
        if op=="alphaArk":
            captured.append((deepcopy(state),deepcopy(kw)))
        return original(op,state,**kw)
    with patch.object(sc,"request",trace):
        if data["kw"]["phase"]=="offer":
            live.io_reward_decide()
            assert live.reward_slot == live.command["slot"]
            assert live.offer == live.observed["self"]["shop"]["slots"][live.reward_slot]
        else:
            live.io_decide()
    assert not squad._current.get()
    [(state,kw)] = captured
    expected = deepcopy(data["kw"])
    for key in ("fielded","benched"):
        expected[key] = sorted(set(expected[key]))
    assert kw.pop("path")==str(live.backend.policy.checkpoint) and kw==expected, (sid,kw,expected)
    target = deepcopy(data["state"])
    if kw["phase"]=="offer":
        # At an offer the desktop sees reward cards, not the covered shop row.
        target["self"]["shop"].update(slots=[],rewardPending=True)
        slots=target["self"]["shop"]["rewardOffer"]["slots"]
        slots.extend([None]*(6-len(slots)))
    assert state==target,sid
    result = dict(live.row["alphaArk"])
    result.pop("id",None)  # IPC sequence number is different for each request.
    detail = result.pop("alliance13",None)
    assert "squad10" not in result
    doc = live.report.doc
    if enabled:
        assert live.squad10.previous is None
        assert doc.get("alliance13Enabled") is True and doc["alliance13Sha256"]==alliance.HASH
        assert doc["alliance13Scored"]==int(detail is not None) and doc.get("alliance13Summary")
        assert doc.get("alliance13Last")==detail
    else:
        assert detail is None and not any(k.startswith("alliance13") for k in doc)
    base = dict(prediction=result,command=live.command,action=live.action,
                source=live.row.get("decisionSource"),counts=live.backend.counts,
                fielded=sorted(live.backend.fielded),benched=sorted(live.backend.benched),
                biased=live._biased_round,sold=live.state.sold_bases)
    return base,dict(enabled=enabled,inferMs=live.row["inferMs"],summary=doc.get("alliance13Summary"),
                     decision=detail)


def compare(worker,sc,model,row,device,batch):
    sid, first = row["style"],row["first"]
    data = first["fixture"]
    base, off = run_one(worker,sc,row,device,False)
    online, on = run_one(worker,sc,row,device,True)
    assert base==online,(sid,device,base,online)
    action,detail = base["prediction"]["action"],on["decision"]
    expected = {k:v for k,v in first.items() if k!="fixture"}
    result = dict(style=sid,device=device,batch=batch,start=row["start"],seed=row["seed"],
                  originalMatchesTraining=action==first["original"],unchanged=True,
                  off=off,on=on,desktop=base,training=expected,scored=detail is not None,
                  stateVerified=True,statsVerified=True,offerOverlay=data["kw"]["phase"]=="offer")
    if action!=first["original"]:
        # Isolate Python adaptation from shadow reconstruction. Keep the discrepancy.
        from harness.decision import checkpoint_backend
        backend = checkpoint_backend(KIT/"models/alpha-ark/econ-v0.3.0")
        direct = backend.policy.predict(sc,data["state"],**data["kw"])
        result["directFixture"] = {k:direct[k] for k in ("action","count","probability","value")}
        result["directMatchesDesktop"] = direct["action"]==action
    if detail is not None:
        x=detail["features"]
        assert (detail["style"],detail["round"],detail["phase"])==(sid,first["round"],data["kw"]["phase"])
        assert detail["plan"]=="alliance-13" and detail["sha256"]==alliance.HASH
        assert detail["accepted"] is False and detail["original"]==action and action!=detail["alternative"]
        assert len(x)==len(alliance.FEATURES) and x[-len(IDS):]==[int(i==sid) for i in IDS]
        # Keep the raw gap for diagnosing the shadow engine. It is not a
        # model input. Build the expected projection independently by name.
        training=dict(zip(alliance.FEATURES,first["x"]))
        desktop=dict(zip(alliance.FEATURES,x))
        assert model["schema"]==alliance.INPUTS==[k for k in alliance.FEATURES if k!="gap"]
        inputs=[desktop[k] for k in model["schema"]]
        expected_inputs=[training[k] for k in model["schema"]]
        assert inputs==detail["modelInputs"] and len(inputs)==len(model["weights"])==36
        result["modelInputsMatchTraining"]=inputs==expected_inputs
        score=sum(w*v for w,v in zip(model["weights"],inputs))
        assert isfinite(score) and isclose(detail["score"],score,rel_tol=1e-10,abs_tol=1e-10)
        result["scoreForTrainingInputs"]=sum(w*v for w,v in zip(model["weights"],expected_inputs))
        assert detail["wouldChange"]==(score>model["threshold"])
        result["featureDifferences"] = {k:dict(training=a,desktop=b)
            for k,a,b in zip(alliance.FEATURES,first["x"],x) if a!=b}
        alternative = dict(detail["alternative"])
        if alternative["kind"]=="field" and "to" not in first["action"]:
            # The training action only has a UID. Preserve the desktop tile
            # in the report and check it independently against the snapshot.
            dest = alternative.pop("to")
            own = data["state"]["self"]
            assert dest["area"]=="board" and f"{dest['row']},{dest['col']}" in own["deployTiles"]
            assert not any((p["row"],p["col"])==(dest["row"],dest["col"]) for p in own["board"])
            result["desktopAddedTarget"]=dest
        result["proposalMatchesTraining"] = (
            (detail["kind"],detail["name"],alternative) ==
            (first["proposal"],first["name"],first["action"]))
    return result


def held_out(worker,sc,model,gd,devices):
    # Never discard an action mismatch. Holdout states are read only after
    # fitting, and cannot be used to change the bundle's decision threshold.
    results=[]
    skipped=[]
    for batch in range(8):
        for i,sid in enumerate(IDS):
            start=449000000+(batch*len(IDS)+i)*500
            raw=json.loads((SAMPLES/f"{start}.json").read_bytes())
            assert (raw["split"],raw["style"],raw["probe"])==("valid",sid,model["probe"])
            if not raw["first"]:
                assert raw["guided"] is None
                skipped.append(start)
                continue
            row,_=recaptured(sid,gd,batch,"valid")
            for dev in devices:
                item=compare(worker,sc,model,row,dev,batch)
                item["exact"]=bool(item["originalMatchesTraining"] and item.get("proposalMatchesTraining")
                                   and item.get("modelInputsMatchTraining"))
                results.append(item)
    assert len(results)+len(skipped)*2==208
    assert all(r["unchanged"] for r in results)
    exact=sum(r["exact"] for r in results)
    report=dict(model=alliance.HASH,offline=True,deviceInputs=0,verifiedLive=False,openings=104,
                noCandidate=skipped,decisions=2*len(results),pairs=len(results),exact=exact,
                scored=sum(r["scored"] for r in results),
                perStyle={sid:dict(pairs=sum(r["style"]==sid for r in results),
                    exact=sum(r["style"]==sid and r["exact"] for r in results)) for sid in IDS},
                records=results)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"alliance-holdout.json").write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2),encoding="utf8")
    print("Held out",exact,"/",len(results),report["perStyle"])


def replay(holdout=False):
    sys.argv=sys.argv[:1]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness.catalog import load, NEWSIM_VERSION
    from harness.decision import checkpoint_backend
    model=alliance.weights()
    assert set(IDS)==set(RULES) and IDS==alliance.IDS
    path=KIT/"models/alpha-ark/econ-v0.3.0"
    catalog=load()
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=NEWSIM_VERSION,
                      **checkpoint_backend(path).engine_options)
    records, corrected, sources = [], [], []
    devices=("adb","pc")
    try:
        worker=make_worker(path,catalog,sc)
        if holdout:
            return held_out(worker,sc,model,catalog.for_mode(MODE),devices)
        # Always retain all 13 first cases. Two fixed later cases exercise the
        # styles whose first adapter decision diverged in the original replay.
        for batch,ids in ((0,IDS),(1,["assist","ursus"])):
            for sid in ids:
                row=fixture(sid,batch)
                assert row["probe"]==model["probe"]
                for device in devices:
                    r=compare(worker,sc,model,row,device,batch)
                    records.append(r)
                    print(device,row["start"],sid,r["desktop"]["prediction"]["action"],r["on"]["summary"],flush=True)
        for sid in IDS:
            row, source=recaptured(sid,catalog.for_mode(MODE))
            sources.append(source)
            for device in devices:
                result=compare(worker,sc,model,row,device,0)
                before=next(r for r in records if r["style"]==sid and r["batch"]==0 and r["device"]==device)
                result["actionBeforeRecapture"]=before["desktop"]["prediction"]["action"]
                corrected.append(result)
                print("recaptured",device,sid,result["desktop"]["prediction"]["action"],
                      result["on"]["summary"],result.get("featureDifferences"),flush=True)
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()
    primary=[r for r in records if r["batch"]==0]
    coverage={d:sorted({r["style"] for r in records if r["device"]==d and r["scored"]}) for d in devices}
    recapture=dict(pairs=len(corrected),decisions=2*len(corrected),
                   unchangedPairs=sum(r["unchanged"] for r in corrected),
                   scored=sum(r["scored"] for r in corrected),
                   originalMatches=sum(r["originalMatchesTraining"] for r in corrected),
                   proposalMatches=sum(r.get("proposalMatchesTraining",False) for r in corrected),
                   exactRawFeatures=sum(r.get("featureDifferences")=={} for r in corrected),
                   exactModelInputs=sum(r.get("modelInputsMatchTraining",False) for r in corrected),
                   source="Same-seed replay before the first divergence. Read ps.find(uid).piece.boughtRound and self.diy for visible base IDs only. No future observations, OCR or device input.",
                   fixtures=sources,records=corrected)
    report=dict(offline=True,deviceInputs=0,verifiedLive=False,model=alliance.HASH,policy=model["policy"],
                mode=MODE,commander=BAND,trainingFixtures=True,decisions=2*len(records),
                rawFeatureNames=alliance.FEATURES,modelInputNames=model["schema"],
                primaryPairs=len(primary),primaryScored=sum(r["scored"] for r in primary),
                primaryExactModelInputs=sum(r.get("modelInputsMatchTraining",False) for r in primary),
                primaryMismatches=[dict(style=r["style"],device=r["device"],start=r["start"])
                                   for r in primary if not r["originalMatchesTraining"]],
                unchangedPairs=sum(r["unchanged"] for r in records),scoredStyles=coverage,
                scope="First-decision integration on training fixtures. No game, screen capture, input or win-rate test.",
                records=records,recapture=recapture,totalDecisions=2*(len(records)+len(corrected)))
    OUT.mkdir(parents=True,exist_ok=True)
    dest=OUT/"alliance-policy.json"
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print(dest,report["primaryScored"],"/",report["primaryPairs"],"primary pairs",coverage)
    print("Recapture",recapture["scored"],"/",recapture["pairs"],"scored",
          recapture["exactRawFeatures"],"exact raw features",recapture["exactModelInputs"],"exact model inputs")
    assert all(set(coverage[d])==set(IDS) for d in devices),coverage
    assert all(r["scored"] for r in records if r["originalMatchesTraining"])
    assert all(r["proposalMatchesTraining"] and r["modelInputsMatchTraining"]
               for r in records if r["originalMatchesTraining"] and r["scored"])
    assert all(r["originalMatchesTraining"] and r["scored"] and r["proposalMatchesTraining"]
               and r["modelInputsMatchTraining"] for r in corrected)
    assert recapture["exactModelInputs"]==recapture["pairs"]==26


if __name__=="__main__":
    if sys.argv[1:] in (["--policy"],["--holdout"]):
        replay(sys.argv[1:]==["--holdout"])
    else:
        unittest.main()
