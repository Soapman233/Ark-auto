"""Offline native desktop hooks with synthetic solo scans and receipts.

No tasker, input or live controller. Quote/funds cases are pinned to results
from tools/probe-reverse-loop.mjs. The prep state is constructed, not footage.
"""
from copy import deepcopy
from functools import lru_cache
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"), str(KIT)]

from desktop_reverse import Reverse, requested, INV, MIR, VIS, SWIRE, LOGOS, SHU
from desktop_worker import DesktopLive
from harness.adapters.alpha import AlphaBackend
from harness.core.track import Track
from harness.live import GameState, Live, NEWSIM_CATALOG, load
from harness.runtime.ledger import LiveLedgerMixin


@lru_cache(maxsize=2)
def catalog(mode):
    return load(NEWSIM_CATALOG).for_mode(mode)


INVESTORS = ("chess_char_4_19_a", "chess_char_5_21_a", "chess_char_2_15_a")
MIRACLES = ("chess_char_2_18_a", "chess_char_5_26_a")
VISION = ("chess_char_2_17_a", "chess_char_4_27_a")
SILVER, GOLD = "chess_item_1_03_e_a", "chess_item_1_03_e_b"


def unit(cid, uid):
    return dict(kind="chess", id=cid, uid=uid, items=[])


def item(cid, uid):
    return dict(kind="item", id=cid, uid=uid)


def offer(cid, price):
    return dict(kind="chess", id=cid, price=price, sold=False)


class Offline(LiveLedgerMixin):
    """Replace only the input, base prediction, persistence and screen layers."""
    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        assert entry == "Screen.ReadPreparation"
        result = deepcopy(self.model_state)
        shop = result["self"]["shop"]
        shop["refreshPrice"] = self.reader.control_price(self.frame, "refresh", shop["level"], self.state.round)
        return result

    def policy_action_name(self, action):
        return self.backend.action_name(action)

    def io_decide(self):
        self.backend.policy.predict.return_value = dict(action=self.proposal, probability=1.0)
        self.action, self.row = Live.decide(self, deepcopy(self.model_state), "prep")
        self.own = self.model_state["self"]
        self.shop = self.own["shop"]
        self.bonds = {b["bondId"]: b for b in self.own["bonds"]}

    def log(self, row):
        self.logs.append(deepcopy(row))


