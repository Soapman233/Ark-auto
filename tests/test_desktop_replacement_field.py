"""Replay a historical R6 sale against both local AlphaArk checkpoints, offline."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
ARCHIVE = ROOT/"runs/desktop/joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"
sys.path[:0] = [str(ROOT/"tests"), str(APP/"tools"), str(KIT)]


@unittest.skipUnless(ARCHIVE.is_file() and (KIT/"runtime/node.exe").is_file(), "local replay unavailable")
class ReplacementFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_desktop_shop_field as fixture
        cls.fx = fixture
        cls.addClassCleanup(os.chdir, Path.cwd())
        os.chdir(KIT)
        rows = [json.loads(x) for x in ARCHIVE.read_text("utf8").splitlines()]
        cls.sale = rows[42]
        # Before the archived sell: two buys, seven refreshes, no removals.
        prior = [r["command"]["name"] for r in rows[:42]
                 if r.get("round")==6 and r.get("decision")=="prep"]
        assert len(prior)==9 and prior.count("buy")==2 and prior.count("refresh")==7
        assert cls.sale["command"]==dict(name="sell",uid=7)
        cls.catalog = fixture.load()

    @contextmanager
    def model(self, version="econ-v0.3.2", *, accepted=True):
        from harness import live
        import desktop_alpha
        fx = self.fx
        weight = KIT/"models/alpha-ark"/version
        report = NS(doc={"state":"offline","message":""})
        report.write = lambda *args, **kw:report.doc.update(kw)
        with (desktop_alpha.bind(live,KIT,version,report),
              patch.multiple(fx, create=True, source=self.sale["state"], catalog=self.catalog,
                             interrupted_id=self.sale["commandId"], model=weight,
                             checkpoint_backend=live.checkpoint_backend)):
            backend = live.checkpoint_backend(weight)
            sc = fx.dc.DesktopSidecar(str(fx.settings("paths").newsim_engine),
                                       version=fx.NEWSIM_VERSION, **backend.engine_options)
            try:
                yield sc
                self.assertIs(report.doc["alphaModelLoaded"],accepted)
                self.assertEqual(report.doc["alphaModel"],version)
            finally:
                sc.close()
                sc.p.wait(timeout=8)
                sc.p.stdin.close()
                sc.p.stdout.close()

    def worker(self, sc, seconds, pc=False):
        fx = self.fx
        w = fx.Worker(sc, "missing_rescan")
        w._unconfirmed_card = None
        w._recovery_attempts.clear()
        w.command = w.row = None
        w.state.round = w.state.prep_round = w.state.clock_round = w.state.holdings_round = 6
        w.state.shop_level = 2
        w.state.actions = 9
        w.backend.turn = (0,6)
        w.backend.counts = dict(buys=2,sells=0,refreshes=7)
        w.req["device"] = "pc" if pc else "adb"
        w.guard.pc = pc
        w.clock = fx.JointClock(pc=pc)
        w.state._deadline = perf_counter()+seconds
        self.assertEqual(w.track.deployed_chess_count(),7)
        self.assertEqual(w.observed["self"]["deployCap"],8)
        return w

    def predict(self, w, mutate=None):
        sidecar = self.fx.dc.Sidecar
        request = sidecar.request
        records = []
        def capture(sc, op, view, **kw):
            result = request(sc,op,view,**kw)
            records.append((op,kw.get("jointFillBeforeRemoval"),deepcopy(result)))
            if mutate:
                mutate(result)
            return result
        seq = w.sc.seq
        try:
            with patch.object(sidecar,"request",capture):
                w.io_decide()
        finally:
            self.assertEqual(w.sc.seq-seq,1)
            self.assertEqual(len(records),1)
        self.assertEqual(records[0][0],"alphaArk")
        return records[0][1:]

    def test_real_top_sale_and_field_from_one_prediction(self):
        for version in ("econ-v0.3.0","econ-v0.3.2"):
            with self.model(version) as sc:
                for pc in (False,True):
                    for seconds in (60,21,12):
                        with self.subTest(version=version,pc=pc,seconds=seconds):
                            w = self.worker(sc,seconds,pc)
                            enabled, raw = self.predict(w)
                            self.assertIs(enabled,True)
                            self.assertEqual(raw["action"],{"kind":"sell","uid":7})
                            self.assertEqual(raw["count"],29)
                            self.assertEqual(raw["fieldBackup"]["fields"],2)
                            if version=="econ-v0.3.0":
                                self.assertAlmostEqual(raw["probability"],self.sale["alphaArk"]["probability"],5)
                            result = w.row["alphaArk"]
                            self.assertNotIn("fieldBackup",result)
                            if seconds!=21:
                                self.assertEqual(w.backend.counts["sells"],int(seconds==60))
                                self.assertNotIn("fillBeforeRemoval",result)
                                self.assertEqual(w.command, self.sale["command"] if seconds==60 else {"name":"ready"})
                                self.assertEqual(w.backend.fielded,set())
                                continue
                            alt, info = raw["fieldBackup"], result["fillBeforeRemoval"]
                            self.assertEqual(info["original"],raw["action"])
                            self.assertEqual(info["originalProbability"],raw["probability"])
                            self.assertEqual(result["probability"],alt["probability"])
                            self.assertEqual(result["action"],alt["action"])
                            self.assertEqual(info["selectedIndex"],alt["selectedIndex"])
                            self.assertEqual(info["originalIndex"],alt["originalIndex"])
                            self.assertLess(info["moveSec"]+1,info["leftSec"])
                            self.assertLessEqual(info["leftSec"],info["window"]["reserveSec"])
                            self.assertEqual(w.command,dict(name="move",uid=12,dir="RIGHT",
                                                          to=dict(area="board",row=9,col=8)))
                            self.assertEqual(self.fx._request(w)["sourceIndex"],8)
                            self.assertEqual(w.backend.counts,dict(buys=2,sells=0,refreshes=7))
                            self.assertEqual((w.backend.fielded,w.backend.benched),({12},set()))
                            import desktop_replacement
                            self.assertTrue(desktop_replacement.valid_record(w.row,w.req["device"]))
                            info["index"][0]["act"]["uid"] = 99
                            info["index"][-1]["act"]["uid"] = 99
                            self.assertFalse(desktop_replacement.valid_record(w.row,w.req["device"]))
                            self.assertEqual(w.track.deployed_chess_count(),7)
                            self.assertEqual(w.row["reserveSec"],17.2 if pc else 16.5)

    def test_invalid_or_stale_live_proposals_cannot_be_used(self):
        with self.model(accepted=False) as sc:
            for case in ("occupied","foreign","duplicate","changed_turn","expired","counts","same_index","nan",
                         "other_legal","other_index","layout","alliance"):
                with self.subTest(case=case):
                    w = self.worker(sc,21)
                    def mutate(result):
                        alt = result["fieldBackup"]
                        if case=="occupied":alt["action"]["to"].update(row=9,col=3)
                        if case=="foreign":alt["action"]["uid"]=7
                        if case=="duplicate":w.track.hand[9].uid=12
                        if case=="changed_turn":w.state.round+=1
                        if case=="expired":w.state._deadline-=6
                        if case=="counts":w.backend.counts["buys"]+=1
                        if case=="same_index":alt["selectedIndex"]=alt["originalIndex"]
                        if case=="other_legal":alt["action"]["uid"]=11
                        if case=="other_index":alt["selectedIndex"]=0
                        if case=="layout":w.req["finishLayoutOnly"]=True
                        if case=="alliance":w.req["alliance13"]=True
                        if case=="nan":alt["probability"]=float("nan")
                    with self.assertRaises(RuntimeError):
                        self.predict(w,mutate)
                    self.assertEqual(w.backend.fielded,set())
                    self.assertEqual(w.backend.counts["sells"],0)

    def test_not_eligible_no_backup_requested(self):
        with self.model() as sc:
            for case in ("alliance","pending","held","history"):
                with self.subTest(case=case):
                    w = self.worker(sc,21)
                    if case=="alliance":w.req["alliance13"]=True
                    if case=="pending":w._unconfirmed_card=(0,6,2,0,"test",2)
                    if case=="held":w.state.dirty_areas=["hand"]
                    if case=="history":w.state.move_history=[dict(round=6)]
                    enabled, raw = self.predict(w)
                    self.assertIsNone(enabled)
                    self.assertNotIn("fieldBackup",raw)
                    self.assertNotIn("fillBeforeRemoval",w.row["alphaArk"])
                    self.assertEqual(w.command,{"name":"ready"})


if __name__=="__main__":
    unittest.main()
