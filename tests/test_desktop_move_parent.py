"""Synthetic movement logs. No game files, controller or network required."""
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
import desktop_move_audit as move


MOVES = [move._Move("bench", [730, 439], None, None, False),
         move._Move("deploy", [730, 610], [800, 420], "RIGHT", False)]
EPOCH = 1_800_000_000


def logs(change=None, *, phases=("Starting", "Succeeded", "done"), foreign=False):
    """The callback ID is allocated before its children and logged after them."""
    lines = []

    def emit(aid, name, kind, task, parent=None, owner=0, *, phase=None, box=None, **detail):
        body = dict(action_id=aid, name=name, task_id=task, parent_task_id=owner,
                    task_parent=None if parent is None else dict(kind="action", id=parent))
        for part in (("Starting",) if phase == "open" else
                     ("run", "Succeeded", "done") if phase == "close" else
                     ("Starting", "run", "Succeeded", "done")):
            if part != "run" and part not in phases:
                continue
            now = datetime.fromtimestamp(EPOCH + len(lines) / 1000, timezone.utc)
            prefix = f"[{now.isoformat(' ', timespec='milliseconds')[:23]}][INF][Px17]"
            if part == "run":
                result = dict(name=name, action_id=aid, action=kind, success=True, detail=detail, box=box)
                suffix = "[TaskBase::run_action] [i=0] [data.repeat=1] [result=" + json.dumps(result) + "]"
            else:
                notice = dict(body)
                if change:
                    change(part, notice)
                if part == "done":
                    done = dict(name=name, action_id=aid, completed=True)
                    suffix = " PipelineTask node done [result=" + json.dumps(done) + "] [task_id_=" + str(notice["task_id"]) + "]"
                else:
                    suffix = f" [msg=Node.Action.{part}] [details=" + json.dumps(notice) + "]"
                    if foreign and name == "Board.ReleaseTarget":
                        bad = dict(notice, task_parent=dict(kind="action", id=2), memo="[Px17]")
                        lines.append(prefix.replace("[Px17]", "[Px18]") +
                                     f" [msg=Node.Action.{part}] [details=" + json.dumps(bad) + "]")
            lines.append(prefix + suffix)

    emit(1, "End.Layout", "Custom", 90, phase="open")
    for i, first in enumerate((2, 10)):
        sequence = f"Layout.DeploySequence.123.{i}"
        emit(first, sequence, "Custom", 91, phase="open")
        emit(first+1, "Motion.Send", "DoNothing", 92+i, 1, 90)
        motion = "Motion.Withdraw" if not i else "Motion.Deploy"
        emit(first+2, motion, "Custom", 92+i, 1, 90, phase="open")
        if not i:
            emit(5, "Withdraw.Board", "DoNothing", 94, 2, 91)
            emit(6, "Withdraw.Pick", "Click", 94, 2, 91, point=[730, 439])
            emit(7, "Withdraw.Click", "Click", 94, 2, 91, point=[510, 400], box=[500, 390, 43, 56])
        else:
            emit(13, "Board.Deploy", "DoNothing", 95, 10, 91)
            emit(14, "Board.Begin", "DoNothing", 95, 10, 91)
            emit(15, "Board.PickHand", "TouchDown", 95, 10, 91, point=[730, 610])
            emit(16, "Board.LiftHand", "TouchMove", 95, 10, 91, point=[730, 530])
            emit(17, "Board.MoveToTile", "TouchMove", 95, 10, 91, point=[800, 420])
            emit(18, "Board.ReleaseTarget", "TouchUp", 95, 10, 91, point=[0, 0])
            emit(19, "Board.ChooseFacing", "Swipe", 95, 10, 91, box=[800, 420, 1, 1],
                 begin=[800, 420], end=[[982, 420]])
        emit(first+2, motion, "Custom", 92+i, 1, 90, phase="close")
        emit(first, sequence, "Custom", 91, phase="close")
    emit(1, "End.Layout", "Custom", 90, phase="close")
    emit(20, "Battle.ClickReady", "Click", 96)
    return lines


def verify(lines):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        split = next(i for i, s in enumerate(lines) if "Board.ReleaseTarget" in s and "::run_action]" in s)
        with gzip.open(root / "maafw.bak.1.log.gz", "wt", encoding="utf8") as out:
            out.write("\n".join(lines[:split]) + "\n")
        (root / "maafw.log").write_text("\n".join(lines[split:]) + "\n", encoding="utf8")
        events = move._native(root, 17, timezone.utc, require_repeat=True)
        move._delivery(events, set(), True)
        move._trace(events, MOVES, False, "adb", EPOCH + 1)


