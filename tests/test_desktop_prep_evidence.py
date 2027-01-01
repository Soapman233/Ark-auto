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
    positions = [dict(engineIndex=i, screenIndex=1-i, kind="chess", nameROI=[10+i], priceROI=[20+i], soldROI=[30+i])
                 for i in (1, 0)]
    catalog = {"A":{"name":"甲"}, "B":{"name":"乙"}}
    reader = NS(shop_positions=lambda *args: positions, mode_records={mode: {}},
                face_keys={"first": ["A"]}, shop_catalog={"chess":catalog},
                offer_kinds=dict.fromkeys(catalog,"chess"),
                offer_names={v["name"]:[(k,v)] for k,v in catalog.items()})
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


def priced_case(mismatch=None):
    live, frame, _ = scene()
    reader = live.reader
    mode = reader.mode_records[live.state.mode_id]
    mode["modeId"] = live.state.mode_id
    rules = []

    def fixed(kind, ident, mode):
        rules.append((kind, ident))
        if mismatch == "duplicate" and len(rules) == 1:
            reader.fixed_shop_price(kind, ident, mode)
        return 3 if mismatch == "amount" else 2

    def slot(f, pos, *, paid_mode):
        card = dict(kind="chess", id="A", sold=False, price=2)
        pixels = deepcopy(f.image) if mismatch == "pixels" else f.image
        f.context.run_recognition("Shop.CardIdentity", pixels, {"Screen.ShopCardName": {"roi": pos["nameROI"]}})
        if mismatch != "absent":
            reader.fixed_shop_price("item" if mismatch == "kind" else "chess",
                                    "B" if mismatch == "id" else "A",
                                    deepcopy(paid_mode) if mismatch == "foreign" else paid_mode)
        if mismatch == "both":
            f.context.run_recognition("Screen.ShopCardPrice", pixels, {"Screen.ShopCardPrice": {"roi": pos["priceROI"]}})
        return card

    def original(f):
        pos = deepcopy(reader.shop_positions()[-1])
        if mismatch == "position":
            pos["engineIndex"] = 1
        if mismatch == "priceROI":
            pos["priceROI"] = [21]
        reader.read_shop_slot(f, pos, paid_mode=deepcopy(mode) if mismatch == "mode" else mode)
        return deepcopy(live.observed)

    if mismatch == "unconfirmed":
        frame.shop_evidence["0"]["confidence"] = .999
    reader.read_shop_slot, reader.fixed_shop_price = slot, fixed
    capture(live, frame, original)
    assert reader.read_shop_slot is slot and reader.fixed_shop_price is fixed
    evidence.attach(live)
    return live.row["prepEvidence"]["slots"], rules, frame.calls


class PrepEvidenceTests(unittest.TestCase):
    def test_high_score_item_in_operator_slot_is_quarantined_without_changing_observation(self):
        for valid in (False, True):
            live,frame,original=scene()
            for item in (live.observed, live.model_state, live.row["state"]):
                item["self"]["shop"]["slots"][1]["kind"]="item"
            reader=live.reader
            reader.shop_catalog["item"]={"B":reader.shop_catalog["chess"].pop("B")}
            reader.offer_kinds["B"]="item"
            if valid:
                reader.shop_positions()[0]["kind"]="item"
            reader.face_keys["breather"]=["B"]
            hit=NS(label="breather",score=.971754)
            frame.sources[11]=NS(name="Shop.Face",hit=True,filtered_results=[hit],all_results=[hit])
            frame.shop_evidence["1"]=dict(source="model",confidence=hit.score)
            before=deepcopy(live.observed)
            capture(live,frame,original)
            evidence.attach(live)
            cell=live.row["prepEvidence"]["slots"][1]
            self.assertEqual(live.observed,before)
            self.assertEqual((cell["id"],cell["price"],cell["kind"]),("B",2,"item"))
            if valid:
                self.assertNotIn("identityConflict",cell)
                self.assertEqual((cell["score"],cell["priceScore"]),(.971754,.951))
            else:
                self.assertEqual((cell["identityConflict"],cell["positionKind"]),("positionKind","chess"))
                for k in ("source","score","priceSource","priceScore"):
                    self.assertIsNone(cell[k])

    def test_missing_or_ambiguous_catalog_never_confers_identity_or_price(self):
        for case, reason in (("ambiguous","catalogIdentity"),("missing","catalogIdentity"),
                             ("kind","catalogKind"),("mislinked","catalogIdentity"),
                             ("position","positionKind"),("face","identityUnverified")):
            with self.subTest(case=case):
                live,frame,original=scene()
                reader=live.reader
                if case=="ambiguous":reader.offer_names["乙"]*=2
                if case=="missing":reader.shop_catalog["chess"].pop("B")
                if case=="kind":reader.offer_kinds["B"]="item"
                if case=="mislinked":reader.offer_names["乙"]=[("A",{"name":"乙"})]
                if case=="position":reader.shop_positions()[0].pop("kind")
                if case=="face":frame.shop_evidence["1"]["text"]="其他"
                capture(live,frame,original)
                evidence.attach(live)
                cells=live.row["prepEvidence"]["slots"]
                self.assertEqual(cells[0]["score"],.87)
                self.assertEqual(cells[1]["identityConflict"],reason)
                for k in ("source","score","priceSource","priceScore"):
                    self.assertIsNone(cells[1][k])

    def test_fixed_price_is_observed_once_and_never_scored(self):
        slots, rules, calls = priced_case()
        self.assertEqual(rules, [("chess", "A")])
        self.assertEqual(calls, ["Shop.CardIdentity"])
        self.assertEqual((slots[0]["priceSource"], slots[0]["priceScore"], slots[0]["score"]),
                         ("Reader.fixed_shop_price", None, .87))
        self.assertIsNone(slots[1]["priceSource"])

    def test_fixed_price_requires_same_observed_rule_slot_frame_mode_and_identity(self):
        for mismatch in ("absent", "duplicate", "both", "id", "kind", "mode", "foreign",
                         "amount", "pixels", "position", "priceROI", "unconfirmed"):
            with self.subTest(mismatch=mismatch):
                slots, _, _ = priced_case(mismatch)
                for cell in slots:
                    self.assertIsNone(cell["priceSource"])
                    self.assertIsNone(cell["priceScore"])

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
            self.assertEqual([p["priceSource"] for p in ev["slots"]], [None,"Screen.ShopCardPrice"])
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
            self.assertEqual([p["priceSource"] for p in ev["slots"]],[None,None])
            self.assertEqual([p["priceScore"] for p in ev["slots"]],[None,None])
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
