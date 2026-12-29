"""Synthetic decision / worker projections. No model, client or device involved."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT/"tools"))
from desktop_policy_receipt import matches, receipt
from desktop_worker import DesktopLive


SESSION = "offline-session"


def decision(index, *, source=None, cancel=False):
    to = dict(area="board", row=3, col=4)
    cmd = dict(name="move", uid=30, to=to, dir="RIGHT")
    alpha = dict(ok=True, id=100+index, probability=.1, count=8, action=dict(kind="field", uid=30, to=to))
    if source:
        original = dict(kind="buy", idx=1) if source == "fillBeforeBuy" else dict(kind="sell", uid=42)
        alpha[source] = dict(original=original, originalProbability=.25, leftSec=19.95,
                             selectedIndex=4, originalIndex=2, fields=1, moveSec=16.5,
                             index=[dict(i=4, p=.1, act=alpha["action"])])
    row = dict(decision="prep", screen="prep", round=7, commandId=f"{index:012x}40008000000000000000",
               alphaArk=alpha, command=cmd, action="move", actionId=5, timeLeftSec=19.9,
               reserveSec=16.5, result=dict(submitted=True, handSlot=1))
    if cancel:
        row.update(proposedCommand=cmd, proposedAction="move", proposedActionId=5, decisionSource="clock",
                   timeLeftSec=16.2, action="ready", actionId=None, command=dict(name="ready"),
                   result=dict(startedRound=7, submitted=True))
    return row


def project(row):
    keys = ("screen","round","decision","action","result","error","fieldCheck","screenshot")
    return {k: row[k] for k in keys if k in row}


def transcript(rows):
    worker, seq = [], 0
    for row in rows:
        worker.append(project(row))
        if row["decision"] == "prep":
            seq += 1
            worker.append(dict(policyReceipt=receipt(row, SESSION, seq)))
    # Worker and decisions are serialized independently, without shared references.
    return json.loads(json.dumps(worker))


class ReplacementReceiptTests(unittest.TestCase):
    def test_desktop_log_projects_receipt_before_observer_only_for_joint(self):
        class Projection:
            def log(self, row):
                print(json.dumps(project(row)))

        class Live(DesktopLive, Projection):
            pass

        rows = [decision(1), dict(decision="calibration", round=7),
                decision(2, source="fillBeforeRemoval"), decision(3, source="fillBeforeBuy", cancel=True),
                dict(decision="prep", round=8, decisionSource="scan-clock", command=dict(name="ready"),
                     action="ready", result=dict(submitted=True, startedRound=8))]
        for mode in ("solo", "joint"):
            live = Live()
            live.req = dict(mode=mode, session=SESSION)
            live.report = SimpleNamespace(observe=lambda row: print(json.dumps({"reported":row["decision"]})))
            out = StringIO()
            with redirect_stdout(out):
                for item in rows:
                    live.log(deepcopy(item))
            worker = [json.loads(line) for line in out.getvalue().splitlines()]
            expected = []
            seq = 0
            for row in rows:
                expected.append(project(row))
                if mode == "joint" and row["decision"] == "prep":
                    seq += 1
                    expected.append(dict(policyReceipt=receipt(row, SESSION, seq)))
                expected.append(dict(reported=row["decision"]))
            self.assertEqual(worker, expected)
            self.assertEqual(matches(rows, worker, SESSION), mode == "joint")

    def test_receipt_envelope_has_exact_types_and_unique_source(self):
        row = decision(1, source="fillBeforeBuy")
        data = receipt(row, SESSION, 1)
        self.assertEqual(data["source"], "fillBeforeBuy")
        self.assertEqual(data["commandId"], row["commandId"])
        self.assertRegex(data["sha256"], "^[0-9a-f]{64}$")
        self.assertEqual(data, receipt(json.loads(json.dumps(row, sort_keys=True)), SESSION, 1))
        for changed in (dict(seq=True), dict(seq=1.0), dict(source="ordinary"), dict(session="other"),
                        dict(sha256="0"*64), dict(commandId=None)):
            self.assertFalse(matches([row], [project(row),dict(policyReceipt=dict(data, **changed))],SESSION))
        self.assertFalse(matches([row], [project(row),dict(policyReceipt=data, extra=True)],SESSION))
        self.assertFalse(matches([dict(row,policyReceipt=data)], transcript([row]), SESSION))
        for seq in (0, -1, True, 1.0):
            with self.assertRaises(ValueError):
                receipt(row, SESSION, seq)
        with self.assertRaises(ValueError):
            receipt(row, "", 1)
        row["alphaArk"]["fillBeforeRemoval"] = {}
        with self.assertRaises(ValueError):
            receipt(row, SESSION, 1)

    def test_normal_move_and_both_replacement_paths_survive_projection(self):
        rows = [dict(decision="prep start", round=7), decision(1),
                decision(2, source="fillBeforeRemoval"), decision(3, source="fillBeforeBuy", cancel=True),
                dict(decision="starting battle", round=7)]
        before = deepcopy(rows)
        worker = transcript(rows)
        self.assertEqual(before, rows)
        worker.insert(2, dict(diagnostic="timing"))
        self.assertTrue(matches(rows, worker, SESSION))
        self.assertFalse(matches(rows, worker, "another-session"))
        self.assertFalse(matches(rows, worker[:-2] + worker[-1:], SESSION))

    def test_scan_clock_and_string_result(self):
        rows = [dict(decision="prep", round=4, decisionSource="scan-clock", action="ready",
                     command=dict(name="ready"), result=dict(startedRound=4, submitted=True)),
                dict(decision="prep", round=5, action="equip", command=dict(name="equip", itemUid=3),
                     commandId="a"*12+"40008000"+"b"*12, result="selected")]
        worker = transcript(rows)
        self.assertTrue(matches(rows, worker, SESSION))
        self.assertFalse(matches(rows, worker[1:], SESSION))
        self.assertFalse(matches(rows, worker[:-1], SESSION))

    def test_deleted_details_are_not_ordinary_moves(self):
        for source in ("fillBeforeRemoval", "fillBeforeBuy"):
            for cancel in (False, True):
                with self.subTest(source=source, cancel=cancel):
                    row = decision(1, source=source, cancel=cancel)
                    worker = transcript([row])
                    self.assertTrue(matches([row], worker, SESSION))
                    del row["alphaArk"][source]
                    self.assertEqual(project(row), worker[0])
                    self.assertFalse(matches([row], worker, SESSION))
                    self.assertTrue(matches([row], transcript([row]), SESSION))

    def test_changes_after_issuance_fail_even_if_command_id_stays(self):
        original = decision(1, source="fillBeforeBuy", cancel=True)
        worker = transcript([original])
        for change in (lambda r:r["alphaArk"]["fillBeforeBuy"]["original"].update(idx=3),
                       lambda r:r["alphaArk"]["fillBeforeBuy"]["index"][0].update(p=.0999),
                       lambda r:r["alphaArk"].update(probability=.11),
                       lambda r:r.update(commandId=decision(2)["commandId"]),
                       lambda r:r.update(decisionSource="scan-clock"),
                       lambda r:r.update(timeLeftSec=16.19),
                       lambda r:r.update(reserveSec=16.6),
                       lambda r:r["proposedCommand"].update(uid=31),
                       lambda r:r["command"].update(name="end")):
            row = deepcopy(original)
            change(row)
            with self.subTest(field=change.__code__.co_firstlineno):
                self.assertFalse(matches([row], worker, SESSION))

    def test_missing_duplicate_and_out_of_order_receipts(self):
        rows = [decision(1, source="fillBeforeRemoval"), decision(2, source="fillBeforeBuy")]
        a, one, b, two = transcript(rows)
        self.assertEqual(a, b)  # The native actions alone cannot identify the proposal.
        for worker in ([a, b], [a, one, b], [a, one, one, b, two], [a, two, b, one],
                       [one, a, b, two], [a, b, one, two], [a, one, b, two, one],
                       [a, one, b, one], [a, dict(policyReceipt=None), b, two],
                       [a, dict(decision="calibration"), one, b, two]):
            with self.subTest(lines=len(worker)):
                self.assertFalse(matches(rows, worker, SESSION))
        self.assertFalse(matches(rows[::-1], [a, one, b, two], SESSION))
        self.assertFalse(matches(rows, [a, one, b, two, b, two], SESSION))


if __name__ == "__main__":
    unittest.main()
