"""Offline pricing of complete post-shop reads using native clock-matched archives."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP / "tools"), str(ROOT / "tests")]
from desktop_rescan_budget import full_budget, full_window
from desktop_resolution import JointClock
from desktop_joint import scan_window


def session(rnd, pc, mode="mode_multi_abyss"):
    return NS(clock=JointClock(pc=pc), state=NS(round=rnd, mode_id=mode),
              gd=NS(boss_round=14, hidden_round=15))


class RescanBudgetTests(unittest.TestCase):
    def test_cold_coverage_is_bound_to_clock_mode_round(self):
        for rnd, expected in ((1,42), (9,42), (10,46), (13,46), (14,60), (15,60)):
            for pc, mode in ((True,"mode_multi_abyss"), (False,"mode_multi_abyss"),
                             (False,"mode_multi_funny"), (True,"mode_multi_normal")):
                client = session(rnd, pc, mode)
                floor = 26 if rnd in (14, 15) else 12
                total = expected if pc and mode=="mode_multi_abyss" else floor+30
                self.assertEqual(full_window(client), dict(baseSec=total-floor, scanSec=total-floor,
                                                           readySec=floor, reserveSec=total))
                self.assertEqual(full_budget(client), total)

    def test_legacy_clock_and_solo(self):
        self.assertEqual(full_budget(NS(clock=None)), 0)
        for rnd, floor in [(8,12), (15,26)]:
            client = session(rnd, False)
            client.clock = NS(layout_reserve=Mock(return_value=floor))
            self.assertEqual(full_budget(client), 30+floor)
            client.clock.layout_reserve.assert_called_once_with(0, boss=(rnd==15))
            client.clock.recovery_reserve = Mock(return_value=float("nan"))
            with self.assertRaises(ValueError):
                full_window(client)

    def test_complete_screen_only_once_including_ready_and_no_side_effects(self):
        client = session(10, True)
        clock = client.clock
        clock.reserve({"name":"buy"}, 91, rnd=10, boss=False)
        before = clock._pending
        self.assertEqual(full_budget(client),46)
        self.assertEqual(clock._pending,before)
        fields = dict.fromkeys(("hand","temp","board"), "initial calibration")
        data = dict(prepMs=41230,scanMs=32000,boardSource="screen",reads=fields)
        for change in (dict(reads=dict(board="round roster",hand="round roster")),
                       dict(applied=False), dict(boardSource="track"), dict(scanMs=42000)):
            clock.observe(dict(decision="prep start", result=dict(data, **change)))
        clock.observe(dict(decision="holdings refresh", result=data))
        self.assertEqual(full_budget(client),46)
        clock.observe(dict(decision="prep start", result=data))
        self.assertEqual(full_window(client), dict(baseSec=34, scanSec=41.3, readySec=12, reserveSec=53.3))
        client.state.round = 15
        self.assertEqual(full_window(client), dict(baseSec=34, scanSec=41.3, readySec=26, reserveSec=67.3))

    def test_live_budget_and_regular_partial_reads_are_independent(self):
        from desktop_recovery import _budget
        client = session(10,True)
        self.assertEqual(_budget(client),46)
        self.assertEqual(scan_window(False,10,True,client.state.mode_id,())["scanSec"],13.2)
        self.assertEqual(client.clock.recovery_reserve(boss=False),42)
        client.state.round = 14
        self.assertEqual(_budget(client),60)
        client.state.mode_id = "mode_multi_funny"
        self.assertEqual(_budget(client),56)

    @patch("desktop_recovery.perf_counter", return_value=100)
    def test_pc_boss_chooses_ready_only_after_two_matching_reads(self, _now):
        from test_desktop_recovery import sample

        for remaining, count in [(58,8), (60,8), (61,8), (58,7)]:
            live, error = sample(False, joint=True, pc=True, seconds=remaining)
            live.clock = JointClock(pc=True)
            mode = "mode_multi_abyss"
            live.state.mode_id = live.req["modeId"] = live.observed["config"]["modeId"] = mode
            live.multi_modes = {mode}
            live.observed["self"]["deployCount"] = count
            live.track.deployed_chess_count.return_value = count
            self.assertEqual(live.state.round,15)
            if count < 8:
                with self.assertRaises(type(error)):
                    live.step()
                live.refresh_holdings.assert_not_called()
                live.ready_battle.assert_not_called()
                continue
            self.assertEqual(live.step(),"Live.Yield")
            self.assertEqual(live.read_observation.call_count,2)
            self.assertEqual(live.ready_battle.call_count,int(remaining<=60))
            self.assertEqual(live.refresh_holdings.call_count,int(remaining>60))
            result = live.log.call_args.args[0]["result"]
            self.assertEqual(result["continuation"],"ready" if remaining<=60 else "redecide")


def _price(row, pc):
    """Cold allowance for the individual action. Do not feed later rows into the clock."""
    from test_desktop_clock import _ledger
    rnd, own = row["round"], row["state"]
    track = _ledger(own)
    boss = rnd in (track.gd.boss_round, track.gd.hidden_round)
    clock = JointClock(pc=pc)
    # Older PC segments have no decision timer. Its value does not set cold costs.
    total = clock.reserve(row["command"], row.get("timeLeftSec", 90), rnd=rnd, boss=boss,
                          view=own, track=track)
    return dict(action=row["command"], coldCategory=clock._pending[1],
                coldTotalSec=total, leftSec=row.get("timeLeftSec"), oldTotalSec=row.get("reserveSec"))


def replay():
    # The ZIP contains the actual clock and recovery code. Data and the read-only
    # archive parser live in the workspace, separate from distributable files.
    sys.path.append(str(ROOT / "tools"))
    import desktop_joint_latency as trace
    opening, reads, missing, sources = [], [], [], {}
    for label, sample in trace.archives():
        pc = sample["device"] == "pc"
        records = sample["records"]
        sources[label] = sample["logHash"]
        reports = {r["round"]:r for r in trace.analyze(records, sample["events"], sample["device"])}
        for rnd, rows, _ in trace.sections(records):
            view = next(r["state"] for r in rows if r["decision"]=="prep")
            mode = view["config"]["modeId"]
            client = session(rnd, pc, mode)
            item = dict(source=label, round=rnd, mode=mode, stage=view["match"]["stageId"])
            info = rows[0]["result"]
            full = {"hand","temp","board"} <= info["reads"].keys() and info["boardSource"]=="screen"
            original = client.clock.recovery_reserve(boss=rnd in (14,15))
            cold = full_window(client)
            client.clock.observe(rows[0])
            opening.append(dict(**item, complete=full, areas=sorted(info["reads"]),
                                oldColdTotalSec=original, coldWindow=cold, afterOpening=full_window(client),
                                prepMs=info["prepMs"], scanMs=info["scanMs"], previewMs=info["previewMs"],
                                ready=reports[rnd]["ready"]["status"]))
            for i, row in enumerate(rows):
                if row["decision"] != "holdings refresh":
                    continue
                prev = max(n for n in range(i) if rows[n]["decision"]=="prep")
                origin = rows[prev]
                result = row["result"]
                following = next((r for r in rows[i+1:] if r["decision"]=="prep"), None)
                awards = [s for s in rows[prev+1:i] if s["decision"]=="recruitment reward"]
                rank = _price(origin, pc)
                ready = cold["readySec"]
                sample_read = dict(**item, **rank, rewards=len(awards), scanMs=result["scanMs"],
                                   areas=sorted(result["reads"]), boardSource=result["boardSource"],
                                   complete=result["boardSource"]=="screen"
                                            and {"hand","temp","board"} <= result["reads"].keys(),
                                   ordinaryReadSec=scan_window(False,rnd,pc,mode,())["scanSec"],
                                   fullRecoverySec=full_window(client)["scanSec"],
                                   readySec=ready, hasNextPrep=bool(following))
                if following:
                    sample_read["receiptDeltaMs"] = trace.milliseconds(origin["t"], following["t"])
                    if "timeLeftSec" in following and "timeLeftSec" in origin:
                        sample_read["countdownDeltaMs"] = round(1000*(origin["timeLeftSec"]-following["timeLeftSec"]))
                    if awards:
                        sample_read["lastRewardToReadEndMs"] = trace.milliseconds(awards[-1]["t"], row["t"])
                reads.append(sample_read)
        if label=="mumu-c":
            prior, stop = records[-2:]
            assert prior["decision"]=="prep" and prior["round"]==7
            assert prior["command"] == dict(name="buy",slot=2)
            assert prior["result"]["submitted"] is True and prior["result"]["slot"]==2
            assert stop["decision"]=="stop" and "no confirmation sent" in stop["error"]
            missing.append(dict(source=label,round=7,**_price(prior,False),
                                purchaseReceiptToStopMs=trace.milliseconds(prior["t"],stop["t"]),
                                hasNextPrep=False, rescanMs=None))
    complete = [r for r in opening if r["complete"]]
    exceeded = [r for r in complete if r["prepMs"]>(r["oldColdTotalSec"]-r["coldWindow"]["readySec"])*1000]
    assert [(r["source"],r["round"]) for r in exceeded] == [("pc-02",10),("pc-05",15)]
    assert all(r["prepMs"]<=r["coldWindow"]["scanSec"]*1000 for r in complete)
    assert len(complete)==7 and len(opening)==14 and len(reads)==10
    assert sum(r["complete"] for r in reads)==1
    assert sum(bool(r["rewards"]) for r in reads)==6
    assert len(missing)==1 and missing[0]["coldTotalSec"]==39
    assert not any(r["ready"]=="loggedSubmission" for r in opening if r["round"]>=14)
    doc = dict(offline=True, deviceInputs=0, sourceHashes=sources, independentMatches=0,
               completeOpeningProxy=dict(samples=len(complete), aboveOld=len(exceeded),aboveNew=0),
               opening=opening, midRoundReads=reads, interrupted=missing,
               caveats=[
                   "Archive segments come from two matches. No new independent trials.",
                   "Complete openings include previews. They calibrate a cold recovery allowance, not measured post-error delays.",
                   "Receipt deltas include the following action. Countdown deltas may include clock corrections.",
                   "The second R7 purchase stops before any recovery measurement. Its cost is unknown.",
                   "No boss Ready success in these archives. The extra 26 seconds remain a policy reserve."])
    output = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment045"))/"budget"
    output.mkdir(parents=True,exist_ok=True)
    path = output / ("source.json" if ROOT == APP else "bundle.json")
    path.write_text(json.dumps(doc, indent=2)+"\n",encoding="utf8")
    print(path,doc["completeOpeningProxy"],missing)


if __name__ == "__main__":
    if "--replay" in sys.argv:
        replay()
    else:
        unittest.main()
