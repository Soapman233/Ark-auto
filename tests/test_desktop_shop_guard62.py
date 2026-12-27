"""Synthetic paid-shop observations with the real rescan and refresh evidence validators."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
from desktop_joint_audit import _paid_guard_evidence as valid
from desktop_shop_recovery import ShopRecovery, _offers


START = 1797863000
BOARD = dict(modeId="mode_multi_funny", round=7, stageId="map", bandId="band_amiya")


def view(ids="AB", price=3, cost=1):
    cards = [dict(kind="chess", id=c, price=price if c=="A" else 3, sold=False) for c in ids]
    return dict(config=dict(modeId=BOARD["modeId"]), match=dict(round=7, stageId="map"),
                self=dict(funds=8, bandId=BOARD["bandId"],
                          shop=dict(level=5, rewardPhase=False, refreshPrice=cost, slots=cards)))


def history(before, after, gained=False):
    result = dict(reason="shop_confirmation", command=dict(name="buy", slot=0), verifiedBoard=BOARD,
                  selected=dict(kind="chess", id="A", slot=0, shopLevel=5, price=3))
    scan = dict(shopReconciled=True, boardSource="screen", reads=["board","hand","temp"])
    if before["self"]["shop"]["slots"][1]["id"] == "A":
        result["copyOffers"] = [_offers(before) for _ in range(3)]
        scan["copyScan"] = dict(before=[], after=[3] if gained else [], offers=_offers(after))
    return [dict(t=START, decision="prep recovery", round=7, result=result),
            dict(t=START+1, decision="holdings refresh", round=7, result=scan)]


def buy(state, slot, guarded=False):
    command = dict(name="buy", slot=slot)
    row = dict(t=START+5, decision="prep", round=7, state=state, command=command)
    if guarded:
        row.update(command=dict(name="ready"), proposedCommand=command, decisionSource="shop-guard")
    return row


class Sink:
    def _receipt(self, result):
        self.state.actions += 1
        self.logs.append(dict(self.row, result=result))

    def io_read(self, entry):
        self.observed = self.new

    def log(self, row):
        self.logs.append(dict(row, t=START+4))


class Refresh(ShopRecovery, Sink):
    def __init__(self, cost, name):
        self.state = NS(game=0, round=7, mode_id=BOARD["modeId"], stage_id="map",
                        band_id=BOARD["bandId"], actions=4, shop_level=5)
        self.observed = view(cost=cost)
        self.model_state = deepcopy(self.observed)
        self.new = view("AC", cost=cost)
        self.new["self"]["funds"] -= cost
        self.logs = history(self.observed, self.observed)
        self._unconfirmed_card = (0, 7, 5, 0, "A", 3)
        self.command = dict(name=name)
        self.row = dict(t=START+3, decision="prep", round=7, state=self.model_state,
                        command=self.command, commandId="refresh-7")
        before = dict(funds=8, round=7, level=5)
        self._receipt(dict(action="refresh", clicked=True, before=before, after=dict(before, funds=8-cost)))
        self.io_read("Screen.ReadPreparation")
        self.logs.append(buy(deepcopy(self.new), 0))


class ShopGuard62(unittest.TestCase):
    def test_shifted_and_repriced_guards(self):
        for case in ("shift","price","gainShift","shiftPrice","twinGain","twinShift","twinPrice"):
            with self.subTest(case=case):
                before = view("AA" if case.startswith("twin") else "AB")
                after = view("BA" if "shift" in case.lower() else "AA" if case.startswith("twin") else "AB")
                slot = 0 if case=="price" else 1
                if "price" in case.lower():
                    after["self"]["shop"]["slots"][slot]["price"] = 2
                rows = history(before, after, "gain" in case.lower())
                protected = [*rows, buy(after, slot, True)]
                self.assertTrue(valid(protected))
                self.assertFalse(valid(protected, strict=False))
                self.assertFalse(valid([*rows, buy(after, slot)]))
        rows = history(view(), view())
        for strict in (True, False):
            self.assertTrue(valid([*rows, buy(view(), 0, True)], strict=strict))
            self.assertTrue(valid([*rows, buy(view(), 1)], strict=strict))
            self.assertTrue(valid([*rows, buy(view("CA"), 0)], strict=strict))
            self.assertFalse(valid([*rows, buy(view(), 1, True)], strict=strict))

    def test_independent_copy_needs_all_observations(self):
        rows = [*history(view("AA"), view("AA")), buy(view("AA"), 1)]
        self.assertTrue(valid(rows))
        self.assertFalse(valid([*rows, rows[-1]]))
        for i in range(3):
            bad = deepcopy(rows)
            bad[0]["result"]["copyOffers"][i][1] = None
            self.assertFalse(valid(bad))
        for change in (lambda r:r[0]["result"].pop("copyOffers"),
                       lambda r:r[1]["result"].pop("copyScan"),
                       lambda r:r[1]["result"]["copyScan"].update(after=[1]),
                       lambda r:r[1]["result"]["copyScan"]["offers"][0].pop(),
                       lambda r:r[1]["result"].update(reads=["hand"]),
                       lambda r:r[2].update(state=view("BA")),
                       lambda r:r.insert(2, dict(r[2], command=dict(name="freeze"), state=view("BA")))):
            bad = deepcopy(rows)
            change(bad)
            self.assertFalse(valid(bad))

    def test_refresh_needs_native_and_fresh_rack(self):
        gestures = [(START+2, "refresh")]
        for cost in (0, 1):
            for name in ("refresh","g.refresh"):
                live = Refresh(cost, name)
                self.assertIsNone(live._unconfirmed_card)
                self.assertTrue(valid(live.logs, gestures=gestures))
                for wrong in ([], gestures*2, [(START, "refresh")], [(START+2,"buy")]):
                    self.assertFalse(valid(live.logs, gestures=wrong))
                for change in (lambda r:r.pop(3), lambda r:r[2]["result"].pop("shopRefresh"),
                               lambda r:r[2]["result"].update(clicked=False),
                               lambda r:r[2]["result"]["before"].update(funds=2),
                               lambda r:r[3]["result"].update(sourceCommandId="other"),
                               lambda r:r[3]["result"].update(actions=6),
                               lambda r:r[3]["result"]["view"]["match"].update(round=6),
                               lambda r:r[3]["result"]["view"]["self"].update(funds=0),
                               lambda r:r[3]["result"]["view"]["self"]["shop"]["slots"][1].update(id="B"),
                               lambda r:r[4]["state"]["self"]["shop"]["slots"][1].update(id="B")):
                    bad = deepcopy(live.logs)
                    change(bad)
                    self.assertFalse(valid(bad, gestures=gestures))


if __name__ == "__main__":
    unittest.main()
