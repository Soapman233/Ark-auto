"""Synthetic evidence only. No recording, native engine, model or controller."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ark_shift_receipt import verify


CARD = "chess_char_4_22_a"
TOKEN = "token_10003_cgbird_bird"
ITEM = "chess_item_3_11_e_a"


def fixture(device="pc", *, field="bossLeft", resume=False):
    """Independent, fictional records in a single session's monotonic clock."""
    scope = dict(session="synthetic", game=1, taskId=200000001, commandId="a"*32,
                 device=device, modeId="mode_multi_abyss", stageId="act3autochess_m06",
                 deployField=field, seat=0, round=15)
    base = [[1, "10,5", "UP", "chess", CARD, None],
            [2, "10,6", "RIGHT", "token", TOKEN, 1],
            [3, "11,5", "LEFT", "chess", "chess_char_5_08_b", None]]
    target = deepcopy(base)
    target[0][1:3] = ["11,6", "LEFT"]
    events = [dict(event=name, startMs=start, atMs=end, ok=True) for name, start, end in (
        ("press", 1250, 1300), ("drag", 1490, 1500), ("drag", 1600, 1680),
        ("release", 1790, 1800), ("facing", 3270, 3500))]
    if resume:
        events.append(dict(event="resumeFacing", startMs=3580, atMs=3750, ok=True))
    motion = dict(scope=scope.copy(), events=events, receipt=dict(
        scope=scope.copy(), op="move", uid=1, id=CARD, fromRow=10, fromCol=5, row=11, col=6,
        facing="LEFT", physicalFacing="RIGHT" if field == "bossRight" else "LEFT",
        submitted=True, facingSwipes=1, resumed=resume))

    def image(first):
        # Raw cells have no UID. Explicitly empty is different from missing.
        sha = ("c" if first else "d") * 64
        def cell(cid, direction, gear=None):
            row = dict(frameSha=sha, origin="screen", p_empty=.003, candidateIds=[cid],
                       confidence=.99, dir=direction, dir_confidence=.97)
            if gear is not None:
                row.update(tier_confidence=.992, items=gear, itemScore=.969)
            return row
        cells = {"10,6": cell(TOKEN, "RIGHT"), "11,5": cell("chess_char_5_08_b", "LEFT", []),
                 "10,5" if first else "11,6": cell(CARD, "UP" if first else "LEFT", [ITEM]),
                 "11,6" if first else "10,5": dict(frameSha=sha, origin="screen", p_empty=.995)}
        pieces = []
        for uid, pos, direction, kind, cid, owner in (base if first else target):
            r, c = map(int, pos.split(","))
            pieces.append(dict(uid=uid, id=cid, row=r, col=c, dir=direction, kind=kind,
                               items=[dict(uid=4, id=ITEM)] if uid == 1 else [], ownerUid=owner, count=1))
        hand = [dict(uid=5, kind="chess", id="chess_char_6_01_a", ownerUid=None, count=1, items=[]),
                dict(uid=6, kind="token", id=TOKEN, ownerUid=1, count=1, items=[])] + [None]*8
        ledger = dict(board=pieces, hand=hand, temp=[None]*5, dirtyAreas=[],
                      pendingAction=None, pendingFacing=False, unresolvedSale=False)
        frame = dict(scope=scope.copy(), capturedMs=1000 if first else 4000,
                     observedMs=1100 if first else 4100, inputCount=9 if first else 9+len(events),
                     sha256=sha, origin="screen", actor="self", screen="preparation", blocked=False, conflict=False,
                     round=15, roundScore=.999, hudSec=60 if first else 57, timerScore=.998,
                     deployCount=2, deployScore=.996, cells=cells, ledger=ledger)
        if first:
            frame["layout"] = dict(scope=dict(scope, commandId="b"*32), commandId="b"*32,
                                   confirmedMs=900, confirmed=True, inputCount=9)
        return frame
    return base, target, image(True), motion, image(False)


