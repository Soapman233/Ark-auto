"""Offline pipeline tests. No ArkHarness, simulator or tasker is required."""
import sys
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from tools.ladder_inventory import InventoryMixin, _Verified, _install, _install_inspections, _recheck_identity, _precise_level


class BoardIdentity(unittest.TestCase):
    def setUp(self):
        self.piece=dict(row=10,col=4,name='A',source='details',id=None,baseId='a',
                        facing='RIGHT',candidateIds=['a','b'])
        self.field=dict(round=13,funds=11,remaining=0,pieces=[self.piece])
        self.new=dict(name='A',baseId='a',id='b',candidateIds=['b'])

    def test_single_exact_fresh_match(self):
        inspect=Mock(return_value={(10,4):self.new})
        self.assertTrue(_recheck_identity(self.field,inspect))
        inspect.assert_called_once_with([(10,4)],(13,11,0))
        self.assertEqual(self.piece['id'],'b')
        self.assertEqual(self.piece['facing'],'RIGHT')
        self.assertFalse(_recheck_identity(self.field,inspect))
        self.assertEqual(inspect.call_count,1)

    def test_tight_level_needs_two_consistent_readings(self):
        reader=Obj(shop_names={'A':[('chess',i,{'status':{'level':lv}}) for i,lv in [('a',1),('b',60)]]})
        for values,expected in [(['1','1',None],'a'),(['60','60','60'],'b'),
                                (['1','1','60'],None),([None,None,'1'],None),(['17']*3,None)]:
            frame=Mock()
            frame.roi.return_value=[110,216,50,32]
            frame.rows.side_effect=[[Obj(text='17',score=.79)]]+[
                [Obj(text=val,score=.98)] if val else [] for val in values]
            self.assertEqual(_precise_level(self.piece,reader,frame)['id'],expected)
        frame.rows.side_effect=[[Obj(text='17',score=.95)]]
        self.assertIsNone(_precise_level(self.piece,reader,frame)['id'])

    def test_never_infers_from_ledger(self):
        for change in (dict(name='B'),dict(kind='token'),dict(baseId='c'),dict(id=None),
                       dict(id='c',candidateIds=['c']),dict(candidateIds=['a','b'])):
            inspect=Mock(return_value={(10,4):{**self.new,**change}})
            self.assertFalse(_recheck_identity(self.field,inspect))
            self.assertIsNone(self.piece['id'])
        self.field['pieces'].append(dict(self.piece,col=5))
        self.assertFalse(_recheck_identity(self.field,None))


def empty(i):
    return dict(screenSlot=i, status="empty", id=None)


def piece(uid=1, name="A"):
    return Obj(uid=uid, id=name, kind="chess", items=[])


def area(rows):
    return dict(round=5, funds=7, stageId="map", remaining=7, slots=rows)


class NativeRead:
    def __init__(self, live):
        self.reader = live.reader
        self.facts = dict(hand=True, board=True, expanded=True, summons=False)
        self.shop_frame = live.reader.preparation_frame[1]
        self.view = dict(round=5, funds=7, expanded=True)
        self.phases = [self.view]
        self.deployed, self.deploy_cap = 1, 8
        self.saved_ids = {}
        self.summons = ()
        self.board = live.board
        self.field = self.hand = self.temp = None
        self.tasker = self.rack_slots = self.bare = self.reviewed = None
        self.board_ok = True

    def io_shop_frame(self, view, params):
        self.facts["frameComplete"] = self.board_ok
        if self.board_ok and self.facts["board"]:
            self.field = dict(pieces=["A"], remaining=7)
        if self.facts["hand"]:
            self.hand = "native"

    def io_hand(self):
        self.hand = "native"

    def io_items(self):
        self.temp = "native"


