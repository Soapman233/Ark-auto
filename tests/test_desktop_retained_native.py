"""Public synthetic Maa records for the zero-input retained-summons END branch."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_joint_audit as audit


ZONE = timezone(timedelta(hours=8))
START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
PREVIOUS = START.timestamp()
CLICK = PREVIOUS + .730
REPORTED = PREVIOUS + .960
PID = 42
TASK = 17

# Explicit contract, independent of the parser. End.Ready encloses the separately
# verified ClickReady run. End.ReportReady encloses the Python decision record.
ORDER = ("Prep.End", "End.Plan", "End.Roster", "End.Layout", "End.Equipment", "End.Tokens",
         "End.Temp", "End.TempHead", "End.TempDone", "End.Tail", "End.TailHead",
         "End.TailDone", "End.Ready", "End.ReportReady")


def node(name, index, start, finish, *, task=TASK, pid=PID):
    """Build three separate records, using deterministic, unrelated synthetic IDs."""
    action, reco, parent = index + 1, index + 101, index + 201
    common = dict(name=name, action_id=action)
    opening = dict(common, task_id=task, reco_id=reco, parent=dict(kind="node", id=parent),
                   parent_task_id=0, task_parent=None, context_id=31, focus=None)
    result = dict(common, action="Custom", success=True, box=[0, 0, 4, 4], detail={})
    closing = dict(common, completed=True, node_id=parent, reco_id=reco)
    return [dict(ms=start, pid=pid, phase="start", data=opening),
            dict(ms=finish, pid=pid, phase="run", data=result, repeat=1, attempt=0),
            dict(ms=finish, pid=pid, phase="done", data=closing, task=task)]


def sequence():
    stamps = [(100 + 30 * i, 106 + 30 * i) for i in range(12)] + [(550, 945), (952, 970)]
    return [event for i, name in enumerate(ORDER) for event in node(name, i, *stamps[i])]


def encode(event, zone=ZONE):
    stamp = (START + timedelta(milliseconds=event["ms"])).astimezone(zone).replace(tzinfo=None)
    head = f"[{stamp.isoformat(' ', timespec='milliseconds')}][INF][Px{event['pid']}][Tx11]"
    data = json.dumps(event["data"], separators=(",", ":"))
    if event["phase"] == "start":
        tail = f"[msg=Node.Action.Starting] [details={data}]"
    elif event["phase"] == "run":
        tail = ("[TaskBase.cpp][L163][MaaNS::TaskNS::TaskBase::run_action] action "
                f"[i={event['attempt']}] [data.repeat={event['repeat']}] [result={data}]")
    else:
        tail = f"[PipelineTask::run_next] PipelineTask node done [result={data}] [task_id_={event['task']}]"
    return (head + tail + "\n").encode("ascii")


def check(events, *, previous=PREVIOUS, click=CLICK, reported=REPORTED, zone=ZONE, pid=PID):
    # Audit consumes a one-pass stream of bytes. No session directory is read.
    return audit._retained_native((encode(e, zone) for e in events), pid, zone, previous, click, reported)


class RetainedNative(unittest.TestCase):
    def test_exact_chain_and_timezone(self):
        self.assertEqual(len(sequence()), 42)
        for zone in (ZONE, timezone.utc, timezone(timedelta(hours=-5))):
            with self.subTest(zone=zone):
                self.assertIs(check(sequence(), zone=zone), True)

    def test_rotation_between_phases_preserves_the_time_order(self):
        # A rotated log can end at the start of a node. The two streams
        # preserve their original timestamps even if enumerated newest first.
        events = sequence()
        split = 3 * ORDER.index("End.Layout") + 1
        self.assertIs(check(events[split:] + events[:split]), True)
        events[split - 1]["ms"] = events[split]["ms"] + 2
        self.assertIs(check(events[split:] + events[:split]), False)

    def test_unrelated_process_and_outside_window_do_not_contaminate_witness(self):
        events = sequence()
        events += node("Motion.Withdraw", 80, -400, -390)
        events += node("Withdraw.Click", 81, 260, 265, pid=420)
        events += node("End.Layout", 82, 285, 288, pid=420)
        events += node("Board.ReleaseTarget", 83, 1120, 1130)
        events.sort(key=lambda e: e["ms"])
        self.assertIs(check(events), True)
        self.assertIs(check(events, pid=420), False)

    def test_every_phase_is_required_exactly_once(self):
        self.assertIs(check([]), False)
        events = sequence()
        for i, event in enumerate(events):
            with self.subTest(node=event["data"]["name"], phase=event["phase"]):
                self.assertIs(check(events[:i] + events[i + 1:]), False)
                self.assertIs(check(events[:i] + [event] + events[i:]), False)

    def test_extra_missing_or_permuted_stages(self):
        start = 3 * ORDER.index("End.Layout")
        for name in ("End.Layout", "End.Sell", "Prep.End"):
            with self.subTest(extra=name):
                events = sequence()
                events[start:start] = node(name, 31, 170, 176)
                self.assertIs(check(events), False)
        events = sequence()
        del events[start:start + 3]
        self.assertIs(check(events), False)
        events = sequence()
        # Reorder stage identities without breaking timestamp monotonicity.
        for event in events:
            data = event["data"]
            if data["name"] == "End.Equipment": data["name"] = "End.Tokens"
            elif data["name"] == "End.Tokens": data["name"] = "End.Equipment"
        self.assertIs(check(events), False)

    def test_invalid_or_detached_node(self):
        for fault in ("task", "doneTask", "wrongPid", "parentTask", "taskParent", "parentKind",
                      "runAction", "doneAction", "reco", "node", "failed", "incomplete",
                      "wrongType", "repeat", "retry", "missingParent", "wrongName"):
            with self.subTest(fault=fault):
                events = sequence()
                i = 3 * ORDER.index("End.Layout")
                start, run, done = events[i:i + 3]
                a, b, c = start["data"], run["data"], done["data"]
                if fault == "task": a["task_id"] = done["task"] = TASK + 1
                if fault == "doneTask": done["task"] = TASK + 1
                if fault == "wrongPid": done["pid"] = PID + 1
                if fault == "parentTask": a["parent_task_id"] = TASK + 1
                if fault == "taskParent": a["task_parent"] = dict(kind="action", id=2)
                if fault == "parentKind": a["parent"]["kind"] = "action"
                if fault == "runAction": b["action_id"] += 50
                if fault == "doneAction": c["action_id"] += 50
                if fault == "reco": c["reco_id"] += 50
                if fault == "node": c["node_id"] += 50
                if fault == "failed": b["success"] = False
                if fault == "incomplete": c["completed"] = False
                if fault == "wrongType": b["action"] = "Click"
                if fault == "repeat": run["repeat"] = 2
                if fault == "retry": run["attempt"] = 1
                if fault == "missingParent": del a["parent"]
                if fault == "wrongName": c["name"] = "End.Temp"
                self.assertIs(check(events), False)

    def test_ids_must_be_positive_unique_integers(self):
        for field, reused in (("action", 1), ("node", 201), ("reco", 101)):
            for value in (reused, 0, -1, True, 3.0, "3"):
                with self.subTest(field=field, value=value):
                    events = sequence()
                    i = 3 * ORDER.index("End.TempHead")
                    start, run, done = (e["data"] for e in events[i:i + 3])
                    if field == "action":
                        start["action_id"] = run["action_id"] = done["action_id"] = value
                    elif field == "node":
                        start["parent"]["id"] = done["node_id"] = value
                    else:
                        start["reco_id"] = done["reco_id"] = value
                    self.assertIs(check(events), False)

    def test_bad_task_or_parent_cannot_be_numeric_alias(self):
        for bad in (False, 0.0, "0", None):
            with self.subTest(parent=bad):
                events = sequence()
                events[0]["data"]["parent_task_id"] = bad
                self.assertIs(check(events), False)
        for bad in (True, 17.0, "17", 0, None):
            with self.subTest(task=bad):
                events = sequence()
                events[0]["data"]["task_id"] = bad
                self.assertIs(check(events), False)
        for phase, field in ((1, "success"), (2, "completed")):
            with self.subTest(field=field):
                events = sequence()
                events[phase]["data"][field] = 1
                self.assertIs(check(events), False)

    def test_malformed_execution_markers_are_not_single_runs(self):
        sample = [encode(event) for event in sequence()]
        i = 3 * ORDER.index("End.Layout") + 1
        for replacement in (b"", b"[i=0]", b"[data.repeat=1]", b"[i=0] [i=0] [data.repeat=1]",
                            b"[i=0] [data.repeat=1] [data.repeat=2]"):
            with self.subTest(markers=replacement):
                lines = sample.copy()
                lines[i] = lines[i].replace(b"[i=0] [data.repeat=1]", replacement)
                self.assertIs(audit._retained_native(iter(lines), PID, ZONE, PREVIOUS, CLICK, REPORTED), False)

    def test_done_task_marker_must_be_complete_and_unambiguous(self):
        sample = [encode(event) for event in sequence()]
        i = 3 * ORDER.index("End.Layout") + 2
        marker = f"[task_id_={TASK}]".encode()
        for replacement in (b"", marker[:-1], marker + b" " + marker, b"[task_id_=+17]"):
            with self.subTest(suffix=replacement):
                lines = sample.copy()
                lines[i] = lines[i].replace(marker, replacement)
                self.assertIs(audit._retained_native(iter(lines), PID, ZONE, PREVIOUS, CLICK, REPORTED), False)

    def test_window_and_nested_events(self):
        events = sequence()
        for previous, click, reported in ((PREVIOUS + .150, CLICK, REPORTED),
                                          (PREVIOUS, PREVIOUS + .500, REPORTED),
                                          (PREVIOUS, PREVIOUS + .950, REPORTED),
                                          (PREVIOUS, CLICK, PREVIOUS + .900),
                                          (PREVIOUS, CLICK, PREVIOUS + 1.050)):
            with self.subTest(previous=previous, click=click, reported=reported):
                self.assertIs(check(events, previous=previous, click=click, reported=reported), False)
        # A closure outside the 100 ms report grace cannot supply the missing witness.
        events[-1]["ms"] = 1080
        self.assertIs(check(events), False)

    def test_clock_must_be_complete_and_node_intervals_cannot_overlap(self):
        events = sequence()
        for previous, click, reported in ((None, CLICK, REPORTED), (PREVIOUS, None, REPORTED),
                                          (PREVIOUS, CLICK, float("inf")), (PREVIOUS, float("nan"), REPORTED),
                                          (CLICK, CLICK, REPORTED), (PREVIOUS, REPORTED + 1, REPORTED)):
            with self.subTest(previous=previous, click=click, reported=reported):
                self.assertIs(check(events, previous=previous, click=click, reported=reported), False)
        events[3 * ORDER.index("End.Layout") + 2]["ms"] = 221
        events.sort(key=lambda e: e["ms"])
        self.assertIs(check(events), False)

    def test_interference_anywhere_in_the_window_counts(self):
        for ms in (10, 600, 1050):
            with self.subTest(ms=ms):
                events = sequence() + node("Board.ReleaseTarget", 89, ms, ms + 1)
                events.sort(key=lambda e: e["ms"])
                self.assertIs(check(events), False)

    def test_one_stray_motion_phase_invalidates_the_complete_chain(self):
        for name in ("Motion.Withdraw", "Withdraw.Click", "Layout.DeploySequence.1",
                     "Board.ReleaseTarget", "Equip.DropTracked", "HandSale.Click"):
            for phase in range(3):
                with self.subTest(name=name, phase=phase):
                    events = sequence()
                    stray = node(name, 50, 193, 194, task=TASK + 1)[phase]
                    events.insert(3 * ORDER.index("End.Layout") + 1, stray)
                    self.assertIs(check(events), False)

    def test_corrupt_or_truncated_native_record_never_counts_as_quiet(self):
        lines = [encode(e) for e in sequence()]
        bad = encode(node("Motion.Withdraw", 90, 245, 246)[1]).replace(b'"Custom"', b'?')
        insertion = 3 * ORDER.index("End.Tokens")
        self.assertIs(audit._retained_native(iter(lines[:insertion] + [bad] + lines[insertion:]),
                                             PID, ZONE, PREVIOUS, CLICK, REPORTED), False)
        lines[insertion] = lines[insertion][:-7] + b"\n"
        self.assertIs(audit._retained_native(iter(lines), PID, ZONE, PREVIOUS, CLICK, REPORTED), False)


if __name__ == "__main__":
    unittest.main()
