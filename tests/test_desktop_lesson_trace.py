"""Offline geometry and separate picker control checks."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import desktop_lesson_trace as trace


class Geometry(unittest.TestCase):
    def test_wrong_camera_is_a_different_legal_cell(self):
        report=trace.geometry()
        self.assertEqual(report["target"],[10,4])
        self.assertEqual(report["normalized1280x720"],dict(hand=[923,482],shopExpanded=[532,292],drag=[553,365]))
        self.assertEqual(report["expandedPointInDrag"],[11,4])
        self.assertEqual(report["dragPointInExpanded"],[9,4])
        self.assertFalse(report["archivedInputsKnown"])


def frames():
    doc=trace.native()
    assert doc["deviceInputs"]==0 and doc["trainingGestureStateFrames"]==0
    controls={Path(r["path"]).name:r for r in doc["controls"]}
    held,picker = (controls[key+".png"] for key in ("1797743660051","1797743662613"))
    assert held["drag"] and picker["drag"] and held["sellText"] and picker["sellText"]
    assert held["anchor"] is None and not held["directionPicker"]
    assert picker["directionPicker"] and picker["diamondCenter"]
    assert picker["round"]==held["round"]=="回合1" and held["name"]==picker["name"]=="艾丝黛尔"
    assert doc["positivePickers"]==doc["pickersReportingDrag"]==doc["pickersWithDragText"]==66
    assert not doc["pickersAlsoShowingSellIcon"] and doc["pickersWithGrayTemplate"]==66
    assert len(doc["sameCoordinateControls"])==4
    assert {controls[Path(path).name]["diamondCenter"] for path in doc["sameCoordinateControls"]}=={(552,348)}
    print("Training gestures unavailable. Separate native picker controls",doc["positivePickers"])


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        frames()
    else:
        unittest.main()
