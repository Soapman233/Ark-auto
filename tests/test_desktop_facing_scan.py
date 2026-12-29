"""Scope tests without the engine. --geometry compares the bundled reader in memory."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
from desktop_fastview import joint_facing_scan


class FacingScope(unittest.TestCase):
    def test_disabled_without_engine(self):
        with patch.dict(sys.modules, {"harness.screen": None, "numpy": None}):
            with joint_facing_scan(False) as enabled:
                self.assertFalse(enabled)

    def test_reader_version_and_identity(self):
        reader = lambda *_: None
        module = SimpleNamespace(facing_outline_center=reader)
        with patch.dict(sys.modules, {"harness.screen":SimpleNamespace(deploy=module),
                                      "numpy":SimpleNamespace()}):
            for file in (None, __file__, str(ROOT/"missing-deploy.py")):
                module.__file__ = file
                with joint_facing_scan(True) as enabled:
                    self.assertFalse(enabled)
                    self.assertIs(module.facing_outline_center, reader)


def geometry():
    import numpy as np
    sys.path.insert(0, str(APP/".runtime/ark-full/ArkHarness"))
    from harness.screen import deploy
    original = deploy.facing_outline_center
    rng = np.random.default_rng(8301)
    hits = total = 0
    class Halt(Exception):
        pass
    try:
        with joint_facing_scan(True) as enabled:
            assert enabled
            scan = deploy.facing_outline_center
            with joint_facing_scan(True) as nested:
                assert not nested and scan is deploy.facing_outline_center
            cases = [(579,362),(186,29),(1093,691),(125,162),(1154,440),(640,0),(640,719)]
            for x,y in cases:
                for style in ("tie","outline","low","dense","single"):
                    image = np.zeros((720,1280,3), dtype=np.uint8)
                    if style=="dense":
                        image[rng.random(image.shape[:2])<.09] = 250
                    elif style=="tie":
                        image.fill(238)
                    else:
                        for side in ((1,) if style=="single" else (-1,1)):
                            for j,distance in enumerate((4,8,12,16,22,28)):
                                col = x + side*(185-round(1.25*distance)) + 2*(-1)**j
                                for row in (y-distance,y+distance):
                                    if 0<=row<720 and 0<=col<1280:
                                        image[row,col] = (237 if style=="low" else 238,255,255)
                    image.setflags(write=False)
                    expected = original(image,(x,y))
                    assert expected == scan(image,(x,y)), (style,x,y,expected)
                    total += 1
                    hits += int(expected is not None)
            # Out-of-domain arrays and non-built-in coordinates stay on the old path.
            for image, point in ((image[:360],(230,50)), (image,(np.int64(555),55)),
                                 (image,[530,360]), (image,(-1,18))):
                assert original(image,point)==scan(image,point)
            raise Halt
    except Halt:
        pass
    assert 0<hits<total and deploy.facing_outline_center is original
    print(f"PASS picker geometry {total} equal, {hits} detections, 4 fallback controls, reader restored")


if __name__=="__main__":
    if sys.argv[1:]==["--geometry"]:
        geometry()
    else:
        unittest.main()
