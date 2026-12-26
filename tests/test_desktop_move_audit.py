"""Offline only. Historical inputs cannot establish new live screen checks."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
sys.path.insert(1, str(ROOT / "tests"))
from desktop_move_audit import _native, move_audit
from desktop_joint_audit import audit_session
from test_desktop_joint_audit import Session, START, MULTI

MUMU = ROOT / "runs/desktop/joint034-live-01-c/live/alpha-ark"
PC = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
ZONE = timezone(timedelta(hours=8))
PID = 74608


def records(base, game=0):
    path = base / f"game{game:02d}/decisions.jsonl"
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def window(rows, events, select):
    i = next(i for i, row in enumerate(rows) if row["decision"] == "prep" and select(row))
    start = next(r["t"] for r in reversed(rows[:i]) if r["decision"] in ("prep", "prep start"))
    row = rows[i]
    sample = [dict(decision="prep start", round=row["round"], t=start + .01), row]
    return deepcopy(sample), deepcopy([(at, event) for at, event in events if start+.01 < at <= row["t"]+.01])


def with_guards(rows, events):
    """Synthetic 0.4.6 positive using an archived deployment as an input."""
    row = rows[-1]
    own, rec = row["state"]["self"], row["result"]
    card = own["hand"][rec["handSlot"]]
    row["moveProof"] = dict(round=row["round"], observedRound=row["round"], sourceIndex=rec["handSlot"],
        uid=card["uid"], id=card["id"], stage=rec["stageId"], row=rec["row"], col=rec["col"],
        dir=rec["facing"], count=own["deployCount"], cap=own["deployCap"], guarded=True, gesture=True,
        preflightMs=105, postflightMs=99, beforeSec=43, afterRound=row["round"],
        observedAfterCount=own["deployCount"]+1, targetId=card["id"])
    events.insert(-2, (row["t"]-.05, dict(name="Board.DesktopAfter", action="DoNothing", success=True)))
    return rows, events


def run(rows, events, *, strict=True, device="adb", pid=PID, require_hud=False):
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        native = []
        for at, event in events:
            stamp = datetime.fromtimestamp(at, ZONE).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            native.append(f"[{stamp}][INF][Px{PID}][TaskBase::run_action] [result=" + json.dumps(event) + "]\n")
        with gzip.open(path / "maafw.bak.1.log.gz", "wb") as stream:
            stream.write("".join(native[:2]).encode())
        (path / "maafw.log").write_text("".join(native[2:]), encoding="utf8")
        return move_audit(rows, path, pid, ZONE, device, require_proof=strict, require_hud=require_hud)


class MoveAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = records(MUMU)
        cls.events = _native(MUMU / "maa", PID, ZONE)

    def example(self, kind="field"):
        return window(self.rows, self.events, lambda r: r["alphaArk"]["action"]["kind"] == kind)

    def test_real_mumu_historical_receipts_are_not_new_live_observations(self):
        flags, counts = move_audit(self.rows, MUMU / "maa", PID, ZONE, "adb", require_proof=False)
        self.assertEqual((flags, counts), ({}, Counter({4:4, 5:2, 6:2, 7:2})))
        flags, counts = move_audit(self.rows, MUMU / "maa", PID, ZONE, "adb")
        self.assertEqual(flags, {r: {"moveProof"} for r in (4, 5, 6, 7)})
        self.assertEqual(counts, {7: 1})  # Only the withdrawal remains.

    def test_hud_proof_binds_mode_and_elapsed_time_across_drag(self):
        rows, events = with_guards(*self.example())
        missing = {4: {"moveProof"}}, {}
        self.assertEqual(run(rows, events, require_hud=True), missing)
        mode = rows[-1]["state"]["config"]["modeId"]
        p = rows[-1]["moveProof"]
        hud = dict(modeId=mode, beforeModeId=mode, afterModeId=mode, beforeHudSec=48, afterHudSec=45)
        p.update(hud)
        self.assertEqual(run(rows, events, require_hud=True), ({}, {4:1}))
        for key in hud:
            p.pop(key)
            self.assertEqual(run(rows, events, require_hud=True), missing)
            p.update(hud)
        for key, value in (("modeId","mode_single"), ("beforeModeId","mode_multi_abyss"),
                           ("afterModeId","mode_single"), ("beforeHudSec",42), ("beforeHudSec",96),
                           ("afterHudSec",49), ("afterHudSec",False), ("afterHudSec",0),
                           ("beforeHudSec",48.0)):
            p[key] = value
            self.assertEqual(run(rows, events, require_hud=True), missing)
            p.update(hud)

    def test_guarded_move_needs_matching_card_count_round_clock_and_postcheck(self):
        rows, events = with_guards(*self.example())
        self.assertEqual(run(rows, events), ({}, {4:1}))
        for field, bad in (("round", 3), ("observedRound", 4.0), ("sourceIndex", 7), ("uid", True),
                           ("id", "wrong"), ("dir", "LEFT"), ("stage", "other"), ("count", 0),
                           ("cap", 9), ("guarded", 1), ("gesture", False), ("afterRound", 5),
                           ("targetId", "wrong"), ("observedAfterCount", 2), ("beforeSec", 1),
                           ("preflightMs", -1), ("postflightMs", float("nan"))):
            with self.subTest(field=field):
                altered = deepcopy(rows)
                altered[-1]["moveProof"][field] = bad
                self.assertEqual(run(altered, events), ({4: {"moveProof"}}, {}))
        self.assertEqual(run(rows, self.example()[1]), ({4: {"moveNative"}}, {}))

    def test_missing_wrong_or_double_receipt_cannot_use_a_real_gesture(self):
        for alter in (
            lambda r: r.pop("result"), lambda r: r["result"].pop("submitted"),
            lambda r: r["result"].update(submitted=1), lambda r: r["result"].update(round=5),
            lambda r: r["result"].update(handSlot=8), lambda r: r["result"].update(name="other"),
            lambda r: r["result"].update(alreadyTracked=True), lambda r: r["result"].update(facing="LEFT"),
            lambda r: r["result"].update(facingSwipes=2), lambda r: r["command"].update(uid=True),
            lambda r: r["state"]["match"].update(round=3), lambda r: r["command"].pop("name"),
            lambda r: r["alphaArk"]["action"].update(uid=2), lambda r: r["command"]["to"].update(col=6),
        ):
            rows, events = self.example()
            alter(rows[-1])
            self.assertEqual(run(rows, events, strict=False), ({4: {"moveReceipt"}}, {}))
        rows, events = with_guards(*self.example())
        rows.append(deepcopy(rows[-1]))
        self.assertEqual(run(rows, events), ({4: {"moveNative", "moveReceipt"}}, {}))

    def test_missing_repeated_wrong_or_out_of_order_native_input(self):
        rows, events = with_guards(*self.example())
        for i, (_, e) in enumerate(events):
            with self.subTest(action=e["name"]):
                missing = events[:i] + events[i+1:]
                self.assertEqual(run(rows, missing), ({4: {"moveNative"}}, {}))
                doubled = events[:i] + events[i:i+1] + events[i:]
                self.assertEqual(run(rows, doubled), ({4: {"moveNative"}}, {}))
                failed = deepcopy(events)
                failed[i][1]["success"] = False
                self.assertEqual(run(rows, failed), ({4: {"moveNative"}}, {}))
        for name in ("Board.PickHand", "Board.MoveToTile", "Board.ChooseFacing"):
            changed = deepcopy(events)
            d = next(e["detail"] for _, e in changed if e["name"] == name)
            d.update(point=[1,2], end=[[100,100]])
            self.assertEqual(run(rows, changed), ({4: {"moveNative"}}, {}))
        changed = deepcopy(events)
        changed[3][1].update(name="Board.LiftHand", action="TouchMove")
        changed[4][1].update(name="Board.PickHand", action="TouchDown")
        self.assertEqual(run(rows, changed), ({4: {"moveNative"}}, {}))
        self.assertEqual(run(rows, events, pid=10), ({4: {"moveNative"}}, {}))
        self.assertEqual(run(rows, events, device="pc"), ({4: {"moveNative"}}, {}))
        rows[-1]["t"] += 20
        self.assertEqual(run(rows, events), ({4: {"moveNative"}}, {}))

    def test_withdrawal_uses_actual_free_slot_and_the_verified_icon(self):
        rows, events = self.example("bench")
        row = rows[-1]
        self.assertNotIn("round", row["result"])
        self.assertNotEqual(row["result"]["handSlot"], row["command"]["to"]["idx"])
        self.assertEqual(run(rows, events), ({}, {7:1}))
        row["result"]["handSlot"] = 0
        self.assertEqual(run(rows, events), ({7: {"moveReceipt"}}, {}))
        rows, events = self.example("bench")
        next(e for _, e in events if e["name"] == "Withdraw.Click")["detail"]["point"] = [0,0]
        self.assertEqual(run(rows, events), ({7: {"moveNative"}}, {}))

    def test_layout_replays_intermediate_sources_without_crediting_direct_actions(self):
        for rnd in (5, 6):
            rows, events = window(self.rows, self.events,
                                  lambda r: r["round"] == rnd and r["command"]["name"] == "end")
            self.assertEqual(run(rows, events), ({}, {}))
            missing = [(at,e) for at,e in events if e["name"] != "Board.ReleaseTarget"]
            self.assertEqual(run(rows, missing), ({rnd: {"moveNative"}}, {}))
            layout = rows[-1]["result"]["layout"]
            layout["actions"][0]["receipt"]["fromRow"] += 1
            self.assertEqual(run(rows, events), ({rnd: {"moveReceipt"}}, {}))
            layout["actions"][0]["receipt"]["fromRow"] -= 1
            layout["board"][0]["dir"] = "unknown"
            self.assertEqual(run(rows, events), ({rnd: {"moveReceipt"}}, {}))
            layout["actions"] = []
            self.assertIn("moveReceipt", run(rows, events)[0][rnd])

    def test_aborted_move_without_a_prep_row_and_a_cancelled_proposal(self):
        rows, events = self.example()
        rows[-1] = dict(decision="stop", t=rows[-1]["t"]+.1)
        self.assertEqual(run(rows, events[:-2]), ({4: {"moveNative","moveReceipt"}}, {}))
        rows[-1].update(decision="deployment unverified", round=4)
        self.assertIn("moveProof", run(rows, [])[0][4])
        rows, _ = self.example()
        rows[-1].update(command={"name":"ready"}, decisionSource="clock", action="ready",
                        result={"submitted":True, "startedRound":4})
        self.assertEqual(run(rows, []), ({}, {}))

    def test_full_session_all_ready_without_movement_evidence_still_fails(self):
        # Synthetic acceptance fixture. Do not export as a completed match.
        with TemporaryDirectory() as tmp:
            s = Session(tmp, device="adb", scan=False)
            s.req["clientVersion"] = s.status["clientVersion"] = "0.4.6"
            s.status["candidateChanges"] = 0
            rows, events = with_guards(*self.example())
            row = rows[-1]
            delta = START + 9 - row["t"]
            row.update(t=START+9, round=1, timeLeftSec=60, reserveSec=16.5)
            row["state"]["config"]["modeId"] = MULTI
            row["state"]["self"]["bandId"] = "band_bonus"
            row["state"]["match"]["round"] = row["result"]["round"] = 1
            row["moveProof"].update(round=1, observedRound=1, afterRound=1)
            for r in s.rows:
                if "state" in r:
                    r["state"]["match"]["stageId"] = row["result"]["stageId"]
            s.rows[2] = row
            own = deepcopy(row["state"]["self"])
            own["board"].append(dict(own["hand"][6], row=9, col=8, dir="RIGHT"))
            own["hand"][6] = None
            own["deployCount"] += 1
            s.rows[4]["state"]["self"] = own
            s.native = s.native[1:]
            missing = s.run()
            self.assertIn("moveNative", missing["flags"])
            self.assertIn("noGameplayEvidence", missing["flags"])
            self.assertEqual(missing["rounds"][0]["deviceActions"], 0)
            self.assertTrue(all(r["readyReceipt"] and r["timed"] for r in missing["rounds"]))

            native = []
            for at, event in events:
                stamp = datetime.fromtimestamp(at+delta, ZONE).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                native.append(f"[{stamp}][INF][Px42][TaskBase::run_action] [data.repeat=1] [result="
                              + json.dumps(event, separators=(",", ":")) + "]\n")
            src = s.base / "maa/maafw.log"
            src.write_text("".join(native) + src.read_text("utf8"), encoding="utf8")
            success = audit_session(s.path)
            self.assertFalse(success["flags"])
            self.assertEqual(success["rounds"][0]["deviceActions"], 1)
            s.req["clientVersion"] = s.status["clientVersion"] = "0.5.1"
            self.assertIn("moveProof", s.run()["flags"])
            row["moveProof"].update(modeId=MULTI, beforeModeId=MULTI, afterModeId=MULTI,
                                    beforeHudSec=45, afterHudSec=42)
            self.assertNotIn("moveProof", s.run()["flags"])
            s.req["clientVersion"] = s.status["clientVersion"] = "0.5.2"
            self.assertIn("moveProof", s.run()["flags"])
            row["moveProof"].update(sourceCheck="native")
            self.assertNotIn("moveProof", s.run()["flags"])
            row["moveProof"].update(sourceCheck="reviewed")
            self.assertIn("moveProof", s.run()["flags"])
            row["moveProof"].update(sourceCheck="native")
            own["board"][-1]["uid"] += 1
            self.assertIn("moveReceipt", s.run()["flags"])

    @unittest.skipUnless((PC / "game05/decisions.jsonl").exists(), "PC source archive unavailable")
    def test_pc_historical_sessions_and_failed_round_15_have_distinct_results(self):
        for game, pid, counts in ((0,64132,{5:2,6:2,7:3,8:1}), (3,50316,{}), (4,65500,{14:3}), (5,62108,{})):
            with self.subTest(game=game):
                errors = {15: {"moveReceipt","moveNative"}} if game == 5 else {}
                self.assertEqual(move_audit(records(PC,game), PC / "maa", pid, ZONE, "pc", require_proof=False),
                                 (errors, counts))


if __name__ == "__main__":
    unittest.main()
