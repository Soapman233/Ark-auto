"""Only synthetic choices and the local AlphaArk sidecar. Never issue game inputs."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"),str(KIT)]
from desktop_mumu_supply_policy import candidates, evaluate, variants


def sample():
    cards = [dict(idx=i,id=f"item{i}",tier=i+1,name=f"sample{i}",soldOut=False) for i in range(6)]
    cards[4] = dict(cards[2],idx=4)
    return dict(title="道具补给",seconds=20,turn="other",canClick=False,cards=cards)


class Policy(unittest.TestCase):
    def test_peer_grid_is_diagnostic_even_if_the_fallback_reader_offers_a_card(self):
        import desktop_fastview as view
        peer = sample()
        peer["cards"][1]["soldOut"]=True
        mode="mode_multi_funny"
        state=NS(mode_id=mode,stage_id="m01",round=2,game=0,pending_action=None,reconnecting=False)
        live=NS(state=state,guard=Mock(),log=Mock(),facts=dict(screen="equipmentSelection"))
        first=dict(config=dict(modeId=mode),match=dict(round=None),equipmentOffers=[])
        retry=dict(first,equipmentOffers=[dict(id="unrelated",idx=1)])
        with patch.object(view,"_supply_frame",return_value=dict(state=retry,peerSupply=peer)) as read:
            with self.assertRaisesRegex(RuntimeError,"请接手"):
                view._supply_retry(live,first,perf_counter())
            read.assert_called_once()
        log=live.log.call_args.args[0]
        self.assertEqual(log["decision"],"supply observed")
        self.assertFalse(log["result"]["canClick"])
        self.assertEqual(log["result"]["occupied"],[1])

    def test_unchanged_items_and_one_way_claims(self):
        first = sample()
        second = dict(deepcopy(first),seconds=15)
        second["cards"][3]["soldOut"] = True
        self.assertEqual(candidates(second,first)[3]["soldOut"], True)
        for bad in (dict(second,turn="mine"),dict(second,seconds=21),dict(second,canClick=True),
                    dict(second,cards=second["cards"][:-1]),dict(first,seconds=12)):
            with self.assertRaises(ValueError):
                candidates(bad,second)
        for change in (dict(soldOut=0),dict(idx=True),dict(name="other"),dict(tier=0),dict(id="other")):
            bad = deepcopy(second)
            bad["cards"][1].update(change)
            with self.assertRaises(ValueError):
                candidates(bad,first)

    def test_all_42_masks_keep_indices_even_when_two_ids_match(self):
        snapshot = sample()
        seen = set()
        for cards in variants(snapshot):
            occupied = tuple(i for i,c in enumerate(cards) if c["soldOut"])
            seen.add(occupied)
            for i in range(6):
                response = dict(ok=True,count=6-len(occupied),action=dict(kind="card",idx=i))
                if i in occupied:
                    with self.assertRaises(ValueError):
                        evaluate(cards,response)
                else:
                    verdict=evaluate(cards,response)
                    self.assertEqual(verdict["slot"],i)
                    self.assertFalse(verdict["canClick"])
        self.assertEqual(len(seen),42)
        self.assertEqual(snapshot,sample())

    def test_stale_and_ambiguous_predictions(self):
        view = sample()
        cards = candidates(view)
        response = dict(ok=True,count=6,action=dict(kind="card",idx=2))
        for bad in (dict(response,ok=1),dict(response,count=5),dict(response,action={}),
                    dict(response,action=dict(kind="card",idx=True)),None):
            with self.assertRaises(ValueError):
                evaluate(cards,bad)
        cards[2]["soldOut"] = True
        # Even an available copy with the same ID cannot replace slot 2.
        for count in (5,6):
            with self.assertRaises(ValueError):
                evaluate(cards,dict(response,count=count))


def offline():
    if not __debug__:
        raise RuntimeError("Run without -O")
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT",ROOT/"runs/desktop/assessment059"))/"mumu-supply"
    label = "source" if APP == ROOT else "bundle"
    path = out/(label+".json")
    report = json.loads(path.read_bytes())
    assert report["offline"] is True and report["deviceInputs"] == 0
    first,second = report["observations"]
    original = candidates(first)
    last = candidates(second,first)
    assert not any(c["soldOut"] for c in original)
    assert [c["idx"] for c in last if c["soldOut"]]==[0,3]
    assert original[2]["id"]==original[4]["id"]
    log = ROOT/"runs/desktop/joint034-live-01-b/live/alpha-ark/game01/decisions.jsonl"
    state = next(r["state"] for r in map(json.loads,log.read_bytes().splitlines()) if r["decision"]=="prep")
    assert state["config"]["modeId"]=="mode_multi_funny" and state["match"]["round"]==3
    assert state["self"]["temp"][:4]==[None]*4 and state["self"]["temp"][4]["id"]==original[3]["id"]
    # Reconstruct a hypothetical state. The later rack is not proof of the selected slot.
    state["self"]["temp"]=[None]*5
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness import live
    from harness.adapters.alpha import AlphaBackend,AlphaPolicy
    from desktop_candidates import DesktopSidecar
    gd=live.load(live.NEWSIM_CATALOG).for_mode("mode_multi_funny")
    assert 3 in gd.mode["spRounds"]
    for card in original:
        item=gd.item(card["id"])
        assert (item["name"],item["tier"])==(card["name"],card["tier"])
    model = KIT/"models/alpha-ark/econ-v0.3.0"
    backend=AlphaBackend(AlphaPolicy(model))
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=live.NEWSIM_VERSION,**backend.engine_options)
    cases=[]
    try:
        for cards in variants(first):
            scenario=deepcopy(state)
            scenario["match"].update(spRound=True,sp=dict(cards=deepcopy(cards),taken={}))
            pred=backend.policy.predict(sc,scenario,"card",stats=dict(buys=0,sells=0,refreshes=0,steps=0),
                                        frozen=False,fielded=[],benched=[])
            cases.append(evaluate(cards,pred))
    finally:
        sc.close()
        sc.p.wait(timeout=8)
    assert len({tuple(c["occupied"]) for c in cases})==42 and all(c["canClick"] is False for c in cases)
    evidence=dict(offline=True,verifiedLive=False,deviceInputs=0,turn="other",reconstructed=True,
                  frameReport=sha256(path.read_bytes()).hexdigest(),model=model.name,
                  modelSha256=sha256(model.read_bytes()).hexdigest(),mode="mode_multi_funny",round=3,
                  syntheticAvailability=True,actualSelectedSlot=None,observedSeconds=[first["seconds"],second["seconds"]],
                  cases=cases)
    (out/("policy-"+label+".json")).write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf8")
    print("PASS 42 simulated availability masks, 2 other-player frames, no input")


if __name__=="__main__":
    offline() if sys.argv[1:]==["--policy"] else unittest.main()