class ShiftReceiptTests(unittest.TestCase):
    def test_both_devices_and_both_sides(self):
        for device in ("pc", "adb"):
            for field in ("bossLeft", "bossRight"):
                for resumed in (False, True):
                    args = fixture(device, field=field, resume=resumed)
                    original = deepcopy(args)
                    out = verify(*args)
                    self.assertEqual(args, original)
                    self.assertEqual(out["status"], "observed")
                    self.assertEqual(out["scope"], args[3]["scope"])
                    self.assertEqual([out[k] for k in ("source", "target", "uid", "id", "facing")],
                                     [[10, 5], [11, 6], 1, CARD, "LEFT"])
                    self.assertEqual(out["lastGestureMs"], 3750 if resumed else 3500)
                    self.assertEqual(out["minScore"], .969)
                    self.assertEqual(out["deviceInputs"], 0)
                    self.assertTrue(out["offline"])
                    self.assertFalse(out["verifiedLive"])
                    self.assertNotIn("ready", out)
                    self.assertNotIn("ledger", out)
                    args[3]["scope"]["game"] = 2
                    self.assertEqual(out["scope"]["game"], 1)

    def reject(self, *args):
        with self.assertRaises(ValueError):
            verify(*args)

    def changes(self, locate, **changes):
        for name, value in changes.items():
            with self.subTest(key=name, value=value):
                args = fixture()
                locate(args)[name] = value
                self.reject(*args)

    def test_session_task_actor_device_and_mode_are_bound(self):
        for select in (lambda a:a[2]["scope"], lambda a:a[4]["scope"], lambda a:a[3]["receipt"]["scope"]):
            self.changes(select, session="other", game=2, taskId=42, commandId="b"*32,
                         device="adb", modeId="mode_multi_funny", stageId="act3autochess_m01",
                         deployField="bossRight", seat=1, round=14)
        for key, value in (("game", True), ("taskId", False), ("seat", False), ("seat", 2),
                           ("session", ""), ("commandId", "id"), ("round", 14), ("device", "unknown"),
                           ("modeId", "solo"), ("stageId", ""), ("deployField", "normal")):
            args = fixture()
            for record in (*args[2:], args[3]["receipt"]):
                record["scope"][key] = value
            self.reject(*args)

    def test_calibrated_stage_allowlist(self):
        for stage in range(14):
            args = fixture()
            for record in (*args[2:], args[3]["receipt"]):
                record["scope"]["stageId"] = f"act3autochess_m{stage:02d}"
            args[2]["layout"]["scope"]["stageId"] = args[2]["scope"]["stageId"]
            if stage in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12):
                self.assertEqual(verify(*args)["status"], "observed")
            else:
                self.reject(*args)

    def test_no_unverified_layout_or_mixed_frame(self):
        self.changes(lambda a:a[2]["layout"], confirmed=1, confirmedMs=1000, commandId="a"*32, inputCount=7)
        self.changes(lambda a:a[2]["layout"]["scope"], game=2, commandId="e"*32, taskId=200000002)
        for i in (2, 4):
            self.changes(lambda a:a[i], actor="spectator", screen="drag", origin="track", blocked=True,
                         conflict=True, round=14, roundScore=None, deployCount=3, deployScore=.55, timerScore=True)
            self.changes(lambda a:a[i]["ledger"], dirtyAreas=["board"], pendingAction="sale",
                         pendingFacing=True, unresolvedSale=True)
        args = fixture()
        args[4]["sha256"] = args[2]["sha256"]
        for row in args[4]["cells"].values():
            row["frameSha"] = args[2]["sha256"]
        self.reject(*args)
        self.changes(lambda a:a[4]["cells"]["11,6"], frameSha="c"*64, origin="cached")

    def test_missing_fields_never_mean_empty(self):
        for select in (lambda a:a[2], lambda a:a[3], lambda a:a[4], lambda a:a[4]["scope"],
                       lambda a:a[3]["receipt"], lambda a:a[3]["events"][0],
                       lambda a:a[2]["layout"], lambda a:a[2]["cells"]["11,6"],
                       lambda a:a[4]["ledger"], lambda a:a[4]["ledger"]["board"][0],
                       lambda a:a[4]["cells"], lambda a:a[4]["cells"]["11,6"]):
            for k in select(fixture()):
                args = fixture()
                del select(args)[k]
                self.reject(*args)

    def test_visual_identity_occupancy_items_and_direction(self):
        for i, pos in ((2, "11,6"), (4, "10,5")):
            self.changes(lambda a:a[i]["cells"][pos], p_empty=.51, candidateIds=[CARD])
        for i, pos in ((2, "10,5"), (4, "11,6"), (4, "11,5")):
            self.changes(lambda a:a[i]["cells"][pos], candidateIds=[CARD, "chess_char_4_22_b"],
                         p_empty=.99, dir="DOWN", dir_confidence=.94, confidence=float("nan"),
                         tier_confidence=float("inf"), itemScore=-1, items=["chess_item_4_01_e_a"])
        self.changes(lambda a:a[4]["cells"]["10,6"], candidateIds=["token_unknown"])
        for score in (None, False, "0.99", 1.1, .949999):
            self.changes(lambda a:a[4]["cells"]["11,6"], confidence=score)

    def test_changed_inventory_and_ambiguous_cards(self):
        self.changes(lambda a:a[4]["ledger"]["board"][0], uid=True, items=[], dir="RIGHT", kind="token")
        self.changes(lambda a:a[4]["ledger"]["board"][0]["items"][0], uid=9, id="chess_item_4_01_e_a")
        self.changes(lambda a:a[4]["ledger"]["board"][1], ownerUid=3, count=2)
        self.changes(lambda a:a[4]["ledger"]["hand"][1], ownerUid=3, count=2, uid=7)
        self.changes(lambda a:a[4]["ledger"], hand=[None]*10, temp=[None]*6)
        for edit in (dict(uid=4), dict(id=CARD), dict(id="chess_char_4_22_b")):
            args = fixture()
            for f in (args[2], args[4]):
                f["ledger"]["hand"][0].update(edit)
            self.reject(*args)
        args = fixture()
        for f in (args[2], args[4]):
            f["ledger"]["temp"][0] = f["ledger"]["hand"][0]
        self.reject(*args)

    def test_sequence_cannot_hide_sale_or_withdraw(self):
        for name in ("sell", "withdraw", "deploy", "equip", "press", "release", "facing", "resumeFacing"):
            self.changes(lambda a:a[3]["events"][2], event=name)
        self.changes(lambda a:a[3]["events"][1], startMs=1100, atMs=1489, ok=1)
        self.changes(lambda a:a[3]["events"][1], startMs=1500)
        self.changes(lambda a:a[3]["receipt"], op="deploy", uid=True, id="other", row=9, fromCol=3,
                     facing="RIGHT", physicalFacing="RIGHT", submitted=1, facingSwipes=True, resumed=True)
        self.changes(lambda a:a[4], inputCount=15, capturedMs=3500, observedMs=3999, hudSec=30)
        self.changes(lambda a:a[2], observedMs=1250, hudSec=56)
        args = fixture(resume=True)
        args[4]["capturedMs"] = 3750
        self.reject(*args)
        args = fixture()
        args[4]["observedMs"] = 61000
        self.reject(*args)

    def test_equal_endpoints_do_not_cancel_intermediate_actions(self):
        for pair in (("withdraw", "deploy"), ("sell", "buy"), ("equip", "equip")):
            args = fixture()
            args[3]["events"].extend(dict(event=event, startMs=start, atMs=start+25, ok=True)
                                     for event, start in zip(pair, (3560, 3620)))
            args[4]["inputCount"] += 2
            self.reject(*args)
            # Even a truncated event list must agree with both frame counters.
            del args[3]["events"][-2:]
            self.reject(*args)

    def test_only_one_real_move_to_empty_nonblind_tile(self):
        for slot, value in ((0, True), (1, "10,5"), (1, "10,6"), (2, None), (4, "chess_char_4_22_b")):
            args = fixture()
            args[1][0][slot] = value
            self.reject(*args)
        args = fixture()
        args[1][1][1] = "12,4"
        self.reject(*args)
        args = fixture(field="bossRight")
        args[1][0][1] = "9,9"
        with self.assertRaisesRegex(ValueError, "unobservable PC tile"):
            verify(*args)


if __name__ == "__main__":
    unittest.main()
