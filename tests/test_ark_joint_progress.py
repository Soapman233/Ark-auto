"""Scheduling a game or interacting with a client is never part of this report."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys
import json
from hashlib import sha256
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from ark_joint_progress import series, assess, collect, _joint_number, _bundle_dir, specialized, withdrawal


def match(n, **extras):
    result = dict(source="desktop", session=str(n), build="fresh", device="pc",modeId="mode_multi_normal",
                  version="v0.5.7", startedAt=f"2026-12-2{n}T08:00", endedAt=f"2026-12-2{n}T09:00",
                  controlled=True, accepted=True, continuous=True, settlement="completed",
                  firstRound=1,lastRound=14,acceptedRounds=14,readyReceipts=14,
                  rounds=[dict(readyTask=i+1,readyReceipt=True,marginSec=10) for i in range(14)])
    return dict(result, **extras)


class JointProgress(unittest.TestCase):
    def test_withdrawal_requires_the_same_frozen_model_and_separate_populations(self):
        def report(n):
            return dict(offline=True,independent=False,verifiedLive=False,deployed=False,deviceInputs=0,
                        openings=n,eligible=5,opportunities=5,model="same",primary="pc",trainingOnly=n==1200,
                        development=n==500,metrics=dict(rapid=dict(n=5,positive=2,predicted=3,truePositive=1)),
                        results={k:dict(total=n,compared=5,hcl=n-1,change=0) for k in ("original","bench","pc")})
        with TemporaryDirectory() as d:
            root = Path(d)
            def store(**changes):
                pins = {}
                for name,data in (("train",report(1200)),("dev",dict(report(500),**changes))):
                    raw = json.dumps(data).encode()
                    (root/name).write_bytes(raw)
                    pins[name] = sha256(raw).hexdigest()
                return patch("ark_joint_progress.BENCH_REPORTS",pins)
            with store():
                result = withdrawal(root)
                self.assertTrue(result["checked"])
                self.assertEqual(result["development"]["guarded"],499)
                self.assertNotIn("reviewCandidate",result)
                (root/"dev").write_bytes(b"{}")
                self.assertFalse(withdrawal(root)["checked"])
            for bad in (dict(deviceInputs=1),dict(independent=True),dict(model="other"),dict(eligible=4),
                        dict(verifiedLive=True),dict(trainingOnly=True),dict(results=report(1200)["results"])):
                with store(**bad):
                    self.assertFalse(withdrawal(root)["checked"])

    def test_specialized_evidence_cannot_count_as_independent_or_live(self):
        def sample(n):
            return dict(offline=True,independent=False,verifiedLive=False,deployed=False,deviceInputs=0,
                        results={k:dict(hcl=n-2,total=n,change=0) for k in ("original","pc","raw")})
        train = dict(sample(1200),trainingOnly=True,openings=1200,opportunities=500,sizes=dict(swap=416,end=310))
        dev = dict(sample(500),trainingOnly=False,development=True,promotion=False)
        with TemporaryDirectory() as d:
            root = Path(d)
            def store(a,b):
                pins = {}
                for name,data in (("train",a),("dev",b)):
                    raw = json.dumps(data).encode()
                    (root/name).write_bytes(raw)
                    pins[name] = sha256(raw).hexdigest()
                return patch("ark_joint_progress.TRAINING_REPORTS",pins)
            self.assertFalse(specialized(root)["checked"])
            with store(train,dev):
                result = specialized(root)
                self.assertTrue(result["checked"])
                self.assertEqual(result["development"]["guarded"],498)
                self.assertFalse(result["deployed"])
                self.assertNotIn("reviewCandidate",result)
                (root/"dev").write_bytes(b"{}")
                self.assertFalse(specialized(root)["checked"])
            for bad in (dict(deviceInputs=1),dict(deployed=True),dict(independent=True),
                        dict(promotion=True),dict(trainingOnly=True),dict(results=train["results"])):
                with store(train,dict(dev,**bad)):
                    self.assertFalse(specialized(root)["checked"])

    def test_joint_100_is_minor_ten_and_cannot_be_reused_by_one_point_zero(self):
        for version, number in (("0.9.9", "099"), ("0.10.0", "100"), ("0.10.1", "101"), ("0.10.2", "102"), ("0.10.3", "103"), ("0.10.4", "104"), ("0.10.5", "105"), ("0.10.6", "106"), ("0.10.7", "107"), ("0.10.8", "108"), ("0.10.9", "109"), ("0.11.0", "110"), ("0.11.1", "111"), ("0.11.2", "112"), ("0.11.3", "113"), ("0.11.4", "114"), ("0.11.5", "115"), ("0.11.6", "116"), ("0.11.7", "117"), ("0.11.8", "118"), ("0.11.9", "119"), ("0.12.0", "120"), ("0.12.1", "121"), ("0.12.2", "122"), ("0.12.3", "123"), ("0.12.4", "124"), ("0.12.5", "125"), ("0.12.6", "126"), ("0.12.7", "127"), ("0.12.8", "128"), ("0.12.9", "129"), ("0.13.0", "130"), ("0.13.1", "131"), ("0.13.2", "132"), ("0.13.3", "133"), ("0.13.4", "134"), ("0.13.5", "135"), ("0.13.6", "136"), ("0.13.7", "137"), ("0.13.8", "138"), ("0.13.9", "139")):
            self.assertEqual(_joint_number(version), number)
        for bad in ("1.0.0", "0.1.00", "0.010.0", "0.10", "v0.10.0"):
            with self.assertRaises(ValueError):
                _joint_number(bad)

    def test_bundle_paths_never_overwrite_old_training_evidence(self):
        self.assertEqual(_bundle_dir("104").parts[-2:],("assessment104","bundle"))
        self.assertEqual(_bundle_dir("105").parts[-3:],("builds","Joint105","bundle"))

    def test_ready_details_cover_only_last_consecutive_games(self):
        games=[match(n) for n in range(1,5)]
        for game in games:
            for row in game["rounds"]:
                row["elapsedMs"]=500
        games[0]["rounds"][1].update(marginSec=.1, elapsedMs=9999)
        for index,elapsed in enumerate((600,700,800)):
            games[2]["rounds"][index]["elapsedMs"]=elapsed
        games[3]["rounds"][6]["marginSec"]=1.125
        result=series(games)["readySummary"]
        self.assertEqual((result["games"], result["rounds"], result["p95Ms"]), (3,42,600))
        self.assertEqual(result["slowest"],dict(session="3", round=3, task=3, elapsedMs=800, marginSec=10))
        self.assertEqual(result["leastMargin"],dict(session="4", round=7, task=7, elapsedMs=500, marginSec=1.125))
        games[-1]["accepted"]=False
        self.assertIsNone(series(games)["readySummary"])

    def test_smoke_and_progress_must_refer_to_the_same_bundle(self):
        with TemporaryDirectory() as d, patch("ark_joint_progress.ROOT",Path(d)), patch.dict(
                "os.environ", {"LOCALAPPDATA":d}):
            root=Path(d)
            bundle=root/"runs/desktop/assessment057/bundle"
            bundle.mkdir(parents=True)
            exe="ArkAuto-Joint057-Alliance13-win-x64.exe"
            (root/"启动卫戍助手.cmd").write_text(exe)
            (root/"dist").mkdir()
            (root/"dist"/exe).write_bytes(b"fixture")
            summary=dict(version="0.5.7",exe=exe,passed=True,offline=True,verifiedLive=False,deviceInputs=0,
                         sha256=sha256(b"fixture").hexdigest().upper(),zipSha256="A"*64)
            smoke=dict(passed=True,engine=True,native=True,exe="A"*16+"/ArkAuto.exe")
            def check(s=summary,t=smoke):
                (bundle/"summary.json").write_text(json.dumps(s))
                (bundle/"check.json").write_text(json.dumps(t))
                return collect()["locations"]["singleFile"]
            self.assertFalse(check()["reviewCandidate"])
            for change in (dict(zipSha256="B"*64),dict(version="0.5.6"),dict(deviceInputs=1)):
                with self.assertRaises(ValueError):
                    check(s=dict(summary,**change))
            for change in (dict(passed=False),dict(native=False),dict(engine=False)):
                with self.assertRaises(ValueError):
                    check(t=dict(smoke,**change))

    def test_hidden_result_uses_verified_round_count(self):
        hidden=match(2,settlement="defeat",passedRounds=14,lastRound=15,acceptedRounds=15,readyReceipts=15)
        hidden["rounds"].append(dict(readyTask=15,readyReceipt=True,marginSec=8))
        report=series([match(1),hidden,dict(hidden,session="3",settlement="completed",passedRounds=15,
                      startedAt=match(3)["startedAt"],endedAt=match(3)["endedAt"])])
        self.assertEqual((report["verifiedWins"],report["hiddenAttempts"],report["hiddenWins"]),(3,2,1))
        self.assertTrue(report["reviewCandidate"])

    def test_malformed_reports_cannot_count_or_abort_a_batch(self):
        for invalid in (dict(session=[]),dict(session={}),dict(device=[]),dict(modeId="unknown"),
                        dict(startedAt=5),dict(rounds=None),dict(accepted=1),dict(flags=["operatorAssisted"])):
            with self.subTest(invalid=invalid):
                self.assertEqual(series([match(1),match(2,**invalid),match(3)])["current"],1)
        for bad in (dict(readyTask=2),dict(readyTask=[]),dict(marginSec=float("inf")),
                    dict(marginSec=True),dict(readyReceipt=1)):
            mid=match(2)
            mid["rounds"][0].update(bad)
            self.assertEqual(series([match(1),mid,match(3)])["current"],1)

    def test_unreadable_request_splits_longest_series(self):
        with TemporaryDirectory() as d:
            p=Path(d)
            for n in range(1,5):
                path=p/f"20261226-0{n}0000-00000{n}"
                path.mkdir()
                req=dict(mode="joint",device="pc",session=path.name if n!=2 else [],
                         clientVersion="v0.5.7",buildId="fresh")
                (path/"request.json").write_text(json.dumps(req))
            with patch("ark_joint_progress.audit_sessions",return_value={"sessions":[match(i) for i in (1,3,4)]}):
                report=assess(p,"v0.5.7","fresh")
            self.assertEqual(report["unreadable"],["20261226-020000-000002"])
            self.assertEqual((report["attempts"],report["longest"],report["current"]),(4,2,0))
            self.assertFalse(report["reviewCandidate"])

    def test_counts_series_separately_from_wins(self):
        report=series([match(1),match(2,settlement="defeat"),match(3)])
        self.assertEqual(report["current"],3)
        self.assertEqual(report["verifiedWins"],2)
        self.assertTrue(report["reviewCandidate"])

    def test_breaks_not_hidden(self):
        for change in [dict(build="other"),dict(device="adb"),dict(duplicate=True),dict(modeId="mode_multi_abyss"),
                       dict(operatorAssisted=True),dict(source="replay"),dict(midMatch=True),dict(accepted=False),
                       dict(startedAt=match(1)["startedAt"]),dict(session="1"),dict(readyReceipts=13)]:
            with self.subTest(change=change):
                self.assertFalse(series([match(1),match(2,**change),match(3)])["reviewCandidate"])

    def test_no_cherry_picking_and_no_unverified_tasks(self):
        rows=[match(i) for i in range(1,5)]
        rows[-1]["rounds"][9]["readyTask"]=None
        self.assertEqual(series(rows)["current"],0)
        self.assertEqual(series(rows)["longest"],3)
        self.assertFalse(series(rows)["reviewCandidate"])

    def test_read_only_and_separate_solo(self):
        with TemporaryDirectory() as d:
            p=Path(d)
            self.assertEqual(assess(p,"v0.5.7")["current"],0)
            name="20261226-151010-abc123"
            (p/name).mkdir()
            self.assertEqual(assess(p,"v0.5.7")["unreadable"],[name])
            (p/name/"request.json").write_text(json.dumps({"mode":"solo"}))
            self.assertEqual(assess(p,"v0.5.7")["unreadable"],[])
            self.assertEqual(len(list(p.rglob("*"))),2)


if __name__=="__main__":
    unittest.main()
