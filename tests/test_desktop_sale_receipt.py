"""Direct joint hand sales, with a synthetic HUD at the native I/O boundary."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
import desktop_sale_receipt as sale
from desktop_shop_recovery import ShopRecovery


PREP = "Screen.ReadPreparation"


class Native:
    def mark_holdings_dirty(self,*areas):
        self.state.dirty_areas = list(areas)

    def save(self):
        self.saved = True

    def _receipt(self, result):
        self.state.actions += 1
        self.log(dict(self.row, result=result))

    def log(self, row):
        self.logs.append(row)

    def io_read(self, entry):
        self.reads.append(entry)
        self.observed = self.next_view
        self.reader.preparation_frame = (self.next_view, object())
        if self.on_read:
            self.on_read()
        return len(self.reads)


class Session(ShopRecovery, Native):
    def __init__(self, mode="mode_multi_funny", verb="sell"):
        self.logs, self.reads, self.on_read = [], [], None
        self.req, self.a, self.facts = dict(mode="joint"), NS(multi=True), dict(screen="preparation")
        self.clock = object()
        self.state = NS(game=0, round=7, clock_round=7, actions=1, end_round=None, mode_id=mode,
                        stage_id="map", band_id="band", reconnecting=False, sold_bases=["chess"])
        self.command = dict(name=verb, uid=3)
        card = dict(kind="chess", uid=3, id="chess_a", items=[])
        seat = dict(hand=[None]*9+[card], board=[], temp=[None]*5, deployCount=8, deployCap=8,
                    bandId="band", funds=0, shop=dict(level=5, rewardPhase=False))
        self.model_state = dict(config=dict(modeId=mode), match=dict(round=7, stageId="map"),
                                self=seat, unread=["self.hand", "self.board", "self.temp"])
        self.observed = deepcopy(self.model_state)
        self.reader = NS(preparation_frame=(self.observed, object()))
        self.row = dict(decision="prep", round=7, commandId="sale1", command=self.command,
                        state=self.model_state)
        self.result = dict(estimated=True, handSlot=9, name="A", price=1,
                           before=dict(round=7, funds=0), after=dict(round=7, funds=1))
        piece = NS(**card)
        self._removal = NS(_hand_sale_started=True, receipt=self.result, piece=piece,
                           loc=dict(area="hand", idx=9, piece=piece), name="A", stage="map", rnd=7)
        self.next_view = deepcopy(self.observed)
        # Native reads supply HUD numbers, never a reconciled hand.
        self.next_view["self"].update(hand=None, board=None, temp=None, funds=1, bandId=None)


class ReceiptTests(unittest.TestCase):
    def observed(self, a):
        original = deepcopy(a.result)
        a._receipt(a.result)
        self.assertEqual(len(a.logs), 1)
        self.assertEqual(a.io_read(PREP), 1)
        self.assertEqual(a.reads, [PREP])
        self.assertEqual(a.state.actions, 2)
        self.assertEqual(a.state.sold_bases, ["chess"])
        self.assertEqual(a.result, original)
        self.assertEqual(a.logs[0]["result"], original)
        self.assertEqual(len(a.logs), 2)
        self.assertEqual(a.logs[1]["decision"], sale.EVENT)
        self.assertNotIn("commandId", a.logs[1])
        evidence = a.logs[1]["result"]
        self.assertEqual(evidence["sourceCommandId"], "sale1")
        self.assertIs(evidence["estimated"], True)
        self.assertIs(evidence["removalVerified"], False)
        self.assertNotIn("submitted", evidence)
        self.assertNotIn("success", evidence)
        return evidence

    def test_standard_and_abyss_consistent_never_certify_removal(self):
        for mode in ("mode_multi_funny", "mode_multi_abyss"):
            for verb in ("sell", "g.sell"):
                with self.subTest(mode=mode, verb=verb):
                    a = Session(mode, verb)
                    result = self.observed(a)
                    self.assertEqual(result, dict(sourceCommandId="sale1", uid=3, handSlot=9, id="chess_a",
                        estimated=True, removalVerified=False, status="consistent", fundsBefore=0,
                        price=1, estimatedFunds=1, observedFunds=1, fundsMatch=True,
                        deployedBefore=8, observedDeployed=8, deployedMatch=True))
                    self.assertEqual(a.io_read(PREP), 2)
                    self.assertEqual(len(a.logs), 2)

    def test_no_credit_extra_credit_and_unrelated_board_change(self):
        for amount, count in ((0, 8), (2, 7), (1, 7), (2, 8)):
            with self.subTest(amount=amount, count=count):
                a = Session()
                a.next_view["self"].update(funds=amount, deployCount=count)
                result = self.observed(a)
                self.assertEqual(result["status"], "conflict")
                self.assertIs(result["fundsMatch"], amount == 1)
                self.assertIs(result["deployedMatch"], count == 8)
                self.assertEqual(a.state.dirty_areas,["hand"] if count==8 else ["hand","board"])
                self.assertTrue(a.saved)
                for fn in (a.io_buy,a.io_sell,a.io_move,a.io_decide,a.begin_end):
                    with self.assertRaisesRegex(RuntimeError,"售后"):
                        fn()

    def test_only_complete_current_rescan_allows_next_decision(self):
        a = Session()
        a.next_view["self"].update(funds=0,deployCount=7)
        self.observed(a)
        a.facts["holdingsApplied"] = True
        a.state.holdings_round = 7
        good = dict(reads=dict(hand=True,board=True))
        sale.reconciled(a,a.observed,good)
        a.state.dirty_areas.clear()
        for view,result in ((a.observed,dict(reads=dict(hand=True))),
                            (a.observed,dict(good,applied=False)),(deepcopy(a.observed),good)):
            sale.reconciled(a,view,result)
            with self.assertRaisesRegex(RuntimeError,"售后"):
                sale.require_clear(a)
        sale.reconciled(a,a.observed,good)
        sale.require_clear(a)
        self.assertIsNone(a._sale_recheck)

    def test_unknown_receipt_or_read_is_not_a_match(self):
        for change in (lambda a: a.result.update(price=None), lambda a: a.result.update(price=True),
                       lambda a: a.result["before"].update(funds=None),
                       lambda a: a.result["after"].update(funds=2),
                       lambda a: a.row["state"]["self"].update(funds=1),
                       lambda a: a.next_view["self"].update(funds=True),
                       lambda a: a.next_view["self"].update(funds=-1),
                       lambda a: a.next_view["self"].update(deployCount=None),
                       lambda a: a.next_view["self"].update(deployCap=9),
                       lambda a: a.next_view.update(unread=None),
                       lambda a: a.next_view["unread"].append("self.funds"),
                       lambda a: a.next_view["unread"].append("self.deployCount")):
            a = Session()
            change(a)
            self.assertEqual(self.observed(a)["status"], "unknown")

    def test_unrelated_or_incomplete_sale_skipped(self):
        for change in (lambda a: a.req.update(mode="solo"), lambda a: setattr(a.a, "multi", False),
                       lambda a: setattr(a.state, "end_round", 7),
                       lambda a: a.command.update(name="end"), lambda a: a.command.update(name="move"),
                       lambda a: a.result.update(submitted=False), lambda a: a.result.update(estimated=False),
                       lambda a: a.result.update(row=9, col=1), lambda a: a.result.pop("handSlot"),
                       lambda a: a.result.update(handSlot=True), lambda a: a.result.update(handSlot=8),
                       lambda a: setattr(a._removal, "_hand_sale_started", False),
                       lambda a: setattr(a._removal, "receipt", deepcopy(a.result)),
                       lambda a: a._removal.loc.update(area="board"),
                       lambda a: a.row.update(commandId=""),
                       lambda a: a.row["state"]["self"]["hand"][9].update(id="other"),
                       lambda a: a.row["state"]["self"]["board"].append(dict(uid=3))):
            a = Session()
            change(a)
            a._receipt(a.result)
            a.io_read(PREP)
            self.assertEqual(len(a.logs), 1)

    def test_new_game_interruption_or_unbound_frame_cannot_leak(self):
        for change in (lambda a: setattr(a.state, "round", 8),
                       lambda a: setattr(a.state, "game", 1),
                       lambda a: setattr(a.state, "actions", 3),
                       lambda a: setattr(a.state, "reconnecting", True),
                       lambda a: setattr(a, "_desktop_ready_epoch", 1),
                       lambda a: setattr(a, "clock", object()),
                       lambda a: setattr(a, "reader", NS(preparation_frame=(a.observed, object()))),
                       lambda a: a.row.update(commandId="other"),
                       lambda a: a.observed["config"].update(modeId="mode_multi_abyss"),
                       lambda a: a.observed["match"].update(stageId="other"),
                       lambda a: a.observed["match"].update(round=8),
                       lambda a: a.observed["self"].update(bandId="other"),
                       lambda a: setattr(a.reader, "preparation_frame", (deepcopy(a.observed), object())),
                       lambda a: setattr(a.reader, "preparation_frame", (a.observed, None))):
            a = Session()
            a._receipt(a.result)
            a.on_read = lambda: change(a)
            a.io_read(PREP)
            self.assertEqual(len(a.logs), 1)
            self.assertIsNone(a._pending_hand_sale)

    def test_superseded_read_stale_and_interrupted_read(self):
        for case in ("receipt", "entry", "old-view", "old-image", "exception"):
            with self.subTest(case=case):
                a = Session()
                a._receipt(a.result)
                old_frame = a.reader.preparation_frame[1]
                if case == "receipt":
                    sale.submitted(a, {"action":"refresh"})
                if case == "old-view":
                    a.next_view = a.observed
                if case == "old-image":
                    a.on_read = lambda: setattr(a.reader, "preparation_frame", (a.observed, old_frame))
                if case == "exception":
                    a.on_read = lambda: self.fail("native read interrupted")
                    with self.assertRaisesRegex(AssertionError, "native read interrupted"):
                        a.io_read(PREP)
                else:
                    a.io_read("ReadScreen" if case == "entry" else PREP)
                a.on_read = None
                a.next_view = deepcopy(a.observed)
                a.io_read(PREP)
                self.assertEqual(len(a.logs), 1)
                self.assertEqual(len(a.reads), 2)


if __name__ == "__main__":
    unittest.main()
