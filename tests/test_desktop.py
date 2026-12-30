"""Offline desktop checks. Use the portable Python. No device is opened."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import desktop_worker as worker
import desktop_policy as policy
import desktop_probe as probe

STYLES = json.loads(worker.STYLES.read_text("utf8"))
PC = dict(device="pc", token="12043:5432", mode="joint", style="court",
          session="offline", modeId="mode_multi_abyss", round=5, commander="band_bonus")
ADB = dict(device="adb", token="127.0.0.1:16384", mode="solo", style="xiexu",
           session="offline", modeId="mode_single_17", round=1)


class DesktopTests(unittest.TestCase):
    def test_requests(self):
        for req in PC, ADB:
            self.assertEqual(worker.select_style(req, STYLES)["id"], req["style"])
        for req in (dict(PC, style="meter"), dict(PC, style="bad"), dict(PC, token="1;cmd"),
                    dict(ADB, token="192.168.0.1:16384"), dict(ADB, token="127.0.0.1:5037"),
                    dict(ADB, token="127.0.0.1:99999")):
            with self.assertRaises(ValueError):
                worker.select_style(req, STYLES)
        self.assertFalse(probe.local_token("127.0.0.1:5037"))
        self.assertTrue(probe.local_token(ADB["token"]))

    def test_status_and_stop_without_device(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(worker, "RUNS", Path(tmp)):
            directory = Path(tmp) / "offline"
            directory.mkdir()
            path = directory / "request.json"
            path.write_text(json.dumps(PC), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "停止通道"):
                worker.read_request(path)
            valid = dict(PC, stopChannel="a"*32)
            path.write_text(json.dumps(valid), encoding="utf8")
            self.assertEqual(worker.read_request(path), valid)
            report = worker.Report(directory, PC)
            report.observe(dict(decision="prep", decisionSource="style", preferredName="佩佩",
                                result={"submitted":True}, round=5, inferMs=21))
            self.assertEqual((report.doc["actions"],report.doc["biases"]),(1,1))
            (directory / "STOP").touch()
            with patch.object(worker,"launch",side_effect=AssertionError("Unexpected launch")) as launch:
                self.assertEqual(worker.run(PC, directory), 0)
                launch.assert_not_called()
            self.assertEqual(json.loads((directory / "status.json").read_text("utf8"))["state"],"stopped")

    def test_match_integrity(self):
        obs={"config":{"modeId": PC["modeId"]},"match":{"round":5, "stageId":"act3autochess_m06"}}
        worker.check_match(PC, obs, "band_bonus", {PC["modeId"]})
        for req in [ADB, dict(PC, round=6), dict(PC, commander="band_limit"),
                    dict(PC, stageId="act3autochess_m08"), dict(PC, modeId="mode_multi_hard")]:
            with self.assertRaises(ValueError):
                worker.check_match(req, obs, "band_bonus", {PC["modeId"]})
        m={"modeId":PC["modeId"],"rounds":{"5":{}},"stages":["act3autochess_m06"]}
        self.assertTrue(probe.readiness("preparation", m, 5, "act3autochess_m06")[0])
        self.assertFalse(probe.readiness("matchInfo", m, 5, "act3autochess_m06")[0])
        self.assertFalse(probe.readiness("preparation", m, 5, None)[0])

    def test_style_guards(self):
        slots=[dict(kind="chess", id=k, price=3, sold=False) for k in ("a","b","c")]
        own=dict(hand=[],board=[],funds=4,shop=dict(slots=slots,rewardPhase=False))
        st={"match":{"round":2},"self":own}
        records={"a":{"name":"甲"},"b":{"name":"佩佩"},"c":{"name":"阿米娅"}}
        cmd={"name":"buy","slot":0}
        def choose(**kw):
            return policy.prefer_core(STYLES[0],cmd,st,st,records,**kw)
        self.assertEqual(choose(),1)
        self.assertIsNone(choose(seconds=11))
        self.assertEqual(choose(sold_bases={"b"}),2)
        slots[1]["price"]=4
        slots[2]["sold"]=True
        self.assertIsNone(choose())
        slots[1]["price"]=3
        own["hand"]=[{"id":"a"}]
        self.assertIsNone(choose())
        own["hand"]=[]
        own["shop"]["rewardPhase"]=True
        self.assertIsNone(choose())
        self.assertTrue(policy.should_ready(cmd, 10, deployed=1, can_ready=True, boss=False))
        self.assertFalse(policy.should_ready(cmd, 10, deployed=0, can_ready=True, boss=False))
        self.assertFalse(policy.blocked_main({"main":"x"},{"x":{"isCore":False}},["x"]))

    def test_kit_can_parse_private_configs(self):
        # Parse using the real CLI and config readers in fresh interpreters.
        for req in PC, ADB:
            with tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp).resolve()
                config=worker.prepare_config(req,base,Path("C:/local/adb.exe"))
                code = """
import sys
from harness.launch import parse_launch
a=parse_launch(live=True)
from harness.config import settings
live=settings('live')
assert a.start=='attach' and live.games==1 and not live.restart and not live.loop
assert live.mode=='auto' and live.backend=='local' and live.policy.name=='econ-v0.4.0'
assert settings('paths').fallback_policy.name==live.policy.name
print(settings('device').controller,live.multi)
"""
                result=subprocess.run([str(worker.KIT/"runtime/python.exe"),"-B","-X","utf8","-c",code,
                    "--attach","--config",str(config)],cwd=worker.KIT, capture_output=True,encoding="utf8")
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(result.stdout.strip(),"win32 True" if req==PC else "adb False")

    def test_offline_frames_never_authorize(self):
        base=worker.KIT / "logs/live"
        solo=next((base/"strong/game00").glob("battle-layout-g00-r01*.png"),None)
        pc=base/"alpha-ark/maa/on_error/2026.12.21-22.44.00.532_Hand.Pick.png"
        if not solo or not pc.exists():
            self.skipTest("local historical frames unavailable")
        for image,args,mode in ((solo,[],"solo"),(pc,["--pc-image"],"joint")):
            output=subprocess.check_output([str(worker.KIT/"runtime/python.exe"),"-B","-X","utf8",
                str(ROOT/"tools/desktop_probe.py"),"--image",str(image),*args],encoding="utf8",timeout=45)
            result=json.loads(output.strip().splitlines()[-1])
            self.assertTrue(result["ok"],result)
            self.assertEqual(result["mode"],mode)
            self.assertEqual(result["commander"],"band_bonus")
            self.assertFalse(result["ready"])
            self.assertFalse(result["known"])


if __name__ == "__main__":
    unittest.main()
