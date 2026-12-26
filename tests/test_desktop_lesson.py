"""Offline prompt recognition including negative multiplayer and exit frames."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_lesson as lesson
import desktop_tutorial as tutorial

EXPECTED = {
    "first": "environment", "f1": "boss", "f2": "core_intro", "f3": "core_pool",
    "f4": "core_lit", "f5": "core_off", "f6": "extra_pool", "f7": "disabled_list",
    "f19": "order", "f20": "preview_strategy", "f21": "strategy_detail",
    "f24": "squad_intro", "f25": "squad_presets", "f26": "squad_limit",
    "f29": "squad_count", "f32": "prep_intro", "f33": "funds",
    "f36": "trait", "f39": "bench", "drag": "deployed_trait",
}


class LessonTests(unittest.TestCase):
    def setUp(self):
        import numpy as np

        self.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        l, t, r, b = lesson.PREVIEW
        self.image[[t, b], l:r] = 255
        self.image[t:b, [l, r]] = 255
        self.image[201:291:2, 1094:1180] = [132, 184, 70]
        self.obs = tutorial.Observation(sha256(self.image.tobytes()).hexdigest(),
                                        "trainingGuide", "selection", "selection", None,
                                        change="strategy_screen")
        self.text = {392: "2/3选择策略", 213: "所有可选的策略标识", 413: "决策中",
                     669: "已被选择", 809: "已被选择", 949: "已被选择"}
        for name, mock in (("_training_badge", lambda image: True),
                           ("_panel", lambda image, y: y == 45)):
            frame_patch = patch.object(lesson, name, mock)
            frame_patch.start()
            self.addCleanup(frame_patch.stop)

    def ocr(self, roi, single):
        words = self.text.get(roi[0])
        return [NS(text=words, score=.99, box=roi)] if words else []

    def read(self, obs=None):
        return lesson.identify(self.image, self.ocr, obs or self.obs)

    def test_order_and_single_preview(self):
        self.assertEqual(tuple(EXPECTED.values()), lesson.PAGES)
        self.assertEqual(self.read(), "preview_strategy")
        for x in (669, 809, 949, 413):
            with patch.dict(self.text, {x: None}):
                self.assertIsNone(self.read())
        with patch.dict(self.text, {1087: "已被选择"}):
            self.assertIsNone(self.read())

    def test_same_frame_same_stage_only(self):
        for wrong in (dict(kind="joint"), dict(kind="exitPrompt"), dict(kind="interrupted"),
                      dict(change=None), dict(guide="briefing"), dict(phase="squad"),
                      dict(rnd=1), dict(cue="confirm_strategy"), dict(digest="other")):
            with self.subTest(wrong=wrong):
                self.assertIsNone(self.read(replace(self.obs, **wrong)))
        self.image[0, 0] = 1
        self.assertIsNone(self.read())

    def test_outline_and_portrait(self):
        l, t, r, b = lesson.PREVIEW
        for region in (self.image[t:b, r-5:r+6], self.image[201:291, 1094:1180]):
            old = region.copy()
            region[:] = 0
            obs = replace(self.obs, digest=sha256(self.image.tobytes()).hexdigest())
            self.assertIsNone(self.read(obs))
            region[:] = old

    def test_conflicts_and_missing_panel(self):
        for wrong in ({392: "1/3确认本局信息"}, {213: "所有可选的策略标识选择策略之后"},
                      {213: "所有可选"}, {392: None}):
            with patch.dict(self.text, wrong):
                self.assertIsNone(self.read())
        for present in (False, True):
            with patch.object(lesson, "_panel", return_value=present):
                self.assertIsNone(self.read())
        with patch.object(lesson, "_training_badge", return_value=False):
            self.assertIsNone(self.read())


def run_frames():
    sys.path.append(str(ROOT / "tools"))
    import desktop_training_replay as archive
    os.environ["PATH"] = str(archive.KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(archive.KIT))
    os.chdir(archive.KIT)
    damaged = []

    def inspect(image, ocr):
        cache = {}
        def read(roi, single):
            key = (tuple(roi), single)
            if key not in cache:
                cache[key] = ocr(roi, single)
            return cache[key]

        obs = tutorial.observe(image, read)
        page = lesson.identify(image, read, obs)
        if page:
            assert not obs.cue
            assert not lesson.identify(image, read, replace(obs, digest="stale"))
            if page == "preview_strategy":
                for region in ((1094, 201, 1180, 291), (1063, 174, 1077, 317),
                               (413, 555, 495, 587), (809, 270, 912, 306)):
                    x, y, r, b = region
                    # The OCR callback references the supplied image array.
                    # Deliberately use uncached recognition for each mutation.
                    backup = image[y:b, x:r].copy()
                    try:
                        image[y:b, x:r] = 0
                        newer = tutorial.observe(image, ocr)
                        assert lesson.identify(image, ocr, newer) is None
                    finally:
                        image[y:b, x:r] = backup
                    damaged.append(region)
        return dict(page=page, cue=obs.cue, phase=obs.phase, rnd=obs.rnd, kind=obs.kind)

    with patch.object(archive, "inspect", inspect), patch.object(archive, "for_client", return_value=None):
        rows = archive.replay()
    controls = [r for r in rows if r["frame"].startswith("joint034-")]
    actual = {r["frame"].removeprefix("training034-"): r["page"] for r in rows if r["page"]}
    assert actual == EXPECTED, actual
    assert len(rows) == 113 and len(controls) == 59 and not any(r["page"] for r in controls)
    assert len(damaged) == 4
    summary = dict(offline=True, deviceInputs=0, frames=len(rows), controls=len(controls),
                   controlMatches=0, damageTests=len(damaged), lessonFrames=len(actual),
                   labels=EXPECTED, coverage="One source image per page. No input or transition proof.")
    output = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment043"))/"lesson"
    output.mkdir(parents=True, exist_ok=True)
    name = "source" if BUNDLE == ROOT else "bundle"
    (output / (name + ".json")).write_text(json.dumps(dict(**summary, observations=rows), indent=2) + "\n",
                                            encoding="utf8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    run_frames() if sys.argv[1:] == ["--frames"] else unittest.main()
