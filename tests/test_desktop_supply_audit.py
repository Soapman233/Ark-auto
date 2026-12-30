"""Local supply evidence fixtures. Standard library only, no game archive or device."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_supply_audit as audit
from desktop_supply_clock import Window, STEPS

MODE = "mode_multi_abyss"


def sample(mode=MODE, rnd=11):
    cards = [dict(idx=i, id=f"item{i}", kind="item", price=0, tier=i+1, name=f"name{i}") for i in range(6)]
    w = Window()
    for i, step in enumerate(STEPS):
        w.check(step, 28-i, 100+i, 100.5+i, page=cards)
    prior = ["item2", "old", None, "item2", None]
    rack = [dict(id=key, kind="item") if key else None for key in prior]
    state = dict(config=dict(modeId=mode), self=dict(temp=rack, bandId="band_bonus"),
                 match=dict(stageId="m06", round=rnd, spRound=True, sp=dict(cards=cards, taken={})))
    submit = dict(decision="supply draft", screen="equipmentSelection", round=rnd, t=1800000000,
                  commandId=f"s{rnd}", command=dict(name="card", slot=2), action="card2", state=state,
                  alphaArk=dict(ok=True, count=6, action=dict(kind="card", idx=2)),
                  result=dict(slot=2, cardId="item2", round=rnd, submitted=True,
                              steps=["Desktop.SupplySubmit","Desktop.SupplyPick",
                                     "Desktop.SupplyConfirm","Draft.Submitted"],
                              supplyTiming=w.receipt(mode, rnd)))
    handoff = dict(decision="supply handoff", screen="preparation", round=rnd, t=1800000002,
                   result=dict(sourceCommandId=f"s{rnd}", modeId=mode, slot=2, cardId="item2",
                               entrySeconds=65, readSeconds=61, priorRack=prior,
                               observedRack=["item2", "old", None, "item2", "item2"]))
    return [submit, handoff, dict(decision="prep start", round=rnd, stageId="m06")]


class SupplyAudit(unittest.TestCase):
    def reject(self, rows, device="pc", mode=MODE):
        self.assertEqual(audit.supply_errors(rows, device, mode), {"supplyChain"})

    def test_supported_rounds_and_unmodified_legacy(self):
        self.assertEqual(Path(audit.__file__).resolve().parent, APP/"tools")
        for suffix, rounds in (("funny", [3,9]), ("normal", [6,9]), ("hard", [3,9,11]), ("abyss", [3,9,11])):
            mode = "mode_multi_"+suffix
            for rnd in rounds:
                rows = sample(mode, rnd)
                original = deepcopy(rows)
                self.assertEqual(audit.supply_errors(rows, "pc", mode), set())
                self.assertEqual(rows, original)
        draft = sample()[0]
        draft["result"] = dict(steps=["Supply.Select"])
        cards = draft["state"]["match"]["sp"]["cards"]
        legacy = dict(draft, state=dict(match=dict(sp=dict(cards=cards[:3]))))
        tactic = dict(draft, decision="tactic draft", screen="tacticSelection")
        self.assertEqual(audit.supply_errors([legacy, tactic], "adb", MODE), set())
        self.reject([draft])
        self.reject(sample(), device="adb")
        self.reject(sample("mode_multi_funny"), mode="mode_multi_funny")
        self.reject(sample(rnd=10))

    def test_standalone_pair_and_orphan_evidence(self):
        draft, following, prep = sample()
        self.assertEqual(audit.supply_errors([draft, following], "pc", MODE), set())
        for rows in ([draft], [following], [following, draft], [draft, prep, following],
                     [prep, draft, following], [draft, following, following], [draft, draft, following],
                     [draft, following, prep, draft, following], [draft, following, dict(prep, round=12)],
                     [draft, following, dict(prep, stageId="m09")],
                     [dict(decision="unrelated", result=dict(supplyTiming=None))],
                     [dict(decision="unrelated", result=dict(steps=["Desktop.SupplyConfirm"]))],
                     [dict(commandId=draft["commandId"]), draft, following]):
            self.reject(rows)
        for extra in (dict(decision="reconnect"), dict(screen="disconnect"), dict(result=dict(screen="disconnect")),
                      dict(error="unexpected action"), dict(decision="prep"), dict(round=12),
                      dict(decision="starting battle"), dict(commandId="other"), dict(command={})):
            self.reject([draft, extra, following])

    def test_exact_binding_and_timing(self):
        changes = [
            ("action", "card1"), ("state.self.bandId", ""),
            ("screen", "tacticSelection"), ("commandId", ""), ("command.slot", True),
            ("command.name", "refresh"), ("alphaArk.action.idx", 4), ("alphaArk.count", 5),
            ("result.slot", "2"), ("result.round", 10), ("result.submitted", 1),
            ("result.cardId", "item1"), ("result.supplyTiming", None),
            ("state.match.spRound", 1), ("state.match.stageId", ""),
            ("state.match.round", 12), ("state.match.sp.taken", {"2": True}),
            ("state.config.modeId", "mode_multi_hard")]
        for key, value in changes:
            with self.subTest(key=key):
                rows = sample()
                target = rows[0]
                *parts, leaf = key.split(".")
                for part in parts:
                    target = target[part]
                target[leaf] = value
                self.reject(rows)
        for key in ("alphaArk", "action", "state.config", "state.self", "state.self.temp", "state.self.bandId"):
            with self.subTest(missing=key):
                rows = sample()
                target = rows[0]
                *parts, leaf = key.split(".")
                for part in parts:
                    target = target[part]
                del target[leaf]
                self.reject(rows)
        rows = sample()
        rows[0]["result"]["steps"].insert(3, "Desktop.SupplyConfirm")
        self.reject(rows)
        rows = sample()
        rows[0]["result"]["supplyTiming"]["checks"][0]["leftMs"] += 1
        self.reject(rows)
        for patch in (dict(idx=False), dict(kind="tactic"), dict(id="switched"), dict(tier=True),
                      dict(tier=7), dict(soldOut=True), dict(name=""), dict(price=False), dict(price=1)):
            rows = sample()
            rows[0]["state"]["match"]["sp"]["cards"][0].update(patch)
            self.reject(rows)

    def test_handoff_and_exact_rack_delta(self):
        for patch in (dict(screen="equipmentSelection"), dict(round=12), dict(t=1800000000), dict(commandId="w")):
            rows = sample()
            rows[1].update(patch)
            self.reject(rows)
        for patch in (dict(sourceCommandId="other"), dict(modeId="mode_multi_hard"), dict(slot=1),
                      dict(cardId="item1"), dict(entrySeconds=126), dict(readSeconds=66),
                      dict(readSeconds=True), dict(readSeconds=0), dict(priorRack=[]), dict(priorRack=None),
                      dict(observedRack=["item2"]*3+["old"]), dict(observedRack=["item2"]*4+[None]),
                      dict(observedRack=["old", "item2", "item2", None, None]),
                      dict(observedRack=["old", "item2", "item2", "other", "item2"]),
                      dict(observedRack=["old", "item2", "item2", {}, "item2"])):
            with self.subTest(patch=patch):
                rows = sample()
                rows[1]["result"].update(patch)
                self.reject(rows)
        rows = sample()
        rows[0]["state"]["self"]["temp"][0]["id"] = "different"
        self.reject(rows)

    def test_adjacent_first_prep_state_precedes_its_command(self):
        draft, handoff, start = sample()
        rack = [dict(id=x, kind="item") if x else None for x in handoff["result"]["observedRack"]]
        first = dict(round=11, decision="prep", command=dict(name="equip"),
                     state=dict(config=dict(modeId=MODE), match=dict(round=11, stageId="m06"),
                                self=dict(bandId="band_bonus", temp=rack)))
        for prefix in ([draft, handoff], [draft, handoff, start]):
            self.assertEqual(audit.supply_errors(prefix + [first], "pc", MODE), set())
            # Later commands may have consumed or combined the item.
            later = deepcopy(first)
            later["state"]["self"]["temp"][4] = None
            self.assertEqual(audit.supply_errors(prefix + [first, later], "pc", MODE), set())
            self.reject(prefix + [later])
            swapped = [rack[1], rack[0], *rack[2:]]
            for items in (swapped, rack[:4], rack + [None], [dict(id="item2", kind="chess"), *rack[1:]]):
                bad = deepcopy(first)
                bad["state"]["self"]["temp"] = items
                self.reject(prefix + [bad])
            for field, change in (("self", dict(bandId="other")), ("config", dict(modeId="mode_multi_hard")),
                                  ("match", dict(stageId="other")), ("match", dict(round=12))):
                bad = deepcopy(first)
                bad["state"][field].update(change)
                self.reject(prefix + [bad])
        legacy = deepcopy(first)
        del legacy["state"]["self"]["temp"]
        for extra in ([legacy], [dict(decision="equipment reward", round=11), later]):
            self.assertEqual(audit.supply_errors([draft, handoff, start, *extra], "pc", MODE), set())

    def test_only_the_rightmost_gap_may_change(self):
        for free in range(5):
            prior = [None if i <= free else f"old{i}" for i in range(5)]
            for position in range(free+1):
                with self.subTest(free=free, position=position):
                    rows = sample()
                    after = prior.copy()
                    after[position] = "item2"
                    rows[0]["state"]["self"]["temp"] = [dict(id=x) if x else None for x in prior]
                    rows[1]["result"].update(priorRack=prior, observedRack=after)
                    expected = set() if position == free else {"supplyChain"}
                    self.assertEqual(audit.supply_errors(rows, "pc", MODE), expected)
                    self.assertEqual(rows[1]["result"]["priorRack"], prior)
        rows = sample()
        rows[1]["result"]["observedRack"] = ["old", "item2", None, "item2", "item2"]
        self.reject(rows)
        rows = sample()
        rows[1]["result"].update(priorRack=["item2"]*5, observedRack=["item2"]*5)
        rows[0]["state"]["self"]["temp"] = [dict(id="item2")]*5
        self.reject(rows)


if __name__ == "__main__":
    unittest.main()
