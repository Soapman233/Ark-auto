"""Checks the local session timing parser, without contacting any device."""
from pathlib import Path
import json
import os
import sys
import unittest
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(BUNDLE/"tools"), str(ROOT/"tools")]
from desktop_joint_latency import Event, READY, decision_intervals, native_events, ready_window, report


class TimingChecks(unittest.TestCase):
    def fixture(self):
        entry = {"t":8, "round":6, "decision":"starting battle", "readyTiming":{"elapsedMs":1000, "beforeSec":14.0}}
        command = {"t":8.1, "round":6, "decision":"prep", "command":{"name":"end"},
                   "result":{"ready":{"submitted":True, "startedRound":6}}}
        events = [Event(t,42,n,op,True) for t,n,op in zip(
            (7,7.3,7.4,7.8), [*READY[:3], READY[-1]], ["DoNothing","DoNothing","Click","DoNothing"])]
        return [entry,command],events

    def test_unverified_terminal_not_counted(self):
        rows,events = self.fixture()
        marker = ready_window(rows,events,"mumu",12)
        self.assertEqual((marker["status"],marker["clientAfterMs"]),("loggedSubmission",13000))
        rows[0]["decision"] = "ready unverified"
        marker = ready_window(rows,events,"mumu",12)
        self.assertEqual(marker["status"],"unverified")
        self.assertNotIn("clientAfterMs",marker)

    def test_duplicates_and_cross_process_rejected(self):
        rows,events = self.fixture()
        for broken in (events[:-1],events[:3]+events[2:],events[:2]+[Event(7.4,87,READY[2],"Click",True)]+events[3:]):
            self.assertEqual(ready_window(rows,broken,"mumu",12)["status"],"unmatched")
        self.assertEqual(ready_window(rows,events,"pc",12)["status"],"unmatched")

    def test_cross_round_or_inconsistent_timing_not_accepted(self):
        rows,events = self.fixture()
        rows[1]["result"]["ready"]["startedRound"] = 7
        self.assertEqual(ready_window(rows,events,"mumu",12)["status"],"unverified")
        rows[1]["result"]["ready"]["startedRound"] = 6
        rows[0]["readyTiming"]["elapsedMs"] = -2000
        self.assertEqual(ready_window(rows,events,"mumu",12)["status"],"unverified")

    def test_omitted_time_does_not_bridge_two_decisions(self):
        def act(left):
            return dict(decision="prep", timeLeftSec=left, command=dict(name="buy"))
        intervals,at_floor,_ = decision_intervals([act(48),act(None),act(30),act(11)],12)
        self.assertEqual([i["ms"] for i in intervals],[19000])
        self.assertEqual(len(at_floor),1)

    def test_native_filter(self):
        with TemporaryDirectory() as d:
            logs = Path(d)
            entry = '[2026-12-21 22:19:32.219][Px123][x::run_action] [result={"name":"Battle.ClickReady","action":"LongPressKey","success":true}]\n'
            (logs/"maafw.log").write_text(entry+entry.replace("::run_action","::callback"),encoding="ascii")
            self.assertEqual(native_events(logs),[Event(1797862772.219,123,"Battle.ClickReady","LongPressKey",True)])

    def test_two_historical_archives(self):
        result = report()
        sessions = result["sessions"]
        m = result["grouped"]["mumu"]
        self.assertEqual((m["rounds"],m["counts"]["unverified"],m["readyTimed"]["n"]),(5,1,3))
        r3 = sessions["mumu-b"]["rounds"][0]["ready"]
        self.assertEqual((r3["status"],r3["afterInputMs"],r3["reserveMinusNativeMs"]),("unverified",16716,-5263))
        pc = result["grouped"]["pc"]
        self.assertEqual((pc["rounds"],pc["readyNative"]["n"],pc["readyTimed"]["n"]),(9,5,0))
        self.assertEqual((pc["salesAboveCold6200"],pc["salesByArea"]["hand"]["medianMs"]), (10,8030))
        self.assertEqual(pc["floorReadings"],2)
        r10 = sessions["pc-02"]["rounds"][0]
        self.assertEqual((r10["scan"]["scanMs"],r10["scan"]["handMs"],r10["scan"]["rackMs"]),(27361,10550,9327))
        self.assertEqual(r10["ready"]["nativeElapsedMs"],3706)
        self.assertEqual(r10["decisionIntervals"][-1]["afterMs"],9750)
        mumu = sessions["mumu-c"]["rounds"]
        self.assertEqual([r["scan"]["details"] for r in mumu], [2,6,7,8])
        self.assertEqual([r["scan"]["boardMs"] for r in mumu[1:]], [9623,11193,12846])
        self.assertEqual([r["ready"]["clientAfterMs"] for r in mumu[:3]],[34107,40614,30927])
        output = json.dumps(result)
        for excluded in ("token","screenshot",'"pid"',str(ROOT),"commandId",'"state"'):
            self.assertNotIn(excluded,output)


if __name__=="__main__":
    unittest.main()
