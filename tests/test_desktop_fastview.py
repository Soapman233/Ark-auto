"""Unit checks. Use --replay with ArkHarness Python for the offline OCR fixtures."""
from pathlib import Path
import json
import os
import sys
from time import perf_counter
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_fastview as fast


def session():
    state = Obj(round=9, holdings_round=8, clock_round=9, pending_action=None,
                dirty_areas=[], layout_step=None, layout_before=None, reconnecting=False)
    observed = {"match": {"round": 9}, "self": {"shop": {"slots": [{}]}, "funds": 5,
                                               "deployCap": 8, "deployCount": 1}}
    track = Obj(hand=[Obj(id="a")], board={"1,2": Obj(id="b", dir="LEFT")},
                deployed_chess_count=lambda: 1)
    return Obj(state=state, reader=Obj(preparation_frame=(observed, object())), observed=observed,
               _collapsed=None, track=track, _read_plan=(8, {}, 0), guard=Mock(),
               prep_deadline=Mock(return_value=perf_counter() + 60), gd=Obj(boss_round=14, hidden_round=15))


class Read:
    def __init__(self, reader, image):
        self.reader, self.shop_frame = reader, image
        self.field = self.hand = None
        self.facts = dict(board=True, hand=True, normalField=True, expanded=True, summons=False, temp=True)
        self.calls = []

    def io_shop_frame(self, view, params):
        areas = {key for key in ("board", "hand") if self.facts[key]}
        self.calls.append(areas)
        self.facts["frameComplete"] = areas <= params
        if self.facts["frameComplete"]:
            if "board" in areas:
                self.field = {"pieces": [dict(row=1, col=2, id="b", facing="LEFT")]}
            if "hand" in areas:
                self.hand = {"slots": [dict(screenSlot=0, status="occupied", id="a")]}


class Holdings(unittest.TestCase):
    def test_clean_bound_opening_only(self):
        live = session()
        self.assertIs(fast._opening_frame(live), live.reader.preparation_frame[1])
        for key, bad in dict(dirty_areas=["temp"], pending_action={}, layout_step={},
                             layout_before={}, reconnecting=True, holdings_round=7).items():
            live = session()
            setattr(live.state, key, bad)
            self.assertIsNone(fast._opening_frame(live))
        live = session()
        live.observed = dict(live.observed)
        self.assertIsNone(fast._opening_frame(live))
        live = session()
        live.observed["self"]["deployCount"] = 2
        self.assertIsNone(fast._opening_frame(live))

    def test_partial_complete_and_no_match(self):
        live, module = session(), Obj(HoldingsRead=Read)
        image = fast._opening_frame(live)
        for success in ({"hand"}, {"board"}, {"hand", "board"}, set()):
            stats = {}
            with fast._split_read(module, live.reader, image, live.track, stats):
                request = module.HoldingsRead(live.reader, image)
                request.io_shop_frame("shopExpanded", success)
            self.assertIs(module.HoldingsRead, Read)
            self.assertEqual(request.calls, [{"board"}, {"hand"}])
            self.assertEqual(set(stats["shopFrameAreas"]), success)
            self.assertEqual(bool(request.hand), "hand" in success)
            self.assertEqual(bool(request.field), "board" in success)
            self.assertEqual(request.facts["frameComplete"], len(success) == 2)
            self.assertTrue(request.facts["temp"])
            if len(success) < 2:
                for area in ("hand", "board"):
                    self.assertEqual(request.facts[area], area not in success)

    def test_identity_and_direction_conflict_fall_back(self):
        live, module = session(), Obj(HoldingsRead=Read)
        image = fast._opening_frame(live)
        live.track.board["1,2"].dir = "RIGHT"
        live.track.hand[0].id = "other"
        with fast._split_read(module, live.reader, image, live.track, {}):
            for success in ({"hand"}, {"board"}):
                request = module.HoldingsRead(live.reader, image)
                request.io_shop_frame("shopExpanded", success)
                self.assertIsNone(request.field)
                self.assertIsNone(request.hand)
                self.assertTrue(request.facts["hand"] and request.facts["board"])

    def test_other_session_or_summons_uses_original_and_errors_restore_adapter(self):
        live, module = session(), Obj(HoldingsRead=Read)
        image = fast._opening_frame(live)
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            with fast._split_read(module, live.reader, image, live.track, {}):
                for reader, frame, summon in ((live.reader, image, True), (object(), image, False),
                                               (live.reader, object(), False)):
                    request = module.HoldingsRead(reader, frame)
                    request.facts["summons"] = summon
                    request.io_shop_frame("shopExpanded", {"hand"})
                    self.assertEqual(request.calls, [{"board", "hand"}])
                raise RuntimeError("stopped")
        self.assertIs(module.HoldingsRead, Read)


