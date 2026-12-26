"""Offline PC and MuMu preparation clocks. Never start a controller."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
if "--prior" in sys.argv:
    APP = ROOT / "dist/ArkAuto-Joint056-Alliance13-win-x64"
    os.environ["ARK_DESKTOP_REPLAY_ROOT"] = str(APP)
sys.path[:0] = [str(APP / "tools"), str(ROOT / "tests")]

import desktop_clock
from desktop_resolution import JointClock
from test_desktop_clock import LOGS, MUMU, _ledger
from test_desktop_economy import Replay


def stall(*, actual=8.42, hud=8.42, resumed=True):
    """Five fast refreshes, one slow observation, then normal speed."""
    clock = JointClock()
    cmd = dict(name="refresh")
    now, left = 100., 38.
    with patch.object(desktop_clock.time, "perf_counter", side_effect=lambda: now):
        for _ in range(5):
            clock.reserve(cmd, left, rnd=6, boss=False)
            now, left = now + 2, left - 2
        before = clock.reserve(cmd, left, rnd=6, boss=False)
        if not resumed:
            clock.observe(dict(decision="prep", command=cmd, result=dict(submitted=False)))
        now, left = now + actual, left - hud
        after = clock.reserve(cmd, left, rnd=6, boss=False)
        now += 2
        normal = clock.reserve(cmd, left - 2, rnd=6, boss=False)
    return dict(before=before, after=after, normal=normal,
                left=round(left, 2), wouldStart=left > after)


def replay():
    data = {"offline": True, "deviceInputs": 0, "verifiedLive": False, "equipment": [], "pressure": [],
            "injectedStall": stall(), "hudChangeOnly": stall(actual=2)}
    for device, paths in (("pc", [LOGS / f"game{i:02}/decisions.jsonl" for i in range(2, 6)]),
                          ("mumu", [ROOT/"runs/desktop/joint034-live-01-b/live/alpha-ark/game01/decisions.jsonl",
                                    MUMU])):
        count, misses = 0, 0
        for path in paths:
            clock = JointClock(pc=device == "pc")
            previous = None
            rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
            for row in rows:
                if row["decision"] != "prep" or "timeLeftSec" not in row:
                    clock.observe(row)
                    continue
                rnd, left = row["round"], row["timeLeftSec"]
                boss, state = rnd in (14, 15), row["state"]
                floor = 26 if boss else 12
                if previous and rnd == previous[0]["round"]:
                    old, seconds = previous
                    cost = round(old["timeLeftSec"] - left, 2)
                    count += 1
                    misses += cost > seconds
                    if old["command"]["name"] == "equip":
                        data["equipment"].append(dict(device=device, round=rnd, item=old["result"]["name"],
                                                      left=old["timeLeftSec"], cost=cost, budget=seconds))
                        if device == "pc" and cost > 5.8:
                            # Keep the archived observation and proposal, change
                            # only the time available at the decision.
                            decision = Replay(deepcopy(old["state"]), floor+6, deepcopy(old["alphaArk"]))
                            decision.clock = JointClock(pc=True)
                            data["pressure"].append(dict(round=rnd, left=floor+6, cost=cost,
                                                         command=decision.select()))
                budget = clock.reserve(row["command"], left, rnd=rnd, boss=boss, view=state, track=_ledger(state))
                previous = row, round(budget - floor, 1)
                clock.observe(row)
        data[device] = dict(intervals=count, underpriced=misses)
    return data


class Clock57(unittest.TestCase):
    def test_next_refresh_covers_measured_stall_then_returns_to_normal(self):
        self.assertEqual(stall(), dict(before=16.5, after=20.5, normal=16.5, left=19.58, wouldStart=False))
        for value in (stall(actual=2), stall(actual=0), stall(resumed=False)):
            self.assertEqual(value["after"], 16.5)
        self.assertEqual(stall(actual=20)["after"], 20.5)
        self.assertEqual(stall(actual=6.02)["after"], 18.1)

    def test_deployed_pc_only_and_preserve_awards_and_observed_costs(self):
        cmd = dict(name="equip", itemUid=3, targetUid=7)
        item = dict(uid=3, kind="item", id="chess_item_3_11_e_a")
        target = dict(uid=7, kind="chess")
        own = dict(temp=[item], board=[target], hand=[])
        view = dict(self=own)

        def price(pc=True, boss=False, cost=None):
            clock = JointClock(pc=pc)
            if cost:
                clock._samples["equip"].append(cost)
            return clock.reserve(cmd, 50, rnd=15 if boss else 11, boss=boss, view=view)

        self.assertEqual(price(), 21.5)
        self.assertEqual(price(boss=True), 35.5)
        self.assertEqual(price(pc=False), 17.8)
        self.assertEqual(price(cost=12.2), 24.2)
        own["hand"], own["board"] = [target], []
        self.assertEqual(price(), 17.8)
        own["hand"], own["board"] = [], [target]
        for code, total in (("chess_item_2_02_e_a", 42), ("chess_item_4_01_e_a", 67)):
            item["id"] = code
            self.assertEqual(price(), total)

    def test_timed_intervals_and_injected_short_deadline(self):
        result = replay()
        self.assertEqual(result["pc"], dict(intervals=50, underpriced=0))
        self.assertEqual(result["mumu"], dict(intervals=43, underpriced=0))
        self.assertEqual([(v["round"], v["cost"], v["command"]) for v in result["pressure"]],
                         [(11, 6.64, "ready"), (15, 9.44, "ready")])


if __name__ == "__main__":
    if "--record" in sys.argv or "--prior" in sys.argv:
        out = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment057"))/"clock"
        out.mkdir(parents=True, exist_ok=True)
        name = "prior" if "--prior" in sys.argv else "source" if APP == ROOT else "bundle"
        result = replay()
        (out / (name+".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
        print(name, result["pc"], result["mumu"], result["pressure"], result["injectedStall"])
    else:
        unittest.main()
