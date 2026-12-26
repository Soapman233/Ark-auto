"""Offline free recruitment checks. Optional --replay accepts archived session directories."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve() / "tools"))
import desktop_reward
from desktop_worker import DesktopLive, KIT, STYLES
sys.path.insert(0, str(KIT))
from harness.adapters.alpha import AlphaBackend
from harness.catalog import GameData, NEWSIM_CATALOG
from harness.core.actions import ACT, action_name
from harness.core.checkpoint import GameState
from harness.planning.rules import Rules
from harness.runtime.rewards import LiveRewardMixin

GD = GameData(NEWSIM_CATALOG).for_mode("mode_single_17")
RULES = Rules(GD)
COURT = next(style for style in json.loads(STYLES.read_text("utf8")) if style["id"] == "court")
STAGE = "act3autochess_m05"
CORE = "chess_char_5_20_a"
ORIGINAL = "chess_char_5_17_a"


def example():
    slots = [None, None] + [dict(id=key, kind="chess", price=0, sold=False)
                            for key in (CORE, "chess_char_5_25_a", ORIGINAL)] + [None]
    return dict(config=dict(modeId=GD.mode_id),
                match=dict(round=8, stageId=STAGE, disabledBonds=["sargonShip"]),
                self=dict(funds=0, deployCount=0, hand=[None]*10, board=[],
                          shop=dict(level=4, rewardPending=True, rewardPhase=True,
                                    slots=[], rewardOffer={"slots": slots})))


class NativeFixture(DesktopLive, LiveRewardMixin):
    """Keep the engine's encoder and submit flow, use a fixed proposal and no controller."""
    policy_action_name = staticmethod(action_name)

    def __init__(self, st=None, index=4, kind="recruitment reward"):
        self.gd, self.rules, self.style = GD, RULES, COURT
        self.req, self.a = dict(mode="solo", preferReward=True), NS(multi=False)
        self.backend = AlphaBackend(None)
        self.guard = Mock()
        self.index = index
        self.observed = deepcopy(st or example())
        own = self.observed["self"]
        shop = own["shop"]
        shop["slots"] = shop["rewardOffer"]["slots"]
        shop["rewardOffer"] = {"slots": [p for p in shop["slots"] if p]}
        match = self.observed["match"]
        self.state = GameState(round=match["round"], prep_round=match["round"], mode_id=GD.mode_id,
                               stage_id=match["stageId"])
        equipment = kind != "recruitment reward"
        if equipment:
            self.state.pending_equipment_reward = {"kind": "chess"}
        self.facts = dict(screen="preparation", rewardKind=None, paidShop=False, equipmentReward=equipment)
        self.track = NS(temp=[], _handslot=lambda kind: 0, merge_chess_sources=lambda key: [],
                        deployed_chess_count=lambda: sum(p["kind"] == "chess" for p in own["board"] if p))
        self.reader = NS(preparation_frame=(None, None))
        self.screen_state = deepcopy
        self.tasker = None
        self.save, self.log = Mock(), Mock()
        self.note_track_gifts, self.record_gain = Mock(), Mock(return_value=True)
        self.chess_gain_areas = lambda key: ("hand",)

    def decide(self, st, kind, **kwargs):
        choice = ACT["REWARD"] + self.index
        self.command = dict(name="reward", slot=self.index)
        return choice, dict(decision=kind, round=self.state.round, actionId=choice,
                            action=action_name(choice), command=self.command, state=deepcopy(st))


