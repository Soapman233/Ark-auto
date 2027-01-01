"""Synthetic 14-round sales with native click records. No device or game data."""
from copy import deepcopy
from datetime import datetime
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
import desktop_joint_audit as audit
from desktop_sale_evidence import Capture, REQUIRED, unverified
import test_desktop_joint_audit as fixture
from test_desktop_ready_collisions import make_session


def sale_history(session, area, command):
    """Insert one sale before Ready or inside end. Its state is pre-action."""
    rows = deepcopy(session.rows)
    status = deepcopy(session.status)
    piece = dict(kind="chess", uid=37, id="c")
    receipt = dict(name="C", estimated=True, price=1, before=dict(round=1, funds=10),
                   after=dict(round=1, funds=11))
    if area == "hand":
        receipt["handSlot"] = 0
    else:
        receipt.update(row=9, col=4, stageId="map")
    end, following = rows[4], rows[6]
    if command == "direct":
        sale = deepcopy(rows[2])
        sale.update(t=fixture.START+17, action="sell0" if area=="hand" else "sell15",
                    actionId=14 if area=="hand" else 29,
                    commandId="00000000000040008000000000000777", command=dict(name="sell", uid=37),
                    timeLeftSec=57, result=receipt)
        rows.insert(3, sale)
        status["actions"] += 1
        following = end
    else:
        sale = end
        end["result"][command] = [dict(op="sell", uid=37, receipt=receipt)]
    before = sale["state"]["self"]
    before.update(funds=10, hand=[None]*10)
    before["board"][0].update(row=8, col=4)
    if area == "hand":
        before["hand"][0] = piece
    else:
        before["board"].insert(0, dict(piece, row=9, col=4))
        before["deployCount"] = 2
    after = following["state"]["self"]
    after.update(funds=11, hand=[None]*10)
    status["styleStats"] = fixture.synthetic_style_rows(rows)
    return rows, status, before, receipt, after


def matrix():
    """All mutations keep the original successful input and Ready lifecycles."""
    records = []
    with TemporaryDirectory() as tmp, patch.object(fixture, "MULTI", "mode_multi_funny"), \
            patch.object(audit, "_briefing_pool", fixture.synthetic_briefing_pool):
        s = make_session(tmp, "adb")
        bak = s.base/"maa/maafw.bak.1.log.gz"
        raw = gzip.decompress(bak.read_bytes()).splitlines(keepends=True)
        stamp = datetime.fromtimestamp(fixture.START+16, fixture.ZONE).isoformat(" ", timespec="milliseconds")
        fields = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")
        for area, command in (("hand", "direct"), ("board", "direct"),
                              ("hand", "makeRoom"), ("hand", "temp"), ("hand", "tail")):
            node = dict(action="Click", action_id=9000, success=True,
                        name="HandSale.Click" if area=="hand" else "Board.ClickSell")
            event = (f"[{stamp}][INF][Px42][TaskBase::run_action] [data.repeat=1] [result="
                     + json.dumps(node, separators=(",", ":")) + "]\n").encode()
            native = b"".join(raw[:1]+[event]+raw[1:])
            bak.write_bytes(gzip.compress(native, mtime=0))
            cases = {"clean":None, "newCopy":None, "unknownFunds":None, "laterBalance":None,
                     "hand":"soldUidPresent", "board":"soldUidPresent", "temp":"soldUidPresent",
                     "flat":"saleEstimateMismatch", "decrease":"saleEstimateMismatch",
                     "excess":"saleEstimateMismatch"}
            if command == "direct":
                cases.update(empty="saleTargetMismatch", substitute="saleTargetMismatch")
            for key, expected in cases.items():
                rows, status, before, receipt, after = sale_history(s, area, command)
                same = dict(uid=37, id="c", kind="chess")
                if key in ("hand", "newCopy"):
                    after["hand"][9] = dict(same, uid=38 if key=="newCopy" else 37)
                elif key == "board":
                    after["board"].append(dict(same, row=8, col=2))
                    after["deployCount"] += 1
                elif key == "temp":
                    after["temp"] = [same]
                elif key in ("flat", "decrease", "excess"):
                    receipt["after"]["funds"] = {"flat":10, "decrease":9, "excess":12}[key]
                elif key == "unknownFunds":
                    receipt["before"]["funds"] = receipt["after"]["funds"] = None
                elif key == "laterBalance":
                    after["funds"] = 7  # A later reading is not the computed receipt.
                elif key == "empty":
                    if area == "hand":
                        before["hand"][0] = None
                    else:
                        before["board"].pop(0)
                        before["deployCount"] = 1
                elif key == "substitute":
                    before[area][0]["uid"] = 99
                (s.path/"status.json").write_text(json.dumps(status), encoding="utf8")
                data = "".join(json.dumps(r)+"\n" for r in rows).encode()
                (s.base/"game00/decisions.jsonl").write_bytes(data)
                (s.path/"worker.log").write_text("".join(
                    json.dumps({k:r[k] for k in fields if k in r})+"\n" for r in rows), encoding="utf8")
                result = audit.audit_session(s.path)
                records.append(dict(area=area, command=command, mutation=key, expected=expected,
                                    decisions=sha256(data).hexdigest(), native=sha256(native).hexdigest(),
                                    **{k:result[k] for k in ("accepted", "continuous", "flags", "readyReceipts")}))
    return records


