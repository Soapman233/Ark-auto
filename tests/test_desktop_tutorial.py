"""--frames replays archived MuMu captures with the native offline OCR engine."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import json
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_tutorial as tutorial


def sample(seq, **changes):
    return replace(tutorial.Observation(str(seq), "trainingGuide", "briefing",
                                       "briefing", None, cue="briefing_ready"), **changes)


class TutorialTests(unittest.TestCase):
    def test_two_distinct_frames_and_receipt(self):
        replay = tutorial.Replay()
        for obs in (sample(1), sample(1), sample(2), sample(3, cue=None), sample(4)):
            self.assertNotIn("intent", replay.step(obs))
        self.assertEqual(replay.step(sample(5))["before"], ["4", "5"])
        replay.step(sample(6, phase="selection", change="strategy_screen"))
        replay.step(sample(6, phase="selection", change="strategy_screen"))
        self.assertEqual(replay.index, 0)
        replay.step(sample(7, phase="selection", change="strategy_screen"))
        self.assertEqual(replay.step(sample(8, phase="selection", change="strategy_screen"))["after"], ["7", "8"])
        self.assertEqual(replay.index, 1)

    def test_stall_cannot_repeat_or_cancel_a_pending_intent(self):
        replay = tutorial.Replay()
        events = [replay.step(sample(i)) for i in range(10)]
        self.assertEqual(sum("intent" in e for e in events), 1)
        self.assertEqual(events[-1]["status"], "stalled")
        replay.resume()
        self.assertEqual(replay.step(sample(11))["status"], "waiting_transition")
        self.assertEqual(replay.pending, "briefing_ready")

    def test_terminal_beats_pause_or_resume(self):
        for kind in ("exitPrompt", "joint", "trainingMenu", "interrupted"):
            replay = tutorial.Replay()
            replay.step(sample(0))
            replay.pause()
            self.assertNotIn("intent", replay.step(sample(1)))
            self.assertEqual(replay.step(sample(2, kind=kind))["status"], kind)
            replay.resume()
            self.assertEqual(replay.step(sample(3))["status"], kind)

    def test_pause_unknown_and_step_order(self):
        replay = tutorial.Replay()
        replay.step(sample(1))
        self.assertEqual(replay.step(sample(2, kind="black"))["status"], "unverified")
        replay.resume()
        self.assertNotIn("intent", replay.step(sample(3)))
        for i in range(4, 9):
            self.assertNotIn("intent", replay.step(sample(i, phase="squad", cue="squad_ready")))

    def test_confirmation_requires_same_card_in_both_phases(self):
        import numpy as np
        original = np.arange(16, dtype=float).reshape((4, 4))
        replay = tutorial.Replay()
        replay.index = 4
        def shop(i, crop, cue):
            return sample(i, phase="preparation", guide="shop", rnd=1, portrait=crop,
                          cue=cue, change="purchase_preview" if cue == "purchase_bison" else "initial_shop")
        replay.step(shop(1, original, "preview_bison"))
        replay.step(shop(2, original, "preview_bison"))
        for i in (3, 4):
            replay.step(shop(i, -original, "purchase_bison"))
        self.assertEqual(replay.index, 4)
        replay.step(shop(5, original * .8, "purchase_bison"))
        replay.step(shop(6, original, "purchase_bison"))
        self.assertEqual(replay.index, 5)
        self.assertNotIn("intent", replay.step(shop(7, -original, "purchase_bison")))
        self.assertNotIn("intent", replay.step(shop(8, original, "purchase_bison")))
        self.assertEqual(replay.step(shop(9, original, "purchase_bison"))["intent"], "purchase_bison")

    def test_all_four_edges_required(self):
        import numpy as np
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        l, t, r, b = tutorial.SHOP
        image[[t, b], l:r] = 255
        image[t:b, l] = 255
        self.assertFalse(tutorial._outlined(image, tutorial.SHOP))
        image[t:b, r] = 255
        self.assertTrue(tutorial._outlined(image, tutorial.SHOP))


def run_frames():
    sys.path.append(str(ROOT / "tools"))
    import desktop_training_replay as archive
    os.environ["PATH"] = str(archive.KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(archive.KIT))
    os.chdir(archive.KIT)
    def inspect(image, ocr):
        return {"observation": tutorial.observe(image, ocr)}
    with patch.object(archive, "inspect", inspect), patch.object(archive, "for_client", return_value=None):
        rows = archive.replay()
    assert len(rows) == 113
    frames = {r["frame"]: r["observation"] for r in rows}
    controls = [o for key, o in frames.items() if key.startswith("joint034-")]
    assert len(controls) == 59 and not any(o.cue or o.change for o in controls)
    training = {key.removeprefix("training034-"): obs
                for key, obs in frames.items() if key.startswith("training034-")}
    assert all(not training[key].cue for key in ("select", "confirm", "start", "first", "f20",
                                                "f21", "f36", "f41", "drag", "r1b", "f45", "status"))
    assert training["f45"].kind == "exitPrompt" and training["status"].kind == "interrupted"
    keys = ["first", *["f" + str(i) for i in range(1, 43)], "drag", "f43", "r1b", "f44", "f45"]
    by_digest = {training[k].digest: k for k in keys}
    def play(resume):
        replay = tutorial.Replay()
        timeline = []
        for key in keys:
            # The uninterrupted control must stay paused. A separate simulated
            # operator resumes only after the historical guide has changed.
            if key == "f19" and resume:
                assert replay.paused == "stalled" and replay.pending == "briefing_ready"
                replay.resume()
                timeline.append(dict(frame=key, status="manual_resume"))
            obs = training[key]
            event = replay.step(obs)
            for pair in ("before", "after"):
                if pair in event:
                    event[pair] = [by_digest[d] for d in event[pair]]
            timeline.append(dict(frame=key, phase=obs.phase, guide=obs.guide, **event))
        return timeline

    strict, resumed = play(False), play(True)
    assert sum("intent" in e for e in strict) == 1 and not any("transition" in e for e in strict)
    assert strict[-2]["status"] == "stalled" and strict[-1]["status"] == "exitPrompt"
    assert [e["intent"] for e in resumed if "intent" in e] == list(tutorial.STEPS)
    assert [e["transition"] for e in resumed if "transition" in e] == list(tutorial.STEPS)
    assert [e["after"] for e in resumed if "after" in e] == [
        ["f19", "f20"], ["f24", "f25"], ["f29", "f30"],
        ["f32", "f33"], ["f36", "f37"], ["f39", "f40"]]
    assert resumed[-2]["status"] == "manual_deployment" and resumed[-1]["status"] == "exitPrompt"
    mismatched = tutorial.Replay()
    mismatched.step(training["f8"])
    mismatched.step(training["f9"])
    assert mismatched.step(frames["joint034-mid3"])["status"] == "joint"
    assert mismatched.step(training["f19"])["status"] == "joint"
    results = dict(live=False, deviceInputs=0, simulatedOnly=True, totalFrames=len(rows),
                   negativeSeriesFrames=len(controls), negativeCues=0,
                   strict=Counter(e["status"] for e in strict),
                   resumed=Counter(e["status"] for e in resumed),
                   limits=["archived frames, no proof of input or server response",
                           "intervening guide changes and strategy preview were external",
                           "no verified drag destination or completed run"])
    out = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment039"))/"tutorial"
    out.mkdir(parents=True, exist_ok=True)
    (out / "replay.json").write_text(json.dumps(dict(**results, strictTimeline=strict,
                                                     resumedTimeline=resumed), indent=2) + "\n", encoding="utf8")
    print(json.dumps(results))


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        run_frames()
    else:
        unittest.main()
