"""Explicit standard joint opening and capture handoff contracts."""
from pathlib import Path
import json
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import desktop_briefing as entry
import desktop_capture
from desktop_worker import DesktopLive


class BriefingTests(unittest.TestCase):
    def setUp(self):
        self.req = dict(start="jointBriefing", device="adb", token="127.0.0.1:16384", mode="joint",
                        style="xiexu")
        self.live = NS(req=self.req, guard=Mock(), report=Mock(), observe=Mock(return_value="briefing"),
                       state=NS(mode_id=entry.STANDARD, incomplete_bonds=["court"]),
                       facts=dict(multi=True, noMode=True, screen="briefing"),
                       gd=NS(mode_inactive_bonds=[], chess=lambda key: {"name":key}, raw={"bonds":{
                           "court":{"isCore":True,"name":"测试核心"},
                           "skillfulShip":{"isCore":False,"name":"灵巧"},
                           "preciShip":{"isCore":False,"name":"精准"},
                           "lethaniaShip":{"isCore":True,"name":"莱塔尼亚"},
                           "other":{"isCore":True,"name":"可用盟约"}}}),
                       rules=NS(pool_initial=Mock(return_value=["one", "two"]),
                                plan=NS(playable=Mock(return_value=True))),
                       style={"id":"xiexu","name":"原流派","main":"court","core":["two"]},
                       catalog=[dict(id="other",name="可用",status="rules",main="other",core=["one"])])
        self.nav = NS(MODE_BY_LABEL={"标准模拟":entry.STANDARD, "其它":"other"})

    def test_no_cross_device_or_stale_selection(self):
        self.assertTrue(entry.requested(self.req))
        self.assertFalse(entry.requested({}))
        for key, value in dict(token="127.0.0.1:16416",device="pc",start="new",commander="x",
                               mode="solo",modeId=entry.STANDARD,round=1,stageId="m05").items():
            with self.assertRaises(ValueError):
                entry.requested({**self.req, key:value})

    def test_standard_whole_catalog_and_replacement(self):
        catalog = json.loads((Path(__file__).resolve().parents[1] / "client/data/styles.json").read_text("utf-8-sig"))
        self.live.gd.mode_inactive_bonds = ["skillfulShip"]
        self.live.state.incomplete_bonds = []
        allowed = []
        for style in catalog:
            if style["status"] != "rules":
                continue
            sid = style["id"]
            request = {**self.req, "style":sid}
            with self.subTest(style=sid):
                if sid in ("court", "assist", "victoria"):
                    with self.assertRaisesRegex(ValueError, "标准模拟禁用「灵巧」"):
                        entry.requested(request)
                    # Even when its main trait and all its carriers are present,
                    # this must not become the fallback of an unrelated style.
                    self.live.catalog = [dict(id=sid, name=style["name"], status="rules", main="other", core=["one"])]
                    self.live.style = dict(id="precision", main="missing", core=["one"])
                    with self.assertRaisesRegex(ValueError, "未找到本局可用"):
                        entry._joint_style(self.live)
                else:
                    self.assertTrue(entry.requested(request))
                    self.live.style = dict(id=sid, main="other", core=["one"])
                    self.assertEqual(entry._joint_style(self.live), (self.live.style, None))
                    allowed.append(sid)
        self.assertEqual(len(allowed), 10)

    def test_stop_before_observe(self):
        self.live.guard.check.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            entry.wait_for_briefing(self.live, candidate=lambda _: True)
        self.live.observe.assert_not_called()

    def test_reject_room_and_expiry(self):
        self.live.observe.return_value = "privateRoom"
        with self.assertRaises(ValueError):
            entry.wait_for_briefing(self.live, candidate=lambda _: True)
        with self.assertRaises(ValueError):
            entry.wait_for_briefing(self.live, 0)
        self.assertFalse(getattr(self.live, "_briefing_armed", False))

    def test_can_confirm_exactly_once(self):
        self.live.observe.side_effect = ["multiEntrance","unknown","briefing"]
        entry.wait_for_briefing(self.live, candidate=Mock(side_effect=[False,True,True,True]))
        def confirm():
            self.assertEqual(self.nav.MODE_BY_LABEL, {"标准模拟":entry.STANDARD})
        entry.confirm_standard(self.live, confirm, self.nav)
        self.assertEqual(self.live.style["id"], "other")
        self.assertIn("阵容不完整", self.live.report.write.call_args.kwargs["styleFallbackReason"])
        self.assertEqual(len(self.nav.MODE_BY_LABEL), 2)
        with self.assertRaises(ValueError):
            entry.confirm_standard(self.live, confirm, self.nav)

    def test_static_exclusion_blocks_even_addon_and_prefers_validated_style(self):
        self.req["style"] = self.live.style["id"] = "court"
        self.live.gd.mode_inactive_bonds = ["skillfulShip"]
        self.live.state.incomplete_bonds = ["skillfulShip", "preciShip"]
        self.live.style["main"] = "skillfulShip"
        self.live.catalog.append(dict(id="leithanien", name="莱塔尼亚精灵", status="rules",
                                      main="lethaniaShip", core=["two"]))
        entry.wait_for_briefing(self.live, candidate=lambda _: True)
        entry.confirm_standard(self.live, Mock(), self.nav)
        self.assertEqual(self.req["style"], "court")
        self.assertEqual(self.live.style["id"], "leithanien")
        self.live.rules.pool_initial.assert_called_once_with(["preciShip"])
        self.assertIn("标准模拟禁用「灵巧」", self.live.report.write.call_args.args[1])
        self.assertEqual(self.live.report.write.call_args.kwargs["requestedStyle"], "court")

    def test_incomplete_addon_with_carriers_keeps_user_choice(self):
        self.live.gd.mode_inactive_bonds = ["skillfulShip"]
        self.live.state.incomplete_bonds = ["preciShip"]
        self.req["style"] = "precision"
        self.live.style.update(id="precision", main="preciShip")
        entry.wait_for_briefing(self.live, candidate=lambda _: True)
        entry.confirm_standard(self.live, Mock(), self.nav)
        self.assertEqual(self.live.style["id"], "precision")
        self.assertIsNone(self.live.report.write.call_args.kwargs["styleFallbackReason"])

    def test_partial_core_stock_keeps_user_choice_but_no_carriers_falls_back(self):
        self.live.state.incomplete_bonds = ["preciShip"]
        self.live.style.update(id="precision", main="preciShip", core=["one","missing"])
        self.assertEqual(entry._joint_style(self.live), (self.live.style, None))
        self.live.rules.plan.playable.side_effect = lambda key, off: key != "preciShip"
        chosen, reason = entry._joint_style(self.live)
        self.assertEqual(chosen["id"], "other")
        self.assertIn("精准", reason)

    def test_only_available_and_executable_fallbacks(self):
        self.live.catalog.extend([
            dict(id="court2", name="未实装", status="research", main="other", core=["one"]),
            dict(id="leithanien", name="莱塔尼亚精灵", status="rules", main="lethaniaShip", core=["absent"]),
        ])
        chosen, _ = entry._joint_style(self.live)
        self.assertEqual(chosen["id"], "other")
        self.live.gd.mode_inactive_bonds = ["other"]
        with self.assertRaisesRegex(ValueError, "未找到本局可用的流派"):
            entry._joint_style(self.live)

    def test_failed_read_does_not_retry(self):
        entry.wait_for_briefing(self.live, candidate=lambda _: True)
        with self.assertRaises(RuntimeError):
            entry.confirm_standard(self.live, Mock(side_effect=RuntimeError), self.nav)
        self.assertFalse(self.live._briefing_armed)
        self.assertEqual(len(self.nav.MODE_BY_LABEL), 2)

    def test_private_node_never_executes(self):
        live = DesktopLive()
        live.facts = dict(screen="briefing")
        with self.assertRaises(ValueError):
            live.io_phase_entry("Multi.PrivateOpen")
        live._briefing_armed = True
        live.io_phase_entry("Multi.PrivateOpen")
        self.assertEqual(live.facts["phaseNode"], "Joint.Briefing")
        live.facts["screen"] = "privateRoom"
        with self.assertRaises(ValueError):
            live.io_phase_entry("Multi.PrivateOpen")

    def test_identity(self):
        device = dict(index=0,adb_host_ip="127.0.0.1",adb_port=16384,android_version="12.0",error_code=0,
                      is_android_started=True,is_process_started=True,player_state="start_finished")
        self.assertTrue(desktop_capture.matches(device, self.req["token"]))
        for key, value in dict(index=1, adb_port=16416, adb_host_ip="localhost", error_code=1,
                               is_android_started=False, player_state="stopped").items():
            self.assertFalse(desktop_capture.matches({**device,key:value}, self.req["token"]))

    def test_capture_falls_back_once_before_input(self):
        class Connect:
            def _connect(self):
                self.calls.append(self.a.use_mumu)
                if self.a.use_mumu:
                    raise RuntimeError("no capture")
        class Session(DesktopLive, Connect):
            pass
        s = Session()
        s.calls, s.guard, s.report = [], Mock(pc=False), Mock()
        s.a = NS(use_mumu=True, multi=False)
        s._connect()
        self.assertEqual(s.calls, [True,False])
        self.assertEqual(s.report.write.call_args.kwargs["capture"],"adb")


if __name__ == "__main__":
    unittest.main()