class NativeLive:
    def __init__(self):
        self.reader = Obj(slots={"equipment": {"centersByView": {"shopExpanded": list(range(5))}}})
        self.state = Obj(round=5, holdings_round=5, mode_id="solo", game=1, dirty_areas=[],
                         dirty_rack_slot=None, pending_action=None, layout_step=None, layout_before=None)
        self.board = dict(stageId="map")
        self.observed = {"match": dict(stageId="map", round=5),
                         "self": dict(shop=dict(slots=[1]), deployCount=1, deployCap=8, funds=7)}
        self.reader.preparation_frame = (self.observed, Obj(shape=(720, 1280, 3)))
        self.track = Obj(board={"1,1": piece()}, hand=[None]*10, temp=[None]*5,
                         deployed_chess_count=lambda: 1,
                         _chess_locs=lambda: [dict(area="board", piece=self.track.board["1,1"])])
        self.gd = Obj(merge_count=lambda cid: 3, base_id_of=lambda cid: cid, is_golden=lambda cid: False)
        self.save = Mock()
        self.facts = dict(holdingsApplied=True)
        self.native = Mock(return_value=dict(reads={"board": "test", "hand": "test"}))
        self.offer = dict(id="A")
        self.receipt = dict(submitted=True, kind="chess", id="A", round=5, price=0)

    def holdings_plan(self, obs, force):
        return self.state.holdings_round, {}, 0

    def mark_holdings_dirty(self, *areas):
        self.state.dirty_areas = sorted(set(self.state.dirty_areas).union(areas))

    def io_reward_submit(self, decision, consume_target):
        self.mark_holdings_dirty("hand")
        return self.receipt

    def refresh_holdings(self, obs, board, **kwargs):
        return self.native()