def deployment(*, before=17.9, after=16, checked=17.61):
    mode, stage = "mode_multi_funny", "stage"
    card = dict(id="card", uid=2, kind="chess")
    target = dict(area="board", row=2, col=3)
    own = dict(hand=[card], board=[], deployCount=0, deployCap=8,
               deployTiles=["2,3"], deployField="normal")
    proof = dict(round=1, observedRound=1, afterRound=1, modeId=mode, beforeModeId=mode,
                 afterModeId=mode, stage=stage, sourceIndex=0, id=card["id"], uid=card["uid"],
                 targetId=card["id"], row=2, col=3, dir="RIGHT", count=0, cap=8, guarded=True,
                 gesture=True, observedAfterCount=1, sourceCheck="native", beforeHudSec=18,
                 beforeSec=before, afterHudSec=after, preflightMs=100, postflightMs=100)
    row = dict(t=EPOCH+18.8, decision="prep", round=1, reserveSec=8, moveProof=proof,
               state=dict(self=own, config=dict(modeId=mode), match=dict(round=1, stageId=stage)),
               command=dict(name="move", uid=2, to=target, dir="RIGHT"),
               alphaArk=dict(ok=True, action=dict(kind="field", uid=2, to=target)),
               result=dict(round=1, name="test", stageId=stage, row=2, col=3, submitted=True,
                           handSlot=0, facing="RIGHT", facingSwipes=1))
    events = []
    def add(at, name, action, **details):
        event = dict(name=name, action=action, success=True, action_id=len(events)+1, detail=details)
        events.append((EPOCH+at, event))
    add(16, "Motion.Send", "DoNothing")
    add(16.1, "Board.Deploy", "DoNothing")
    add(16.3, "Board.Begin", "DoNothing")
    add(16.61, "Board.PickHand", "TouchDown", point=[730, 610])
    add(16.8, "Board.LiftHand", "TouchMove", point=[730, 530])
    add(17, "Board.MoveToTile", "TouchMove", point=[800, 420])
    add(17.15, "Board.ReleaseTarget", "TouchUp")
    add(17.3, "Board.ChooseFacing", "Swipe", begin=[800, 420], end=[[982, 420]])
    events[-1][1]["box"] = [800, 420, 1, 1]
    add(checked, "Board.DesktopAfter", "DoNothing")
    add(18.72, "Motion.Deploy", "Custom")
    add(18.8, "Prep.Move", "Custom")
    return row, events


def audit_window(row, events, **kwargs):
    rows = [dict(t=EPOCH, decision="prep start", round=1), row]
    with (patch.object(move, "_native", return_value=events),
          patch.object(move, "_slots", return_value=[[730, 610]]),
          patch.object(move, "_names", return_value={("chess", "card"): "test"}),
          patch.object(move, "_points", return_value={"drag": {(2, 3): [800, 420]}})):
        return move.move_audit(rows, ".", 17, timezone.utc, "adb", **kwargs)


