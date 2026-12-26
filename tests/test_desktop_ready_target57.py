"""Verify Ready target details against archived Maa actions. No device access."""
from collections import Counter
import gzip
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_joint_audit as audit

READY = "Battle.ClickReady"
CONFIRM = "Battle.ConfirmReady"


def native(device):
    if device == "pc":
        path = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark/maa"
        pids = (64132, 60784, 50316)
    else:
        path = ROOT / "runs/desktop/joint034-live-01-c/live/alpha-ark/maa"
        pids = (74608,)
    markers = [f"[Px{pid}]".encode() for pid in pids]
    for file in path.glob("maafw*.log*"):
        opener = gzip.open if file.suffix == ".gz" else open
        with opener(file, "rb") as stream:
            for raw in stream:
                if (b"::run_action]" in raw and b"[result=" in raw and
                        (b"Battle.ClickReady" in raw or b"Battle.ConfirmReady" in raw)
                        and any(pid in raw for pid in markers)):
                    detail = json.loads(raw.split(b"[result=", 1)[1].rstrip()[:-1])
                    if detail["name"] in (READY, CONFIRM):
                        yield detail


def valid(name, device, action, **payload):
    return audit._valid_ready_input(name, dict(name=name, action=action, action_id=5, success=True,
                                              detail=payload), device)


class ReadyTarget57(unittest.TestCase):
    def test_historical_pc_and_mumu_targets(self):
        self.assertTrue(Path(audit.__file__).resolve().is_relative_to(APP))
        for device, counts in (("pc", {READY: 5, CONFIRM: 1}), ("adb", {READY: 3})):
            actions = list(native(device))
            self.assertEqual(Counter(row["name"] for row in actions), counts)
            for row in actions:
                name = row["name"]
                self.assertTrue(audit._valid_ready_input(name, row, device), row)
                for bad in (dict(detail={}), dict(detail=None), dict(success=False),
                            dict(action_id=True), dict(name="Battle.ResumeReady"),
                            dict(detail={**row["detail"], "point": [0, 0]})):
                    self.assertFalse(audit._valid_ready_input(name, {**row, **bad}, device))

    def test_pc_keys_and_mouse(self):
        self.assertTrue(valid(READY, "pc", "LongPressKey", keycode=[67], duration=100))
        self.assertTrue(valid(READY, "pc", "LongPress", point=[1197, 102], duration=100,
                              contact=0, pressure=1))
        for keys in ([68], [67, 68], 67, [67.0], ["67"], None):
            self.assertFalse(valid(READY, "pc", "LongPressKey", keycode=keys, duration=100))
        for duration in (None, 10, True, 100.0, 300):
            self.assertFalse(valid(READY, "pc", "LongPressKey", keycode=[67], duration=duration))
            self.assertFalse(valid(READY, "pc", "LongPress", point=[1197, 102], duration=duration))
        self.assertFalse(valid(READY, "pc", "LongPress", point=[1198, 102], duration=100))
        self.assertFalse(valid(READY, "pc", "Click", point=[1197, 102]))
        self.assertFalse(valid(READY, "adb", "LongPressKey", keycode=[67], duration=100))

    def test_click_regions_and_dialog(self):
        for name, device, rect in ((READY, "adb", (1115, 93, 1263, 137)),
                                   (CONFIRM, "adb", (889, 441, 1050, 526)),
                                   (CONFIRM, "pc", (889, 441, 1050, 526))):
            x, y, right, bottom = rect
            for point in ([x, y], [right-1, bottom-1]):
                self.assertTrue(valid(name, device, "Click", point=point))
            for point in ([x-1, y], [right, y], [x, y-1], [x, bottom], [710, 483],
                          [float(x), y], [x], [x, y, 0], None):
                self.assertFalse(valid(name, device, "Click", point=point))
            for extra in (dict(contact=1), dict(pressure=0), dict(pressure=True), dict(keycode=[67])):
                self.assertFalse(valid(name, device, "Click", point=[x, y], **extra))
        self.assertFalse(valid(CONFIRM, "pc", "LongPressKey", keycode=[67], duration=100))
        self.assertFalse(valid(CONFIRM, "other", "Click", point=[960, 483]))


if __name__ == "__main__":
    unittest.main()
