"""A seven-unit standard board, a late purchase, and real desktop policy scores."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
VERSIONS = ("econ-v0.3.0", "econ-v0.3.2")
sys.path[:0] = [str(ROOT / "tests"), str(APP / "tools"), str(KIT)]
AVAILABLE = ((KIT / "runtime/node.exe").is_file()
             and all((KIT / "models/alpha-ark" / v).is_file() for v in VERSIONS))


def normal_board(full=False):
    """Reconstruct a stripped training position using only game catalog IDs."""
    def unit(uid, code, **extra):
        return dict(uid=uid, kind="chess", id="chess_char_" + code, items=[], **extra)

    hand = [None] * 10
    for index, uid, code in ((0, 56, "2_07_b"), (2, 54, "2_20_a"), (7, 47, "2_20_a"),
                             (8, 135, "4_26_a"), (9, 114, "4_23_a")):
        hand[index] = unit(uid, code)
    board = [unit(117, "4_02_b", row=10, col=3, dir="RIGHT"),
             unit(97, "4_18_a", row=11, col=6, dir="RIGHT"),
             unit(70, "5_16_a", row=9, col=3, dir="RIGHT"),
             unit(69, "1_19_b", row=9, col=4, dir="UP"),
             unit(100, "5_18_a", row=12, col=3, dir="RIGHT"),
             unit(115, "4_26_a", row=11, col=7, dir="LEFT"),
             unit(137, "5_11_a", row=9, col=8, dir="RIGHT")]
    board[2]["items"] = ["chess_item_2_09_e_a", "chess_item_4_09_e_a"]
    if full:
        board.append(unit(118, "6_07_a", row=9, col=9, dir="RIGHT"))
    temp = [None] * 4 + [dict(uid=58, kind="item", id="chess_item_3_04_e_a", items=[])]
    slots = [dict(id="chess_char_" + code, kind="chess", price=price, sold=False)
             for code, price in (("4_25_a", 3), ("5_01_a", 4), ("3_01_a", 3),
                                 ("3_03_a", 3), ("6_11_a", 4))]
    slots.append(dict(id="chess_item_4_12_e_a", kind="item", price=2, sold=False))
    for slot in slots:
        slot.update(baseId=slot["id"], isGolden=False)
    bonds = [dict(bondId=k + "Ship", layers=n, count=count, active=count > 1) for k, n, count in
             (("lethania", 54, 3), ("preci", 0, 1), ("swift", 2, 1),
              ("indom", 0, 1), ("doc", 0, 1), ("arcane", 51, 4))]
    if full:
        bonds.insert(0, dict(bondId="victoriaShip", layers=0, count=1, active=False))
    own = dict(hand=hand, board=board, temp=temp, bandId="band_jesica", bonds=bonds,
               deployCount=len(board), deployCap=8, canReady=True, lp=22, funds=3 if full else 4,
               shop=dict(level=6, slots=slots, rewardPhase=False, rewardOffer=None))
    return dict(config=dict(modeId="mode_multi_funny"), self=own,
                match=dict(stageId="act3autochess_m01", round=12, bossId="boss_12",
                           disabledBonds=["deputShip", "preciShip"]))


@unittest.skipUnless(AVAILABLE, "local desktop policy and engine required")
class PurchaseFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_desktop_shop_field as fx
        from harness.catalog import NEWSIM_CATALOG
        cls.fx = fx
        cls.addClassCleanup(os.chdir, Path.cwd())
        os.chdir(KIT)
        cls.catalog = fx.load(NEWSIM_CATALOG)
        styles = json.loads((APP / "client/data/styles.json").read_bytes())
        cls.style = next(x for x in styles if x["id"] == "leithanien")

    @contextmanager
    def model(self, version):
        from harness import live
        import desktop_alpha
        fx = self.fx
        report = NS(doc=dict(state="offline", message=""))
        report.write = lambda *args, **kw: report.doc.update(kw)
        weight = KIT / "models/alpha-ark" / version
        with (desktop_alpha.bind(live, KIT, version, report),
              patch.multiple(fx, create=True, model=weight, catalog=self.catalog,
                             interrupted_id="0" * 32, checkpoint_backend=live.checkpoint_backend)):
            backend = live.checkpoint_backend(weight)
            sc = fx.dc.DesktopSidecar(str(fx.settings("paths").newsim_engine),
                                      version=fx.NEWSIM_VERSION, **backend.engine_options)
            try:
                yield sc
                self.assertIs(report.doc["alphaModelLoaded"], True)
                self.assertEqual(report.doc["alphaModelSha256"], desktop_alpha.HASHES[version])
            finally:
                sc.close()
                sc.p.wait(timeout=10)
                sc.p.stdin.close()
                sc.p.stdout.close()

    def worker(self, sc, pc, seconds, full=False):
        from harness.planning.rules import Rules
        fx = self.fx
        with patch.object(fx, "source", normal_board(full), create=True):
            w = fx.Worker(sc, "missing_rescan")
        w.preparation_view = fx.Live.preparation_view.__get__(w)
        w._unconfirmed_card = None
        w._recovery_attempts.clear()
        w._shop_open = full
        w.command = w.row = None
        w.guard.pc = pc
        w.clock = fx.JointClock(pc=pc)
        w.style = deepcopy(self.style)
        w.rules = Rules(w.gd)
        w.req.update(device="pc" if pc else "adb", style=w.style["id"])
        w.state.round = w.state.prep_round = w.state.clock_round = w.state.holdings_round = 12
        w.state.shop_level = 6
        w.state.actions = 14 if full else 15
        w.state.incomplete_bonds = w.observed["match"]["disabledBonds"]
        w.state._deadline = seconds
        for item, uid in zip(w.track.board["9,3"].items, (19, 80), strict=True):
            item.uid = uid
        w.observed["self"].update(w.track.to_screen(include_overflow=True)["self"])
        w.backend.turn = (0, 12)
        w.backend.counts = dict(buys=3, sells=3 if full else 4, refreshes=4)
        w.backend.fielded = {118, 136, 137}
        w.backend.benched = {56}
        self.assertEqual(w.track.deployed_chess_count(), 8 if full else 7)
        return w

    def predict(self, w):
        import desktop_replacement
        request = self.fx.dc.Sidecar.request
        calls = []
        def capture(sc, op, view, **kwargs):
            raw = request(sc, op, view, **kwargs)
            calls.append((op, deepcopy(raw)))
            return raw

        seq = w.sc.seq
        with (patch.object(self.fx.dc.Sidecar, "request", capture),
              patch.object(desktop_replacement, "perf_counter", return_value=0.),
              patch.object(time, "perf_counter", return_value=0.)):
            w.io_decide()
        self.assertEqual((w.sc.seq - seq, len(calls)), (1, 1))
        self.assertEqual(calls[0][0], "alphaArk")
        self.assertEqual(w.row["state"]["self"]["deployField"], "normal")
        return calls[0][1]

    def test_sidecar_cannot_supply_local_preview(self):
        side = self.fx.dc.Sidecar
        request = side.request
        def injected(*args, **kwargs):
            raw = request(*args, **kwargs)
            raw["alliance13"] = dict(plan="alliance-13", accepted=False, score="bad")
            return raw
        with self.model("econ-v0.3.2") as sc:
            self.predict(self.worker(sc, False, 20.077))
            w = self.worker(sc, False, 20.077)
            with patch.object(side, "request", injected), self.assertRaisesRegex(
                    self.fx.dc.SidecarError, "试评来源"):
                self.predict(w)

    def test_passive_preview_preserves_pc_purchase_fallback(self):
        import desktop_replacement as replacement
        import desktop_squad as squad
        import desktop_policy_receipt as receipts
        styles = json.loads((APP / "client/data/styles.json").read_bytes())
        with self.model(VERSIONS[1]) as sc, patch.object(squad, "perf_counter", return_value=0.):
            for sid, funds, seconds, scored in (("court", 4, 21., 0), ("precision", 6, 24.1, 1)):
                view = normal_board()
                view["self"].update(bandId="band_bonus", funds=funds)
                view["config"]["modeId"] = "mode_multi_abyss"
                view["match"]["round"] = 6
                pairs = []
                for enabled in (False, True):
                    with patch.object(sys.modules[__name__], "normal_board", return_value=view):
                        w = self.worker(sc, True, seconds)
                    w._shop_open = True
                    w.req.update(style=sid, alliance13=enabled, round=6)
                    w.style = next(x for x in styles if x["id"] == sid)
                    w.state.round = w.state.prep_round = w.state.clock_round = w.state.holdings_round = 6
                    w.backend.turn = (0, 6)
                    w.report = NS(doc={})
                    w.report.write = lambda *args, **kw: w.report.doc.update(kw)
                    w.squad10 = squad.load(w.req, w.style, w.report)
                    raw = self.predict(w)
                    result = w.row["alphaArk"]
                    self.assertEqual(w.command["name"], "move")
                    self.assertEqual(raw["action"], {"kind": "buy", "idx": 1})
                    self.assertEqual(w.report.doc.get("alliance13Scored", 0), scored if enabled else 0)
                    self.assertTrue(replacement.valid_record(w.row, "pc"))
                    self.assertEqual(receipts.receipt(w.row, "test", 1)["source"], "fillBeforeBuy")
                    pairs.append((raw["count"], raw["probability"], raw["fieldBackup"],
                                  w.command, w.row["reserveSec"], result["fillBeforeBuy"]))
                self.assertEqual(*pairs)
                if scored:
                    self.assertIs(result["alliance13"]["accepted"], False)
                    for edit in (dict(sha256="invalid"),dict(score=True),dict(score=float("inf")),
                                 dict(style="unknown"),dict(round=6.0)):
                        bad=deepcopy(w.row)
                        bad["alphaArk"]["alliance13"].update(edit)
                        self.assertFalse(replacement.valid_record(bad, "pc"))
                    for key, change in (("config",dict(modeId="mode_multi_normal")),
                                        ("self",dict(bandId="band_bond"))):
                        bad=deepcopy(w.row)
                        bad["state"][key].update(change)
                        self.assertFalse(replacement.valid_record(bad, "pc"))
                    result["alliance13"]["accepted"] = True
                    self.assertFalse(replacement.valid_record(w.row, "pc"))
                else:
                    self.assertEqual(raw["squadProposal"]["skip"], "noProposal")
                    result["squad10"] = dict(accepted=True)
                    self.assertFalse(replacement.valid_record(w.row, "pc"))

    def test_real_purchase_window(self):
        import desktop_replacement
        for version in VERSIONS:
            with self.model(version) as sc:
                for pc in (False, True):
                    move = 17.2 if pc else 16.5
                    for seconds in (45., 24.101, 24.1, 20.077, move + 1, 12.):
                        with self.subTest(version=version, pc=pc, seconds=seconds):
                            w = self.worker(sc, pc, seconds)
                            raw = self.predict(w)
                            self.assertEqual(raw["action"], dict(kind="buy", idx=1))
                            self.assertEqual(raw["count"], 42)
                            self.assertEqual(w.track.deployed_chess_count(), 7)
                            self.assertEqual(w.backend.benched, {56})
                            self.assertEqual(w.backend.counts, dict(buys=4 if seconds > 24.1 else 3,
                                                                   sells=4, refreshes=4))
                            result = w.row["alphaArk"]
                            self.assertNotIn("fieldBackup", result)
                            if seconds > 24.1:
                                self.assertEqual(w.command, dict(name="buy", slot=1))
                            elif seconds <= move + 1:
                                self.assertEqual(w.command, dict(name="ready"))
                            else:
                                self.assertEqual(w.command, dict(name="move", uid=135, dir="RIGHT",
                                                               to=dict(area="board", row=9, col=9)))
                                self.assertEqual(self.fx._request(w)["sourceIndex"], 8)
                                self.assertEqual(w.backend.fielded, {118, 136, 137, 135})
                                info, alt = result["fillBeforeBuy"], raw["fieldBackup"]
                                self.assertEqual(info["original"], raw["action"])
                                self.assertEqual(info["originalProbability"], raw["probability"])
                                self.assertEqual(result["probability"], alt["probability"])
                                self.assertEqual(result["action"], alt["action"])
                                self.assertEqual(info["fields"], 4)
                                self.assertEqual(info["moveSec"], move)
                                self.assertEqual(info["window"]["reserveSec"], 24.1)
                                self.assertTrue(desktop_replacement.valid_record(w.row, w.req["device"]))
                                info["window"]["slot"] = 4
                                self.assertFalse(desktop_replacement.valid_record(w.row, w.req["device"]))
                                continue
                            self.assertNotIn("fillBeforeBuy", result)
                            self.assertEqual(w.backend.fielded, {118, 136, 137})
                    for case in ("move_history", "pending", "previous", "unscanned"):
                        with self.subTest(version=version, pc=pc, case=case):
                            w = self.worker(sc, pc, 20.077)
                            if case == "move_history":
                                w.state.move_history = [dict(round=12)]
                            else:
                                rnd = 12 if case == "pending" else 11
                                w._unconfirmed_card = (0, rnd, 6, 1, "chess_char_5_01_a", 4)
                                if case == "unscanned":
                                    w.state.holdings_round = 11
                            if case == "pending":
                                with self.assertRaisesRegex(RuntimeError, "已阻止重复购卡"):
                                    self.predict(w)
                                self.assertEqual(w.backend.fielded, {118, 136, 137})
                                continue
                            raw = self.predict(w)
                            self.assertEqual("fieldBackup" in raw, case == "previous")
                            self.assertEqual(w.command["name"], "move" if case == "previous" else "ready")
                            self.assertEqual(w.backend.counts["buys"], 3)

    def test_full_board_sale(self):
        for version in VERSIONS:
            with self.model(version) as sc:
                for pc in (False, True):
                    reserve = 37.9 if pc else 35.8
                    for seconds in (26.277, reserve, 65.):
                        with self.subTest(version=version, pc=pc, seconds=seconds):
                            w = self.worker(sc, pc, seconds, full=True)
                            raw = self.predict(w)
                            self.assertEqual(raw["action"], dict(kind="sell", uid=118))
                            self.assertEqual(w.track.deployed_chess_count(), 8)
                            window = w.row["replacementWindow"]
                            self.assertIn("fundedPurchase", window)
                            self.assertEqual(window["fundedPurchase"]["slot"], 1)
                            self.assertEqual(window["buySec"], 12.1)
                            self.assertEqual(window["reserveSec"], reserve)
                            self.assertEqual(w.backend.counts["sells"], 4 if seconds == 65. else 3)
                            self.assertEqual(w.command, dict(name="sell", uid=118) if seconds == 65.
                                             else dict(name="ready"))
                    # The same board with sold-out offers gives both policies a real refresh.
                    for seconds in (12., 65.):
                        with self.subTest(version=version, pc=pc, sold_out=seconds):
                            w = self.worker(sc, pc, seconds, full=True)
                            for slot in w.observed["self"]["shop"]["slots"]:
                                slot["sold"] = True
                            self.assertEqual(self.predict(w)["action"], dict(kind="refresh"))
                            self.assertEqual(w.command["name"], "ready" if seconds == 12. else "refresh")
                            self.assertEqual(w.backend.counts["refreshes"], 4 if seconds == 12. else 5)


if __name__ == "__main__":
    unittest.main()