class Session(DesktopLive, Offline):
    def __init__(self, n=10, *, ban=False, level=None, funds=3, vis=0, inv=100, mir=328, rnd=9):
        mode = f"mode_single_{n}"
        self.gd = catalog(mode)
        config = self.gd.mode["rounds"][str(rnd)]
        stage = config["template"] or config["bossTemplates"]["boss_1"]
        level = level or (6 if ban else 5)
        self.state = GameState(game=1, round=rnd, stage_id=stage, mode_id=mode, prep_round=rnd,
                               holdings_round=rnd, shop_level=level, band_id="band_bonus")
        self.req = dict(mode="solo", modeId=mode, device="adb" if n == 10 else "pc", reverse=True, start="attach")
        self.a = NS(multi=False)
        self.reverse = Reverse()
        self.reader = NS(control_price=Mock(return_value=0))
        self.frame = NS(hit=lambda name: name == "Shop.FreeRefresh" and self.marker)
        self.backend = AlphaBackend(Mock())
        self.events = NS(emit=Mock(), wants=lambda _: False)
        self.choice_source = self.sc = self.preferred_prep_action = None
        self._ctx = lambda _: self.state
        self.prep_deadline = lambda: None
        self.report = NS(doc={}, observe=Mock())
        self.style = dict(id="test", core=[])
        self.rules = NS(pool_initial=lambda disabled: [])
        self.guard = NS(check=Mock())
        self.track = NS(deployed_chess_count=lambda: len(self.own["board"]))
        self.save = Mock()
        self.facts = {}
        self.tasker = None
        self._shop_open = True
        self.logs = []
        pieces = [unit(cid, i + 1) for i, cid in enumerate(INVESTORS + MIRACLES + VISION)]
        self.shop = dict(level=level, refreshPrice=0, upgradePrice=9, slots=[offer(SWIRE, 3)], frozen=False,
                         rewardPhase=False)
        self.bonds = {k: dict(bondId=k, layers=v, active=True, count=3 if k == INV else 2)
                      for k, v in ((INV, inv), (MIR, mir), (VIS, vis))}
        self.own = dict(funds=funds, shop=self.shop, canReady=True, deployCount=1, board=[dict(pieces[0], row=1, col=1)],
                        hand=pieces[1:] + [None]*4, temp=[None]*5, bonds=list(self.bonds.values()))
        self.model_state = {"config": dict(modeId=mode), "self": self.own,
                            "match": dict(round=rnd, stageId=stage, disabledBonds=["yanShip"] if ban else [])}
        self._stock_key = (self.style["id"], frozenset(self.model_state["match"]["disabledBonds"]))
        self._missing_core = []

    def scan(self, cost=0, marker=None):
        self.marker = (cost == 0) if marker is None else marker
        self.shop["refreshPrice"] = cost
        with patch("harness.screen.read.screen_integer", return_value=cost):
            self.observed = self.read_observation(entry="Screen.ReadPreparation")
        self.reader.control_price.assert_not_called()
        if isinstance(self.track, Track):
            # A normal prep HUD only reports bond layers. The native tracker
            # supplies positions and derives membership and activation.
            seen = self.observed["self"]
            seen.update(board=None, hand=None, temp=None)
            for bond in seen["bonds"]:
                bond.update(active=None, count=None, tier=None)
            self.model_state = Live.screen_state(self, self.observed, preparation=True)
            self.own = self.model_state["self"]
            self.shop = self.own["shop"]
            self.bonds = {b["bondId"]: b for b in self.own["bonds"]}

    def decide(self, choice=None):
        self.proposal = choice or dict(kind="end")
        self.io_decide()
        return self.command

    def step(self, cost=0, marker=None, choice=None):
        self.scan(cost, marker)
        return self.decide(choice)

    def receipt(self, result, **changes):
        if changes:
            self.log({**self.row, "result": result, **changes})
        else:
            Live._receipt(self, result)

    def purchase(self, cid, price, balance, *, uid=108, index=6, coins=False):
        self.receipt(dict(submitted=True, id=cid, slot=0, price=price, round=self.state.round,
                          fundsBefore=self.own["funds"], kind="chess", shopLevel=self.shop["level"]))
        if self.reverse.trade:
            assert self.state.dirty_areas == ["hand", "temp"]
        # Simulate the fresh hand/rack scan after a submitted purchase.
        self.state.dirty_areas.clear()
        self.own["hand"][index] = unit(cid, uid)
        self.shop["slots"][0]["sold"] = True
        self.own["funds"] = balance
        if coins:
            self.own["temp"][3:] = [item(SILVER, 101), item(GOLD, 102)]

    def control(self, action):
        return dict(action=action, clicked=True,
                    before=dict(round=self.state.round, funds=self.own["funds"], level=self.shop["level"]))

    def cash(self, uid, value):
        self.receipt(dict(consumed=True, item=uid, target=108))
        self.own["funds"] += value
        self.own["temp"][uid - 98] = None

    def sold(self, cid):
        self.receipt(dict(name=self.gd.chess(cid)["name"], price=1, handSlot=6))
        self.own["hand"][6] = None
        self.own["funds"] += 1