class MoveParent(unittest.TestCase):
    def test_deployment_review_uses_the_earliest_visible_post_gesture_countdown(self):
        for first, cap in ((16,33.91),(17,34.51)):
            row, events = deployment(checked=18.61)
            row["moveProof"]["postflightReview"] = dict(firstHudSec=first, gapMs=600, reason="source_unresolved")
            caps = {}
            self.assertEqual(audit_window(row, events, require_source=True, deadline_caps=caps), ({}, {1: 1}))
            self.assertAlmostEqual(caps[1], EPOCH+cap, places=5)

    def test_deployment_review_cannot_hide_an_impossible_gap_or_rewound_hud(self):
        for options in [dict(gapMs=0),dict(gapMs=220),dict(gapMs=2100),dict(gapMs=float("nan")),
                        dict(firstHudSec=15),dict(firstHudSec=19),dict(firstHudSec=True),
                        dict(reason="confirmed"),dict(unknown=True)]:
            row, events = deployment()
            review = dict(firstHudSec=16,gapMs=120,reason="target_unresolved")
            row["moveProof"]["postflightReview"] = {**review, **options}
            caps = {}
            errors, counts = audit_window(row, events, require_source=True, deadline_caps=caps)
            with self.subTest(options=options):
                self.assertTrue(errors)
                self.assertFalse(counts)
                self.assertFalse(caps)

    def test_native_caps_use_callback_upper_bounds_and_keep_the_earliest_round_limit(self):
        caps = {2: EPOCH+90}
        for options, limit in ((dict(checked=18.61), 34.51), (dict(before=17.5), 33.51),
                               (dict(after=18), 33.51), (dict(before=16.5), 33.11)):
            row, events = deployment(**options)
            self.assertEqual(audit_window(row, events, require_source=True, deadline_caps=caps), ({}, {1: 1}))
            self.assertAlmostEqual(caps[1], EPOCH+limit, places=5)
            self.assertEqual(caps[2], EPOCH+90)

    def test_invalid_or_partial_evidence_cannot_update_a_cap(self):
        for issue in ("wrongRound", "missingAfter", "overlongCallback", "failedOuter", "extraInput"):
            row, events = deployment()
            if issue == "wrongRound":
                row["moveProof"]["afterRound"] = 2
            elif issue == "missingAfter":
                events.pop(-3)
            elif issue == "overlongCallback":
                row["moveProof"]["postflightMs"] = 315
            elif issue == "failedOuter":
                events[-1][1]["success"] = False
            else:
                events.append((row["t"], dict(name="Board.CancelDrag", action_id=20, action="TouchUp", success=True)))
            caps = {2: EPOCH+90}
            errors, counts = audit_window(row, events, require_source=True, deadline_caps=caps)
            with self.subTest(issue=issue):
                self.assertTrue(errors)
                self.assertFalse(counts)
                self.assertEqual(caps, {2: EPOCH+90})

    def test_source_requirement_and_legacy_without_postcheck(self):
        caps = {}
        row, events = deployment()
        for kwargs in ({}, dict(deadline_caps=caps), dict(require_source=True, deadline_caps=None),
                       dict(require_source=True, deadline_caps=False)):
            self.assertEqual(audit_window(row, events, **kwargs), ({}, {1: 1}))
        del row["moveProof"]
        events.pop(-3)
        self.assertEqual(audit_window(row, events, require_proof=False, deadline_caps=caps), ({}, {1: 1}))
        self.assertFalse(caps)

    def test_passive_deployment_fallback_never_creates_a_deadline(self):
        names = ["Board.Deploy", "Scene.Navigate", "Scene.BoardAccess", "Board.Begin", ""]
        row = dict(decision="prep recovery", round=1, t=EPOCH+8,
                   result=dict(reason="deployment_not_sent", moveProof=dict(noInput=dict(nodes=names))))
        actions = [(n, "DoNothing", True) for n in ["Motion.Send", *names[:-1]]]
        actions.extend([("Motion.Deploy", "Custom", False), ("Prep.Move", "Custom", False),
                        ("Battle.ClickReady", "Click", True)])
        events = [(EPOCH+i, dict(name=n, action=a, success=s, action_id=i))
                  for i, (n, a, s) in enumerate(actions, 1)]
        caps = {}
        with patch("desktop_joint_audit._deployment_fallback", return_value=True):
            self.assertEqual(audit_window(row, events, require_source=True, deadline_caps=caps), ({}, {}))
        self.assertFalse(caps)

    def test_rotation_nested_tasks_and_same_id_in_foreign_process(self):
        verify(logs())
        verify(logs(foreign=True))

    def test_unrelated_notices_do_not_supply_a_parent(self):
        unrelated = ('[2027-01-15 08:00:00.000][INF][Px17] [msg=Node.Action.Starting] '
                     '[details={"name":"Shop.Refresh","action_id":18,"task_parent":null}]')
        verify([unrelated] + logs())

    def test_legacy_omissions_do_not_create_a_conflict(self):
        for phases in ((), ("done",), ("Starting",), ("Succeeded",), ("Starting", "done")):
            with self.subTest(phases=phases):
                verify(logs(phases=phases))

    def test_release_and_entire_new_task_cannot_belong_to_withdrawn_step(self):
        for prefix in ("Board.ReleaseTarget", "Board.", "Withdraw."):
            def change(part, d):
                if d["name"].startswith(prefix):
                    d["task_parent"] = dict(kind="action", id=10 if prefix == "Withdraw." else 2)
            for phases in (("Starting",), ("Succeeded",), ("Starting", "Succeeded", "done")):
                with self.subTest(prefix=prefix, phases=phases), self.assertRaises(ValueError):
                    verify(logs(change, phases=phases))

    def test_identity_conflicts_across_rotation(self):
        for phase, values in (("Starting", dict(parent_task_id=999)),
                              ("Succeeded", dict(task_parent=dict(kind="node", id=10))),
                              ("Succeeded", dict(task_parent=None)),
                              ("Starting", dict(task_parent=dict(kind="action", id=True))),
                              ("done", dict(task_id=94))):
            def change(part, d):
                if part == phase and d["name"] == "Board.ReleaseTarget":
                    d.update(values)
            with self.subTest(phase=phase, values=values), self.assertRaises(ValueError):
                verify(logs(change))

    def test_relabelled_tasks_and_outer_dispatch(self):
        for prefix, values in (("Board.", dict(task_id=94)), ("Board.", dict(parent_task_id=90)),
                               ("Layout.DeploySequence.123.1", dict(task_id=99)),
                               ("Motion.Deploy", dict(task_id=95)),
                               ("Motion.Withdraw", dict(task_id=99)),
                               ("Motion.", dict(task_parent=dict(kind="action", id=10))),
                               ("Motion.", dict(parent_task_id=91)),
                               ("Motion.Withdraw", dict(task_parent=dict(kind="action", id=2)))):
            def change(part, d):
                if d["name"].startswith(prefix):
                    d.update(values)
            with self.subTest(prefix=prefix, values=values), self.assertRaises(ValueError):
                verify(logs(change))


if __name__ == "__main__":
    unittest.main()
