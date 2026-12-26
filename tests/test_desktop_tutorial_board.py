"""Review historical deployment evidence only. Run --frames to use bundled OCR and ONNX."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import json
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(BUNDLE / "tools"), str(ROOT / "tools")]
import desktop_tutorial as tutorial
import desktop_tutorial_board as board


def before(n, source=9, cell=(10, 4), name="拜松", slope=.475):
    obs = tutorial.Observation(str(n), "trainingHud", "preparation", "deploy", 1)
    return obs, dict(frame=obs.digest, round=1, sourceSlot=source, candidate=cell,
                     remaining=8, slope=slope, handIdentity=dict(top=name, reliable=False))


def after(n, rnd=1, cell=(10, 4)):
    obs = tutorial.Observation(str(n), "trainingHud", "training", None, rnd)
    return obs, dict(frame=obs.digest, round=rnd, occupiedCell=cell, remaining=7,
                     boardIdentity=dict(top="陨星", reliable=False), validatedStage=False)


class BoundaryTests(unittest.TestCase):
    def test_motion_cannot_authorize_receipt(self):
        r = board.Review()
        for n in (1, 2):
            self.assertEqual(r.step(*before(n)), "geometry_only")
        self.assertEqual(r.step(*after(3)), "occupancy_only")
        self.assertEqual(r.step(*after(3)), "duplicate")
        self.assertEqual(r.step(*after(4, rnd=2)), "round_boundary")
        self.assertEqual(r.step(*after(5)), "closed")
        summary = r.summary()
        self.assertFalse(summary["receipt"])
        self.assertEqual(summary["sameRoundAfter"], 1)
        for reason in ("reused_frame", "weak_hand_identity", "weak_board_identity",
                       "insufficient_same_round_after", "round_changed"):
            self.assertIn(reason, summary["reasons"])

    def test_conflicting_identity_motion_slot_and_frame(self):
        for obs, data in (before(2, name="陨星"), before(2, source=3), before(2, slope=.51),
                          before(2, cell=(10, 3)), (before(2)[0], before(3)[1])):
            r = board.Review()
            r.step(*before(1))
            self.assertIn(r.step(obs, data), ("different_frame", "source_changed", "conflicting_geometry"))
            self.assertEqual(r.step(*before(4)), "closed")
            self.assertIsNone(r.summary()["candidate"])

    def test_missing_or_duplicate_direction(self):
        r = board.Review()
        r.step(*before(1))
        self.assertEqual(r.step(*before(1)), "duplicate")
        self.assertEqual(r.step(*after(2)), "unmatched_change")
        self.assertIsNone(r.summary()["candidate"])

    def test_missing_or_conflicting_occupancy(self):
        for obs, data in (after(3, cell=(10, 3)), (after(3)[0], None)):
            r = board.Review()
            r.step(*before(1))
            r.step(*before(2))
            self.assertIn(r.step(obs, data), ("unmatched_change", "manual_boundary"))
            self.assertEqual(r.summary()["sameRoundAfter"], 0)

    def test_non_training_or_reused_capture(self):
        for kind in ("exitPrompt", "black", "interrupted", "unresolved", "joint"):
            r = board.Review()
            obs, data = before(1)
            self.assertEqual(r.step(replace(obs, kind=kind), data), "stopped")
            self.assertEqual(r.step(obs, data), "closed")


def run_frames():
    import desktop_training_replay as archive
    os.environ["PATH"] = str(archive.KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(archive.KIT))
    os.chdir(archive.KIT)
    reader = board.Reader(archive.KIT)

    def inspect(image, ocr):
        obs = tutorial.observe(image, ocr)
        evidence = reader.inspect(obs, image, ocr)
        if evidence:
            assert reader.inspect(replace(obs, digest="wrong_frame"), image, ocr) is None
        return {"obs": obs, "board": evidence}

    with patch.object(archive, "inspect", inspect), patch.object(archive, "for_client", return_value=None):
        rows = archive.replay()
    assert len(rows) == 113
    controls = [r for r in rows if r["frame"].startswith("joint034-")]
    assert len(controls) == 59 and not any(r["board"] for r in controls)
    frames = {r["frame"].removeprefix("training034-"): r for r in rows
              if r["frame"].startswith("training034-")}
    assert {k for k, r in frames.items() if r["board"]} == {"f40", "f41", "f42", "drag", "r1b", "f44"}

    # Replay the same explicit historical resumption as v0.3.9. No slot can
    # be associated with a proposed purchase before its two screen changes.
    session = tutorial.Replay()
    audit = board.Review()
    timeline = {}
    for key in ["first", *["f" + str(i) for i in range(1, 43)], "drag", "f43", "r1b", "f44", "f45"]:
        if key == "f19":
            assert session.paused == "stalled"
            session.resume()
        row = frames[key]
        obs, evidence = row["obs"], row["board"]
        event = session.step(obs)
        if session.index != len(tutorial.STEPS):
            continue
        if key == "f40":
            assert event["transition"] == "purchase_bison"
        else:
            assert "intent" not in event
        status = audit.step(obs, evidence)
        timeline[key] = dict(status=status, round=obs.rnd, evidence={k:v for k,v in (evidence or {}).items()
                                                                    if k != "frame"})
    assert [e["status"] for e in timeline.values()][:5] == [
        "geometry_only", "marker_only", "geometry_only", "occupancy_only", "manual_boundary"]
    assert timeline["r1b"]["evidence"]["hint"] == "refresh" and timeline["f44"]["evidence"]["hint"] == "upgrade"
    summary = audit.summary()
    assert summary["sourceSlot"] == 9 and summary["candidate"] == (10, 4)
    assert summary["directionFrames"] == 2 and summary["sameRoundAfter"] == 1 and not summary["receipt"]
    assert "weak_hand_identity" in summary["reasons"] and "weak_board_identity" in summary["reasons"]
    assert session.terminal == "exitPrompt"
    # Even if the battle frame is absent from a replay, R2 cannot serve as a
    # second R1 observation. A repeated drag screenshot cannot do that either.
    interrupted = board.Review()
    for key in ("f40", "f41", "f42", "drag", "drag", "r1b"):
        row = frames[key]
        status = interrupted.step(row["obs"], row["board"])
    assert status == "round_boundary" and interrupted.summary()["sameRoundAfter"] == 1
    report = dict(live=False, deviceInputs=0, deploymentIntents=0, frames=len(rows),
                  negativeControls=len(controls), falseControlHits=0, threshold=reader.threshold,
                  stage=board.STAGE, calibratedMeleeCells=len(reader.cells),
                  evidence=summary, duplicateAndRoundChange=interrupted.summary(), timeline=timeline)
    out = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment040"))/"tutorial"
    out.mkdir(parents=True, exist_ok=True)
    (out / "board.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        run_frames()
    else:
        unittest.main()
