"""Pure Python guards. Add --replay with ArkHarness Python for game02 + native io_holdings."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_supply_rack as rack

ITEM, OLD = "chess_item_4_01_e_a", "chess_item_6_03_e_a"
PRIOR = [None, None, None, None, OLD]
AFTER = [None, None, None, ITEM, OLD]


def line(i, key):
    return dict(screenSlot=i, status="occupied" if key else "empty", id=key,
                candidateIds=[key] if key else [])


def piece(key):
    return Obj(kind="item", id=key)


def fixture():
    s = Obj(game=2, stage_id="stage", mode_id="mode", round=10, band_id="band",
            preview_round=10, holdings_round=10, clock_round=10, dirty_areas=[],
            pending_action=None, pending_equipment_reward=None, pending_mimic_recruit=None,
            layout_step=None, layout_before=None, prep_round=None, reconnecting=False, dirty_rack_slot=None)
    t = Obj(temp=[None]*4+[piece(OLD)], guessed=[], unpredicted=[], gift_rack_slots=[],
            gd=Obj(item=lambda k: dict(isGolden=False, itemType="EQUIP") if k in (OLD, ITEM) else None),
            _item_fusion_partner=lambda k: None, _completes_item_merge=lambda k: False,
            _handslot=lambda kind: 3, deployed_chess_count=lambda: 0)
    return Obj(state=s, track=t, guard=Mock(), facts={"screen":"equipmentSelection"})


class Guard(unittest.TestCase):
    def setUp(self):
        self.plan = Mock(return_value=({}, 0))
        self.original = Mock(return_value=dict(applied=True, newPiecesAt=["temp:3"], reusedIdentityAt=[]))
        self.hook = Obj(reconcile_holdings=self.original)
        modules = {"harness.screen": Obj(holdings=self.hook),
                   "harness.runtime.prep_holdings": Obj(prep_read_details=self.plan)}
        mocked = patch.dict(sys.modules, modules)
        mocked.start()
        self.addCleanup(mocked.stop)

    def tearDown(self):
        self.assertIs(self.hook.reconcile_holdings, self.original)

    def test_clean_prior_and_forecast_do_not_change_track(self):
        live = fixture()
        prior = rack.before(live)
        self.assertEqual(rack.expected(live, prior, ITEM), AFTER)
        self.assertEqual(rack.before(live), PRIOR)
        self.assertEqual(prior, PRIOR)

    def test_unknown_unsettled_full_overflow_and_multiple_grants(self):
        for state in (dict(round=11), dict(holdings_round=9), dict(preview_round=9), dict(dirty_areas=["hand"]),
                      dict(dirty_rack_slot=0), dict(reconnecting=True), dict(pending_equipment_reward={}),
                      dict(pending_action={}), dict(layout_step={}), dict(prep_round=10)):
            live = fixture()
            vars(live.state).update(state)
            with self.subTest(state=state), self.assertRaises(RuntimeError):
                rack.before(live)
        for track in (dict(temp=[piece(OLD)]*5), dict(temp=[None]*5+[piece(OLD)]), dict(temp=[None]*4),
                      dict(temp=[None]*4+[piece("?")]), dict(guessed=[1]), dict(gift_rack_slots=[3])):
            live = fixture()
            vars(live.track).update(track)
            with self.subTest(track=track), self.assertRaises(RuntimeError):
                rack.before(live)
        self.plan.return_value = ({"temp": "scheduled equipment"}, 0)
        self.assertRaises(RuntimeError, rack.before, fixture())

    def test_invalid_card_merge_fusion_and_changed_prior(self):
        live = fixture()
        self.assertRaises(RuntimeError, rack.expected, live, PRIOR, "?")
        self.assertRaises(RuntimeError, rack.expected, live, AFTER, ITEM)
        for field, answer in (("_completes_item_merge", True), ("_item_fusion_partner", {}), ("_handslot", 1)):
            with patch.object(live.track, field, return_value=answer):
                self.assertRaises(RuntimeError, rack.expected, live, PRIOR, ITEM)

    def prep(self):
        live = self.live = fixture()
        live.state.round = live.state.clock_round = 11
        live.state.dirty_areas = ["temp"]
        live.facts["screen"] = "preparation"
        live.observed = dict(match=dict(round=11, stageId="stage"), self=dict(funds=3, deployCap=8, shop={}))
        live._read_plan = (10, {}, 0)
        self.scan = dict(stageId="stage", round=11, funds=3, hand=[], board=[], unreadTiles=[],
                         boardSource="screen", temp=[line(i,k) for i,k in enumerate(AFTER)])
        self.callback = Mock(side_effect=self.read)
        return live

    def read(self):
        live = self.live
        rec = self.hook.reconcile_holdings(live.track, self.scan, deploy_cap=8)
        live.facts["holdingsApplied"] = rec["applied"]
        live._holdings = dict(boardSource="screen", reads=dict.fromkeys(["hand","board","temp"]))
        live.state.dirty_areas = []
        live.state.holdings_round = 11
        live.track.temp[3] = piece(ITEM)
        return "native result"

    def check(self):
        return rack.reconcile(self.live, PRIOR, ITEM, 11, self.callback)

    def test_single_callback_chains_and_restores_existing_hook(self):
        self.prep()
        self.assertEqual(self.check(), ("native result", AFTER))
        self.assertRaises(RuntimeError, self.check)
        self.callback.assert_called_once_with()
        self.original.assert_called_once()

    def test_no_read_for_stale_or_other_reward(self):
        for state in (dict(round=12), dict(clock_round=10), dict(holdings_round=11), dict(dirty_areas=[]),
                      dict(dirty_areas=["hand","temp"]), dict(dirty_rack_slot=3), dict(pending_mimic_recruit={})):
            vars(self.prep().state).update(state)
            self.assertRaises(RuntimeError, self.check)
            self.callback.assert_not_called()
        self.prep().observed["self"]["shop"]["rewardPending"] = True
        self.assertRaises(RuntimeError, self.check)
        self.callback.assert_not_called()

    def test_raw_mismatch_never_reaches_original(self):
        for change in (dict(round=12), dict(stageId="other"), dict(funds=1), dict(rackSlots=[3]),
                       dict(hand=None), dict(board=None), dict(boardSource="track"), dict(unreadTiles=[1]),
                       dict(temp=[line(3, ITEM)])):
            self.prep()
            self.scan.update(change)
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                self.check()
        for slot, change in ((0, dict(screenSlot=False)), (2, line(2, ITEM)), (3, line(3, None)),
                             (3, line(3, OLD)), (3, dict(screenSlot=4)), (3, dict(status="unknown")),
                             (3, dict(candidateIds=[ITEM, OLD])), (4, dict(id=None, candidateIds=[OLD, ITEM]))):
            self.prep()
            self.scan["temp"][slot].update(change)
            with self.subTest(slot=slot, change=change), self.assertRaises(RuntimeError):
                self.check()
        self.original.assert_not_called()

    def test_no_callback_retry_after_error_missing_or_double_commit(self):
        for action in (TimeoutError("read"), lambda: None, lambda: (self.read(), self.read())):
            self.prep()
            self.callback.side_effect = action
            self.assertRaises(RuntimeError, self.check)
            self.callback.assert_called_once_with()
            self.assertIs(self.hook.reconcile_holdings, self.original)
        self.original.assert_called_once()

    def test_postconditions_checked_after_native_callback(self):
        for action in (lambda x: setattr(x.state, "game", 3), lambda x: setattr(x.state, "round", 12),
                       lambda x: setattr(x.state, "holdings_round", 10), lambda x: x.state.dirty_areas.append("temp"),
                       lambda x: x.track.temp.pop(), lambda x: x.facts.update(rewardVisible=True),
                       lambda x: x.facts.update(holdingsApplied=False), lambda x: x._holdings.update(rackSlots=[3])):
            self.prep()
            self.callback.side_effect = lambda: (self.read(), action(self.live))
            self.assertRaises(RuntimeError, self.check)


@unittest.skipUnless("--replay" in sys.argv, "optional native replay")
class Native(unittest.TestCase):
    def test_pc_r10_all_six_and_ambiguous_old_item(self):
        sys.path.insert(0, str(APP / ".runtime/ark-full/ArkHarness"))
        from harness import live as native
        from harness.screen import holdings
        from desktop_fastview import FastView

        game = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark/game02"
        doc = native.load_checkpoint(game / "state.json")
        gd = native.load(native.NEWSIM_CATALOG).for_mode("mode_multi_abyss")

        class Replay(FastView, native.Live):
            def __init__(self):
                self.gd, self.state = gd, native.GameState(**deepcopy(doc["state"]))
                self.track = native.Track(gd, legacy_equip_snapshot=False)
                if not native.restore_track(self.track, doc):
                    raise RuntimeError("No historical ledger")
                self.state.prep_expires_at = None
                self.facts, self.guard = dict(screen="equipmentSelection", multi=True), Mock()
                self.reader = Obj(preparation_frame=(None, None))
                self.a, self.tasker = Obj(multi=True, start="current"), None
                self._shop_open = self._fresh_opening = False
                self._collapsed = None
                self.save, self.log = Mock(), Mock()
                self.board_calibration = lambda stage: {"stageId":stage}
                self.flow = Mock(side_effect=lambda action, **kw: dict(submitted=True, slot=kw["slot"],
                                 cardId=kw["expected_id"], round=kw["expected_round"]))

        accepted = []
        for slot, code in enumerate(("5_10", "3_11", "4_01", "4_13", "1_03", "6_01", "4_01")):
            live = Replay()
            key = f"chess_item_{code}_e_a"
            prior = rack.before(live)
            self.assertEqual(prior, PRIOR)
            planned = rack.expected(live, prior, key)
            live.state.arm_prep_clock(11, perf_counter(), 80)
            live.offer = dict(idx=2 if slot == 6 else slot, id=key, kind="item", price=0)
            live.row = dict(commandId="offline", round=11, decision="supply draft")
            live.io_supply_submit("Supply.Submit")
            live.flow.assert_called_once()
            live._draft_binding = None
            live.facts.update(screen="preparation")
            stage = live.state.stage_id
            live.observed = dict(match=dict(round=11, stageId=stage),
                                 self=dict(funds=11, shop={}, deployCap=8, deployCount=live.track.deployed_chess_count()))
            live.io_read_plan()
            shadow = Replay().track
            shadow._acquire_item(key)
            own = shadow.to_screen()["self"]
            def row(i, p):
                return dict(line(i, p["id"]), kind=p["kind"]) if p else line(i, None)
            sample = dict(round=11, stageId=stage, funds=11, rackSlots=None, unreadTiles=[],
                          remaining=8-live.track.deployed_chess_count(), totalMs=1, boardSource="screen",
                          facingSource="field", temp=[line(i, p and p["id"]) for i,p in enumerate(own["temp"])],
                          hand=[row(i,p) for i,p in enumerate(own["hand"])],
                          board=[dict(row(i,p), row=p["row"], col=p["col"], facing=p["dir"])
                                 for i,p in enumerate(own["board"])])
            original = holdings.reconcile_holdings
            with patch.object(holdings, "scan_holdings", return_value=sample) as scan:
                if slot == 6:
                    sample["temp"][4].update(id=None, candidateIds=[OLD, ITEM])
                    self.assertRaises(RuntimeError, rack.reconcile, live, prior, key, 11, live.io_holdings)
                    self.assertIsNone(live.track.temp[3])
                    self.assertEqual(live.state.dirty_areas, ["temp"])
                else:
                    receipt = rack.reconcile(live, prior, key, 11, live.io_holdings)
                    self.assertEqual(receipt, (None, planned))
                    accepted.append(dict(slot=slot, cardId=key, observedRack=receipt[1]))
                scan.assert_called_once()
                self.assertIsNone(scan.call_args.kwargs["rack_slots"])
                self.assertEqual(scan.call_args.kwargs["areas"], {"board", "hand", "temp"})
                self.assertIs(holdings.reconcile_holdings, original)
        self.assertEqual(len(accepted), 6)
        if out := os.environ.get("ARK_EVIDENCE_OUTPUT"):
            path = Path(out) / "supply-rack" / "bundle.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            evidence = dict(offline=True, deviceInputs=0, verifiedLive=False, simulatedScan=True,
                            simulatedSubmit=True, source="game02", priorRack=PRIOR, round=11,
                            nativeAccepted=len(accepted), cases=accepted, ambiguousRejected=True)
            path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main(argv=[arg for arg in sys.argv if arg != "--replay"])
