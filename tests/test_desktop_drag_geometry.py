"""Offline checks of the normal hand-to-empty override, before any native task."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_drag_geometry as geometry
import desktop_move_guard as guard


def sample(pc=False, direction="RIGHT"):
    # Mirrors harness.screen.deploy.place_operator(from_board=False, summon=False).
    origin = [737, 609]
    destination = [904, 439]
    slots = {"hand": {"centersByView": {"normal": [origin]}}}
    app = NS(reader=NS(slots=slots), req={"device": "pc" if pc else "adb"},
             board_calibration=lambda stage: {"stageId": stage})
    proof = dict(sourceIndex=0, stage="m", row=7, col=9, dir=direction)
    def facing(d):
        dx, dy = {"RIGHT": (182, 0), "LEFT": (-182, 0), "UP": (0, -182),
                  "DOWN": (0, 235 if pc else 205)}[d]
        return dict(begin=True, end=True, end_offset=[dx, dy, 0, 0])
    deploy = NS(PC=pc, tile_point=lambda *_: tuple(destination), facing_override=facing)
    options = {"Board.PickHand": dict(target=origin.copy()),
               "Board.NudgeHand": dict(target=origin.copy()),
               "Board.LiftHand": dict(target=[737, 529]),
               "Board.CancelMove": dict(target=origin.copy()),
               "Board.MoveToTile": dict(target=destination.copy()),
               "Board.ChooseFacing": dict(facing(direction), next=[]),
               "Board.PlacementWithoutSwipe": dict(enabled=False)}
    return app, proof, options, deploy


class DragGeometry(unittest.TestCase):
    def test_native_paths_are_read_only_for_both_devices(self):
        for pc in (True, False):
            for direction in ("RIGHT", "LEFT", "UP", "DOWN"):
                args = sample(pc, direction)
                before = deepcopy(args[2])
                self.assertIsNone(geometry.validate(*args))
                guard._geometry(*args)
                self.assertEqual(args[2], before)

    def test_explicit_default_waypoints_and_single_release(self):
        for pc in (True, False):
            args = sample(pc)
            opts = args[2]
            opts["Board.NudgeHand"]["target_offset"] = [-4, -5, 0, 0]
            opts["Board.MoveToTile"].update(repeat=1, target_offset=[0, 0, 0, 0])
            opts["Board.ReleaseTarget"] = dict(repeat=1)
            opts["Board.CancelDrag"] = dict(max_hit=1)
            geometry.validate(*args)

    def test_wrong_device_or_missing_native_waypoint(self):
        for pc in (True, False):
            args = sample(pc)
            args[0].req["device"] = "adb" if pc else "pc"
            with self.assertRaises(RuntimeError):
                geometry.validate(*args)
            for name in ("NudgeHand", "LiftHand", "CancelMove"):
                args = sample(pc)
                del args[2]["Board." + name]
                with self.subTest(name=name, pc=pc), self.assertRaises(RuntimeError):
                    geometry.validate(*args)

    def test_invalid_waypoints_offsets_or_routes(self):
        for node, changes in (
            ("PickHand", dict(target_offset=[1, 0, 0, 0])),
            ("NudgeHand", dict(target=[738, 609])),
            ("NudgeHand", dict(target_offset=[0, 0, 0, 0])),
            ("LiftHand", dict(target=[737, 530])),
            ("LiftHand", dict(target=[737.0, 529])),
            ("LiftHand", dict(auto_up=True)),
            ("CancelMove", dict(target=[35, 675])),
            ("MoveToTile", dict(target_offset=[0, 0, 1, 0])),
            ("MoveToTile", dict(target=[1280, 719])),
            ("MoveToTile", dict(target=[True, 50])),
            ("ChooseFacing", dict(begin=1)),
            ("ChooseFacing", dict(end_offset=[182, 0, False, 0])),
            ("ReleaseTarget", dict(next=["Board.PickHand"])),
            ("CancelDrag", dict(action="TouchDown")),
            ("PickHand", dict(action={"type":"TouchDown","param":{"repeat":2}})),
            ("PlacementWithoutSwipe", dict(enabled=0)),
            ("Other", dict(action="Click")),
        ):
            args = sample(True)
            args[2].setdefault("Board." + node, {}).update(changes)
            with self.subTest(node=node, changes=changes), self.assertRaises(RuntimeError):
                geometry.validate(*args)

    def test_repeated_actions_rejected_before_task(self):
        for name in (*sample()[2], "Board.CancelDrag", "Board.ReleaseTarget"):
            for key in ("repeat", "max_hit"):
                for invalid in (2, True, 1.0, 0, None, "1"):
                    args = sample()
                    args[2].setdefault(name, {})[key] = invalid
                    with self.subTest(name=name, key=key, value=invalid), self.assertRaises(RuntimeError):
                        geometry.validate(*args)

    def test_geometry_call_site_rejects_before_entering_task(self):
        # Parent binds the destination to its live board calibration.
        for node, values in (("MoveToTile", {"target": [903, 439]}),
                             ("MoveToTile", {"target_offset": [1, 0, 0, 0]}),
                             ("LiftHand", {"target": [737, 550]}),
                             ("CancelMove", {"repeat": 2})):
            args = sample()
            args[2]["Board." + node].update(values)
            with self.subTest(node=node, values=values), self.assertRaises(RuntimeError):
                guard._geometry(*args)


if __name__ == "__main__":
    unittest.main()