class RewardTests(unittest.TestCase):
    def test_noncompact_native_slot_and_submit_validation(self):
        live = NativeFixture()
        live.io_reward_decide()
        self.assertEqual(live.row["decisionSource"], "style_reward")
        self.assertEqual(live.row["preferredName"], "Mon3tr")
        self.assertEqual(live.row["preferredId"], CORE)
        self.assertEqual(live.row["proposedCommand"], dict(name="reward", slot=4))
        self.assertEqual(live.row["proposedActionId"], ACT["REWARD"] + 4)
        self.assertEqual(live.row["proposedAction"], "reward4")
        self.assertEqual(live.reward_slot, 2)
        self.assertEqual(live.command["slot"], 2)
        self.assertEqual(live.action, ACT["REWARD"] + 2)
        self.assertEqual(live.offer["id"], CORE)
        receipt = dict(submitted=True, kind="chess", slot=2, id=CORE, price=0, round=8)
        with patch("harness.screen.shop.pick_reward", return_value=receipt) as choose:
            live.io_reward_submit("recruitment reward", False)
            choose.assert_called_once_with(None, live.reader, 2, expected_id=CORE,
                                           expected_round=8, kind="chess")
        self.assertEqual(live.log.call_args.args[0]["result"]["receipt"], receipt)
        self.assertFalse(desktop_reward.apply(live))
        live.io_reward_decide()
        self.assertEqual(live.reward_slot, 4)

    def test_opt_in_session_and_non_equipment_only(self):
        for change in (lambda l: l.req.pop("preferReward"), lambda l: l.req.update(mode="joint"),
                       lambda l: l.facts.update(paidShop=True),
                       lambda l: l.facts.update(equipmentReward=True),
                       lambda l: setattr(l.state, "pending_equipment_reward", {"kind":"chess"}),
                       lambda l: setattr(l.state, "pending_action", {"action":"buy"}),
                       lambda l: setattr(l.state, "dirty_areas", ["board"]),
                       lambda l: setattr(l.state, "sold_bases", [CORE]),
                       lambda l: setattr(l.state, "dirty_areas", ["hand"])):
            live = NativeFixture()
            change(live)
            live.io_reward_decide()
            self.assertEqual(live.command["slot"], 4)
            self.assertNotIn("decisionSource", live.row)

    def test_no_paid_or_stale_slot_and_no_guess_when_ledger_conflicts(self):
        for change in (lambda l: l.observed["match"].update(round=7),
                       lambda l: l.facts.update(rewardKind="item"),
                       lambda l: l.observed["self"].update(funds=2),
                       lambda l: l.observed["self"].update(deployCount=1),
                       lambda l: l.observed["self"]["shop"]["slots"][2].update(price=1),
                       lambda l: l.observed["self"]["shop"]["slots"].__setitem__(
                           0, dict(kind="item", price=0, sold=False, id="other")),
                       lambda l: l.observed["self"]["shop"]["slots"][2].update(id=ORIGINAL),
                       lambda l: l.observed["self"]["shop"].update(rewardPhase=False),
                       lambda l: l.model_state["self"]["shop"]["rewardOffer"]["slots"][2].update(id=ORIGINAL),
                       lambda l: l.model_state["match"].update(disabledBonds=["emptyShip"]),
                       lambda l: setattr(l, "reward_slot", 3),
                       lambda l: setattr(l.track, "merge_chess_sources", lambda key: [1]),
                       lambda l: l.model_state["self"].update(hand=[dict(id=ORIGINAL,kind="chess")]+[None]*9),
                       lambda l: l.model_state["self"].update(hand=[dict(id=CORE,kind="chess")]+[None]*9),
                       lambda l: l.model_state["self"].update(hand=[dict(id=ORIGINAL,kind="chess")]*10)):
            live = NativeFixture()
            LiveRewardMixin.io_reward_decide(live)
            change(live)
            before = deepcopy(live.row)
            self.assertFalse(desktop_reward.apply(live))
            self.assertEqual(live.row, before)
            self.assertEqual(live.command["slot"], 4)

    def test_recheck_only_the_same_preparation_frame(self):
        empty = [dict(screenSlot=i, status="empty") for i in range(10)]
        for fresh, rows, expected in [(False,empty,4),(True,empty[:-1],4),(True,empty,2)]:
            live = NativeFixture()
            live.state.dirty_areas = ["hand"]
            live.reader.preparation_frame = (live.observed if fresh else deepcopy(live.observed), object())
            with patch("harness.screen.hand.bench_matches", return_value=rows):
                live.io_reward_decide()
            self.assertEqual(live.reward_slot, expected)

    def test_honors_cancellation_without_mutating_proposal(self):
        live = NativeFixture()
        LiveRewardMixin.io_reward_decide(live)
        live.guard.check.side_effect = RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            desktop_reward.apply(live)
        self.assertNotIn("decisionSource", live.row)
        self.assertEqual(live.reward_slot, 4)


def replay(sessions):
    """Reconstruct the mapping only. No raw hand frames or dirty flags are in the logs."""
    count, scanned = 0, []
    for path in sessions:
        file = Path(path) / "live/alpha-ark/game00/decisions.jsonl"
        for n, line in enumerate(file.read_text("utf8").splitlines(), 1):
            row = json.loads(line)
            if row.get("decision") not in ("recruitment reward", "pager reward"):
                continue
            count += 1
            st = row["state"]
            live = NativeFixture(st, row["command"]["slot"], row["decision"])
            LiveRewardMixin.io_reward_decide(live)
            assert live.reward_slot == row["result"]["receipt"]["slot"]
            assert live.offer["id"] == row["result"]["receipt"]["id"]
            if desktop_reward.apply(live):
                scanned.append(dict(round=live.state.round, line=n, name=live.row["preferredName"],
                                    proposed=row["command"]["slot"], target=live.reward_slot))
    print(json.dumps(dict(receipts=count, possibleIfClean=scanned), ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--replay"]:
        replay(sys.argv[2:])
    else:
        unittest.main()