class SaleEvidenceTests(unittest.TestCase):
    def test_current_hand_sale_scores_and_native_id(self):
        start = fixture.START
        proof = dict(node="HandSale.Click", identityVerified=True, localOnly=False, commandId="m",
                     operatorId="u", actionId=534, taskId=204, recognitionId=419,
                     round=1, uid=10, slot=1, hudSec=51, afterSec=12, spentMs=900,
                     leftMs=50500, requiredMs=17300, scores={k:.95 for k, _ in REQUIRED})
        piece = dict(kind="chess", id="u", uid=10)
        receipt = dict(handSlot=1, before=dict(round=1), after=dict(round=1))
        row = dict(decision="prep", round=1, t=start+5, command=dict(name="sell", uid=10),
                   commandId="m", result=receipt, reserveSec=18.2, handSaleEvidence=proof,
                   state={"self":{"hand":[None, piece]+[None]*8}})
        begin = dict(decision="prep start", round=1, t=start)
        def valid(entry, actions=None, device="adb"):
            return audit._hand_sales_valid([begin, entry], {534:start+4} if actions is None else actions,
                                           device, "mode_multi_abyss")
        self.assertTrue(valid(row))
        self.assertFalse(valid(row, device="pc"))
        self.assertTrue(valid(dict(row, handSaleEvidence=dict(proof, pcPressChecked=True)), device="pc"))
        for actions in ({}, {534:start+8}, {534:start}, {535:start+4}, {534:start+4, 532:start+3}):
            self.assertFalse(valid(row, actions))
        for mut in (dict(localOnly=True), dict(actionId=9), dict(identityVerified=False), dict(round=2),
                    dict(operatorId="other"), dict(commandId="n"), dict(uid=9), dict(slot=2),
                    dict(taskId=False), dict(recognitionId=0), dict(requiredMs=50500), dict(hudSec=40),
                    dict(spentMs=890), dict(afterSec=4), dict(scores=None)):
            self.assertFalse(valid(dict(row, handSaleEvidence=dict(proof, **mut))), mut)
        for k, label in REQUIRED:
            for v in (None, False, True, 1.1, float("nan"), float("inf"), .949):
                scores = dict(proof["scores"], **{k:v})
                self.assertEqual(unverified(scores), label)
                self.assertFalse(valid(dict(row, handSaleEvidence=dict(proof, scores=scores))))
        op = dict(op="sell", uid=10, receipt=receipt)
        second = dict(op, uid=11, receipt=dict(receipt, handSlot=2))
        nested = dict(proof, requiredMs=12200)
        later = dict(nested, uid=11, actionId=535, slot=2)
        end = dict(decision="prep", round=1, command=dict(name="end"), commandId="m", t=start+8,
                   result=dict(makeRoom=[op], tail=[second]), endHandSales=[nested, later])
        actions = {534:start+2, 535:start+3}
        self.assertTrue(valid(end, actions))
        self.assertFalse(valid(end, {534:start+3, 535:start+2}))
        for wrong in ([], [proof], [later, proof], [proof, proof], [proof, later, later], None):
            self.assertFalse(valid(dict(end, endHandSales=wrong), actions))

    def test_native_hand_id_only_for_success_in_window(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            lines = []
            for offset, aid, pid, name, ok in (
                (-3, 6, 42, "HandSale.Click", True), (1, 7, 42, "HandSale.Click", True),
                (2, 8, 42, "Board.ClickSell", True), (3, 9, 41, "HandSale.Click", True),
                (4, 10, 42, "HandSale.Click", False)):
                when = datetime.fromtimestamp(fixture.START+offset, fixture.ZONE).isoformat(" ", timespec="milliseconds")
                node = dict(action="Click", name=name, action_id=aid, success=ok)
                lines.append(f"[{when}][INF][Px{pid}][TaskBase::run_action] [data.repeat=1] [result="
                             + json.dumps(node, separators=(",", ":")) + "]\n")
            (path/"maafw.log").write_text("".join(lines), encoding="utf8")
            collected = {}
            audit.native_events(path, 42, fixture.ZONE, "adb", set(), (fixture.START, fixture.START+7),
                                check_sales=True, check_shop_inputs=True, hand_actions=collected)
            self.assertEqual(collected, {7:fixture.START+1})

    def test_native_deadline_versions_and_first_end_sale(self):
        # R1 Ready starts at +30. The initial 38 s ends at +68, though HUD
        # tightening leaves just 4.5 s. The first sale completes at +16.
        with TemporaryDirectory() as tmp, patch.object(fixture, "MULTI", "mode_multi_funny"), \
                patch.object(audit, "_briefing_pool", fixture.synthetic_briefing_pool):
            s = make_session(tmp, "adb")
            bak = s.base/"maa/maafw.bak.1.log.gz"
            raw = gzip.decompress(bak.read_bytes()).splitlines(keepends=True)
            fields = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")
            for area, command in (("hand", "direct"), ("board", "direct"), ("hand", "tail")):
                events = []
                for i, sec in enumerate((16, 19) if command == "tail" else (16,)):
                    stamp = datetime.fromtimestamp(fixture.START+sec, fixture.ZONE).isoformat(" ", timespec="milliseconds")
                    node = dict(action="Click", action_id=9000+i, success=True,
                                name="HandSale.Click" if area == "hand" else "Board.ClickSell")
                    events.append((f"[{stamp}][INF][Px42][TaskBase::run_action] [data.repeat=1] [result="
                                   + json.dumps(node, separators=(",", ":")) + "]\n").encode())
                bak.write_bytes(gzip.compress(b"".join(raw[:1]+events+raw[1:]), mtime=0))
                for version in ("v0.7.6", "v0.7.7"):
                    for left in (52.5, 51.91, 51.89):
                        with self.subTest(area=area, command=command, version=version, left=left):
                            rows, status, before, receipt, _ = sale_history(s, area, command)
                            sale = rows[3 if command == "direct" else 4]
                            sale.update(timeLeftSec=left, reserveSec=18.2 if command == "direct" else 18.8)
                            if command == "tail":
                                before["hand"][1] = dict(uid=38, kind="chess", id="d")
                                sale["result"]["tail"].append(dict(op="sell", uid=38,
                                    receipt=dict(handSlot=1, before=dict(round=1), after=dict(round=1))))
                            for name, data in (("request", s.req), ("status", status)):
                                (s.path/(name+".json")).write_text(json.dumps(dict(data, clientVersion=version)),
                                                                  encoding="utf8")
                            (s.base/"game00/decisions.jsonl").write_text(
                                "".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                            (s.path/"worker.log").write_text("".join(
                                json.dumps({k:r[k] for k in fields if k in r})+"\n" for r in rows), encoding="utf8")
                            result = audit.audit_session(s.path)
                            conflict = version == "v0.7.7" and left == 51.89
                            self.assertEqual(result["accepted"], not conflict, result["flags"])
                            self.assertEqual("clockMismatch" in result["rounds"][0]["flags"], conflict)

    def test_non_swap_withdrawal_budget(self):
        t = fixture.START
        command = dict(name="move", uid=5, to=dict(area="hand", idx=0))
        own = dict(deployCount=2, canReady=True)
        move = dict(decision="prep", round=13, t=t+8.5, command=command,
                    state=dict(self=own), reserveSec=15.5, timeLeftSec=18.8)
        ready = dict(decision="prep", round=13, t=t+20.01, command=dict(name="ready"),
                     timeLeftSec=6, reserveSec=16.5)

        def check(before=5.5, after=6, matched=True, **kw):
            row = dict(move, **kw)
            errors = set()
            audit._clock_evidence([row, dict(ready, timeLeftSec=after)], t+19, before, errors, True, 150,
                                  withdrawal_times={id(row):(t+5.8, t+8.48)} if matched else {})
            return errors

        self.assertFalse(check())
        self.assertFalse(check(timeLeftSec=18.61))
        self.assertFalse(check(timeLeftSec=18.5, matched=False))
        self.assertEqual(check(timeLeftSec=18.5), {"clockMismatch"})
        self.assertEqual(check(after=16.4), {"clockMismatch"})
        self.assertEqual(check(reserveSec=15.4), {"invalidReserve"})
        self.assertEqual(check(reserveSec=18.81), {"reserveExhausted"})
        self.assertFalse(check(reserveSec=18.8))
        self.assertFalse(check(reserveSec=18.81, state=dict(self=dict(deployCount=2, canReady=False))))

    def test_sale_binding_does_not_cross_unowned_intervals(self):
        t = fixture.START
        begin = dict(decision="prep start", t=t, round=1)
        end = dict(decision="prep", round=1, t=t+8, command=dict(name="end"),
                   result=dict(tail=[dict(op="sell")]))
        gestures = [(t-1, "sell"), (t+1, "buy"), (t+2, "sell"), (t+9, "sell")]
        self.assertEqual(audit._sale_times([begin, end], gestures), {id(end):(t+2, t+2)})
        self.assertFalse(audit._sale_times([begin, end], gestures+[(t+3, "sell")]))
        self.assertFalse(audit._sale_times([end], gestures))
        for kind in ("prep recovery", "end recovery", "waiting for battle result"):
            self.assertFalse(audit._sale_times([begin, dict(decision=kind, t=t+1), end], gestures))

    def test_whole_match(self):
        records = matrix()
        self.assertEqual(len(records), 54)
        for row in records:
            with self.subTest(area=row["area"], command=row["command"], mutation=row["mutation"]):
                self.assertEqual(row["accepted"], row["expected"] is None, row)
                self.assertEqual(row["continuous"], row["accepted"], row)
                self.assertEqual(row["readyReceipts"], 14, row)
                self.assertEqual(row["flags"], [row["expected"]] if row["expected"] else [])

    def ledger(self, *rows):
        errors = set()
        audit._sale_ledger(rows, errors)
        return errors

    def test_uid_lifetime_and_incomplete_evidence(self):
        sale = dict(decision="prep", round=1, command=dict(name="g.sell", uid=4),
                    result=dict(handSlot=1, after=dict(round=1)))
        later = dict(decision="prep", round=2, command=dict(name="move", uid=4),
                     state=dict(self=dict(hand=[None, dict(uid=4)])), result={})
        self.assertFalse(self.ledger(sale))
        self.assertFalse(self.ledger(later))  # Independent session.
        self.assertFalse(self.ledger(dict(sale, state=dict(self=dict(hand=[None, None])))))
        for boundary in ("match start", "match attached", "match resumed", "disconnect", "match end"):
            self.assertFalse(self.ledger(sale, dict(decision=boundary), later))
        for middle in (dict(decision="prep recovery", round=1, result=dict(continuation="redecide")),
                       dict(decision="prep", round=1, command=dict(name="buy"), result={}),
                       dict(decision="holdings refresh", round=1)):
            self.assertEqual(self.ledger(sale, middle, later), {"soldUidPresent"})
        self.assertFalse(self.ledger(dict(sale, result=dict(submitted=False, after=dict(round=1))), later))

    def test_estimate_invariants(self):
        sale = dict(decision="prep", round=1, command=dict(name="sell", uid=7))
        for before, price, after, valid in ((1, 0, 1, True), (0, 1, 1, True), (0, 1, True, False),
                                             (None, 1, None, True), (2, None, None, True),
                                             (None, 1, 1, False), (2, -1, 1, False), (2, 1, None, False)):
            receipt = dict(estimated=True, price=price, handSlot=0,
                           before=dict(round=1, funds=before), after=dict(round=1, funds=after))
            self.assertEqual(self.ledger(dict(sale, result=receipt)), set() if valid else {"saleEstimateMismatch"})
        # Compact receipts don't claim to have estimated proceeds.
        self.assertFalse(self.ledger(dict(sale, result=dict(submitted=True, action="sell", after=dict(round=1)))))


class SaleCaptureTests(unittest.TestCase):
    class Handle:
        pass

    @staticmethod
    def line(text, score):
        return SimpleNamespace(text=text, score=score, box=[8, 20, 100, 24])

    def frame(self):
        return SimpleNamespace(context=self.ctx, image=self.args.image, results={})

    def put(self, frame, name, text, score):
        frame.results[name] = SimpleNamespace(name=name, algorithm="OCR", hit=True,
                                              filtered_results=[self.line(text, score)])

    def setUp(self):
        self.ctx = self.Handle()
        self.args = SimpleNamespace(image=self.Handle())
        self.capture = Capture(self.ctx, self.args.image)
        self.button_frame, self.hud, self.detail = self.frame(), self.frame(), self.frame()
        self.put(self.button_frame, "Board.CarriedName", "甲", .965)
        self.put(self.hud, "Round.Number", "回合 9", .979)
        self.put(self.hud, "Screen.PrepSeconds", "83", .982)
        self.put(self.detail, "Board.OperatorLevel", "60", .993)
        self.buttons = [self.line("出售", .963)]
        self.names = [self.line("甲", .971)]
        self.rec = SimpleNamespace(name="甲", sell_button=self.button)
        self.detail.rows = self.rows
        self.result = SimpleNamespace()
        self.identity = dict(name="甲", id="b", candidateIds=["b"])
        self.calls = []

    def button(self, frame, buttons):
        self.calls.append("button")
        return buttons[0].box

    def original(self, ctx, args):
        self.calls.append("original")
        self.assertIs(ctx, self.ctx)
        self.assertIs(args, self.args)
        self.rec.sell_button(self.button_frame, self.buttons)
        return self.result

    def rows(self, key, **kw):
        self.calls.append("name")
        self.assertEqual(key, "Board.CarriedName")
        self.assertEqual(kw, {"expected": "name-filter"})
        return self.names

    def read(self, reader, frame):
        self.calls.append("identity")
        self.assertIs(frame, self.detail)
        self.assertIs(frame.rows("Board.CarriedName", expected="name-filter"), self.names)
        return self.identity

    def observe(self, seconds=83):
        button, rows = self.rec.sell_button, self.detail.rows
        self.assertIs(self.capture.original(self.rec, self.original, self.ctx, self.args), self.result)
        self.assertIs(self.rec.sell_button, button)
        self.capture.hud(self.hud, 9, seconds)
        self.assertIs(self.capture.identity(self.read, None, self.detail), self.identity)
        self.assertIs(self.detail.rows, rows)
        self.assertEqual(self.calls, ["original", "button", "identity", "name"])
        return self.capture.scores()

    def test_separate_numeric_scores_only_and_no_extra_calls(self):
        result = self.observe()
        self.assertEqual(result, dict(titleScore=.965, catalogNameScore=.971, levelScore=.993,
                                      buttonScore=.963, roundScore=.979, timerScore=.982))
        result["levelScore"] = None
        self.assertEqual(self.capture.scores()["levelScore"], .993)

    def test_changed_context_or_new_image_discards_entire_record(self):
        for target in ("button_frame", "hud", "detail"):
            for attr in ("context", "image"):
                with self.subTest(frame=target, field=attr):
                    self.setUp()
                    setattr(getattr(self, target), attr, self.Handle())
                    self.assertIsNone(self.observe())

    def test_duplicate_or_missing_rows_have_no_score(self):
        self.names *= 2
        self.buttons *= 2
        self.hud.results.pop("Round.Number")
        self.detail.results["Board.OperatorLevel"].filtered_results *= 2
        result = self.observe(seconds=81)
        self.assertEqual(result, dict(titleScore=.965, catalogNameScore=None, levelScore=None,
                                      buttonScore=None, roundScore=None, timerScore=None))

    def test_invalid_values_and_conflicting_digits_are_not_backfilled(self):
        self.put(self.hud, "Round.Number", "回合1", .999)
        self.put(self.hud, "Screen.PrepSeconds", "8", .99)
        self.put(self.detail, "Board.OperatorLevel", "60", float("nan"))
        self.put(self.button_frame, "Board.CarriedName", "乙", .999)
        self.buttons[0].score = True
        result = self.observe()
        self.assertEqual(result, dict(titleScore=None, catalogNameScore=.971, levelScore=None,
                                      buttonScore=None, roundScore=None, timerScore=None))

    def test_ambiguous_identity_and_repeated_record_do_not_emit(self):
        self.identity["candidateIds"].append("a")
        self.assertIsNone(self.observe())
        self.setUp()
        self.assertIsNotNone(self.observe())
        self.capture.hud(self.hud, 9, 83)
        self.assertIsNone(self.capture.scores())

    def test_reader_without_button_is_still_called_once(self):
        calls = []
        def simple(ctx, args):
            calls.append((ctx, args))
            return self.result
        self.assertIs(self.capture.original(object(), simple, self.ctx, self.args), self.result)
        self.assertEqual(calls, [(self.ctx, self.args)])
        self.hud.results = None
        self.capture.hud(self.hud, 9, None)
        self.assertIs(self.capture.identity(self.read, None, self.detail), self.identity)
        self.assertIsNone(self.capture.scores()["titleScore"])

    def test_restore_and_propagate_original_error(self):
        def fail(*args):
            raise RuntimeError("original error")
        self.rec.sell_button = fail
        with self.assertRaisesRegex(RuntimeError, "original error"):
            self.capture.original(self.rec, self.original, self.ctx, self.args)
        self.assertIs(self.rec.sell_button, fail)
        self.assertIsNone(self.capture.scores())

    def test_no_binding_on_unsupported_context_still_preserves_calls(self):
        self.capture = Capture(object(), object())
        self.assertIsNone(self.observe())


if __name__ == "__main__":
    unittest.main()
