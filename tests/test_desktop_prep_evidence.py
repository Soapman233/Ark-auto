"""A single joint read may only describe its own decision. Standard library only."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
import desktop_prep_evidence as evidence


def ocr(name, text, score=.985):
    hit = NS(text=text, score=score)
    return NS(name=name, algorithm="OCR", hit=True, filtered_results=[hit], all_results=[hit])


def scene(device="pc"):
    pixels = NS(shape=(720, 1280, 3), dtype="uint8")
    mode = "mode_multi_abyss"
    positions = [dict(engineIndex=i, screenIndex=1-i, nameROI=[10+i], priceROI=[20+i], soldROI=[30+i])
                 for i in (1, 0)]
    reader = NS(shop_positions=lambda *args: positions, mode_records={mode: {}},
                face_keys={"first": ["A"]}, shop_catalog={"chess": {"B": {"name": "乙"}}})
    view = {"config": {"modeId": mode}, "match": {"stageId": "stage", "round": 11},
            "self": {"funds": 3, "shop": {"level": 5, "rewardPhase": False, "slots": [
                dict(kind="chess", id=k, sold=False, price=2) for k in ("A", "B")]}}}
    live = NS(reader=reader, state=NS(game=3, round=11, actions=2, mode_id=mode, stage_id="stage"),
              req=dict(mode="joint",device=device), observed=view, model_state=deepcopy(view),
              row=dict(decision="prep", commandId="first", round=11, state=deepcopy(view),
                       timeLeftSec=45, alphaArk=dict(probability=.995), prepEvidence={"stale": True}))
    reader.preparation_frame = (view, deepcopy(pixels))
    hits = {"Screen.PrepSeconds": ocr("Screen.PrepSeconds","51",.976),
            "Round.Number": ocr("Round.Number","回合11"), "Screen.Funds": ocr("Screen.Funds","3")}
    face = NS(label="first",score=.87)
    sources = {10:NS(name="Shop.Face",hit=True,filtered_results=[face],all_results=[face]),
               11:ocr("Screen.ShopCardName","乙",.93)}
    calls = []
    def run(name, image, override):
        calls.append(name)
        if name=="Shop.CardIdentity":
            result = sources[override["Screen.ShopCardName"]["roi"][0]]
            return NS(best_result=NS(sub_results=[result]))
        return ocr(name,"2" if name=="Screen.ShopCardPrice" else "NO INFO",.951)
    frame = NS(image=pixels, context=NS(run_recognition=run), results=hits, calls=calls, sources=sources,
               shop_evidence={"0":dict(source="model",confidence=.87),"1":dict(source="ocr",text="乙")})
    def original(f):
        for p in positions:
            if view["self"]["shop"]["slots"][p["engineIndex"]]["sold"]:
                f.context.run_recognition("Screen.ShopSold",f.image,{"Screen.ShopSold":{"roi":p["soldROI"]}})
                continue
            f.context.run_recognition("Shop.CardIdentity",f.image,{"Screen.ShopCardName":{"roi":p["nameROI"]}})
            if p["engineIndex"]==1:
                f.context.run_recognition("Screen.ShopCardPrice",f.image,{"Screen.ShopCardPrice":{"roi":p["priceROI"]}})
        return deepcopy(view)
    return live, frame, original


def capture(live, frame, original, seconds=51):
    start = frame.context.run_recognition
    cap = evidence.Capture(live)
    state = cap.read(original,frame,seconds)
    assert frame.context.run_recognition is start
    assert state == live.observed
    with patch.dict(sys.modules, numpy=NS(uint8="uint8",array_equal=lambda a,b:a==b)):
        cap.bind(live.observed)
    assert cap.sample is None
    return cap


class PrepEvidenceTests(unittest.TestCase):
    def test_native_scores_are_separate_from_model_and_no_extra_reads(self):
        for device in ("pc","adb"):
            live,frame,original=scene(device)
            initial=deepcopy(live.observed)
            capture(live,frame,original)
            evidence.attach(live)
            ev=live.row["prepEvidence"]
            self.assertEqual((ev["device"],ev["commandId"],ev["round"]),(device,"first",11))
            self.assertEqual((ev["seconds"],ev["secondsScore"],ev["funds"],ev["fundsScore"]),(51,.976,3,.985))
            self.assertEqual([(p["slot"],p["screenIndex"],p["source"],p["score"],p["priceScore"]) for p in ev["slots"]],
                             [(0,1,"Shop.Face",.87,None),(1,0,"Screen.ShopCardName",.93,.951)])
            self.assertEqual(frame.calls,["Shop.CardIdentity","Screen.ShopCardPrice","Shop.CardIdentity"])
            self.assertEqual(live.observed,initial)
            self.assertEqual(live.model_state,initial)
            json.dumps(live.row,allow_nan=False)
            live.row["commandId"]="again"
            evidence.attach(live)
            self.assertNotIn("prepEvidence",live.row)

    def test_sold_has_its_own_source_and_no_identity(self):
        live,frame,original=scene()
        for v in (live.observed,live.model_state,live.row["state"]):
            v["self"]["shop"]["slots"][0]=dict(sold=True)
        capture(live,frame,original)
        evidence.attach(live)
        p=live.row["prepEvidence"]["slots"][0]
        self.assertEqual((p["source"],p["score"],p["id"]),("Screen.ShopSold",.951,None))

    def test_unknown_fallback_conflicting_and_unfiltered_values_never_gain_scores(self):
        for case in ("initial","raw","fallback","ambiguous","bad","missing","foreign"):
            live,frame,original=scene()
            name="Screen.PrepSeconds"
            if case=="raw":frame.results[name].filtered_results=[]
            if case=="fallback":frame.results[name]=ocr(name,"51",.79)
            if case=="ambiguous":frame.results[name].all_results*=2
            if case=="bad":frame.results[name]=ocr(name,"51",float("nan"))
            if case=="missing":del frame.results[name]
            if case=="foreign":frame.results[name]=ocr(name,"61")
            del frame.results["Screen.Funds"]
            frame.sources[11].filtered_results=[]
            frame.shop_evidence["0"]["confidence"]=.999
            capture(live,frame,original,None if case=="initial" else 51)
            evidence.attach(live)
            ev=live.row["prepEvidence"]
            self.assertIsNone(ev["secondsScore"])
            self.assertIsNone(ev["fundsScore"])
            self.assertEqual([p["score"] for p in ev["slots"]],[None,None])
            if case=="initial":self.assertIsNone(ev["seconds"])

    def test_stale_or_different_owner_never_binds(self):
        for case in ("view","pair","action","device","round","mode","game","model","row","reward","missingId","reader"):
            with self.subTest(case=case):
                live,frame,original=scene()
                capture(live,frame,original)
                if case=="view":live.observed=deepcopy(live.observed)
                if case=="pair":live.reader.preparation_frame=deepcopy(live.reader.preparation_frame)
                if case=="action":live.state.actions+=1
                if case=="device":live.req["device"]="adb"
                if case=="round":live.state.round=12
                if case=="mode":live.req["mode"]="solo"
                if case=="game":live.state.game+=1
                if case=="model":live.model_state["self"]["shop"]["slots"][0]["id"]="C"
                if case=="row":live.row["state"]["self"]["funds"]=2
                if case=="reward":live.observed["self"]["shop"]["rewardPhase"]=True
                if case=="missingId":live.row.pop("commandId")
                if case=="reader":live.reader=deepcopy(live.reader)
                live.row.pop("prepEvidence")
                evidence.attach(live)
                self.assertNotIn("prepEvidence",live.row)

    def test_image_mismatch_and_duplicate_callback_are_not_evidence(self):
        for case in ("changed","duplicate"):
            live,frame,original=scene()
            if case=="changed":live.reader.preparation_frame[1].pixel=0
            cap=evidence.Capture(live)
            cap.read(original,frame,51)
            if case=="duplicate":cap.read(original,frame,51)
            with patch.dict(sys.modules,numpy=NS(uint8="uint8",array_equal=lambda a,b:a==b)):
                cap.bind(live.observed)
            evidence.attach(live)
            self.assertNotIn("prepEvidence",live.row)

    def test_missing_instrumentation_is_passive_and_reader_error_survives(self):
        live,frame,original=scene()
        del frame.shop_evidence
        capture(live,frame,original)
        evidence.attach(live)
        self.assertNotIn("prepEvidence",live.row)
        before=frame.context.run_recognition
        def fail(frame):
            raise RuntimeError("native failure")
        with self.assertRaisesRegex(RuntimeError,"native failure"):
            evidence.Capture(live).read(fail,frame,51)
        self.assertIs(before,frame.context.run_recognition)


if __name__=="__main__":
    unittest.main()