def reward(name="one", price=0, rnd=9):
    cards = [dict(id=name, price=price, kind="chess", sold=False)]
    shop = dict(rewardPending=True, rewardOffer=dict(slots=cards), slots=cards)
    return {"match": {"round": rnd}, "self": dict(funds=5, deployCount=1, shop=shop)}


class Rewards(unittest.TestCase):
    def test_only_confirm_consistent_free_offer(self):
        live = session()
        for second in (None, reward("other"), reward(price=2), reward(rnd=10), reward()):
            with patch.object(fast, "_reward_frame", side_effect=[reward(), second]) as read:
                result = fast._retry_reward(live, live.observed, "chess")
                self.assertEqual(read.call_count, 2)
                self.assertIs(result, second if second == reward() else None)

    def test_unknown_short_or_expired_budget_and_pending_actions(self):
        for times, pending, count in (([None], None, 0), ([0], None, 0), ([1e10], {}, 0),
                                      ([1e10, 0], None, 1), ([1e10, 1e10, 0], None, 2)):
            live = session()
            live.state.pending_action = pending
            live.prep_deadline.side_effect = times
            with patch.object(fast, "_reward_frame", return_value=reward()) as read:
                self.assertIsNone(fast._retry_reward(live, live.observed, "chess"))
                self.assertEqual(read.call_count, count)


class Supply(unittest.TestCase):
    def test_only_one_empty_draft_recheck(self):
        live = session()
        live.state.game, live.state.stage_id, live.state.mode_id = 2, "m06", "joint"
        live.facts, live.log = {"screen": "equipmentSelection"}, Mock()
        first = dict(match={"round": None}, config={"modeId": "joint"}, equipmentOffers=[])
        fresh = dict(first, equipmentOffers=[{"idx": 1, "id": "equipment"}])
        with patch.object(fast, "_supply_frame", return_value={"state": fresh}) as read:
            self.assertIs(fast._supply_retry(live, first, perf_counter()), fresh)
            self.assertIs(fast._supply_retry(live, fresh, perf_counter()), fresh)
            self.assertIs(fast._supply_retry(live, first, perf_counter()-3), first)
            live.state.pending_action = {}
            self.assertIs(fast._supply_retry(live, first, perf_counter()), first)
            read.assert_called_once()
            live.state.pending_action = None
            read.return_value = {"state": fresh, "grid": {"0": "equipment"}}
            self.assertIs(fast._supply_retry(live, first, perf_counter()), first)
            live.log.assert_called_once()
            read.return_value = {"state": dict(fresh, match={"round": 10})}
            self.assertIs(fast._supply_retry(live, first, perf_counter()), first)


