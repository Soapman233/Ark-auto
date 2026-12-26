"""Synthetic local logs through the source audit and assess. Never call collect()."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tests")]
with patch.dict(os.environ, ARK_DESKTOP_REPLAY_ROOT=str(ROOT)):
    import ark_joint_progress as progress
    import test_desktop_joint_audit as fixture
    import test_desktop_sequence57 as sequence


VERSION = "v0.5.7"  # Native task evidence format emitted by sequence.sample.
BUILD = "offline-fixture"
NAMES = [f"20261226-0{i}0000-00000{i}" for i in (1, 2, 3)]
WORKER_FIELDS = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")


def populate(root, device, hidden=None):
    for i, name in enumerate(NAMES):
        # Session timestamps must remain distinct and non-overlapping. Keep
        # the middle game's confirmation and split native log in every case.
        session = fixture.Session(root, name, offset=i*3600, device=device, scan=False,
                                  rounds=15 if hidden else 14,
                                  outcome="interrupted" if hidden and i == 1 else "completed")
        if hidden and i != 2:
            # Both possible hidden-loss settlement labels, followed by one win.
            session.life_zero()
            session.status["passedRounds"] = session.rows[-1]["result"]["passedRounds"] = 14
        with patch.object(sequence.f, "Session", return_value=session):
            sequence.sample(root, device, "confirmed" if i == 1 else "direct")
        # Match Live.log's stdout projection. Decisions retain the complete state.
        (session.path/"worker.log").write_text("".join(
            json.dumps({k: row[k] for k in WORKER_FIELDS if k in row})+"\n"
            for row in session.rows), encoding="utf8")


class JointReview(unittest.TestCase):
    def review(self, root):
        # Both production entry points run unchanged, reading only this test's files.
        self.assertEqual(Path(sequence.audit.__file__).resolve().parent, ROOT/"tools")
        self.assertIs(progress.audit_sessions, sequence.audit.audit_sessions)
        result = progress.assess(root, VERSION, BUILD)
        self.assertEqual(result["attempts"], 3)
        return result

    def test_three_games_and_worker_only_manual_roster(self):
        for device in ("pc", "adb"):
            with self.subTest(device=device), TemporaryDirectory() as tmp:
                root = Path(tmp)
                populate(root, device)
                clean = self.review(root)
                self.assertEqual((clean["current"], clean["longest"], clean["verifiedWins"]), (3, 3, 3))
                self.assertEqual(clean["lastSessions"], NAMES)
                self.assertTrue(clean["reviewCandidate"])
                self.assertEqual(clean["failures"] + clean["unreadable"], [])
                with (root/NAMES[1]/"worker.log").open("a", encoding="utf8") as stream:
                    stream.write('{"decision":"operator observed roster"}\n')
                failed = self.review(root)
                self.assertEqual((failed["current"], failed["longest"], failed["verifiedWins"]), (1, 1, 2))
                self.assertEqual(failed["lastSessions"], NAMES[2:])
                self.assertFalse(failed["reviewCandidate"])
                self.assertEqual(failed["unreadable"], [])
                self.assertEqual([f["session"] for f in failed["failures"]], NAMES[1:2])
                self.assertIn("operatorAssisted", failed["failures"][0]["flags"])

    def test_bad_request_breaks_the_longest_sequence(self):
        for device in ("pc", "adb"):
            with self.subTest(device=device), TemporaryDirectory() as tmp:
                root = Path(tmp)
                populate(root, device)
                path = root/NAMES[1]/"request.json"
                valid = json.loads(path.read_bytes())
                for body in (json.dumps(dict(valid, session=["x"])), json.dumps(dict(valid, session=[])), "{"):
                    with self.subTest(request=body):
                        path.write_text(body, encoding="utf8")
                        report = self.review(root)
                        self.assertEqual(report["unreadable"], NAMES[1:2])
                        self.assertEqual(report["failures"], [])
                        self.assertEqual((report["longest"], report["verifiedWins"]), (1, 2))
                        self.assertEqual((report["current"], report["lastSessions"]), (0, []))
                        self.assertFalse(report["reviewCandidate"])

    def test_hidden_losses_keep_main_round_wins(self):
        for device in ("pc", "adb"):
            with self.subTest(device=device), TemporaryDirectory() as tmp:
                root = Path(tmp)
                populate(root, device, hidden=True)
                result = self.review(root)
                self.assertEqual(result["failures"] + result["unreadable"], [])
                self.assertEqual(result["current"], 3)
                self.assertTrue(result["reviewCandidate"])
                self.assertEqual((result["verifiedWins"], result["hiddenAttempts"], result["hiddenWins"]),
                                 (3, 3, 1))


if __name__ == "__main__":
    unittest.main()