class Live(InventoryMixin, NativeLive):
    pass


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.live = Live()
        self.h = Obj(HoldingsRead=NativeRead, HAND=10, TEMP=5,
                     bench_matches=Mock(return_value=[empty(i) for i in range(10)]),
                     read_hand=Mock(), read_equipment_slots=Mock())
        self.e = Obj(empty_slot_row=empty, equipment_recognizer=Mock(),
                     empty_rack_slots=Mock(return_value=list(range(5))))
        _install(self.h, self.e)
        modules = {"harness": Obj(), "harness.screen": Obj(holdings=self.h, equipment_read=self.e)}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.snapshot()

    def snapshot(self):
        self.verified = _Verified((1, "solo", "map", 5))
        self.verified.update(self.live.track, ["board", "hand", "temp"], None)
        self.live._inventory_verified = self.verified

    def request(self):
        self.live.reader._ladder_inventory = self.live._inventory_scan(
            self.live.observed, self.live.board, 5, {}, False, None)
        return self.h.HoldingsRead(self.live)

    def refresh(self, **kw):
        return self.live.refresh_holdings(self.live.observed, self.live.board, **kw)

    def test_board_fails_keep_complete_hand(self):
        req = self.request()
        req.board_ok = False
        req._board_hints = Mock(return_value={(1, 1): "A"})
        req.io_shop_frame("shopExpanded", dict(identity=.8))
        self.assertFalse(req.facts["frameComplete"])
        self.assertFalse(req.facts["hand"])
        self.assertTrue(req.facts["board"])
        self.assertEqual(len(req.hand["slots"]), 10)
        self.assertEqual(req.saved_ids, {(1, 1): "A"})

    def inspection_modules(self):
        class Hand:
            def analyze(self, context, argv):
                return Obj(detail=argv.detail)

        player = Hand()
        player.reader = self.live.reader
        tasker = Obj(screen_recognizers=Obj(_recognizers={
            "ArkHand": Obj(active=player), "ArkBoardRead": Obj(active=Obj(reader=self.live.reader))
        }))
        hand = Obj(HandRecognition=Hand, run_task=Mock())
        board = Obj(run_task=Mock())
        self.inspect_hand = hand.run_task
        self.inspect_board = board.run_task
        _install_inspections(board, hand)
        _install_inspections(board, hand)
        return board, hand, player, tasker

    def test_native_details_only_change_idle_time_in_scope(self):
        board, hand, player, tasker = self.inspection_modules()
        board.run_task(tasker, "BoardRead.Inspect")
        self.assertIsNone(self.inspect_board.call_args.args[-1])
        req = self.request()
        board.run_task(tasker, "BoardRead.Inspect")
        self.assertEqual(self.inspect_board.call_args.args[-1],
                         {"BoardRead.ReadDetails": {"pre_delay": 0, "post_delay": 120}})
        opts = {"BoardRead.Empty": {"enabled": True}}
        board.run_task(tasker, "BoardRead.Inspect", opts)
        self.assertIs(self.inspect_board.call_args.args[-1], opts)
        tasker.screen_recognizers._recognizers["ArkBoardRead"].active.allow_missing = True
        board.run_task(tasker, "BoardRead.Inspect")
        self.assertIsNone(self.inspect_board.call_args.args[-1])
        self.assertEqual(req._scope().stats["boardDetails"], 1)
        hand.run_task(tasker, "Hand.ScanBare")
        self.assertIsNone(self.inspect_hand.call_args.args[-1])
        self.assertFalse(hasattr(player, "_ladder_early_read"))

    def test_hand_detail_unsettled_retries_read_without_second_pick(self):
        req = self.request()
        board, hand, player, tasker = self.inspection_modules()
        def inspect(tasker, entry, options):
            self.assertEqual(options, {"Hand.Pick": {"post_delay": 320}})
            arg = Obj(node_name="Hand.ReadDetails", detail={"id": None})
            self.assertIsNone(player.analyze(None, arg))
            self.assertIsNotNone(player.analyze(None, arg))
            arg.detail["id"] = "A"
            return player.analyze(None, arg)
        self.inspect_hand.side_effect = inspect
        self.assertEqual(hand.run_task(tasker, "Hand.Inspect").detail["id"], "A")
        self.assertEqual(req._scope().stats["handRechecks"], 1)
        self.assertEqual(self.inspect_hand.call_count, 1)
        self.inspect_hand.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            hand.run_task(tasker, "Hand.Inspect")
        self.assertFalse(hasattr(player, "_ladder_early_read"))

    def test_leader_has_native_geometry_with_fast_details(self):
        self.live.board["deployField"] = "bossRight"
        req = self.request()
        self.assertIsNone(req._scope())
        req.io_shop_frame("shopExpanded", dict(identity=.8))
        self.assertEqual(req.hand, "native")
        board, hand, player, tasker = self.inspection_modules()
        hand.run_task(tasker, "Hand.Inspect")
        self.assertEqual(self.live.reader._ladder_inventory.stats["handDetails"], 1)
        self.live.board["deployField"] = "invalid"
        self.request()
        self.assertIsNone(self.live.reader._ladder_inventory)

    def test_partial_hand_only_reads_missing_and_moved(self):
        self.live.track.hand[4] = piece(4)
        req = self.request()
        self.h.bench_matches.return_value.pop()
        req.io_shop_frame("shopExpanded", dict(identity=.8))
        self.assertFalse(req.facts["board"])
        self.assertTrue(req.facts["hand"])
        self.assertFalse(req.facts["frameComplete"])
        self.h.read_hand.return_value = area([empty(4), empty(9)])
        req.io_hand()
        self.assertEqual(self.h.read_hand.call_args.kwargs["indices"], [4, 9])
        self.assertEqual(req.hand["slots"], [empty(i) for i in range(10)])
        self.assertEqual(req.phases[-1], req.hand)

    def test_complete_bench_disagreeing_on_golden_variant_is_rechecked(self):
        self.live.track.hand[3] = piece(3, "A_gold")
        self.snapshot()
        self.h.bench_matches.return_value[3] = dict(screenSlot=3, status="occupied", id="A")
        req = self.request()
        req.io_shop_frame("shopExpanded", dict(identity=.8))
        self.assertFalse(req.facts["frameComplete"])
        self.h.read_hand.return_value = area([dict(screenSlot=3, status="occupied", id="A_gold")])
        req.io_hand()
        self.assertEqual(self.h.read_hand.call_args.kwargs["indices"], [3])
        self.assertEqual(req.hand["slots"][3]["id"], "A_gold")

    def test_inconsistent_deployment_never_combined(self):
        req = self.request()
        self.h.bench_matches.return_value.pop()
        req.io_shop_frame("shopExpanded", dict(identity=.8))
        self.h.read_hand.return_value = dict(area([empty(9)]), remaining=6)
        with self.assertRaisesRegex(RuntimeError, "Deployment"):
            req.io_hand()

    def test_malformed_bench_and_duplicate_do_not_complete(self):
        req = self.request()
        self.h.bench_matches.return_value.append(empty(2))
        req.io_shop_frame("shopExpanded", dict(identity=.8))
        self.assertFalse(req.facts["frameComplete"])
        req.io_hand()
        self.assertEqual(req.hand, "native")

    def test_dirty_or_replaced_board_gets_no_hint(self):
        self.live.state.dirty_areas = ["board"]
        self.assertEqual(self.request()._scope().matching_board(), {})
        self.live.state.dirty_areas = []
        self.live.track.board["1,1"] = piece(99)
        self.assertEqual(self.request()._scope().matching_board(), {})

    def test_rack_never_predicts_equipment_or_deletes_occupied(self):
        self.live.track.temp[0] = piece(99)
        self.e.empty_rack_slots.return_value = [0, 1, 2, 3]
        req = self.request()
        self.h.read_equipment_slots.return_value = area([empty(0), empty(4)])
        req.io_items()
        self.assertEqual(self.h.read_equipment_slots.call_args.args[2], [0, 4])
        self.assertEqual([r["screenSlot"] for r in req.temp["slots"]], list(range(5)))

    def test_rack_all_empty_needs_no_input(self):
        req = self.request()
        req.io_items()
        self.h.read_equipment_slots.assert_not_called()
        self.assertEqual(req._scope().stats["rackFrameSlots"], 5)
        self.assertEqual(len(req.temp["slots"]), 5)

    def test_single_grants_summons_and_view_changes_bypass(self):
        for key in ("grant", "summon", "changed", "image"):
            with self.subTest(key):
                req = self.request()
                if key == "grant":
                    req.rack_slots = [4]
                elif key == "summon":
                    req.facts["summons"] = True
                elif key == "changed":
                    req.phases.append(req.view)
                else:
                    req.shop_frame = object()
                req.io_items()
                self.assertEqual(req.temp, "native")

    def test_forced_gap_reward_stale_and_recovery_reads_bypass(self):
        for key in ("force", "gap", "reward", "stale", "pending", "overflow", "wrongShape"):
            with self.subTest(key):
                self.live = Live()
                if key == "gap":
                    self.live.state.holdings_round = 2
                elif key == "reward":
                    self.live.observed["self"]["shop"]["rewardPending"] = True
                elif key == "stale":
                    self.live.observed = self.live.observed.copy()
                elif key == "pending":
                    self.live.state.pending_action = "buy"
                elif key == "overflow":
                    self.live.track.temp.append(piece())
                elif key == "wrongShape":
                    self.live.reader.preparation_frame[1].shape = (1080, 1920, 3)
                self.live.native.side_effect = lambda: dict(
                    reads={}, skipped=not hasattr(self.live.reader, "_ladder_inventory"))
                self.assertTrue(self.refresh(force=key == "force")["skipped"])

    def test_exception_preserves_failure_and_removes_scope(self):
        self.live.native.side_effect = RuntimeError("HUD")
        with self.assertRaisesRegex(RuntimeError, "HUD"):
            self.refresh()
        self.assertIsNone(self.live._inventory_verified)
        self.assertFalse(hasattr(self.live.reader, "_ladder_inventory"))

    def test_two_same_rewards_merge_across_receipts_and_commit_once(self):
        self.live.track.board["1,1"].items.append(piece(99))
        self.live.state.dirty_rack_slot = 3
        for _ in range(2):
            self.live.io_reward_submit("recruitment reward", False)
        self.live.native.assert_not_called()
        self.assertEqual(self.live.state.dirty_areas, ["board", "hand", "temp"])
        self.assertIsNone(self.live.state.dirty_rack_slot)
        self.live.native.return_value["reads"]["temp"] = "merge"
        self.assertEqual(self.refresh()["inventory"]["recruitments"], 2)
        self.live.native.assert_called_once()
        self.assertIsNone(self.live._inventory_rewards)

    def test_reconciliation_failure_drops_hints_keeps_reward_batch(self):
        self.live.io_reward_submit("recruitment reward", False)
        self.live.facts["holdingsApplied"] = False
        self.refresh()
        self.assertIsNone(self.live._inventory_verified)
        self.assertEqual(self.live._inventory_rewards.ids, ["A"])
        self.live.state.game += 1
        self.refresh()
        self.assertIsNone(self.live._inventory_rewards)

    def test_other_receipts_do_not_count(self):
        self.live.io_reward_submit("equipment reward", True)
        for bad in [dict(id="B"), dict(kind="item"), dict(price=1), dict(round=4), dict(submitted=False)]:
            with patch.dict(self.live.receipt, bad):
                self.live.io_reward_submit("recruitment reward", False)
        self.assertIsNone(self.live._inventory_rewards)


if __name__ == "__main__":
    unittest.main()
