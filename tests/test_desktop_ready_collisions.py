"""Public synthetic Maa lifecycle records. No device or archived session required."""
from datetime import datetime
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP / "tools"), str(ROOT / "tests")]
import desktop_alpha as models
import desktop_joint_audit as audit
import test_desktop_joint_audit as fixture
import test_desktop_sequence57 as sequence


def lines(name="Scene.Navigate", *, pid=42, seconds=30.8, task=1, action=201, node=202, reco=203):
    """A single valid, independent node with selectable typed IDs."""
    stamp = datetime.fromtimestamp(fixture.START + seconds, fixture.ZONE).isoformat(" ", timespec="milliseconds")
    prefix = f"[{stamp}][INF][Px{pid}][Tx11]"
    start = dict(name=name, action_id=action, task_id=task, parent=dict(kind="node", id=node), reco_id=reco)
    run = dict(name=name, action_id=action, action="DoNothing", success=True)
    done = dict(name=name, action_id=action, node_id=node, reco_id=reco, completed=True)
    messages = ("[msg=Node.Action.Starting] [details=" + json.dumps(start) + "]",
                "[MaaNS::TaskNS::TaskBase::run_action] action [i=0] [data.repeat=1] [result="
                + json.dumps(run) + "]",
                "PipelineTask node done [result=" + json.dumps(done) + f"] [task_id_={task}]")
    return [(prefix + msg + "\n").encode() for msg in messages]


def make_session(root, device):
    # Reuse the native 14-round test, including its distinct IDs per round.
    s = fixture.Session(root, device=device, scan=False)
    with patch.object(fixture, "Session", return_value=s):
        sequence.sample(root, device, "direct")
    model = models.DEFAULT
    s.req.pop("commander")
    s.req.update(clientVersion="v0.7.6", token="127.0.0.1:16384", style="leithanien",
                 ownerPid=1234, ownerCreatedUtcFileTime=134270000000000001, buildId="A"*16,
                 allowPivot=False, preferReward=False, boardEvidence=False,
                 alphaModel=model, alphaModelSha256=models.HASHES[model])
    s.status.update(clientVersion=s.req["clientVersion"], buildId=s.req["buildId"], modeId=fixture.MULTI,
                    supplyPicks=0, supplyHandoffs=0, minReadyMarginSec=2.5, waitingBriefing=False,
                    style=s.req["style"], requestedStyle=s.req["style"], styleFallbackReason=None,
                    alphaModel=model, alphaModelSha256=models.HASHES[model],
                    alphaModelLoaded=True, model=models.label(model))
    s.rows[0]["action"].update(incompleteBonds=[], styleSelection=dict(
        requested=s.req["style"], chosen=s.req["style"], reason=None))
    s.rows[0]["screen"] = "briefing"
    for index, row in enumerate(s.rows):
        if row["decision"] == "starting battle":
            row["readyTiming"]["verifiedAt"] = row["t"]
        if "commandId" in row:
            row["commandId"] = f"00000000000040008000{index:012x}"
    s.status["styleStats"] = fixture.synthetic_style_rows(s.rows)
    s.rows[3]["readyTiming"].update(initialBeforeSec=38, beforeSec=4.5)
    s.rows[4]["result"]["ready"]["readyProof"]["hudSeconds"] = [5, 4]
    for row in s.rows[5:]:
        if row["decision"] == "prep":
            row["result"]["readyProof"]["clickBudgetMs"] = 18700
    # Derive the final dispatch identities from the clean split trace before
    # injecting any competing lifecycle. Direct Ready has one input per task.
    folder = s.base / "maa"
    raw = gzip.decompress((folder / "maafw.bak.1.log.gz").read_bytes()) + (folder / "maafw.log").read_bytes()
    starts = [json.loads(line.split(b"[details=", 1)[1].rstrip()[:-1]) for line in raw.splitlines()
              if b"Node.Action.Starting" in line and b"Battle.ClickReady" in line]
    for node, row in zip(starts, (r for r in s.rows[4:] if r["decision"] == "prep"), strict=True):
        assert node["task_id"] == row["round"]
        result = row["result"]
        proof = result.get("ready", result)["readyProof"]
        proof["inputChecks"] = [dict(taskId=node["task_id"], actionId=node["action_id"],
                                     recognitionId=node["reco_id"], waitMs=0, remainingMs=proof["clickBudgetMs"])]
    for key, data in (("request", s.req), ("status", s.status)):
        (s.path / (key + ".json")).write_text(json.dumps(data), encoding="utf8")
    (s.base / "game00/decisions.jsonl").write_text(
        "".join(json.dumps(row)+"\n" for row in s.rows), encoding="utf8")
    fields = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")
    (s.path / "worker.log").write_text("".join(
        json.dumps({k: row[k] for k in fields if k in row})+"\n" for row in s.rows), encoding="utf8")
    return s


