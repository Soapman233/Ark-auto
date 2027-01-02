"""Run --replay [image.png] for the real N17 R10 failure with no device input."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_shop


ETHAN = "chess_char_3_18_a"
ITEM = "chess_item_3_12_e_a"


def row(text, score=.999, box=(313, 671, 41, 25)):
    return Obj(text=text, score=score, box=box)


class ShopTests(unittest.TestCase):
    def test_paid_confirmation_conflict_is_a_selected_only_stop(self):
        mode = self.reader.mode_id_hint = "mode_multi_normal"
        selected = self.order._joint_selection = (mode, {}, self.position)
        self.shop.Frame = Mock()
        argv = Obj(custom_recognition_param=json.dumps(desktop_shop._POPUP),
                   image=Obj(shape=(720, 1280, 3)))
        with patch("desktop_shop._capacity_veto", return_value=False), \
             patch("desktop_shop._prompt_clear", return_value=False) as check, \
             patch("desktop_shop._popup") as submit:
            self.assertIsNone(self.order.analyze(None, argv))
            check.assert_called_once_with(self.shop, self.order, None, argv.image, self.position)
            submit.assert_not_called()
        self.assertIs(self.order._joint_selection, selected)
        self.assertFalse(getattr(self.order, "_prompt_conflict", False))
        self.assertTrue(self.order._shop_blocked)
        # Even a later clean frame cannot authorize another confirmation.
        with patch("desktop_shop._capacity_veto", return_value=False), \
             patch("desktop_shop._prompt_clear", return_value=True):
            self.assertIsNone(self.order.analyze(None, argv))
        argv.custom_recognition_param = json.dumps(desktop_shop._BLOCKED)
        self.assertEqual(self.order.analyze(None, argv), (0, 0, 1, 1))

    def test_joint_prompt_is_exclusive_across_levels_and_devices(self):
        image = MagicMock(shape=(720, 1280, 3))
        image.__getitem__.return_value.__ge__.return_value = Obj(sum=lambda: 300)
        for pc, x, y, dy in ((True, 1037, 625, 87), (False, 1013, 617, 95)):
            with self.subTest(pc=pc):
                target, alias, other = (dict(center=[x, y]), dict(center=[x+4, y+3]),
                                        dict(center=[x-160, y]))
                self.reader.slots = {"shop": {"layouts": {"1": [target, other], "4": [alias]}}}
                self.order._shop_owner = Obj(guard=Obj(pc=pc))
                self.order.reward_kind = "item"
                frame = self.shop.Frame = Mock()
                active = set()

                def native(key, roi, roi_offset):
                    self.assertEqual(key, "InScene.PurchaseConfirmation")
                    self.assertEqual(roi_offset, [0] * 4)
                    self.assertEqual(roi[2:], [100, 4])
                    return Obj(hit=(roi[0]+50, roi[1]-dy) in active)

                frame.return_value.node.side_effect = native

                def clear(selected=None):
                    return desktop_shop._prompt_clear(self.shop, self.order, None, image, selected)

                self.assertTrue(clear())
                self.assertFalse(clear(target))
                active.update([(x, y), (x+4, y+3)])
                self.assertFalse(clear())
                self.assertTrue(clear(alias))
                self.assertTrue(clear(target))
                self.assertFalse(clear(other))
                self.assertFalse(clear(dict(center=[x+1, y])))
                active.add((x-160, y))
                self.assertFalse(clear(target))
                active.difference_update([(x, y), (x+4, y+3)])
                self.assertFalse(clear())
                self.assertFalse(clear(target))
                frame.return_value.node.side_effect = None
                frame.return_value.node.return_value = None
                self.assertFalse(clear())
                self.assertFalse(clear(target))
                self.reader.slots = {}
                self.assertFalse(clear())

    def setUp(self):
        self.position = dict(kind="chess", engineIndex=0, screenIndex=1,
                             nameROI=[317, 672, 119, 32], priceROI=[358, 528, 22, 23])
        self.rows = {
            "Screen.Mode": [row("标准模拟")],
            "Screen.ShopCardName": [row("伊桑", .990771)],
            "Shop.ConfirmBuyText": [row("突袭", .984892, (310, 648, 33, 12)), row("伊桑", .998226)],
            "Screen.ShopCardPrice": [row("3", .999423)],
        }
        self.frame = Obj(rows=lambda key, **kw: self.rows[key],
                         text=lambda key, **kw:"40" if key=="Screen.PrepSeconds" else None,
                         attach=lambda _: {"aroundName": [-8, -24, 24, 57]},
                         scene=lambda: "preparation", hit=lambda _: False)
        self.reader = Obj(read_mode=lambda _: {}, shop_positions=lambda *args: [self.position],
                          offer_names={"伊桑": [(ETHAN, {})]}, offer_kinds={ETHAN: "chess", ITEM: "item"},
                          face_keys={"char": [ETHAN]}, read_shop_slot=Mock(return_value={
                              "sold": False, "kind": "item", "id": ITEM}))

        class Native:
            def __init__(self, reader, slot, key, price, rnd):
                self.reader, self.slot, self.expected_id = reader, slot, key
                self.expected_price, self.expected_round, self.reward_kind = price, rnd, None

            def target(self, *args, **kwargs):
                # Original recognizer rejected the portrait. Only the private
                # OCR-only reader can return a target for this test.
                return None if self.reader.face_keys else "ocr-target"

        self.shop = Obj(BuyRecognition=Native, shop_reward_phase=Mock(return_value=False),
                        shop_status=Mock(return_value=(10, 4, 3)), shop_confirm_box=Mock(return_value=None))
        desktop_shop._install(self.shop)
        cls = self.shop.BuyRecognition
        desktop_shop._install(self.shop)
        self.assertIs(self.shop.BuyRecognition, cls)
        self.order = cls(self.reader, 0, ETHAN, 3, 10)

    def check(self, **kwargs):
        return self.order.target(self.frame, 10, 4, 3, **kwargs)

    @patch("desktop_recovery._joint_mode",lambda frame,mode: None)
    def test_paid_portrait_needs_current_operator_name_before_selection(self):
        self.reader.mode_id_hint = "mode_multi_funny"
        self.reader.face_keys = {}
        self.order._shop_copy = None
        with patch("ark_shop_name.inspect_name", return_value=Obj(ok=False,reason="mismatch")) as read:
            self.assertIsNone(self.check())
            read.assert_called_once_with(self.reader,self.frame,self.position,ETHAN,slot=0)
            self.assertTrue(self.order._shop_blocked)
            self.assertTrue(self.order._name_blocked)
            self.assertFalse(self.order._matched)
            read.return_value = Obj(ok=True)
            self.assertIsNone(self.check())
            self.assertEqual(read.call_count,1)
            self.order = self.shop.BuyRecognition(self.reader,0,ETHAN,3,10)
            self.assertEqual(self.check(),"ocr-target")
            self.assertTrue(self.order._matched)
            self.assertEqual(read.call_count,2)
            self.assertIsNone(self.check(pending=True))
            self.assertEqual(read.call_count,2)

    def test_paid_name_veto_revokes_copy_and_keeps_reward_out(self):
        self.reader.mode_id_hint = "mode_multi_funny"
        ticket = self.order._shop_copy = Obj(revoked=False)
        with patch("ark_shop_name.inspect_name", return_value=Obj(ok=False,reason="lowScore")) as read:
            self.assertTrue(desktop_shop._operator_identity(self.order,self.frame,dict(kind="item")))
            read.assert_not_called()
            self.assertFalse(desktop_shop._operator_identity(self.order,self.frame,self.position))
            self.assertTrue(ticket.revoked)
            argv = Obj(custom_recognition_param=json.dumps(desktop_shop._NAME))
            self.assertTrue(self.order.analyze(None,argv))
            self.order.reward_kind = "chess"
            self.assertIsNone(self.order.analyze(None,argv))

    def test_joint_paid_requires_independent_price_and_balance(self):
        self.reader.mode_id_hint = "mode_multi_funny"
        for price, funds, actual, phase in (
                ("3", 2, (10, 4, 2), False), ("2", 3, (10, 4, 3), False),
                ("3", 3, (9, 4, 3), False), ("3", 3, (10, 4, 2), False),
                ("3", 3, (10, 4, 3), None), ("3", 3, (10, 4, 3), True),
                ("3", None, (10, 4, None), False)):
            with self.subTest(price=price, funds=funds, actual=actual, phase=phase):
                self.rows["Screen.ShopCardPrice"] = [row(price)]
                self.shop.shop_reward_phase.return_value = phase
                self.shop.shop_status.return_value = actual
                self.assertFalse(desktop_shop._joint_target(
                    self.shop, self.order, self.frame, 10, 4, funds, self.position))
        self.shop.shop_status.return_value = (10, 4, 3)
        self.assertTrue(desktop_shop._joint_target(
            self.shop, self.order, self.frame, 10, 4, 3, self.position))

    def test_joint_reward_rejects_visible_price_or_paid_screen(self):
        self.reader.mode_id_hint = "mode_multi_funny"
        self.order.reward_kind, self.order.expected_price = "chess", 0
        self.shop.shop_reward_phase.return_value = True
        self.assertFalse(desktop_shop._joint_target(
            self.shop, self.order, self.frame, 10, 4, 3, self.position))
        for rows in ([row("3", .80)], [row("0"), row("3")]):
            self.rows["Screen.ShopCardPrice"] = rows
            self.assertFalse(desktop_shop._joint_target(
                self.shop, self.order, self.frame, 10, 4, 3, self.position))
        self.rows["Screen.ShopCardPrice"] = []
        self.assertTrue(desktop_shop._joint_target(
            self.shop, self.order, self.frame, 10, 4, 3, self.position))
        self.shop.shop_reward_phase.return_value = False
        self.assertFalse(desktop_shop._joint_target(
            self.shop, self.order, self.frame, 10, 4, 3, self.position))

    def test_joint_reward_confirmation_bound_to_this_order(self):
        mode = self.reader.mode_id_hint = "mode_multi_funny"
        self.order.reward_kind, self.order.expected_price = "chess", 0
        self.shop.shop_reward_phase.return_value = True
        self.rows["Screen.ShopCardPrice"] = []
        purchase = dict(slot=0, screenSlot=1, round=10, shopLevel=4, kind="chess", id=ETHAN,
                        price=0, fundsBefore=3)
        hit = Obj(detail=dict(position=self.position, purchase=dict(purchase, pendingConfirmation=True)))
        native = Obj(target=Mock(return_value=hit))

        def check():
            return desktop_shop._popup(self.shop, native, self.order, self.frame)

        self.assertIsNone(check())
        self.assertTrue(desktop_shop._joint_target(self.shop,self.order,self.frame,10,4,3,self.position))
        self.order._joint_selection = (mode, purchase, self.position)
        for status in ((9, 4, 3), (10, 5, 3), (10, 4, 2), (None, 4, 3), None):
            self.shop.shop_status.return_value = status
            self.assertIsNone(check())
        self.shop.shop_status.return_value = (10, 4, 3)
        for phase in (False, None):
            self.shop.shop_reward_phase.return_value = phase
            self.assertIsNone(check())
        self.shop.shop_reward_phase.return_value = True
        self.reader.mode_id_hint = "mode_multi_abyss"
        self.assertIsNone(check())
        self.reader.mode_id_hint = mode
        native.target.assert_not_called()
        for delta in (dict(slot=1), dict(screenSlot=3), dict(price=2), dict(id=ITEM),
                      dict(kind="item"), dict(pendingConfirmation=False)):
            native.target.return_value = Obj(detail=dict(
                position=self.position, purchase={**hit.detail["purchase"], **delta}))
            self.assertIsNone(check())
        native.target.return_value = hit
        self.assertIs(check(), hit)
        native.target.assert_called_with(self.order, self.frame, 10, 4, 3, pending=True)
        self.assertIsNone(check())

    def test_single_target_and_private_reader(self):
        faces = self.reader.face_keys
        self.assertEqual(self.check(), "ocr-target")
        self.assertIsNone(self.check())
        self.assertIsNone(self.check(pending=True))
        self.assertIs(faces, self.reader.face_keys)
        self.assertTrue(faces)

    def test_evidence_must_be_unambiguous(self):
        for key, rows in [
            ("Screen.ShopCardName", []), ("Screen.ShopCardName", [row("伊桑", .9)]),
            ("Screen.ShopCardPrice", [row("2")]), ("Screen.ShopCardPrice", [row("3", .83)]),
            ("Shop.ConfirmBuyText", [row("伊桑", box=(479, 672, 38, 25))]),
            ("Shop.ConfirmBuyText", [row("伊桑"), row("极光")]),
            ("Shop.ConfirmBuyText", [row("确认购买")]),
        ]:
            with self.subTest(key=key, rows=rows):
                prior, self.rows[key] = self.rows[key], rows
                self.assertIsNone(self.check())
                self.rows[key] = prior
        self.reader.offer_names["伊桑"].append(("other", {}))
        self.assertIsNone(self.check())

    def test_no_correction_after_input_or_on_unknown_phase(self):
        self.assertIsNone(self.check(pending=True))
        self.assertIsNone(self.check(sold=True))
        self.order._matched = True
        self.assertIsNone(self.check())
        self.order._matched = False
        for phase in (None, True):
            self.shop.shop_reward_phase.return_value = phase
            self.assertIsNone(self.check())
        self.shop.shop_reward_phase.return_value = False
        self.shop.shop_confirm_box.return_value = (1, 2, 3, 4)
        self.assertIsNone(self.check())
        self.reader.read_shop_slot.assert_not_called()

    def test_only_paid_item_prediction_in_operator_slot(self):
        for card in [None, dict(sold=True), dict(sold=False, kind="chess")]:
            self.reader.read_shop_slot.return_value = card
            self.assertIsNone(self.check())
        self.position["kind"] = "item"
        self.assertIsNone(self.check())

    def test_recheck_round_level_funds_and_slot(self):
        for status in [None, (None, 4, 3), (9, 4, 3), (10, 3, 3), (10, 4, 2)]:
            self.shop.shop_status.return_value = status
            self.assertIsNone(self.check())
        self.shop.shop_status.return_value = (10, 4, 3)
        self.assertIsNone(self.order.target(self.frame, 9, 4, 3))
        self.position["engineIndex"] = 1
        self.assertIsNone(self.check())


def replay(path):
    kit = BUNDLE / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    os.environ.update(PATH=str(kit / "runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
    from desktop_probe import decode_frame
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from maa.resource import Resource
    from harness.screen import shop
    from harness.screen.native import OfflineController, completed_data
    from harness.screen.read import Reader, CATALOG
    from harness.screen.session import SessionRecognizers, run, task_recognition

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    reader = Reader(CATALOG, json.loads((kit / "calib/slots.json").read_text("utf8")))
    reader.mode_id_hint, reader.shop_level_hint, reader.band_id_hint = "mode_single_17", 4, "band_bonus"
    controller = OfflineController(decode_frame(path))
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(kit / "resource").wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    tasker.screen_recognizers = SessionRecognizers(resource)

    def read(recognizer):
        node = "Shop.ExpectedOffer"
        with task_recognition(tasker, "ArkShopBuy", recognizer):
            job = run(tasker, node, {node: {"action": "DoNothing", "next": [], "timeout": 360}})
        assert all(not n.action or n.action.action.value == "DoNothing" for n in job.nodes)
        return completed_data(job.nodes, node)

    faces = reader.face_keys
    assert read(shop.BuyRecognition(reader, 0, ETHAN, 3, 10)) is None
    desktop_shop.install()
    desktop_shop.install()
    order = shop.BuyRecognition(reader, 0, ETHAN, 3, 10)
    result = read(order)
    assert result["purchase"] == dict(slot=0, screenSlot=1, round=10, shopLevel=4,
                                      kind="chess", id=ETHAN, price=3, fundsBefore=3)
    assert order._reconciled and read(order) is None
    for args in [(0, ITEM, 2, 10), (1, ETHAN, 3, 10), (0, ETHAN, 2, 10), (0, ETHAN, 3, 9)]:
        assert read(shop.BuyRecognition(reader, *args)) is None
    normal = shop.BuyRecognition(reader, 1, "chess_char_3_07_a", 3, 10)
    assert read(normal)["purchase"]["slot"] == 1 and not normal._reconciled
    assert reader.face_keys is faces
    print("N17 R10, no input, original rejected, checked", result["purchase"],
          "duplicate, wrong item, slot, price and round rejected")


def joint_replay():
    import tempfile
    from unittest.mock import patch
    kit = BUNDLE / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    log = ROOT / "runs/desktop/joint034-live-01-c"
    os.environ.update(PATH=str(kit / "runtime")+os.pathsep+os.environ["PATH"],
                      ARK_HARNESS_CONFIG=str(log / "config.yaml"))
    from harness.config import settings
    from harness.screen import capture, commander, shop, flow
    from harness.screen.native import OfflineController
    from harness.screen.read import read_screen
    from desktop_probe import decode_frame
    path = next((log / "live/alpha-ark/maa/on_error").glob("*Shop.BuySlot.png"))

    class Static(OfflineController):
        taps = 0
        popup = None

        def touch_down(self, *args):
            self.taps += 1
            if self.popup is not None:
                self.image = self.popup
            return True

        click = touch_down

        def touch_up(self, *args):
            return True

    ctrl = Static(decode_frame(path))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
          patch.object(capture, "connect", side_effect=AssertionError("No devices")),
          patch.object(commander, "build_card_templates", return_value=None)):
        ses = capture.session(controller=ctrl, catalog=settings("paths").catalog, log_dir=Path(tmp))
        reader = ses.reader
        snap = flow.observe_snapshot(ses.tasker)
        assert snap["round"] == 7 and snap["canReady"] is True
        state = read_screen(ses.tasker, reader)
        assert state["config"]["modeId"] == "mode_multi_funny"
        assert state["match"]["stageId"] == "act3autochess_m01"
        assert state["self"]["funds"] == 2
        assert state["self"]["shop"]["slots"][3]["price"] == 3
        reader.mode_id_hint, reader.shop_level_hint, reader.band_id_hint = "mode_multi_funny", 3, "band_amiya"
        desktop_shop.install()
        import ladder_recovery
        from harness.live import Live, GameState, load, NEWSIM_CATALOG
        from desktop_clock import PrepClock
        from time import perf_counter
        native = shop.run_task

        def record(tasker, entry, override):
            assert not override["Scene.ReopenPurchase"]["enabled"]
            assert not override["Scene.ConfirmPurchase"]["enabled"]
            job = native(tasker, entry, override)
            print(job.names, ctrl.taps)
            return job

        shop.run_task = record
        ladder_recovery.install(lambda: None)
        for slot, name, price in ((3, "chess_char_2_17_a", 3), (1, "chess_char_1_14_a", 2)):
            try:
                shop.buy_slot(ses.tasker,reader,slot,expected_id=name,expected_price=price,expected_round=7)
            except ladder_recovery._NoPurchaseInput:
                assert slot == 3 and ctrl.taps == 0
            except ladder_recovery._SelectedOnly as exc:
                assert slot == 1 and ctrl.taps == 1 and exc.purchase["price"] == 2
                assert desktop_shop.clear_paid_shop(Obj(reader=reader, tasker=ses.tasker), exc.purchase)
                print("Single tap confirmed", exc.purchase)
                live = object.__new__(Live)
                mode = "mode_multi_funny"
                live.state = GameState(game=0, mode_id=mode, round=7, prep_round=7, clock_round=7,
                                       holdings_round=7, shop_level=3, band_id="band_amiya",
                                       stage_id=state["match"]["stageId"], dirty_areas=["board", "hand"])
                live.tasker, live.reader, live.observed = ses.tasker, reader, state
                live.gd, live.clock = load(NEWSIM_CATALOG).for_mode(mode), PrepClock()
                live.a = Obj(start="attach", multi=True)
                live.guard = Obj(pc=False)
                live.req = dict(mode="joint", device="adb", modeId=mode, commander="band_amiya")
                live.command, live.multi_modes = dict(name="buy", slot=1), {mode}
                live.facts = dict(command="buy", multi=True, start="current", screen="preparation")
                live.stop_event, live._prep_timer = None, None
                live.save, live.log = Mock(), Mock()
                live.start_prep_timer(7, perf_counter(), 54)
                live.prep_deadline = lambda: live.state._deadline
                assert ladder_recovery._recover(live, exc, lambda: None)
                assert not ladder_recovery._recover(live, exc, lambda: None)
                assert live.state.dirty_areas == ["board", "hand", "temp"]
                print("Verified recovery", live.log.call_args.args[0]["result"])
                # Simulate the single-tap version of the R7 free-reward
                # transition. The historical double-tap is explicitly rejected
                # in test_ladder_recovery; this is not a receipt for that run.
                live._recovery_attempts = set()
                live._shop_rescan = None
                sys.path.append(str(ROOT / "tools"))
                import desktop_reward_trace
                case = desktop_reward_trace.trace()
                live.command, live.reward_slot = case["command"], case["selected"]["slot"]
                live.observed = case["observed"]
                live.offer = live.observed["self"]["shop"]["slots"][live.reward_slot]
                live.facts.update(rewardVisible=True, rewardPending=True)
                reward = ladder_recovery._SelectedOnly(case["selected"], True)
                assert ladder_recovery._recover(live, reward, lambda: None)
                assert live.log.call_args.args[0]["result"]["slotMap"] == dict(policy=3,engine=3,screen=4)
                assert live.facts["rewardVisible"] and not ladder_recovery._recover(live, reward, lambda: None)
                print("Single reward tap -> normal shop -> rescan")
            else:
                raise AssertionError("A still frame cannot complete a purchase")
        assert ctrl.taps == 1

        # All three archived cards are centered at x=690 and cost 2. Only
        # the R1 order actually belongs to the R1 confirmation frame. These
        # deliberately misordered frames are not claims about the live trace.
        frames = ROOT / ".runtime/trial10"
        ctrl.popup = decode_frame(frames / "joint034-buy.png")
        for rnd, level, before, slot, key in (
                (7, 3, path, 1, "chess_char_1_14_a"),
                (4, 1, frames / "joint034-r4c.png", 0, "chess_char_1_15_a"),
                (1, 1, frames / "joint034-r1.png", 0, "chess_char_1_10_a")):
            reader.shop_level_hint = level
            ctrl.image, ctrl.taps = decode_frame(before), 0
            try:
                receipt = shop.buy_slot(ses.tasker, reader, slot, expected_id=key,
                                        expected_price=2, expected_round=rnd)
            except ladder_recovery._SelectedOnly as exc:
                assert rnd != 1 and ctrl.taps == 1 and exc.purchase["round"] == rnd
                assert exc.purchase["id"] == key
                print(f"R{rnd} -> R1 mismatched popup refused, no confirmation")
            else:
                assert rnd == 1 and ctrl.taps == 2
                assert receipt == dict(round=1, slot=0, screenSlot=1, shopLevel=1, price=2, id=key,
                                       fundsBefore=4, kind="chess", submitted=True)
                print("R1 -> matching popup submitted exactly once in replay")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--replay"]:
        if len(sys.argv) > 2:
            image = Path(sys.argv[2])
        else:
            packs = Path(os.environ["LOCALAPPDATA"]) / "ArkAuto/packs"
            image = next(packs.glob("*/runs/desktop/*/live/alpha-ark/maa/on_error/"
                                   "2026.12.22-12.25.50.362_Scene.ShopChoice.png"))
        replay(image)
    elif sys.argv[1:2] == ["--joint"]:
        joint_replay()
    else:
        unittest.main()