class TestReverse(unittest.TestCase):
    def test_swire_setup_to_net_one(self):
        for n in (10, 20):
            with self.subTest(n=n):
                s = Session(n, funds=7)
                s.own["hand"][1] = None
                s.bonds[INV].update(count=2, active=False, layers=99)
                s.shop["slots"] = [offer(INVESTORS[2], 3)]
                self.assertEqual(s.step(1), dict(name="buy", slot=0))
                self.assertIsNone(s.reverse.trade)
                s.purchase(INVESTORS[2], 3, 4, uid=34, index=1)
                s.bonds[INV].update(count=3, active=True, layers=100)
                self.assertEqual(s.step(1), dict(name="refresh"))
                s.receipt(s.control("refresh"))
                s.own["funds"] = 3
                s.shop["slots"] = [offer(SWIRE, 3)]
                self.assertEqual(s.step(), dict(name="buy", slot=0))
                s.purchase(SWIRE, 3, 0, coins=True)
                self.assertEqual(s.step(), dict(name="equip", targetUid=108, itemUid=102))
                s.cash(102, 2)
                self.assertEqual(s.step(), dict(name="equip", targetUid=108, itemUid=101))
                s.cash(101, 1)
                self.assertEqual(s.step(), dict(name="sell", uid=108))
                s.sold(SWIRE)
                self.assertEqual(s.step(), dict(name="refresh"))
                self.assertEqual(s.own["funds"], 4)
                self.assertEqual((s.report.doc["reverseTrades"], s.report.doc["reverseNet"]), (1, 1))
                self.assertEqual(s.backend.counts, {"buys": 2, "sells": 1, "refreshes": 2})
                self.assertTrue(all(r["decisionSource"] == "reverse" for r in s.logs))

    def test_price_read_and_second_click_check(self):
        from harness.screen.shop import ShopControlRecognition

        for cost in (0, 1):
            for problem in ("none", "changed", "marker", "balance", "round", "notice"):
                with self.subTest(cost=cost, problem=problem):
                    s = Session(funds=4)
                    s.shop["slots"] = [offer(INVESTORS[0], 3)]
                    self.assertEqual(s.step(cost), dict(name="refresh"))
                    old = s.reader.control_price
                    before = s.control("refresh")["before"]
                    status = (9 + int(problem == "round"), 5, 4 + int(problem == "balance"))
                    quote = 1 - cost if problem == "changed" else cost
                    s.marker = (quote == 0) != (problem == "marker")
                    s.frame = NS(rows=lambda name: [NS(box=(0, 0, 1, 1))],
                                 hit=lambda name: (s.marker if name == "Shop.FreeRefresh" else problem == "notice"))
                    clicks = []

                    def change_shop(tasker, reader, action):
                        self.assertIsNone(tasker)
                        self.assertEqual(action, "refresh")
                        target = ShopControlRecognition(reader, action, None).target(s.frame, before)
                        if target:
                            clicks.append(target.detail["price"])
                        return s.control(action)

                    with patch("harness.screen.shop.change_shop", change_shop), \
                         patch("harness.screen.shop.shop_status", return_value=status), \
                         patch("harness.screen.read.screen_integer", return_value=quote):
                        if problem == "none":
                            s.receipt(s._refresh(s.action, s.model_state))
                            self.assertEqual(clicks, [cost])
                            self.assertTrue(s.reverse.pending["ack"])
                            with self.assertRaises(RuntimeError):
                                s._refresh(s.action, s.model_state)
                            self.assertEqual(clicks, [cost])
                        else:
                            with self.assertRaises(RuntimeError):
                                s._refresh(s.action, s.model_state)
                            self.assertFalse(clicks)
                    self.assertIs(s.reader.control_price, old)

    def test_no_paid_retry_or_unproven_quote(self):
        for price, marker in ((0, False), (1, True), (None, False), (2, False)):
            with self.subTest(price=price, marker=marker):
                s = Session(funds=5)
                self.assertEqual(s.step(price, marker=marker), dict(name="end"))
                self.assertIsNone(s.reverse.pending)
        s = Session(funds=5)
        self.assertEqual(s.step(1), dict(name="refresh"))
        s.receipt(s.control("refresh"))
        s.own["funds"] = 4
        s.shop["slots"] = [offer(INVESTORS[0], 3)]
        self.assertEqual(s.step(1), dict(name="end"))
        self.assertEqual(s.backend.counts["refreshes"], 1)

    def test_refresh_change_and_count_limits(self):
        for problem in ("price", "stale"):
            with self.subTest(problem=problem):
                s = Session(funds=5)
                self.assertEqual(s.step(1), dict(name="refresh"))
                s.receipt(s.control("refresh"))
                if problem == "price":
                    s.shop["slots"] = [offer(INVESTORS[0], 3)]
                else:
                    s.own["funds"] = 4
                with self.assertRaises(RuntimeError):
                    s.step()
                self.assertEqual(s.backend.counts["refreshes"], 1)
        s = Session()
        for i in range(40):
            s.shop["slots"] = [offer(INVESTORS[i % 2], 3)]
            self.assertEqual(s.step(), dict(name="refresh"))
            s.receipt(s.control("refresh"))
        s.shop["slots"] = [offer(INVESTORS[0], 3)]
        self.assertEqual(s.step(), dict(name="end"))
        self.assertEqual(s.report.doc["reverseRefreshes"], 40)

    def test_upgrade_then_confirm(self):
        for n in (10, 20):
            for success in (True, False):
                with self.subTest(n=n, success=success):
                    s = Session(n, level=4, funds=7)
                    s.shop["upgradePrice"] = 3
                    self.assertEqual(s.step(1), dict(name="level"))
                    s.receipt(s.control("level"))
                    s.own["funds"] = 4
                    if success:
                        s.state.shop_level = s.shop["level"] = 5
                        self.assertEqual(s.step(1), dict(name="refresh"))
                    else:
                        with self.assertRaises(RuntimeError):
                            s.step(1)

    def test_interruption_guards(self):
        for problem in ("stage", "reward", "price", "level", "reconnect", "stop", "multi", "unknown"):
            with self.subTest(problem=problem):
                s = Session()
                s.scan()
                if problem == "stage":
                    s.observed["match"]["stageId"] = "wrong"
                elif problem == "reward":
                    s.observed["self"]["shop"]["rewardPhase"] = True
                elif problem == "price":
                    s.observed["self"]["shop"]["slots"][0]["price"] = 4
                elif problem == "level":
                    s.state.shop_level = 4
                elif problem == "reconnect":
                    s.state.reconnecting = True
                elif problem == "stop":
                    s.guard.check.side_effect = RuntimeError("stop")
                    with self.assertRaisesRegex(RuntimeError, "stop"):
                        s.decide()
                    self.assertEqual(s.reverse.attempts, 0)
                    continue
                elif problem == "multi":
                    s.a.multi = True
                else:
                    s.state.shop_level_uncertain = True
                self.assertEqual(s.decide(), dict(name="end"))
                self.assertIsNone(s.reverse.pending)

    def test_stale_vision_or_money_retains_new_logos(self):
        for problem in ("stale", "no_read", "funds"):
            with self.subTest(problem=problem):
                s = Session(20, vis=150, funds=6, ban=True)
                s.shop["slots"] = [offer(LOGOS, 2)]
                self.assertEqual(s.step(), dict(name="buy", slot=0))
                s.purchase(LOGOS, 2, 5 if problem == "funds" else 6)
                if problem != "stale":
                    s.bonds[VIS].update(layers=165, layerReadFailed=problem == "no_read")
                with self.assertRaises(RuntimeError):
                    s.step()
                self.assertEqual(s.reverse.trades, 0)
                self.assertEqual(s.backend.counts["sells"], 0)

    def test_native_buy_rescan_consume_and_sale(self):
        from harness.runtime.rewards import equipment_execution, LiveRewardMixin
        from harness.screen.holdings import reconcile_holdings

        def slots(ids):
            return [dict(screenSlot=i, status="occupied" if cid else "empty", id=cid, candidateIds=[cid])
                    for i, cid in enumerate(ids)]

        s = Session()
        tr = s.track = Track(s.gd)
        tr.board["1,1"] = tr._new("chess", INVESTORS[0])
        for i, cid in enumerate(INVESTORS[1:] + MIRACLES + VISION):
            tr.hand[i] = tr._new("chess", cid)
        s.own.update(tr.to_screen()["self"])
        old = [p.uid for p in tr.hand if p]
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        self.assertTrue(s.record_gain(s.action, s.model_state, SWIRE))
        uid = tr.hand[9].uid
        self.assertNotIn(uid, old)
        s.receipt(dict(submitted=True, id=SWIRE, price=3, slot=0, round=9, fundsBefore=3, kind="chess", shopLevel=5))
        self.assertEqual(s.state.dirty_areas, ["hand", "temp"])
        scan = dict(round=9, board=None, unreadTiles=[], hand=slots([p and p.id for p in tr.hand]),
                    temp=slots([None, None, None, SILVER, GOLD]))
        result = reconcile_holdings(tr, scan, deploy_cap=6)
        self.assertTrue(result["applied"], result)
        self.assertEqual(tr.hand[9].uid, uid)
        s.state.dirty_areas.clear()
        s.own.update(tr.to_screen()["self"])
        s.own["funds"] = 0
        s.shop["slots"] = [dict(id=None, sold=True, price=None, kind=None), offer(INVESTORS[0], 3)]
        for pos, value in ((4, 2), (3, 1)):
            coin = tr.temp[pos]
            self.assertEqual(s.step(), dict(name="equip", itemUid=coin.uid, targetUid=uid))
            execution = equipment_execution(s.gd.item(coin.id))
            self.assertTrue(execution.consumes)
            self.assertEqual(execution.gain_range, (value, value))
            s._equipment = NS(item=coin.uid, execution=execution, facts={}, receipt={})
            LiveRewardMixin.io_equip_consume(s)
            self.assertTrue(s._equipment.facts["consumed"])
            s.receipt(dict(item=coin.uid, target=uid, **s._equipment.receipt))
            s.own["funds"] += value
            s.own.update(tr.to_screen()["self"])
        self.assertEqual(s.step(), dict(name="sell", uid=uid))
        self.assertTrue(tr._sell(9))
        s.receipt(dict(name=s.gd.chess(SWIRE)["name"], price=1, handSlot=9))
        s.own.update(tr.to_screen()["self"])
        s.own["funds"] = 4
        self.assertEqual(s.step(), dict(name="refresh"))
        self.assertEqual([p.uid for p in tr.hand if p], old)
        self.assertEqual((s.reverse.trades, s.reverse.profit), (1, 1))

    def test_logos_post_cost_and_layer_credit(self):
        # Starting balance, displayed price, credit on acquisition and net after resale.
        for vis, price, credit, net in ((0, 4, 2, -1), (80, 3, 2, 0), (150, 2, 2, 1),
                                        (155, 2, 4, 3), (989, 2, 2, 1)):
            with self.subTest(vis=vis):
                s = Session(20, funds=6, ban=True, vis=vis, rnd=14)
                s.shop["slots"] = [offer(LOGOS, price), offer(SWIRE, 3), offer(SHU, price)]
                self.assertEqual(s.step(), dict(name="buy", slot=0))
                s.purchase(LOGOS, price, 6 - price + credit)
                s.bonds[VIS]["layers"] = min(999, vis + 15)
                self.assertEqual(s.step(), dict(name="sell", uid=108))
                s.sold(LOGOS)
                self.assertEqual(s.step(), dict(name="end" if vis == 989 else "refresh"))
                self.assertEqual((s.reverse.trades, s.reverse.profit), (1, net))
                self.assertEqual(s.own["funds"], 6 + net)

    def test_ban_yan_first_loss_still_funds_next_logos(self):
        s = Session(20, funds=7, ban=True)
        s.shop["slots"] = [offer(INVESTORS[0], 3)]
        self.assertEqual(s.step(1), dict(name="refresh"))
        s.receipt(s.control("refresh"))
        s.own["funds"] = 6
        for after, balance, sold in ((15, 4, 5), (30, 5, 6)):
            s.shop["slots"] = [offer(LOGOS, 4)]
            self.assertEqual(s.step(), dict(name="buy", slot=0))
            s.purchase(LOGOS, 4, balance, uid=after + 100)
            s.bonds[VIS]["layers"] = after
            self.assertEqual(s.step(), dict(name="sell", uid=after + 100))
            s.sold(LOGOS)
            s.state.sold_bases.append(LOGOS)
            self.assertEqual(s.own["funds"], sold)
            if after == 15:
                self.assertEqual(s.step(), dict(name="refresh"))
                s.receipt(s.control("refresh"))
        s.step()
        self.assertEqual((s.reverse.trades, s.reverse.profit), (2, 0))

    def test_shu_profitable_only(self):
        for vis, price, buy in ((0, 4, False), (80, 3, True), (150, 2, True), (999, 2, False)):
            with self.subTest(vis=vis):
                s = Session(vis=vis, funds=6)
                s.shop["slots"] = [offer(SHU, price)]
                self.assertEqual(s.step()["name"], "buy" if buy else "refresh")
                if buy:
                    s.purchase(SHU, price, 6 - price + 2)
                    s.bonds[VIS]["layers"] = vis + 12
                    self.assertEqual(s.step(), dict(name="sell", uid=108))
                    s.sold(SHU)
                    s.step()
                    self.assertEqual(s.reverse.profit, 3 - price)

    def test_scope_opt_in(self):
        req = Session().req
        self.assertFalse(requested({}))
        for n in range(10, 21):
            self.assertTrue(requested(dict(req, modeId=f"mode_single_{n}")))
        for args in (dict(device="unknown"), dict(mode="joint"), dict(start="trainingLesson"),
                     dict(modeId="mode_single_9"), dict(modeId="mode_single_21"), dict(reverse=1),
                     *( {k: True} for k in ("allowPivot", "preferReward", "squad10", "alliance13", "replay", "source", "dryRun"))):
            with self.subTest(args=args), self.assertRaises(ValueError):
                requested({**req, **args})

    def test_funding_and_activation_boundaries(self):
        cases = [({"inv": 99}, 0), ({"mir": 327}, 0), ({"funds": 2}, 0), ({"funds": 3}, 1),
                 ({"funds": 96}, 0), ({"ban": True, "funds": 6}, 1),
                 ({"ban": True, "funds": 9, "vis": 990}, 0), ({"ban": True, "funds": 9, "vis": 999}, 0)]
        for init, cost in cases:
            with self.subTest(init=init, cost=cost):
                s = Session(**init)
                self.assertEqual(s.step(cost), dict(name="end"))
                self.assertIsNone(s.reverse.pending)

    def test_not_ready_without_distinct_members_and_layers(self):
        for reason in ("duplicate", "no_miracle", "unread", "inactive", "mismatch", "old_round", "old_mode"):
            with self.subTest(reason=reason):
                s = Session()
                if reason == "duplicate":
                    s.own["hand"][1]["id"] = INVESTORS[1]
                elif reason == "no_miracle":
                    s.own["hand"][3] = None
                s.scan()
                other = s.observed["self"]["bonds"][0]
                if reason == "unread":
                    other["layerReadFailed"] = True
                elif reason == "inactive":
                    other["active"] = False
                elif reason == "mismatch":
                    other["layers"] = 101
                elif reason == "old_round":
                    s.observed["match"]["round"] -= 1
                elif reason == "old_mode":
                    s.observed["config"]["modeId"] = "mode_single_20"
                self.assertEqual(s.decide(), dict(name="end"))
                self.assertIsNone(s.reverse.pending)

    def test_protect_component_and_leave_board_move_to_model(self):
        s = Session(mir=326)
        self.assertEqual(s.step(choice=dict(kind="sell", uid=1)), dict(name="end"))
        self.assertEqual(s.row["proposedCommand"], dict(name="sell", uid=1))
        self.assertEqual(s.backend.counts["sells"], 0)
        s = Session()
        self.assertEqual(s.step(choice=dict(kind="bench", uid=1, to=dict(area="hand")))["name"], "move")
        self.assertNotIn("decisionSource", s.row)

    def test_full_board_defers_bench_without_committing_model_move(self):
        for cap in (5, 6):
            with self.subTest(cap=cap):
                s = Session(20)
                for i in range(4):
                    s.own["board"].append(dict(s.own["hand"][i], row=2, col=i))
                    s.own["hand"][i] = None
                s.own.update(deployCount=5, deployCap=cap)
                command = s.step(choice=dict(kind="bench", uid=1, to=dict(area="hand")))
                if cap == 5:
                    self.assertEqual(command, dict(name="buy", slot=0))
                    self.assertEqual(s.row["decisionSource"], "reverse")
                    self.assertEqual(s.row["proposedCommand"]["name"], "move")
                    self.assertFalse(s.backend.benched)
                else:
                    self.assertEqual(command["name"], "move")
                    self.assertEqual(s.backend.benched, {1})
                    self.assertIsNone(s.reverse.pending)

    def test_basic_style_still_selects_same_cost_core_before_activation(self):
        s = Session(inv=99)
        core = "chess_char_2_07_a"
        s.style.update(status="rules", core=[s.gd.chess(core)["name"]])
        s.shop["slots"] = [offer(SWIRE, 3), offer(core, 3)]
        self.assertEqual(s.step(choice=dict(kind="buy", idx=0)), dict(name="buy", slot=1))
        self.assertEqual(s.row["decisionSource"], "style")
        self.assertEqual(s.row["preferredName"], "复奏")
        self.assertEqual(s.row["proposedCommand"], dict(name="buy", slot=0))
        self.assertIsNone(s.reverse.pending)
        self.assertEqual(s.reverse.attempts, 0)

    def test_busy_rack_and_existing_cards_block_swire(self):
        for reason in ("coins", "full", "old", "old_golden", "temp_chess", "duplicate_uid", "no_space"):
            with self.subTest(reason=reason):
                # Isolate Swire. With active vision the controller may refresh for Shu.
                s = Session(vis=999)
                if reason == "coins":
                    s.own["temp"][3] = item(SILVER, 101)
                elif reason == "full":
                    s.own["temp"][:3] = [item("chess_item_1_01_e_a", i + 101) for i in range(3)]
                elif reason.startswith("old"):
                    cid = SWIRE if reason == "old" else s.gd.golden_id_of(SWIRE)
                    s.own["hand"][6] = unit(cid, 108)
                elif reason == "temp_chess":
                    s.own["temp"][2] = unit(SWIRE, 108)
                elif reason == "duplicate_uid":
                    s.own["hand"][1]["uid"] = 1
                else:
                    s.own["hand"][6:8] = [unit(INVESTORS[0], 10), unit(INVESTORS[1], 11)]
                self.assertEqual(s.step(), dict(name="end"))
                self.assertIsNone(s.reverse.trade)

    def test_no_trade_on_banned_or_incorrect_quote(self):
        for cid, price, ban in ((SWIRE, 3, True), (SHU, 2, True), (LOGOS, 3, True), (SWIRE, 2, False)):
            with self.subTest(cid=cid, price=price, ban=ban):
                s = Session(20, ban=ban, vis=150, funds=6)
                s.shop["slots"] = [offer(cid, price)]
                self.assertEqual(s.step(), dict(name="refresh"))
                self.assertIsNone(s.reverse.trade)

    def test_missing_duplicate_or_wrong_ack_never_retries(self):
        for problem in ("missing", "wrong_id", "wrong_round", "unsubmitted", "pending", "duplicate", "old_frame"):
            with self.subTest(problem=problem):
                s = Session()
                s.step()
                result = dict(submitted=True, slot=0, id=SWIRE, price=3, fundsBefore=3, round=9, kind="chess", shopLevel=5)
                with self.assertRaises(RuntimeError):
                    if problem == "missing":
                        s.step()
                    elif problem == "wrong_id":
                        s.receipt(result, commandId="stale")
                    elif problem == "wrong_round":
                        s.receipt(result, round=10)
                    elif problem == "unsubmitted":
                        s.receipt(dict(result, submitted=False))
                    elif problem == "pending":
                        s.receipt(dict(result, pendingConfirmation=True))
                    elif problem == "duplicate":
                        s.receipt(result)
                        s.receipt(result)
                    else:
                        s.purchase(SWIRE, 3, 0, coins=True)
                        s.decide()
                self.assertEqual(s.reverse.attempts, 1)
                self.assertEqual(s.reverse.trades, 0)

    def test_bad_post_buy_never_consumes_or_sells(self):
        for reason in ("missing", "duplicate", "wrong_uid", "wrong_balance", "missing_coin", "item", "round", "dirty"):
            with self.subTest(reason=reason):
                s = Session()
                s.step()
                s.purchase(SWIRE, 3, 0, coins=True)
                hand = s.own["hand"]
                if reason == "missing":
                    hand[6] = None
                elif reason == "duplicate":
                    hand[7] = unit(SWIRE, 109)
                elif reason == "wrong_uid":
                    hand[6]["uid"], hand[0] = hand[0]["uid"], None
                elif reason == "wrong_balance":
                    s.own["funds"] = 1
                elif reason == "missing_coin":
                    s.own["temp"][3] = None
                elif reason == "item":
                    hand[6]["items"].append(SILVER)
                elif reason == "round":
                    s.state.round += 1
                else:
                    s.state.dirty_areas = ["temp"]
                with self.assertRaises(RuntimeError):
                    s.step()
                self.assertEqual(s.reverse.attempts, 1)

    def test_bad_coin_and_sale_evidence_blocks_continuation(self):
        for problem in ("wrong_target", "missing_gain", "coin_still_here", "moved_coin", "new_uid", "moved_card", "wrong_sale", "still_held"):
            with self.subTest(problem=problem):
                s = Session()
                s.step()
                s.purchase(SWIRE, 3, 0, coins=True)
                s.step()
                if problem == "wrong_target":
                    with self.assertRaises(RuntimeError):
                        s.receipt(dict(item=102, target=1, consumed=True))
                    continue
                s.cash(102, 2)
                if problem == "missing_gain":
                    s.own["funds"] = 1
                elif problem == "coin_still_here":
                    s.own["temp"][4] = item(GOLD, 102)
                elif problem == "moved_coin":
                    rack = s.own["temp"]
                    rack[0], rack[3] = rack[3], None
                elif problem == "new_uid":
                    s.own["hand"][6]["uid"] = 199
                elif problem == "moved_card":
                    hand = s.own["hand"]
                    hand[7], hand[6] = hand[6], None
                else:
                    s.step()
                    s.cash(101, 1)
                    s.step()
                    if problem == "wrong_sale":
                        with self.assertRaises(RuntimeError):
                            s.receipt(dict(name=s.gd.chess(SWIRE)["name"], price=1, handSlot=0))
                        continue
                    s.sold(SWIRE)
                    s.own["hand"][6] = unit(SWIRE, 108)
                with self.assertRaises(RuntimeError):
                    s.step()
                self.assertEqual(s.reverse.trades, 0)


if __name__ == "__main__":
    unittest.main()