def replay():
    kit = BUNDLE / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    os.environ.update(PATH=str(kit / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
    from desktop_probe import decode_frame
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from maa.resource import Resource
    from harness.screen import holdings
    from harness.screen.deploy import read_board
    from harness.screen.device.hud import merge, read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import Reader, CATALOG
    from harness.screen.session import SessionRecognizers

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    logs = ROOT / ".runtime/ark-full/ArkHarness/logs/live"
    pc = logs / "alpha-ark"
    frame = next((pc / "maa/on_error").glob("*22.33.33*_Shop.WaitRewardOffer.png"))
    prior = (pc / "game00/decisions.jsonl").read_text("utf8").splitlines()
    previous = next(r["state"] for r in map(json.loads, reversed(prior))
                    if r.get("round") == 9 and r["decision"] == "recruitment reward")
    previous["unread"] = []
    slots = read_json(kit / "calib/slots.json")
    reader = Reader(CATALOG, merge(slots, read_json(kit / "calib/pc/slots.json")))
    reader.mode_id_hint = previous["config"]["modeId"]
    reader.stage_hint = previous["match"]["stageId"]
    reader.shop_level_hint = previous["self"]["shop"]["level"]
    live = session()
    live.reader = reader
    live.gd.mode = reader.mode_records[reader.mode_id_hint]
    controller = OfflineController(decode_frame(frame, True))
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    resources = Resource()
    resources.use_cpu()
    for bundle in ("resource", "resource_pc"):
        assert resources.post_bundle(kit / bundle).wait().succeeded
    live.tasker = Tasker()
    assert live.tasker.bind(resources, controller)
    live.tasker.screen_recognizers = SessionRecognizers(resources)
    # Only one full-resolution failure frame survives. Check the OCR result,
    # never pretend the static image is two independent live observations.
    faces = reader.face_keys
    result = fast._reward_frame(live, previous, "chess")
    assert reader.face_keys is faces and fast._reward_signature(result, previous, "chess")
    ids = [card["id"] for card in result["self"]["shop"]["rewardOffer"]["slots"]]
    assert ids == ["chess_char_5_20_a", "chess_char_5_13_a", "chess_char_5_24_a"]
    controller.image = decode_frame(next((pc / "maa/on_error").glob("*22.39.36*DeviceCache.png")), True)
    live.guard.pc = True
    supply = fast._supply_frame(live)
    assert supply["state"]["equipmentOffers"] == [] and len(supply["grid"]) == 6

    # Archived solo full-frame shop samples are mid-turn. Exercise the image
    # decoder in isolation, using only the latest earlier ledger as evidence.
    params = read_json(kit / "resource/pipeline/HOLDINGS.json")["Holdings.ShopFrame"]["custom_action_param"][2]
    reader = Reader(CATALOG, slots)
    counts = dict(frames=0, complete=0, partial=0, fallback=0)
    for path in (logs / "strong").glob("game*/rack-samples/*-shop.png"):
        sample = read_json(path.with_suffix(".json"))
        rows = (path.parents[1] / "decisions.jsonl").read_text("utf8").splitlines()
        state = next(r["state"] for r in map(json.loads, reversed(rows))
                     if r["decision"] == "prep" and r["round"] == sample["round"]
                     and r["t"] <= sample["capturedNs"] / 1e9)
        own = state["self"]
        track = Obj(hand=[Obj(**piece) if piece else None for piece in own["hand"]],
                    board={f'{p["row"]},{p["col"]}': Obj(**p) for p in own["board"]})
        board = read_board(kit / "calib" / f'board.{sample["stage"].split("_")[-1]}.json')
        image = decode_frame(path)
        view = dict(round=sample["round"], funds=sample["funds"], expanded=True)
        args = (None, reader, board, {"hand", "board"}, None, (), view, True)
        kw = dict(shop_frame=image, deployed=own["deployCount"], deploy_cap=own["deployCap"])
        base = holdings.HoldingsRead(*args, **kw)
        base.io_shop_frame("shopExpanded", params)
        stats = {}
        with fast._split_read(holdings, reader, image, track, stats):
            test = holdings.HoldingsRead(*args, **kw)
            test.io_shop_frame("shopExpanded", params)
        assert base.facts["frameComplete"] == test.facts["frameComplete"]
        if base.facts["frameComplete"]:
            assert (base.hand, base.field) == (test.hand, test.field)
        counts["frames"] += 1
        counts[("fallback", "partial", "complete")[len(stats["shopFrameAreas"])]] += 1
    print(json.dumps({"jointReward": ids, "soloDecoder": counts, "equipmentOnly": supply["grid"]}))


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        unittest.main()
