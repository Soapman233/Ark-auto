"""Offline checks for the temporary, non-policy shop recovery observation."""
from pathlib import Path
import os
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", Path(__file__).resolve().parents[1]))/"tools"))
import desktop_recovery
from desktop_shop_recovery import _first_shop_frame


class Reader:
    """Synthetic stand-in with the production method signature."""
    __module__ = "harness.screen.read"
    mode_id_hint = stage_hint = None

    def read_bonds(self, frame, scene, *, leader=False):
        return (frame, scene, leader)


def fixture():
    mode = dict(spRounds=[3,9],rounds={str(n):dict(isSpPrepare=False) for n in range(1,16)})
    return NS(reader=Reader(), req=dict(device="adb",mode="joint"), facts={},
              state=NS(round=7,mode_id="mode_multi_funny",stage_id="act3autochess_m01"),
              guard=NS(pc=False),gd=NS(boss_round=14,hidden_round=15,mode=mode))


class ShopPreviewTests(unittest.TestCase):
    def check(self, live, inspect):
        guard=object()
        with patch.object(desktop_recovery,"_frame",side_effect=inspect) as read:
            value=_first_shop_frame(live,guard)
            read.assert_called_once_with(live,guard)
            return value

    def test_only_first_unhinted_preparation_avoids_unused_bonds(self):
        live=fixture()
        marker=object()
        def inspect(owner,guard):
            self.assertIsNone(owner.reader.read_bonds(1,"preparation"))
            self.assertEqual(owner.reader.read_bonds(2,"preparation"),(2,"preparation",False))
            return marker
        self.assertIs(self.check(live,inspect),marker)
        self.assertNotIn("read_bonds",vars(live.reader))
        self.assertEqual(live.reader.read_bonds(3,"preparation"),(3,"preparation",False))

    def test_non_target_paths_preserve_reader(self):
        cases = (
            lambda x:x.req.update(device="pc"), lambda x:x.req.update(mode="solo"),
            lambda x:setattr(x.guard,"pc",True), lambda x:setattr(x.state,"mode_id","mode_multi_abyss"),
            lambda x:setattr(x.state,"stage_id","act3autochess_m12"),
            lambda x:x.facts.update(holdingsApplied=False), lambda x:setattr(x,"_grid_ticket",()),
            lambda x:setattr(x,"_supply_started",1), lambda x:setattr(x.reader,"read",object()),
            lambda x:x.gd.mode.update(spRounds=None), lambda x:x.gd.mode["rounds"].pop("7"),
            lambda x:x.gd.mode["rounds"]["7"].update(isSpPrepare=True),
            *(lambda x,n=n:setattr(x.state,"round",n) for n in (3,9,14,15)))
        for i,change in enumerate(cases):
            with self.subTest(case=i):
                live=fixture()
                change(live)
                def inspect(owner,guard):
                    self.assertNotIn("read_bonds",vars(owner.reader))
                    return owner.reader.read_bonds(1,"preparation")
                self.assertEqual(self.check(live,inspect),(1,"preparation",False))

    def test_live_hints_other_scenes_and_changed_round_use_native(self):
        live=fixture()
        def inspect(owner,guard):
            reader=owner.reader
            for key in ("stage_hint","mode_id_hint"):
                setattr(reader,key,"unknown")
                self.assertEqual(reader.read_bonds(1,"preparation"),(1,"preparation",False))
                setattr(reader,key,None)
            self.assertEqual(reader.read_bonds(2,"bondDetail"),(2,"bondDetail",False))
            self.assertEqual(reader.read_bonds(3,"preparation",leader=True),(3,"preparation",True))
            owner.state.round=9
            self.assertEqual(reader.read_bonds(4,"preparation"),(4,"preparation",False))
        self.check(live,inspect)

    def test_error_does_not_retry_and_restores_binding(self):
        live=fixture()
        def fail(owner,guard):
            self.assertIsNone(owner.reader.read_bonds(1,"preparation"))
            raise RuntimeError("unread")
        with patch.object(desktop_recovery,"_frame",side_effect=fail) as read:
            with self.assertRaisesRegex(RuntimeError,"unread"):
                _first_shop_frame(live,object())
            read.assert_called_once()
        self.assertNotIn("read_bonds",vars(live.reader))

    def test_external_binding_untouched(self):
        for preinstalled in (True,False):
            live=fixture()
            other=lambda *args: "native"
            if preinstalled:
                live.reader.read_bonds=other
            def inspect(owner,guard):
                if not preinstalled:
                    owner.reader.read_bonds=other
                return owner.reader.read_bonds(1,"preparation")
            self.assertEqual(self.check(live,inspect),"native")
            self.assertIs(live.reader.read_bonds,other)


if __name__=="__main__":
    unittest.main()