class ReadyCollisionTests(unittest.TestCase):
    def exercise(self, device, cases):
        with TemporaryDirectory() as root, patch.object(fixture, "MULTI", "mode_multi_funny"), \
                patch.object(audit, "_briefing_pool", fixture.synthetic_briefing_pool):
            s = make_session(root, device)
            prev = s.base / "maa/maafw.bak.1.log.gz"
            current = s.base / "maa/maafw.log"
            raw = (gzip.decompress(prev.read_bytes()) + current.read_bytes()).splitlines(keepends=True)
            split = next(i+1 for i, line in enumerate(raw)
                         if b"Node.Action.Starting" in line and b"Battle.ClickReady" in line)
            click = json.loads(raw[split-1].split(b"[details=", 1)[1].rstrip()[:-1])
            self.assertEqual((click["action_id"], click["parent"]["id"], click["reco_id"]), (3, 2, 2))
            for label, allowed, prefix, suffix in cases:
                with self.subTest(device=device, case=label):
                    prev.write_bytes(gzip.compress(b"".join(raw[:1] + prefix + raw[1:split]), mtime=0))
                    current.write_bytes(b"".join(raw[split:] + suffix))
                    result = audit.audit_session(s.path)
                    # Only MuMu can originate a standard briefing. The same
                    # native checks still apply to PC receipts in isolation.
                    self.assertEqual(result["accepted"], allowed and device == "adb", result["flags"])
                    if device == "pc":
                        self.assertIn("openingStyle", result["flags"])
                    self.assertEqual(result["readyReceipts"], 14 if allowed else 13)
                    self.assertEqual(result["acceptedRounds"], 14 if allowed else 13)
                    self.assertEqual(result["rounds"][0]["readyReceipt"], allowed)
                    if not allowed:
                        self.assertIn("readySequence", result["flags"])
                        self.assertIn("readySequence", result["rounds"][0]["flags"])
                        self.assertIsNone(result["rounds"][0]["readyTask"])

    def test_rotated_navigation_collisions(self):
        for device in ("adb", "pc"):
            self.exercise(device, [
                ("same_task", True, lines(), []),
                ("action", False, lines(action=3), []),
                ("node", False, lines(node=2), []),
                ("recognition", False, lines(reco=2), []),
                ("foreign_pid", True, lines(pid=43, action=3, node=2, reco=2), []),
                ("outside_session", True, lines(seconds=-1, action=3, node=2, reco=2), []),
                ("different_task_later", False, [], lines("Observe.Scene", task=91, node=2, seconds=40)),
            ])

    def test_single_witness_and_nested_return(self):
        outer = lines("Live.Snapshot", task=55, action=199, node=200, reco=201)
        inner = lines("Observe.Scene", task=56)
        alias = [line.replace(b'"reco_id"', b'"recognition_id"') for line in lines(reco=2)]
        self.exercise("adb", [
            ("nested", True, outer[:1] + inner + outer[1:], []),
            # 43 is the last Ready action number, not a node or recognition ID.
            ("separate_namespaces", True, lines(node=43, reco=43), []),
            ("other_task_same_number", True, lines(task=3), []),
            ("ready_once", False, lines(action=2), []),
            ("ready_submitted", False, lines(action=4), []),
            ("start_action", False, lines(action=3)[:1], []),
            ("run_action", False, lines(action=3)[1:2], []),
            ("done_action", False, lines(action=3)[2:], []),
            ("start_parent", False, lines(node=2)[:1], []),
            ("done_node", False, lines(node=2)[2:], []),
            ("start_reco", False, lines(reco=2)[:1], []),
            ("done_reco", False, lines(reco=2)[2:], []),
            ("recognition_alias", False, alias, []),
        ])


if __name__ == "__main__":
    unittest.main()
