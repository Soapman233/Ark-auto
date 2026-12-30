"""Synthetic log fixtures and read-only negative controls. No device imports."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)) / "tools"))
from desktop_joint_audit import (MODES, _deployment_fallback, _early_layout, _round, _settlement,
                                 audit_session, audit_sessions, native_events, prep_limit)
from desktop_joint import scan_window


ZONE = timezone(timedelta(hours=8))
MULTI = "mode_multi_abyss"
START = 1_797_863_000.0


class Session:
    def __init__(self, root, name="example", *, offset=0, device="pc", scan=True, outcome="completed", rounds=14):
        self.path = Path(root)/name
        self.base = self.path/"live/alpha-ark"
        (self.base/"game00").mkdir(parents=True)
        (self.base/"maa").mkdir()
        (self.path/"started").touch()
        t = START + offset
        self.req = dict(session=name, start="jointBriefing", mode="joint", device=device,
                        clientVersion="0.3.9", buildId="offline-fixture", commander="band_bonus")
        end = t+230+(rounds-2)*100
        self.status = dict(self.req, state="done", pid=42, actions=rounds+1, readyRounds=list(range(1,rounds+1)),
                           earlyReady=rounds-1,
                           readyEvidence="same-round-v1", timedReady=rounds, minReadyMarginSec=18.5,
                           round=rounds, updatedAt=datetime.fromtimestamp(end+1, ZONE).isoformat(),
                           outcome=outcome, passedRounds=rounds if outcome == "completed" else rounds-1)
        def state(rnd):
            return dict(config={"modeId":MULTI}, match={"round":rnd, "stageId":"map"},
                        self=dict(deployCount=1, deployCap=8, board=[dict(kind="chess", uid=2)],
                                  canReady=True, bandId="band_bonus"))
        self.rows = [
            dict(t=t, decision="match start", action=dict(mode=MULTI, band="band_bonus")),
            dict(t=t+4, decision="prep start", round=1),
            dict(t=t+9, decision="prep", round=1, state=state(1), commandId="refresh1",
                 action="refresh", command=dict(name="refresh"), timeLeftSec=60, reserveSec=16.5,
                 result=dict(action="refresh", clicked=True, after=dict(round=1))),
            dict(t=t+32, decision="starting battle", round=1, readyTiming=dict(beforeSec=38, elapsedMs=2000)),
            dict(t=t+32.02, decision="prep", round=1, state=state(1), commandId="end1",
                 action="end", command=dict(name="end"), timeLeftSec=51, reserveSec=18.8,
                 result=dict(ready=dict(startedRound=1, submitted=True, readyProof=dict(
                     round=1, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False)))),
            dict(t=t+198, decision="starting battle", round=2, readyTiming=dict(beforeSec=19, elapsedMs=500)),
            dict(t=t+198.01, decision="prep", round=2, command=dict(name="ready"), action="ready",
                 decisionSource="scan-clock", deployed=8, stageId="map", reserveSec=30, timeLeftSec=19,
                 start=True, funds=0,
                 result=dict(startedRound=2, submitted=True, readyProof=dict(
                     round=2, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False))),
            dict(t=end, decision="match end", screen="matchEnded", round=rounds, result=dict(outcome=outcome,
                 passedRounds=self.status["passedRounds"]))]
        if not scan:
            self.rows[6].update(commandId="clock2", decisionSource="clock", state=state(2))
        for r in self.rows:
            r["mode"] = "auto"
        gesture = "LongPressKey" if device == "pc" else "Click"
        self.native = [(t+8, "Shop.RefreshKnown", gesture), (t+31, "Battle.ClickReady", gesture),
                       (t+197.8, "Battle.ClickReady", gesture)]
        for rnd in range(3, rounds+1):
            at = t + 198 + (rnd-2)*100
            self.rows[-1:-1] = [
                dict(t=at, mode="auto", decision="starting battle", round=rnd,
                     readyTiming=dict(beforeSec=19, elapsedMs=500)),
                dict(t=at+.01, mode="auto", decision="prep", round=rnd, commandId=f"clock{rnd}",
                     command=dict(name="ready"), action="ready", decisionSource="clock", timeLeftSec=19, reserveSec=30,
                     state=state(rnd), result=dict(startedRound=rnd, submitted=True, readyProof=dict(
                         round=rnd, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False)))]
            self.native.append((at-.2, "Battle.ClickReady", gesture))

    def life_zero(self):
        rnd = self.status["round"]
        end = self.rows[-1]["t"] - 10
        proof = dict(round=rnd, phase="end", endSource="settlement", endLife=0, outcome="failed",
                     modeId=MULTI, endedAt=end, lastLife=0, lastLifeAt=end)
        self.rows.insert(-1, dict(t=end+.05, mode="auto", decision="boss timing", screen="battle",
                                  round=rnd, result=proof))
        return proof

    def run(self, *, rotate=False):
        for name, data in (("request", self.req), ("status", self.status)):
            (self.path/(name+".json")).write_text(json.dumps(data), encoding="utf8")
        text = "".join(json.dumps(row)+"\n" for row in self.rows)
        (self.base/"game00/decisions.jsonl").write_text(text, encoding="utf8")
        (self.path/"worker.log").write_text("worker\n"+text, encoding="utf8")
        native = []
        for i, (at, name, action, *success) in enumerate(self.native):
            when = datetime.fromtimestamp(at, ZONE).isoformat(" ", timespec="milliseconds")
            detail = dict(action=action, action_id=i+1, name=name, success=success[0] if success else True)
            native.append(f'[{when}][INF][Px42][TaskBase::run_action] [data.repeat=1] [result='
                          +json.dumps(detail, separators=(",", ":"))+"]\n")
        if rotate:
            with gzip.open(self.base/"maa/maafw.bak.1.log.gz", "wb") as stream:
                stream.write("".join(native[:2]).encode())
            native = native[2:]
        (self.base/"maa/maafw.log").write_text("".join(native), encoding="utf8")
        return audit_session(self.path)


def synthetic_briefing_pool():
    """Public tests exercise the audit contract without ArkHarness or its card data."""
    from types import SimpleNamespace as NS
    cards = {"a": {"name":"A"}, "b": {"name":"B"}, "c": {"name":"C"}}
    gd = NS(raw=dict(chess=cards, bonds={"first":{"isCore":True}, "other":{"isCore":True}, "off":{}}),
            mode_inactive_bonds={"off"}, chess=cards.get)
    rules = NS(gd=gd, pool_initial=lambda disabled: cards, plan=NS(playable=lambda *args: True))
    catalog = [dict(id="leithanien", name="first", status="rules", main="first", core=["A","B"]),
               dict(id="yan", name="other", status="rules", main="other", core=["C"])]
    return gd, rules, catalog


def synthetic_style_rows(rows, disabled=(), chosen="leithanien"):
    total = 0
    for row in rows:
        if row.get("decision") == "prep" and row.get("state"):
            row["state"]["match"].update(disabledBonds=sorted(["off", *disabled]),
                                         drawnDisabledBonds=sorted(disabled), bondChoice=None)
            row["styleCheck"] = dict(style=chosen, kind="idle", coreSold=None, visibleCore=[], unavailableCore=[])
            total += 1
    return {chosen: dict(idle=total)}


class AuditTests(unittest.TestCase):
    def recovered(self, name):
        s = self.example(name)
        s.req["clientVersion"] = s.status["clientVersion"] = "0.3.7"
        s.status.update(actions=14, recoveries=1, earlyReady=12)
        def proof(rnd):
            return dict(round=rnd, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False)
        s.rows[4]["result"]["ready"]["readyProof"] = proof(1)
        s.rows[6] = dict(t=START+198.01, decision="prep recovery", mode="auto", round=2, timeLeftSec=19,
                         result=dict(reason="rank_unverified", continuation="ready", inputReplayed=False,
                                     deployed=7, ready=dict(startedRound=2, submitted=True, readyProof=proof(2)),
                                     verifiedBoard=dict(modeId=MULTI, bandId="band_bonus", stageId="map", round=2,
                                                        deployed=7, cap=8, lp=25, funds=10, canReady=True)))
        return s

    def test_verified_recovery_receipt_requires_same_round_board_and_device(self):
        record = self.recovered("valid").run()
        self.assertTrue(record["accepted"], record)
        self.assertEqual(record["readyReceipts"], 14)
        self.assertEqual(record["rounds"][1]["readySource"], "rank_unverified")
        for i, mutation in enumerate((
                lambda r: r["ready"].pop("readyProof"),
                lambda r: r["ready"]["readyProof"].update(round=1),
                lambda r: r["ready"]["readyProof"].update(signal="Recovery.Notice"),
                lambda r: r["ready"]["readyProof"].update(clicks=2),
                lambda r: r["verifiedBoard"].update(deployed=0),
                lambda r: r["verifiedBoard"].update(bandId="wrong"),
                lambda r: r["verifiedBoard"].update(modeId="mode_single_20"),
                lambda r: r.update(inputReplayed=True),
                lambda r: r.update(reason="hand_sale_mismatch"),
        )):
            with self.subTest(index=i):
                s = self.recovered("bad"+str(i))
                mutation(s.rows[6]["result"])
                self.assertFalse(s.run()["accepted"])
        s = self.recovered("noclick")
        s.native.pop()
        self.assertFalse(s.run()["accepted"])
        s = self.recovered("missing")
        s.rows[4]["result"]["ready"].pop("readyProof")
        self.assertEqual(s.run()["readyReceipts"], 13)

    def delayed(self, name):
        s = self.recovered(name)
        s.req["clientVersion"] = s.status["clientVersion"] = "0.4.0"
        row = s.rows[6]
        row.update(screen="preparation", timeLeftSec=9)
        s.rows[5]["readyTiming"]["beforeSec"] = 8.99
        s.status["minReadyMarginSec"] = 8.49
        result = row["result"]
        result.pop("deployed")
        result["verifiedBoard"]["deployed"] = 8
        result.update(reason="layout_picker_missing", command=dict(name="end"),
                      interruptedStep=dict(round=2, stageId="map", uid=32, source=[9,5], target=[10,4], handSlot=None),
                      completed=[dict(uid=3, receipt=dict(submitted=True, stageId="map", round=2))],
                      scan=dict(boardSource="screen", reads=dict.fromkeys(["board", "hand", "temp"]), scanMs=3000),
                      budgetTransition="after_scan")
        return s

    def test_ready_after_delay_checks_the_matching_recovery_branch(self):
        s = self.delayed("scanned")
        self.assertTrue(s.run()["accepted"])
        s.rows[6]["result"].update(budgetTransition="before_scan")
        s.rows[6]["result"].pop("scan")
        self.assertTrue(s.run()["accepted"])
        s = self.delayed("sale")
        result = s.rows[6]["result"]
        result.update(reason="hand_sale_mismatch", command=dict(name="sell", uid=25))
        result.pop("interruptedStep")
        result.pop("completed")
        self.assertTrue(s.run()["accepted"])
        for i, change in enumerate((
                lambda r: r["result"].pop("scan"),
                lambda r: r["result"].update(budgetTransition="before_scan"),
                lambda r: r.update(timeLeftSec=15),
                lambda r: r["result"]["scan"]["reads"].pop("temp"),
                lambda r: r["result"]["scan"].update(boardSource="ledger"),
                lambda r: r["result"]["completed"][0]["receipt"].update(submitted=False),
                lambda r: r["result"]["completed"][0]["receipt"].update(round=3),
                lambda r: r["result"]["interruptedStep"].update(stageId="other"),
                lambda r: r.update(interruptedLayout=dict(commandId="lost", status="confirmed", shortCompleted=True)))):
            with self.subTest(case=i):
                s = self.delayed("broken"+str(i))
                change(s.rows[6])
                report = s.run()
                self.assertFalse(report["accepted"])
                self.assertIn("recoveryBoard", report["rounds"][1]["flags"])

    def test_065_scan_applied_is_boolean_or_absent(self):
        for index, value in enumerate((True, False, 0, 1, None, "false", [], {})):
            with self.subTest(value=value):
                s = self.delayed("scan-type"+str(index))
                s.rows[6]["result"]["scan"]["applied"] = value
                self.assertEqual(s.run()["accepted"], value is True)
        self.assertTrue(self.delayed("scan-absent").run()["accepted"])

    def test_065_recovery_cannot_lend_a_sale_to_another_round(self):
        from desktop_joint_audit import _receipted_inputs
        start = dict(t=START, decision="prep start", round=1)
        recovery = dict(t=START+9, decision="prep recovery", round=1)
        click = [(START+10, "HandSale.Click")]
        sale = dict(t=START+11, decision="prep", round=1, action="sell0",
                    command=dict(name="sell", uid=3), result=dict(handSlot=0, after=dict(round=1)))
        self.assertTrue(_receipted_inputs([start, recovery, sale], click))
        self.assertFalse(_receipted_inputs([start, recovery], click))
        self.assertFalse(_receipted_inputs([start, recovery, sale], click*2))
        self.assertFalse(_receipted_inputs([start, recovery, dict(sale, round=2,
            result=dict(handSlot=0, after=dict(round=2)))], click))

    def test_066_sale_receipts_each_require_their_own_input(self):
        from desktop_joint_audit import _receipted_inputs
        start = dict(t=START, decision="prep start", round=1)
        click = (START+1, "HandSale.Click")
        sale = dict(t=START+2, decision="prep", round=1, action="sell0",
                    command=dict(name="sell", uid=3), result=dict(handSlot=0, after=dict(round=1)))
        end = dict(sale, action="end", command=dict(name="end"), t=START+4,
                   result=dict(tail=[dict(op="sell", uid=4, receipt=sale["result"])]))
        second = dict(sale, t=START+4, command=dict(name="sell", uid=4))
        for row in (second, end):
            with self.subTest(action=row["action"]):
                self.assertTrue(_receipted_inputs([start, sale, row], [click, (START+3, click[1])]))
                self.assertFalse(_receipted_inputs([start, sale, row], [click]))
                self.assertFalse(_receipted_inputs([start, row], []))
        nxt = dict(start, round=2, t=START+3)
        later = dict(second, round=2, result=dict(handSlot=1, after=dict(round=2)))
        self.assertFalse(_receipted_inputs([start, sale, nxt, later], [click]))
        self.assertTrue(_receipted_inputs([start, sale, nxt, later], [click, (START+3.5, click[1])]))
        self.assertTrue(_receipted_inputs([start, sale], [], check_claims=False))

    def test_066_noop_and_recovery_do_not_claim_shop_inputs(self):
        from desktop_joint_audit import _receipted_inputs
        start = dict(t=START, decision="prep start", round=1)
        def cmd(name, **result):
            return dict(t=START+3, decision="prep", round=1, command=dict(name=name), result=result)
        for row in (cmd("freeze", clicked=False), cmd("buy", submitted=False, reason="sold"),
                    cmd("buy", submitted=True, pendingConfirmation=True, alreadyTracked=True),
                    dict(cmd("sell"), decision="prep recovery", result=dict(reason="hand_sale_mismatch")),
                    cmd("end", sidecar=dict(ops=[dict(op="sell")]))):
            self.assertTrue(_receipted_inputs([start, row], []))
        for row in (cmd("refresh", clicked=True), cmd("freeze", clicked=True),
                    cmd("level", clicked=True), cmd("buy", submitted=True)):
            self.assertFalse(_receipted_inputs([start, row], []))

    def test_066_rotated_native_input_identity_and_damage(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            def event(at, aid, pid=42):
                t = datetime.fromtimestamp(START+at, ZONE).isoformat(" ", timespec="milliseconds")
                action = dict(name="HandSale.Click", action_id=aid, action="Click", success=True)
                return (f"[{t}][INF][Px{pid}][TaskBase::run_action] [result="+json.dumps(action)+"]\n").encode()
            def flags(data):
                (folder/"maafw.log").write_bytes(data)
                errors = set()
                native_events(folder, 42, ZONE, "adb", errors, (START, START+100), check_shop_inputs=True)
                return errors
            self.assertIn("deviceLogMissing", flags(event(3, 1, 43)))
            with gzip.open(folder/"maafw.bak.1.log.gz", "wb") as f:
                f.write(event(1, 7))
            self.assertFalse(flags(event(2, 8)+event(3, 7, 43)+event(101, 7)))
            self.assertIn("deviceInputDuplicate", flags(event(50, 7)))
            self.assertIn("deviceInputMalformed", flags(event(50, 8)[:-10]))
            self.assertIn("deviceInputMalformed", flags(event(50, True)))
            (folder/"maafw.bak.1.log.gz").write_bytes(b"damaged")
            self.assertIn("deviceLogUnreadable", flags(event(50, 8)))

    def test_067_sale_uid_is_spent_once_per_match(self):
        from desktop_joint_audit import _sale_ledger
        receipt = dict(handSlot=0, after=dict(round=1))
        sale = dict(decision="prep", round=1, command=dict(name="sell", uid=8), result=receipt)
        op = dict(op="sell", uid=8, receipt=receipt)
        echo = dict(decision="make room", round=1, result=[op])
        end = dict(sale, command=dict(name="end"), result=dict(makeRoom=[op]))
        later = dict(sale, round=3, result=dict(handSlot=1, after=dict(round=3)))
        for rows, expected in (([sale], set()), ([later], set()), ([echo, end], set()),
                               ([echo], {"saleEchoMissing"}), ([sale, later], {"duplicateSaleUid"}),
                               ([sale, echo, end], {"duplicateSaleUid"}),
                               ([end, later], {"duplicateSaleUid"})):
            errors = set()
            _sale_ledger(rows, errors)
            self.assertEqual(errors, expected)

    def test_067_new_purchase_does_not_restore_a_sold_uid(self):
        from desktop_joint_audit import _sale_ledger
        def sale(uid, slot_uid):
            own = dict(hand=[dict(kind="chess", id="same", uid=slot_uid)]+[None]*9)
            return dict(round=1, decision="prep", command=dict(name="sell", uid=uid),
                        state=dict(self=own), result=dict(handSlot=0, after=dict(round=1)))
        buy = dict(round=1, decision="prep", command=dict(name="buy", slot=0),
                   result=dict(slot=0, id="same", submitted=True, round=1))
        for uid, seen, expected in ((12, 12, set()), (3, 3, set()), (8, 8, {"duplicateSaleUid"}),
                                    (12, 3, {"saleTargetMismatch"})):
            errors = set()
            _sale_ledger([sale(8, 8), buy, sale(uid, seen)], errors)
            self.assertEqual(errors, expected)

    def test_067_missing_sale_action_with_native_witness(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stamp = datetime.fromtimestamp(START+3, ZONE).isoformat(" ", timespec="milliseconds")
            prefix = f"[{stamp}][INF][Px42]"
            node = dict(name="HandSale.Click", action_id=7, completed=True, node_id=8, reco_id=9)
            done = prefix+"[PipelineTask::run_next] PipelineTask node done [result="+json.dumps(node)+"] [task_id_=5]\n"
            start = prefix+"[msg=Node.Action.Starting] [details="+json.dumps(node)+"]\n"
            def flags(lines, strict=True):
                (folder/"maafw.log").write_text(lines, encoding="utf8")
                errors = set()
                native_events(folder, 42, ZONE, "adb", errors, (START, START+5),
                              check_shop_inputs=True, check_sales=strict)
                return errors
            self.assertIn("saleActionMissing", flags(done))
            for log in (start, done.replace("Px42", "Px43"), done.replace("true", "false")):
                self.assertNotIn("saleActionMissing", flags(log))
            self.assertNotIn("saleActionMissing", flags(done, False))
            action = dict(name="HandSale.Click", action="Click", action_id=7, success=True)
            with gzip.open(folder/"maafw.bak.log.gz", "wb") as f:
                f.write((prefix+"[TaskBase::run_action] [result="+json.dumps(action)+"]\n").encode())
            self.assertFalse(flags(done))
            self.assertIn("saleActionMissing", flags(done.replace("HandSale.Click", "Board.ClickSell")))

    def briefing_case(self, disabled=()):
        request = dict(start="jointBriefing", mode="joint", device="adb", token="127.0.0.1:16384",
                       style="leithanien", ownerPid=12, ownerCreatedUtcFileTime=123)
        intro = dict(mode="mode_multi_funny", band="band_bonus", incompleteBonds=list(disabled),
                     styleSelection=dict(requested="leithanien", chosen="leithanien", reason=None))
        rows = [dict(decision="prep", round=i, state=dict(match=dict(round=i)), result={})
                for i in (1, 2)]
        status = dict(requestedStyle="leithanien", style="leithanien", styleFallbackReason=None,
                      commander=intro["band"], modeId=intro["mode"], styleStats=synthetic_style_rows(rows, disabled))
        return request, status, intro, rows

    def test_068_rechecks_unchanged_briefing_style(self):
        from desktop_joint_audit import _opening_style
        from unittest.mock import patch
        with patch("desktop_joint_audit._briefing_pool", synthetic_briefing_pool):
            self.assertEqual(_opening_style(*self.briefing_case(), strict=True), "leithanien")
            blocked = self.briefing_case(["first"])
            self.assertEqual(_opening_style(*blocked), "leithanien")  # 067 contract
            self.assertIsNone(_opening_style(*blocked, strict=True))
            self.assertIsNone(_opening_style(*self.briefing_case(["unknown"]), strict=True))

    def test_068_style_evidence_is_bound_to_each_preparation(self):
        from desktop_joint_audit import _opening_style
        from unittest.mock import patch
        with patch("desktop_joint_audit._briefing_pool", synthetic_briefing_pool):
            for change in (lambda r:r.pop("styleCheck"), lambda r:r["styleCheck"].update(kind="switched"),
                           lambda r:r["styleCheck"].update(unavailableCore=["A"]),
                           lambda r:r["state"]["match"].update(drawnDisabledBonds=["other"]),
                           lambda r:r["state"]["match"].update(disabledBonds=[])):
                args = self.briefing_case()
                change(args[-1][-1])
                self.assertIsNone(_opening_style(*args, strict=True))
            args = self.briefing_case()
            args[-1].append(dict(decision="prep", decisionSource="scan-clock", round=3, result={}))
            self.assertEqual(_opening_style(*args, strict=True), "leithanien")
            args[1]["styleStats"]["leithanien"]["idle"] = 3
            self.assertIsNone(_opening_style(*args, strict=True))

    def test_068_briefing_rejects_wrong_context_and_missing_pool(self):
        from desktop_joint_audit import _opening_style
        from unittest.mock import patch
        args = self.briefing_case()
        with patch("desktop_joint_audit._briefing_pool", side_effect=ImportError("no engine")) as pool:
            for invalid in (dict(device="pc"), dict(token="other"), dict(commander="band_bonus"),
                            dict(allowPivot=True), dict(ownerPid=True)):
                self.assertIsNone(_opening_style(dict(args[0], **invalid), *args[1:], strict=True))
            pool.assert_not_called()
            errors = set()
            self.assertIsNone(_opening_style(*args, strict=True, errors=errors))
            self.assertIn("openingPoolUnavailable", errors)

    def test_069_briefing_wait_and_sampling_are_not_gameplay(self):
        from desktop_joint_audit import _ready_origin
        request = dict(ownerPid=12, ownerCreatedUtcFileTime=1234)
        status = dict(start="jointBriefing", waitingBriefing=False, pid=42)
        opening = dict(screen="briefing")
        self.assertTrue(_ready_origin(request, status, opening))
        for bad in (dict(confirm=True), dict(unlock=True), dict(readOnly=True), dict(ownerPid=42)):
            self.assertFalse(_ready_origin(dict(request, **bad), status, opening))
        for bad in (dict(waitingBriefing=True), dict(waitingBriefing=0), dict(start="attach"),
                    dict(deviceInputs=0), dict(verifiedLive=False), dict(pid=2**32)):
            self.assertFalse(_ready_origin(request, dict(status, **bad), opening))
        self.assertFalse(_ready_origin(request, status, dict(screen="privateRoom")))
        self.assertFalse(_ready_origin(request, status, {}))

    def test_standard_prewarm_rejects_attached_round_or_preceding_prep(self):
        from desktop_joint_audit import _briefing_conflict
        opening = dict(decision="match start", t=START, screen="briefing")
        prep = dict(decision="prep start", t=START, round=1)
        warning = dict(decision="warning", t=START, round=3, screen="preparation")
        recovery = dict(decision="prep recovery", round=1)
        self.assertFalse(_briefing_conflict({}, opening, [warning, opening, prep, recovery], []))
        self.assertTrue(_briefing_conflict({}, opening, [prep, opening], []))
        attached = dict(mode="mode_multi_funny", band="band_bonus", stage="map", shopLevel=1)
        for residue in (dict(round=3), dict(result=attached), dict(round=3, result=attached)):
            bad = dict(opening, **residue)
            self.assertTrue(_briefing_conflict({}, bad, [bad, prep], []))
        for status in (dict(attachedRound=3), dict(equipmentAfterRound=8)):
            self.assertTrue(_briefing_conflict(status, opening, [opening], []))

    def test_standard_prewarm_distinguishes_squad_request_and_execution(self):
        from desktop_joint_audit import _briefing_conflict
        opening = dict(decision="match start")
        idle = dict(squad10Requested=True, squad10Enabled=False, squad10Scored=0,
                    squad10Changed=0, squad10Last=None)
        self.assertFalse(_briefing_conflict(idle, opening, [opening], []))
        for status in (dict(squad10Enabled=True), dict(squad10Scored=1), dict(squad10Changed=1),
                       dict(squad10Last=dict(plan="squad-10", accepted=False))):
            self.assertTrue(_briefing_conflict(status, opening, [opening], []))
        for changed in (False, True):
            decision = dict(decision="prep", alphaArk=dict(squad10=dict(plan="squad-10", accepted=changed)))
            self.assertTrue(_briefing_conflict({}, opening, [opening, decision], []))
            self.assertTrue(_briefing_conflict({}, opening, [opening], [decision]))

    def test_standard_prewarm_terminal_residue_is_not_a_settlement(self):
        from desktop_joint_audit import _terminal_stop
        done = dict(state="done")
        for residue in (dict(equipmentStopMs=int(START*1000)), dict(equipmentStopMs=int((START-3600)*1000)),
                        dict(recoveredAt=datetime.fromtimestamp(START, ZONE).isoformat()),
                        dict(message="已按请求停止。"), dict(message="控制进程已退出，未收到结算回执。")):
            self.assertTrue(_terminal_stop(dict(done, **residue)))
            self.assertFalse(_terminal_stop(dict(state="running", **residue)))
        for value in (None, True, "", "unknown", 0, 10**400):
            self.assertFalse(_terminal_stop(dict(done, equipmentStopMs=value, recoveredAt=value)))

    def test_completed_status_cannot_hold_failed_ready_messages(self):
        from desktop_joint_audit import _stopped_status
        for msg in ("正在就绪","本轮就绪未能确认，请检查游戏画面",
                    "保留阵容后的就绪回执待核对，正在退出","未取得两张独立且一致的整备画面，未拖动或请求就绪",
                    "部署前画面未核实，未拖动","部署未核实，等待复核棋盘，未重复拖动"):
            for mu in (True,False):
                self.assertTrue(_stopped_status(dict(state="done",message=msg),mu))
                self.assertFalse(_stopped_status(dict(state="running",message=msg),mu))
        self.assertFalse(_stopped_status(dict(state="done"),True))

    def test_standard_prewarm_conflicts_are_versioned_and_reach_session_flags(self):
        s = self.example(device="adb")
        s.req.update(modeId="", commander="", ownerPid=12, ownerCreatedUtcFileTime=123)
        s.status.update(modeId="mode_multi_funny", waitingBriefing=False)
        s.rows[0].update(screen="briefing")
        s.rows[0]["action"]["mode"] = "mode_multi_funny"
        for row in s.rows:
            if "state" in row:
                row["state"]["config"]["modeId"] = "mode_multi_funny"
        s.status.update(squad10Enabled=True, equipmentStopMs=int(START*1000))
        self.assertTrue(s.run()["accepted"])
        s.req["clientVersion"] = s.status["clientVersion"] = "0.7.1"
        self.assertTrue({"readyOrigin", "interruption"}.issubset(s.run()["flags"]))
        s.status.update(squad10Enabled=False, equipmentStopMs=None)
        s.req.update(equipmentStopMs=int(START*1000))
        self.assertFalse({"readyOrigin", "interruption"}.intersection(s.run()["flags"]))

    def test_unrecognized_desktop_version_cannot_bypass_audit(self):
        session = self.example("version")
        for version in ("v0.6.9-rc.1", "v0.6.²", "vv0.6.9", "0.6.9.1", "0.6.1000000"):
            with self.subTest(version=version):
                session.req["clientVersion"] = session.status["clientVersion"] = version
                self.assertIn("buildMismatch", session.run()["flags"])

    def test_069_ready_requires_one_native_submission(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stamp = datetime.fromtimestamp(START+3, ZONE).isoformat(" ", timespec="milliseconds")
            def flags(repeat, name="Battle.ClickReady", strict=True):
                node = dict(action="Click", name=name, success=True, action_id=5)
                line = f"[{stamp}][INF][Px42][TaskBase::run_action] [data.repeat={repeat}] [result="
                (folder/"maafw.log").write_text(line+json.dumps(node)+"]\n", encoding="utf8")
                errors = set()
                native_events(folder, 42, ZONE, "adb", errors, (START, START+5), check_ready_origin=strict)
                return errors
            self.assertFalse(flags(1))
            self.assertFalse(flags(2, strict=False))
            for repeat in (0, 2):
                self.assertIn("readySequence", flags(repeat))
                self.assertIn("readySequence", flags(repeat, "Battle.ConfirmReady"))
            self.assertIn("readySequence", flags(1, "Battle.ResumeReady"))

    def test_clock_and_recovery_counts_must_agree_with_worker(self):
        for key in ("earlyReady", "recoveries"):
            s = self.delayed(key)
            s.status[key] += 1
            self.assertIn("statusCounts", s.run()["flags"])
        s = self.example("rescan")
        s.rows.insert(3, dict(t=START+10, mode="auto", decision="prep recovery", round=1, screen="preparation",
                              result=dict(reason="shop_preflight", command=dict(name="buy", slot=1),
                                          inputReplayed=False, dirtyAreas=["hand"])))
        s.status["recoveries"] = 1
        self.assertTrue(s.run()["accepted"])
        s.rows.pop(3)
        (s.base/"game00/decisions.jsonl").write_text("".join(json.dumps(r)+"\n" for r in s.rows), encoding="utf8")
        self.assertIn("workerMismatch", audit_session(s.path)["flags"])

    def test_clock_shortening_and_scan_bounds(self):
        s = self.example("shortened", scan=False)
        row = s.rows[6]
        row.update(reserveSec=25.9, proposedCommand=dict(name="refresh"),
                   economyClock=dict(original="refresh", decision="ready", reason="shortened", endSec=25.9,
                                     nextSec=30.4, leftSec=29, commitSec=19.002))
        self.assertTrue(s.run()["accepted"])
        for value in (None, 29, 18):
            row["economyClock"]["commitSec"] = value
            self.assertIn("clockMismatch", s.run()["rounds"][1]["flags"])
        s = self.example("scan")
        for update in (dict(reserveSec=29), dict(reserveSec=48), dict(funds=-1), dict(start="true")):
            saved = s.rows[6].copy()
            s.rows[6].update(update)
            self.assertIn("scanClock", s.run()["rounds"][1]["flags"])
            s.rows[6] = saved

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def example(self, *args, **kwargs):
        return Session(self.tmp.name, *args, **kwargs)

    def with_ready_identity(self, session, version="v0.4.8"):
        session.req["clientVersion"] = session.status["clientVersion"] = version
        session.status["candidateChanges"] = 0
        for row in session.rows:
            result = row.get("result", {})
            proof = result.get("ready", result).get("readyProof")
            if proof:
                seconds = [38, 37] if row["round"] == 1 else [19, 19]
                proof.update(modeId=MULTI, hudSeconds=seconds, clickBudgetMs=seconds[1]*1000-200)
            if row.get("decisionSource") == "scan-clock":
                window = scan_window(row["start"], row["round"], session.req["device"] == "pc", MULTI, [])
                row.update(scanWindow=window, deployCap=8, reserveSec=round(12+window["scanSec"], 2))
        return session

    def test_new_ready_identity_on_both_devices_and_all_receipt_shapes(self):
        for s in (self.example("identity-pc",device="pc"), self.example("identity-adb",device="adb",scan=False),
                  self.recovered("identity-recovery"), self.protected("identity-core"),
                  self.protected("identity-core-direct",direct=True)):
            self.with_ready_identity(s)
            report = s.run()
            self.assertTrue(report["accepted"], report["flags"])
            self.assertEqual(report["readyReceipts"], 14)
            self.assertEqual(report["rounds"][0]["hudSeconds"], [38, 37])
            self.assertEqual(report["rounds"][0]["clickBudgetMs"], 36800)
            self.assertEqual(report["rounds"][1]["modeId"], MULTI)
            row = s.rows[-2] if s.rows[-2].get("coreGuard") else s.rows[6]
            result = row["result"]
            result.get("ready", result)["readyProof"]["modeId"] = "mode_multi_funny"
            bad = s.run()
            self.assertFalse(bad["accepted"])
            self.assertEqual(bad["readyReceipts"], 13)
            rejected = bad["rounds"][row["round"]-1]
            self.assertIn("readyIdentity",rejected["flags"])
            self.assertFalse(rejected["readyReceipt"])
            self.assertIsNone(rejected["readySignal"])
            self.assertNotIn("clickBudgetMs",rejected)

    def test_recovery_cannot_follow_ready_or_overlap_its_click_window(self):
        for i, at in enumerate((16, 31.5, 33)):
            s = self.with_ready_identity(self.example("rescan-order"+str(i), scan=False), "v0.5.4")
            result = dict(reason="hand_sale_mismatch", command=dict(name="sell",uid=2), inputReplayed=False,
                          continuation="redecide", scan=dict(boardSource="screen", applied=True,
                                                               reads=["board","hand","temp"]))
            s.rows.insert(3 if at < 32 else 5,dict(t=START+at, mode="auto", screen="preparation",
                                                    decision="prep recovery", round=1, result=result))
            s.status["recoveries"] = 1
            report = s.run()
            self.assertEqual(report["accepted"], i == 0)
            if i:
                self.assertIn("recoveryOrder", report["rounds"][0]["flags"])
                self.assertFalse(report["continuous"])
        for reason in ("rank_unverified","unknown"):
            s = self.with_ready_identity(self.example("missing-"+reason,scan=False), "v0.5.4")
            s.rows.insert(3,dict(t=START+12,mode="auto",screen="preparation",decision="prep recovery",round=1,
                                 result=dict(reason=reason,inputReplayed=False)))
            s.status["recoveries"] = 1
            self.assertIn("recoveryBoard",s.run()["rounds"][0]["flags"])

    def test_ready_hud_budget_can_shorten_but_cannot_extend_the_deadline(self):
        s = self.with_ready_identity(self.example("click-window",scan=False), "v0.5.4")
        timing = s.rows[3]["readyTiming"]
        for initial in (None, True, 37, 601, "38"):
            timing["initialBeforeSec"] = initial
            self.assertIn("clockMismatch", s.run()["rounds"][0]["flags"])
        del timing["initialBeforeSec"]
        proof = s.rows[4]["result"]["ready"]["readyProof"]
        proof.update(hudSeconds=[39,39],clickBudgetMs=38900)
        self.assertIn("clockMismatch",s.run()["rounds"][0]["flags"])
        # Even measured from the click, the second HUD budget has elapsed
        # before the same-round confirmation. The original reserve is stale.
        proof.update(hudSeconds=[4,4],clickBudgetMs=3001)
        s.rows[3]["readyTiming"]["elapsedMs"] = 6000
        s.native[1] = START+27,"Battle.ClickReady","LongPressKey"
        report = s.run()
        self.assertIn("lateReady",report["rounds"][0]["flags"])
        self.assertFalse(report["accepted"])

    def ready_061(self, *, before=21, elapsed=1250, hud=(21, 21), budget=20500,
                  initial=None, confirm=None, wrong_task=None, strict=True, preceding=(), rank=False,
                  pressed=500, check_click_window=False, backdrop=None, device="adb",
                  mode="mode_multi_funny", allow_backdrop=False, key=False, settle=False, ready_once=125):
        """Millisecond lifecycle events, including the click origin at 500 ms."""
        view = dict(config=dict(modeId=mode), match=dict(stageId="map", round=3),
                    self=dict(deployCount=1, deployCap=8, board=[dict(kind="chess", uid=2)], canReady=True))
        proof = dict(round=3, signal="Battle.InProgress", modeId=mode, hudSeconds=list(hud),
                     clickBudgetMs=budget, clicks=1, confirmedPrompt=confirm is not None)
        timing = dict(beforeSec=before, elapsedMs=elapsed)
        if initial is not None:
            timing["initialBeforeSec"] = initial
        end = START + elapsed/1000
        rows = [dict(t=end, decision="starting battle", round=3, readyTiming=timing),
                dict(t=end+.01, round=3, decision="prep", action="ready", command=dict(name="ready"),
                     commandId="R3", decisionSource="clock", state=view, timeLeftSec=21, reserveSec=30,
                     result=dict(readyProof=proof, startedRound=3, submitted=True))]
        if rank:
            board = dict(modeId=mode, bandId="band_bonus", stageId="map", round=3, deployed=1,
                         cap=8, lp=25, funds=10, canReady=True)
            rows[1] = dict(t=end+.01, mode="auto", round=3, screen="preparation", timeLeftSec=21,
                           decision="prep recovery",
                           result=dict(reason="rank_unverified", continuation="ready", inputReplayed=False,
                                       deployed=1, ready=rows[1]["result"], verifiedBoard=board))
        steps = [("ReadyOnce", ready_once, None), ("ClickReady", pressed, [1192, 121])]
        if confirm is not None:
            steps.append(("ConfirmReady", confirm, [960, 483]))
        steps.append(("ReadySubmitted", elapsed, None))
        actions, done, starts = [], {}, {}
        for idx, (step, ms, point) in enumerate(steps, 1):
            name, task, t = "Battle."+step, 78 if step == wrong_task else 77, START+ms/1000
            node = dict(name=name, action_id=idx)
            actions.append((t, dict(node, action="Click" if point else "DoNothing", success=True,
                                    detail={"point": point} if point else {})))
            if device=="pc" and step=="ClickReady":
                actions[-1][1].update(action="LongPressKey" if key else "LongPress",
                                    detail=dict(duration=100,**({"keycode":[67]} if key else {"point":[1197,102]})))
            starts[idx] = [(t, dict(node, task_id=task, reco_id=idx, parent=dict(kind="node", id=idx)))]
            done[idx] = [(t, dict(node, completed=True, node_id=idx, reco_id=idx), task)]
        if backdrop is not None:
            proof.update(inputChecks=[dict(taskId=77,actionId=i,recognitionId=i,waitMs=1,
                           remainingMs=round(before*1000)-ms-1) for i,ms in enumerate((pressed,confirm),2) if ms is not None])
            backdrop(proof)
        return _round(3, [*preceding, *rows], [START+pressed/1000], Counter(), require_proof=True, mode=mode, require_identity=True,
                      require_candidates=True, native_ready=(actions, done, starts, device), strict_ready=strict,
                      allow_backdrop=allow_backdrop,require_dispatch=backdrop is not None,
                      check_click_window=check_click_window,check_settle=settle,require_gap=settle)

    def test_093_ready_pc_delay_and_capture_must_fit(self):
        sample = dict(input="touch",priorMs=700,postDelayMs=100,firstCaptureMs=105)

        def audit(record=sample, *, gap=200, **options):
            def attach(proof):
                proof.update(hudGapMs=gap)
                if record is not None:
                    proof.update(pcSettle=record)
            return self.ready_061(**dict(dict(device="pc",backdrop=attach,settle=True,
                                               check_click_window=True),**options))

        passed = audit()
        self.assertTrue(passed["readyReceipt"], passed)
        self.assertEqual(passed["readyTask"],77)
        self.assertEqual(passed["pcSettle"],sample)
        self.assertTrue(audit(None,ready_once=850,pressed=1060,budget=19940)["readyReceipt"])
        for row in (audit(None),audit(device="adb"),audit(settle=False),
                    audit(dict(sample,postDelayMs=99)),audit(dict(sample,priorMs=True)),
                    audit(dict(sample,firstCaptureMs=99)),audit(dict(sample,firstCaptureMs=176)),
                    audit(gap=446)):
            self.assertFalse(row["readyReceipt"],row)
            self.assertNotIn("pcSettle",row)

    def test_088_backdrop_requires_pc_ultimate_and_binding_to_both_inputs(self):
        def case(mutate=lambda p:None, **overrides):
            def attach(proof):
                proof.update(promptGapMs=400,promptSource="verifiedBackdrop")
                mutate(proof)
            args=dict(allow_backdrop=True,device="pc",mode=MULTI,confirm=900,check_click_window=True)
            return self.ready_061(**dict(args,**overrides),backdrop=attach)
        for key in (True,False):
            row=case(key=key)
            self.assertTrue(row["readyReceipt"],row)
            self.assertEqual(row["promptGapMs"],400)
        for kwargs in (dict(device="adb"),dict(allow_backdrop=False),dict(confirm=None),
                       dict(mode="mode_multi_funny"),dict(wrong_task="ConfirmReady"),dict(confirm=1200)):
            row=case(**kwargs)
            self.assertFalse(row["readyReceipt"],kwargs)
            self.assertNotIn("promptSource",row)
        for mutate in (lambda p:p.pop("promptSource"),lambda p:p.pop("promptGapMs"),
                       lambda p:p.update(promptGapMs=True),lambda p:p.update(promptGapMs=410),
                       lambda p:p.update(promptGapMs=390),lambda p:p.update(promptGapMs=2001),
                       lambda p:p.update(promptSource="unknown"),lambda p:p.pop("inputChecks"),
                       lambda p:p["inputChecks"][1].update(recognitionId=2)):
            row=case(mutate)
            self.assertFalse(row["readyReceipt"])
            self.assertIn("readySequence",row["flags"])

    def test_ready_063_second_check_keeps_native_click_deadline(self):
        for ms, allowed in ((999, True), (1000, False), (1001, False)):
            kwargs = dict(pressed=125+ms, elapsed=1750, budget=21000-125-ms)
            self.assertTrue(self.ready_061(**kwargs)["readyReceipt"])
            current = self.ready_061(**kwargs, check_click_window=True)
            self.assertEqual(current["readyReceipt"], allowed)
            self.assertEqual("readySequence" in current["flags"], not allowed)

    def test_064_input_floor_recomputed_from_the_effective_deadline(self):
        for confirm in (None, 2000):
            end = (confirm or 500) + 500
            for reserve in (2999, 3000, 3001):
                before = ((confirm or 500) + reserve) / 1000
                with self.subTest(confirm=confirm, reserve=reserve):
                    options = dict(before=before, elapsed=end, budget=round(before*1000),
                                   hud=(6, 6), confirm=confirm)
                    self.assertTrue(self.ready_061(**options)["readyReceipt"])
                    report = self.ready_061(**options, check_click_window=True)
                    self.assertEqual(report["readyReceipt"], reserve > 3000)

    def test_ready_061_rank_needs_current_calibration(self):
        # Same fields as an unapplied board scan. The dirty path logs a summary too.
        reads = dict(board="initial calibration", hand="initial calibration", temp="initial calibration")
        unit = dict(row=9, col=8, kind=None, name="温蒂", id=None, baseId="chess_char_4_05_a",
                    candidateIds=["chess_char_4_05_a", "chess_char_4_05_b"], facing="RIGHT")
        details = dict(applied=False, reads=reads, unresolvedBoard=[unit],
                       issues=["board:9,8: exact identity unresolved"])
        scan = dict(t=START-.5, mode="auto", screen="preparation", decision="calibration", round=3, result=details)
        summary = dict(applied=False, reads=reads, scanMs=2100)
        dirty = dict(scan, t=START-.4, decision="holdings refresh", result=summary)
        for preceding in ([scan], [scan, dirty]):
            valid = self.ready_061(rank=True, preceding=preceding)
            self.assertEqual(valid["flags"], [])
            self.assertTrue(valid["readyReceipt"])
            self.assertEqual(valid["readyTask"], 77)
        self.assertEqual(self.ready_061(rank=True, strict=False)["flags"], [])
        cases = [[], [dirty], [dict(scan, round=2)], [dict(scan, t=START+.3)],
                 [dict(scan, screen="battle")], [dict(scan, commandId="new-command")],
                 [scan, dict(dirty, round=2)], [scan, dict(dirty, result=dict(summary, applied=True))],
                 [scan, dict(dirty, result=dict(summary, reads=dict(board="fresh")))],
                 [scan, dict(dirty, decision="prep start")], [scan, dirty, dirty]]
        for change in (dict(applied=True), dict(reads={}), dict(issues=[]),
                       dict(issues=details["issues"] + ["hand identity unresolved"]),
                       dict(issues=["board:9,9: exact identity unresolved"]), dict(unresolvedBoard=[]),
                       dict(unresolvedBoard=[unit, unit])):
            cases.append([dict(scan, result=dict(details, **change))])
        for change in (dict(id=unit["baseId"]), dict(kind="token"), dict(name=""), dict(row=True),
                       dict(candidateIds=[unit["baseId"], "chess_char_4_04_b"]),
                       dict(candidateIds=[unit["baseId"], unit["baseId"]])):
            cases.append([dict(scan, result=dict(details, unresolvedBoard=[dict(unit, **change)]))])
        for idx, preceding in enumerate(cases):
            with self.subTest(case=idx):
                report = self.ready_061(rank=True, preceding=preceding)
                self.assertIn("recoveryBoard", report["flags"])
                self.assertFalse(report["readyReceipt"])
                self.assertIsNone(report["readyTask"])

    def test_ready_061_breaks_interrupt(self):
        for i, kind in enumerate(("disconnect", "unresolved mimic recruit")):
            event = dict(t=START-.25, mode="auto", screen="preparation", decision=kind, round=3)
            report = self.ready_061(preceding=[event])
            self.assertIn("roundInterrupted", report["flags"])
            self.assertFalse(report["readyReceipt"])
            self.assertIsNone(report["readyTask"])
            for worker_only in (True, False):
                with self.subTest(decision=kind, worker_only=worker_only):
                    session = self.example(f"break{i}-{worker_only}", device="adb")
                    if worker_only:
                        self.assertTrue(session.run()["accepted"])
                        with (session.path/"worker.log").open("a", encoding="utf8") as stream:
                            stream.write(json.dumps(event)+"\n")
                        audit = audit_session(session.path)
                        self.assertIn("workerMismatch", audit["flags"])
                    else:
                        session.rows.insert(-1, dict(event, t=session.rows[-1]["t"]-1, round=14))
                        audit = session.run()
                        self.assertNotIn("workerMismatch", audit["flags"])
                    self.assertIn("interruption", audit["flags"])
                    self.assertFalse(audit["accepted"] or audit["continuous"])

    def test_ready_061_deadline_and_confirmation(self):
        for change in (dict(elapsed=5999), dict(confirm=2500, elapsed=7999)):
            with self.subTest(change=change):
                result = self.ready_061(**change)
                self.assertEqual(result["flags"], [])
                self.assertEqual(result["readyTask"], 77)
        for change in (dict(elapsed=6000), dict(elapsed=16865), dict(confirm=2501, elapsed=3000),
                       dict(confirm=2500, elapsed=8000), dict(wrong_task="ReadySubmitted"),
                       dict(confirm=900, wrong_task="ConfirmReady"),
                       dict(confirm=1000, before=4, hud=(4,4), budget=3500)):
            with self.subTest(change=change):
                result = self.ready_061(**change)
                self.assertFalse(result["readyReceipt"])
                self.assertIsNone(result["readyTask"])
                self.assertIn("readySequence", result["flags"])
        self.assertEqual(self.ready_061(elapsed=16865, strict=False)["flags"], [])

    def test_ready_062_round_limit_rejects_impossible_hud_and_initial_budget(self):
        self.assertEqual(self.ready_061(hud=(65,21))["flags"], [])
        for change in (dict(hud=(66,21)), dict(hud=(215,215)), dict(initial=66), dict(before=66)):
            with self.subTest(change=change):
                report = self.ready_061(**change)
                self.assertFalse(report["readyReceipt"])
                self.assertIsNone(report["readyTask"])
                self.assertTrue({"readyIdentity","clockMismatch"}.intersection(report["flags"]))

    def test_ready_061_budget_and_identity(self):
        short = dict(hud=(4,4), budget=3500)
        valid = self.ready_061(**short, before=4, initial=18)
        self.assertEqual((valid["marginSec"], valid["flags"]), (2.75, []))
        self.assertEqual(self.ready_061(**short, before=4, elapsed=3999)["flags"], [])
        for change in (dict(**short, before=18), dict(**short, before=18, elapsed=4010),
                       dict(**short, before=4, elapsed=4000), dict(**short, before=4, initial=4),
                       dict(**short, before=3.49), dict(hud=(4,4), budget=3950, before=4.45)):
            with self.subTest(change=change):
                result = self.ready_061(**change)
                self.assertFalse(result["readyReceipt"])
                self.assertIn("readySequence", result["flags"])
        self.assertEqual(self.ready_061(**short, before=18, strict=False)["flags"], [])

    def unsent(self, name, device="adb"):
        s = self.with_ready_identity(self.example(name,device=device,scan=False),"v0.5.4")
        stage = "act3autochess_m12"
        for row in s.rows:
            if "state" in row:
                row["state"]["match"]["stageId"] = stage
        cmd = dict(name="move", uid=12, dir="RIGHT", to=dict(area="board",row=9,col=4))
        nodes = ["Board.Deploy","Scene.Navigate","Scene.BoardAccess","Board.Begin",""]
        proof = dict(round=1,modeId=MULTI,sourceIndex=8,uid=12,id="chess_char_1_13_a",stage=stage,
                     row=9,col=4,dir="RIGHT",count=1,cap=8,guarded=False,gesture=False)
        proof["noInput"] = dict(game=0,round=1,count=1,cap=8,stage=stage,modeId=MULTI,seconds=42,
                                uid=12,commandId="f"*32,reason="source_unresolved",nodes=nodes)
        board = dict(modeId=MULTI,bandId="band_bonus",stageId=stage,round=1,deployed=1,cap=8,
                     lp=25,funds=9,canReady=True)
        checks = [dict(board,seconds=41-i,atMs=250*i,frame=str(i)*64) for i in (0,1)]
        receipt = s.rows[4]["result"]["ready"]
        result = dict(game=0,reason="deployment_not_sent",cause="source_unresolved",command=cmd,
                      commandId="f"*32,moveProof=proof,checks=checks,verifiedBoard=board,
                      inputReplayed=False,continuation="ready",ready=receipt)
        s.rows[4] = dict(t=START+32.02,decision="prep recovery",mode="auto",screen="preparation",
                         round=1,timeLeftSec=39,result=result)
        s.status.update(actions=14,recoveries=1)
        s.native[1:1] = [(START+24+i/10,n,"DoNothing") for i,n in enumerate(["Motion.Send",*nodes[:-1]])] + [
            (START+28,"Motion.Deploy","Custom",False), (START+28.1,"Prep.Move","Custom",False)]
        return s

    def test_duplicate_observation_must_be_bound_to_the_accepted_pair(self):
        from desktop_joint_audit import _deployment_fallback
        for i, mutate in enumerate((
            lambda r:r["recoveryFrames"][1].update(atMs=149),
            lambda r:r["recoveryFrames"][1].update(atMs=451),
            lambda r:r["recoveryFrames"][0].update(atMs=False),
            lambda r:r["recoveryFrames"][1].update(seconds=37),
            lambda r:r["recoveryFrames"][1].update(frame="2"*64),
            lambda r:r["recoveryFrames"][2].update(status="duplicate"),
            lambda r:r["recoveryFrames"][2].update(accepted=True),
            lambda r:r.pop("recoverySource"), lambda r:r.pop("recoveryFrames"),
            lambda r:r.update(recoverySource="foreign"),
            lambda r:r["moveProof"]["noInput"].update(reason="source_unresolved"),
            lambda r:r["moveProof"]["noInput"].update(commandId="e"*32))):
            with self.subTest(i=i):
                row = self.unsent("duplicate-case-"+str(i)).rows[4]
                r = row["result"]
                r["cause"] = r["moveProof"]["noInput"]["reason"] = "source_duplicate"
                r["checks"][1]["atMs"] = 600
                frames = [dict(atMs=c["atMs"], seconds=c["seconds"], frame=c["frame"],
                               status="verified") for c in r["checks"]]
                frames.insert(1, dict(frames[0], status="duplicate", atMs=300))
                r.update(recoverySource="mumu_frostleaf_duplicate", recoveryFrames=frames)
                self.assertTrue(_deployment_fallback(row))
                mutate(r)
                self.assertFalse(_deployment_fallback(row))

    def test_no_input_recovery_needs_two_distinct_current_board_frames(self):
        for i, mutation in enumerate((
            lambda v:v.update(continuation="redecide"),lambda v:v.update(inputReplayed=True),
            lambda v:v.update(game=1), lambda v:v.update(commandId="a"*32),
            lambda v:v.update(cause="wrong"),lambda v:v.update(submitted=True),
            lambda v:v["command"].update(uid=3),lambda v:v["moveProof"].update(gesture=True),
            lambda v:v["moveProof"]["noInput"]["nodes"].insert(3,"Board.PickHand"),
            lambda v:v["checks"].pop(),lambda v:v["checks"][1].update(frame="0"*64),
            lambda v:v["checks"][0].update(frame="A"*64),lambda v:v["checks"][0].update(seconds=43),
            lambda v:v["checks"][1].update(seconds=42),lambda v:v["checks"][1].update(seconds=35),
            lambda v:v["checks"][1].update(atMs=149),lambda v:v["checks"][1].update(atMs=4001),
            lambda v:v["checks"][1].update(funds=0),lambda v:v["checks"][0].update(round=True),
            lambda v:v["verifiedBoard"].update(deployed=0),lambda v:v.pop("ready"))):
            with self.subTest(case=i):
                row = self.unsent("noinput-mutation"+str(i)).rows[4]
                self.assertTrue(_deployment_fallback(row))
                mutation(row["result"])
                self.assertFalse(_deployment_fallback(row))

    def test_unsent_recovery_binds_ready_clock_to_second_frame_and_mode(self):
        for device in ("adb","pc"):
            session = self.unsent("unsent-clock-"+device,device)
            row = session.rows[4]
            proof = row["result"]["ready"]["readyProof"]
            # Equality with the second check is normal on fast devices. An
            # internally ordered pair must not rewind across the handoff.
            proof.update(hudSeconds=[40,37])
            self.assertTrue(_deployment_fallback(row))
            proof.update(hudSeconds=[41,37])
            self.assertFalse(_deployment_fallback(row))
            report = session.run()
            self.assertFalse(report["accepted"])
            self.assertIn("deploymentRecovery", report["flags"])
            self.assertIn("recoveryBoard", report["rounds"][0]["flags"])
            proof.update(modeId="mode_multi_normal",hudSeconds=[40,37])
            self.assertFalse(_deployment_fallback(row))
            proof.update(modeId=MULTI,hudSeconds=[40,40],clickBudgetMs=39700)
            self.assertFalse(_deployment_fallback(row))
            proof["clickBudgetMs"]=39000
            self.assertTrue(_deployment_fallback(row))

    def test_unsent_after_withdrawal_uses_actual_slot_and_preserves_other_hand(self):
        from copy import deepcopy
        from unittest.mock import patch
        import desktop_move_audit as moves

        session = self.unsent("unsent-withdrawal")
        recovery = session.rows[4]
        proof = recovery["result"]["moveProof"]
        proof["sourceIndex"] = 9
        hand = [None]*10
        hand[7] = dict(kind="chess", uid=13, id="chess_char_1_14_a")
        before = dict(hand=hand, deployCount=2, deployCap=8,
                      board=[dict(kind="chess", uid=12, id=proof["id"]),
                             dict(kind="chess", uid=2, id="chess_char_1_12_a")])
        withdrawal = dict(t=START+18, decision="prep", round=1,
                          state=dict(config=dict(modeId=MULTI), self=before),
                          command=dict(name="move", uid=12, to=dict(area="hand", idx=0)),
                          result=dict(stageId=proof["stage"], handSlot=9))
        motion = moves._Move("bench", [], None, None, False)

        def check(row, middle=()):
            # Isolate the ledger from native coordinates and gesture traces.
            rows = [withdrawal, *middle, session.rows[3], row]
            with patch.object(moves, "_native", return_value=[]), \
                    patch.object(moves, "_receipts", return_value=[motion]), \
                    patch.object(moves, "_trace"), patch.object(moves, "_unsent_trace"):
                return moves.move_audit(rows, session.path, 42, ZONE, "adb")

        self.assertEqual(check(recovery), ({}, {1:1}))
        other = deepcopy(recovery)
        res = other["result"]
        res["moveProof"].update(sourceIndex=7, id=hand[7]["id"], uid=13)
        res["command"]["uid"] = res["moveProof"]["noInput"]["uid"] = 13
        self.assertEqual(check(other), ({}, {1:1}))
        for change in ("slot","requested","uid","id","count","cap"):
            with self.subTest(change=change):
                row = deepcopy(recovery)
                res = row["result"]
                p = res["moveProof"]
                if change == "slot": p["sourceIndex"] = 8
                if change == "requested": p["sourceIndex"] = 0
                if change == "uid": p["uid"] = p["noInput"]["uid"] = res["command"]["uid"] = 22
                if change == "id": p["id"] = hand[7]["id"]
                if change in ("count", "cap"):
                    p[change] = p["noInput"][change] = 2 if change == "count" else 7
                    for board in [res["verifiedBoard"], *res["checks"]]:
                        board["deployed" if change == "count" else "cap"] = p[change]
                self.assertTrue(_deployment_fallback(row))
                self.assertEqual(check(row), ({1:{"moveReceipt"}}, {}))
                if change == "slot":
                    for kind in ("holdings refresh", "calibration", "recruitment reward"):
                        self.assertEqual(check(row,[dict(decision=kind,round=1)]), ({}, {1:1}))

    def test_unsent_verified_board_requires_current_round_and_integer_count(self):
        for key,value in (("round",2),("round",True),("deployed",True),("cap",8.0)):
            with self.subTest(key=key,value=value):
                row = self.unsent(f"unsent-board-{key}-{value}").rows[4]
                result = row["result"]
                for board in [result["verifiedBoard"], *result["checks"]]:
                    board[key] = value
                self.assertFalse(_deployment_fallback(row))

    def test_successful_deployment_cannot_also_be_unsent_or_in_hand(self):
        from desktop_move_audit import _Move, _follow_up, _proof, _MissingProof
        card = dict(kind="chess", uid=12, id="chess_char_1_13_a")
        motion = _Move("deploy", [], [], "RIGHT", False)
        row = dict(round=1, command=dict(uid=12), state={"self":dict(hand=[card], deployCount=1)},
                   result=dict(handSlot=0,row=9,col=4,facing="RIGHT"),
                   moveProof=dict(round=1, observedRound=1, sourceIndex=0, uid=12, row=9, col=4,
                                  dir="RIGHT", guarded=True, gesture=True))
        after = dict(deployCount=2, hand=[dict(card,uid=13)],board=[dict(card,row=9,col=4,dir="RIGHT")])
        following = dict(decision="prep",round=1,state={"self":after})
        _follow_up(row, following, motion)
        after["hand"][0] = card
        with self.assertRaises(ValueError):
            _follow_up(row, following, motion)
        _proof(row, 0, 12, (9,4), "RIGHT", False, False, False)
        row["moveProof"]["noInput"] = {}
        with self.assertRaises(_MissingProof):
            _proof(row, 0, 12, (9,4), "RIGHT", False, False, False)

    def test_unsent_recovery_rejects_impossible_initial_clock(self):
        for mode in sorted(MODES):
            row = self.unsent("unsent-limit-"+mode).rows[4]
            result = row["result"]
            proof = result["moveProof"]
            initial = proof["noInput"]
            checks = result["checks"]
            for data in (proof,initial,result["verifiedBoard"],*checks,result["ready"]["readyProof"]):
                data["modeId"] = mode
            # Keep the two checks within the tolerated drift, even after
            # forging an extra second before the initial handoff.
            initial["seconds"] = prep_limit(mode,1)
            checks[0]["seconds"],checks[1]["seconds"] = 64,63
            self.assertTrue(_deployment_fallback(row))
            initial["seconds"] += 1
            self.assertFalse(_deployment_fallback(row))

    def test_unsent_handoff_counts_ready_but_never_counts_the_failed_move(self):
        for dev in ("adb","pc"):
            s = self.unsent("unsent-"+dev,dev)
            report = s.run()
            self.assertTrue(report["accepted"],(report["flags"],report["rounds"][0]))
            self.assertEqual(report["actions"],14)
            self.assertEqual(report["deviceActions"],1)  # only the refresh
            self.assertEqual(report["verifiedMoves"],0)
            self.assertEqual(report["readyReceipts"],14)
            self.assertEqual(report["rounds"][0]["readySource"],"deployment_not_sent")
            s.rows[2]["commandId"] = "f"*32
            self.assertIn("duplicateCommand",s.run()["flags"])
        s = self.unsent("unsent-previous")
        s.status["clientVersion"] = s.req["clientVersion"] = "v0.5.3"
        self.assertIn("deploymentRecovery",s.run()["flags"])
        s = self.unsent("unsent-bad-proof")
        s.rows[4]["result"]["checks"][1]["frame"] = "0"*64
        self.assertIn("recoveryBoard",s.run()["rounds"][0]["flags"])
        s = self.unsent("unsent-no-ready")
        s.native = [ev for ev in s.native if ev[0] != START+31]
        self.assertIn("deviceReadyCount",s.run()["rounds"][0]["flags"])

    def test_ready_identity_needs_two_ordered_integer_reads_and_consistent_budget(self):
        s = self.with_ready_identity(self.example("identity-bounds", scan=False))
        proof = s.rows[4]["result"]["ready"]["readyProof"]
        for seconds, budget in (([4, 4], 3001), ([19, 18], 18000), ([215, 19], 18500)):
            proof.update(hudSeconds=seconds, clickBudgetMs=budget)
            self.assertTrue(s.run()["accepted"])
        for seconds, budget in (([19], 5000), ([20, 19, 18], 5000), (None, 5000), ("19", 5000),
                                ([19.0, 18], 5000), ([19, 18.0], 5000), ([19, True], 5000),
                                ([19, "18"], 5000), ([19, 20], 5000), ([216, 19], 5000),
                                ([4, 3], 3000), ([4, 4], 3000), ([19, 18], 18001),
                                ([19, 18], 3600.0), ([19, 18], True), ([19, 18], None)):
            with self.subTest(seconds=seconds,budget=budget):
                proof.update(hudSeconds=seconds, clickBudgetMs=budget)
                report = s.run()
                self.assertFalse(report["accepted"])
                self.assertIn("readyIdentity",report["rounds"][0]["flags"])
                self.assertEqual(report["readyReceipts"], 13)

    def test_pre048_logs_remain_compatible_but_new_logs_need_all_three_fields(self):
        s = self.example("identity-release",scan=False)
        s.req["clientVersion"] = s.status["clientVersion"] = "v0.4.7"
        s.status["candidateChanges"] = 0
        self.assertTrue(s.run()["accepted"])
        for version in ("0.4.8", "v0.4.9", "0.5.0"):
            s.req["clientVersion"] = s.status["clientVersion"] = version
            missing = s.run()
            self.assertFalse(missing["accepted"])
            self.assertEqual(missing["readyReceipts"], 0)
        self.with_ready_identity(s)
        proof = s.rows[-2]["result"]["readyProof"]
        proof.update(signal="Battle.LeaderActive", roundSource="leaderTransition", leaderSeconds=159,
                     transitionMs=1432, confirmedPrompt=True)
        self.assertTrue(s.run()["accepted"])
        for key in ("modeId", "hudSeconds", "clickBudgetMs"):
            saved = proof.pop(key)
            report = s.run()
            self.assertFalse(report["accepted"])
            self.assertIn("readyIdentity",report["rounds"][-1]["flags"])
            proof[key] = saved

    def protected(self, name, *, direct=False):
        s = self.example(name)
        row = s.rows[-2]
        board = [dict(kind="chess", uid=i) for i in range(1, 5)]
        row["state"]["self"].update(board=board, deployCount=4, deployCap=4)
        row.update(decisionSource="core-guard", timeLeftSec=50, reserveSec=32.2,
                   coreGuard=dict(status="confirmed", uid=2, name="折光", reason="completeCoreLoss"),
                   alphaArk=dict(ok=True, count=9, action=dict(kind="sell", uid=2)),
                   proposedCommand=dict(name="sell", uid=2))
        s.status["protected"] = 1
        s.status["earlyReady"] -= 1
        if not direct:
            row.update(action="end", command=dict(name="end"), result=dict(
                ready=row["result"], sidecar=dict(ops=[]), rosterSource="alpha-ark", rosterUids=[1,2,3,4],
                layout=dict(stageId="map", round=14, board=[dict(uid=i) for i in (3,4,2,1)])))
        return s

    def hand_guard(self, name, *, boss=False, grant=True):
        s = self.example(name, scan=False)
        s.req["clientVersion"] = s.status["clientVersion"] = "0.4.1"
        s.status["handGuardReady"] = 1
        row, start = (s.rows[-2], s.rows[-3]) if boss else (s.rows[8], s.rows[7])
        card = "chess_item_2_02_e_a" if grant else "chess_item_4_01_e_a"
        base = (26 if boss else 12) + (30 if grant else 55)
        left = base + 10
        state = row["state"]["self"]
        state["board"][0].update(id="chess_char_1_06_a")
        state.update(hand=[dict(uid=i, id="chess_char_1_10_a", kind="chess") for i in range(11, 21)],
                     temp=[dict(uid=22, id=card, kind="item")]+[None]*4, shop=dict(rewardPhase=False))
        row.update(reserveSec=base+30, timeLeftSec=left,
                   proposedCommand=dict(name="equip", itemUid=22, targetUid=2),
                   alphaArk=dict(ok=True, action=dict(kind="equip", item=22, target=2)),
                   handGuard=dict(kind="equip+grant" if grant else "equip+award", itemId=card, itemUid=22,
                                  reason="fullHandScan",
                                  targetUid=2, slots=10, baseSec=base, scanSec=30, reserveSec=base+30,
                                  leftSec=left, status="confirmed"))
        start["readyTiming"]["beforeSec"] = left-.1
        return s, row

    def test_hand_guard_confirms_both_kinds_and_learned_scan_budget(self):
        for boss, grant in ((True, False), (False, True)):
            s, row = self.hand_guard("guard"+str(boss), boss=boss, grant=grant)
            r = s.run()
            self.assertTrue(r["accepted"], r["flags"])
            self.assertEqual(r["handGuardReady"], 1)
            self.assertTrue(r["rounds"][row["round"]-1]["handGuardReady"])
        s, row = self.hand_guard("learned", grant=True)
        s.rows[1]["result"] = dict(boardSource="screen", prepMs=33160, scanMs=27000,
                                   reads=dict.fromkeys(["board", "hand", "temp"]))
        self.assertFalse(s.run()["accepted"])
        row.update(reserveSec=75.2)
        row["handGuard"].update(reserveSec=75.2, scanSec=33.2)
        self.assertTrue(s.run()["accepted"])

    def test_high_time_mimic_guard_requires_blocked_native_recruitment(self):
        s, row = self.hand_guard("mimic", boss=True)
        row.update(decisionSource="hand-guard", reserveSec=56, timeLeftSec=92)
        row["handGuard"].update(reason="mimicUnavailable", reserveSec=56, leftSec=92,
                                itemId="chess_item_5_03_e_a")
        s.rows[-3]["readyTiming"]["beforeSec"] = 91.9
        own = row["state"]["self"]
        own["temp"][0]["id"] = row["handGuard"]["itemId"]
        for p, code in zip(own["hand"], ("1_10", "3_13", "3_15", "2_15", "3_16",
                                        "5_07", "2_16", "3_09", "4_07", "2_06")):
            p["id"] = f"chess_char_{code}_a"
        report = s.run()
        self.assertTrue(report["accepted"], report["rounds"][-1])
        self.assertEqual(report["handGuardReady"], 1)
        row["handGuard"]["reason"] = "fullHandScan"
        self.assertFalse(s.run()["accepted"])
        row["handGuard"]["reason"] = "mimicUnavailable"
        own["hand"][0]["id"] = own["board"][0]["id"]
        # Another copy would enable a guaranteed merge despite a full hand.
        self.assertIn("handGuard", s.run()["rounds"][-1]["flags"])
        row.pop("handGuard")
        s.status.pop("handGuardReady")
        self.assertFalse(s.run()["accepted"])

    def test_hand_guard_rejects_false_confirmations(self):
        for i, mutate in enumerate((
                lambda r: r["handGuard"].update(status="pending"),
                lambda r: r["handGuard"].update(status="unverified"),
                lambda r: r["handGuard"].update(itemUid=21),
                lambda r: r["handGuard"].update(leftSec=41),
                lambda r: r["handGuard"].update(baseSec=50),
                lambda r: r["handGuard"].update(scanSec=50),
                lambda r: r["state"]["self"]["hand"].pop(),
                lambda r: r["state"]["self"]["temp"][0].update(id="chess_item_4_15_e_a"),
                lambda r: r["proposedCommand"].update(targetUid=17),
                lambda r: r["alphaArk"]["action"].update(item=21),
                lambda r: r["result"]["readyProof"].update(round=5),
                lambda r: r.update(decisionSource="scan-clock"))):
            with self.subTest(case=i):
                s, row = self.hand_guard("false"+str(i), grant=True)
                mutate(row)
                r = s.run()
                self.assertFalse(r["accepted"])
                self.assertIn("handGuard", r["rounds"][2]["flags"])
                self.assertEqual(r["handGuardReady"], 0)
        s, row = self.hand_guard("missing", grant=True)
        s.status.pop("handGuardReady")
        self.assertIn("handGuardCount", s.run()["flags"])
        row.pop("handGuard")
        self.assertIn("handGuard", s.run()["rounds"][2]["flags"])
        s, row = self.hand_guard("interrupted", grant=True)
        row["interruptedHandGuard"] = row.pop("handGuard")
        self.assertIn("handGuard", s.run()["flags"])

    def early(self, name, kind="short"):
        s = self.example(name, scan=False)
        s.status["clientVersion"] = s.req["clientVersion"] = "0.4.0"
        s.status.update(earlyLayout=1, shortLayouts=int(kind == "short"), earlyReady=12)
        row = s.rows[6]
        board = [dict(kind="chess", uid=i, row=9, col=i, dir="RIGHT") for i in (1,2)]
        row["state"]["self"].update(board=board, deployCount=2, deployCap=2, hand=[None]*10, temp=[None]*5,
                                    deployField="normal", deployTiles={f"9,{i}":"melee" for i in (1,2,3)})
        full, chosen = {"short":(2,1), "full":(1,1), "unchanged":(0,0), "skipped":(3,0)}[kind]
        budget = (12, 16, 19.1, 22.2)
        timing = dict(fullSteps=full, selectedSteps=chosen, reserveSec=budget[chosen], fullReserveSec=budget[full],
                      leftSec=21 if kind == "skipped" else 24)
        if kind == "skipped":
            layout = dict(actions=[], skipped="clock", moves=full)
        else:
            layout = dict(stageId="map", round=2, actions=[],
                          board=[dict(uid=i, to=[9,i], dir="RIGHT") for i in (1,2)])
        if chosen:
            layout["board"][0]["to"] = [9,3]
            receipt = dict(round=2, stageId="map", row=9, col=3, fromRow=9, fromCol=1,
                           facing="RIGHT", facingSwipes=1, submitted=True)
            layout["actions"].append(dict(uid=1, op="move", ms=1400, receipt=receipt))
            s.native.append((START+196.5,"Board.ReleaseTarget","TouchUp"))
        window = dict(original="refresh", decision="end", status="confirmed", layout=kind,
                      shortCompleted=kind == "short", readySec=12, entrySec=6.8, plannedSteps=2,
                      actionReserveSec=16.5, endSec=25.9, nextSec=30.4, leftSec=29.1, commitSec=29.003)
        row.update(decisionSource="layout-clock", action="end", command=dict(name="end"),
                   proposedCommand=dict(name="refresh"), alphaArk=dict(ok=True, count=5, action=dict(kind="refresh")),
                   economyClock=window, timeLeftSec=29, reserveSec=25.9,
                   result=dict(ready=row["result"], sidecar=dict(ops=[]), rosterSource="alpha-ark",
                               rosterUids=[2,1], layoutTiming=timing, layout=layout))
        return s

    def test_early_layout_counts_only_confirmed_outcomes(self):
        for kind in ("short", "full", "unchanged", "skipped"):
            s = self.early(kind, kind)
            r = s.run()
            self.assertTrue(r["accepted"], r["rounds"][1])
            self.assertEqual(r["rounds"][1]["earlyLayout"], kind)
            self.assertEqual((r["earlyLayout"], r["shortLayouts"]), (1, int(kind == "short")))
        s = self.example("continued")
        s.rows[2]["economyClock"] = dict(decision="continue", original="refresh")
        self.assertTrue(s.run()["accepted"])

    def test_early_layout_cannot_hide_a_replaced_or_impossible_proposal(self):
        s = self.early("hidden")
        for key in ("decisionSource", "economyClock", "proposedCommand"):
            del s.rows[6][key]
        s.status.update(earlyLayout=0, shortLayouts=0)
        self.assertFalse(s.run()["accepted"])
        s = self.early("purchase")
        row = s.rows[6]
        row.update(proposedCommand=dict(name="buy", slot=0))
        row["alphaArk"]["action"] = dict(kind="buy", idx=0)
        row["economyClock"].update(original="buy", actionReserveSec=24.1, nextSec=38)
        card = dict(id="card", sold=False, kind="chess", price=2)
        row["state"]["self"].update(shop=dict(slots=[card]), funds=2)
        self.assertTrue(s.run()["accepted"])
        card["sold"] = True
        self.assertFalse(s.run()["accepted"])
        card["sold"] = False
        row["proposedCommand"]["slot"] = row["alphaArk"]["action"]["idx"] = -1
        self.assertFalse(s.run()["accepted"])

    def test_early_layout_rechecks_receipts_budget_and_counts(self):
        for i, mutate in enumerate((
                lambda r: r.pop("economyClock"),
                lambda r: r.pop("decisionSource"),
                lambda r: r["economyClock"].update(status="unverified"),
                lambda r: r["economyClock"].update(shortCompleted=False),
                lambda r: r["economyClock"].update(commitSec=19),
                lambda r: r["economyClock"].update(leftSec=50),
                lambda r: r["economyClock"].update(entrySec=2),
                lambda r: r["economyClock"].update(nextSec=99),
                lambda r: r["alphaArk"]["action"].update(kind="end"),
                lambda r: r["state"]["self"].update(deployCap=3),
                lambda r: r["result"]["layoutTiming"].update(selectedSteps=2),
                lambda r: r["result"]["layoutTiming"].update(leftSec=15),
                lambda r: r["result"]["layoutTiming"].update(leftSec=30),
                lambda r: r["result"]["layoutTiming"].update(reserveSec=1),
                lambda r: r["result"]["layout"]["actions"][0].pop("receipt"),
                lambda r: r["result"]["layout"]["actions"][0]["receipt"].update(submitted=False),
                lambda r: r["result"]["layout"]["actions"][0]["receipt"].update(round=3),
                lambda r: r["result"]["layout"]["board"][0].update(to=[9,1]),
                lambda r: r["result"]["sidecar"]["ops"].append(dict(op="sell")),
                lambda r: r["result"]["ready"].pop("readyProof"))):
            with self.subTest(i=i):
                s = self.early("bad"+str(i))
                mutate(s.rows[6])
                r = s.run()
                self.assertFalse(r["accepted"])
                self.assertIn("earlyLayout", r["rounds"][1]["flags"])
                self.assertEqual(r["earlyLayout"], 0)
        for i, mutate in enumerate((
                lambda s: s.native.pop(),
                lambda s: s.native.append(s.native[-1]),
                lambda s: s.native.__setitem__(-1, (START+11, "Board.ReleaseTarget", "TouchUp")),
                lambda s: s.status.pop("shortLayouts"),
                lambda s: s.status.update(earlyLayout=2))):
            s = self.early("count"+str(i))
            mutate(s)
            self.assertIn("layoutCount", s.run()["flags"])

    def test_archived_short_layout_uses_all_five_native_gestures(self):
        path = ROOT/"runs/desktop/joint034-live-01-c"
        root = path/"live/alpha-ark"
        if not (root/"maa/maafw.log").exists():
            self.skipTest("joint034 mid-match archive not available")
        records = list(map(json.loads, (root/"game00/decisions.jsonl").read_text("utf8").splitlines()))
        status = json.loads((path/"status.json").read_text("utf8"))
        _, gestures = native_events(root/"maa", status["pid"], datetime.fromisoformat(status["updatedAt"]).tzinfo,
                                    status["device"], set())
        row = next(r for r in records if r.get("action") == "end" and r["round"] == 6)
        start = next(r for r in records if r["decision"] == "starting battle" and r["round"] == 6)
        timing = start["readyTiming"]
        at = start["t"] - timing["elapsedMs"]/1000
        # R6 was a normal END. Overlay only a synthetic early proposal and
        # reserve to replay the recorded move/withdraw/redeploy receipts.
        row.update(decisionSource="layout-clock", proposedCommand=dict(name="refresh"), reserveSec=25.9,
                   alphaArk=dict(ok=True, count=5, action=dict(kind="refresh")),
                   economyClock=dict(original="refresh", decision="end", status="confirmed", layout="short",
                                     shortCompleted=True, readySec=12, entrySec=6.8, plannedSteps=2,
                                     actionReserveSec=28, endSec=25.9, nextSec=41.9, leftSec=40.1, commitSec=40.05))
        self.assertEqual(_early_layout(row, records, gestures, at, timing["beforeSec"]), "short")
        self.assertIsNone(_early_layout(row, records, [], at, timing["beforeSec"]))
        self.assertFalse(audit_session(path)["accepted"])

    def test_core_guard_requires_original_target_receipt_and_consistent_roster(self):
        for direct in (True, False):
            s = self.protected("good"+str(direct), direct=direct)
            r = s.run()
            self.assertTrue(r["accepted"], r["flags"])
            self.assertEqual(r["protected"], 1)
            self.assertTrue(r["rounds"][-1]["coreProtected"])
        s = self.protected("withdrawal")
        row = s.rows[-2]
        row["alphaArk"]["action"].update(kind="bench", to=dict(area="hand", idx=0))
        row["proposedCommand"].update(name="move", to=dict(area="hand", idx=0))
        self.assertTrue(s.run()["accepted"])
        for i, mutate in enumerate((
                lambda r: r.pop("coreGuard"),
                lambda r: r.update(decisionSource="clock", timeLeftSec=19),
                lambda r: r["coreGuard"].update(status="unverified"),
                lambda r: r["coreGuard"].update(status="pending"),
                lambda r: r["coreGuard"].update(uid=8),
                lambda r: r["proposedCommand"].update(uid=1),
                lambda r: r["alphaArk"]["action"].update(kind="buy"),
                lambda r: r["result"]["ready"]["readyProof"].update(round=13),
                lambda r: r["result"]["layout"]["board"].pop(),
                lambda r: r["result"]["rosterUids"].pop(),
                lambda r: r["result"]["sidecar"]["ops"].append(dict(op="sell")),
                lambda r: r["result"].update(tail=[dict(op="sell")]))):
            with self.subTest(i=i):
                s = self.protected("bad"+str(i))
                mutate(s.rows[-2])
                r = s.run()
                self.assertFalse(r["accepted"])
                self.assertIn("coreProtection", r["rounds"][-1]["flags"])
                self.assertEqual(r["protected"], 0)
        s = self.protected("missingcount")
        s.status.pop("protected")
        self.assertIn("protectionCount", s.run()["flags"])

    def test_timing_budget_and_unconfirmed_status_cannot_pass(self):
        for i, (mutate, flag) in enumerate((
                (lambda s:s.rows[2].update(timeLeftSec=58), "clockMismatch"),
                (lambda s:s.rows[2].update(timeLeftSec=50), "clockMismatch"),
                (lambda s:s.rows[2].update(timeLeftSec=66), "clockMismatch"),
                (lambda s:s.rows[2].update(reserveSec=62), "reserveExhausted"),
                (lambda s:s.rows[2].pop("reserveSec"), "invalidReserve"),
                (lambda s:s.rows[4].update(clockUnverified=True), "decisionClock"),
                (lambda s:s.rows[3]["readyTiming"].update(elapsedMs=.05), "readyTiming"),
                (lambda s:s.rows[2].update(t=START+31.2), "receiptOrder"))):
            with self.subTest(i=i):
                s = self.example("timing"+str(i))
                mutate(s)
                r = s.run()
                self.assertFalse(r["accepted"])
                self.assertIn(flag, r["rounds"][0]["flags"])
        s = self.recovered("missing_recovery_clock")
        s.rows[6]["clockUnverified"] = True
        self.assertIn("decisionClock", s.run()["rounds"][1]["flags"])
        for field, value, flag in (("unverifiedReady", 1, "readyUnverified"),
                                   ("timedReady", 13, "statusTiming"),
                                   ("minReadyMarginSec", -1, "statusTiming"),
                                   ("protected", 1, "protectionCount"),
                                   ("readyEvidence", "stale", "readyEvidence")):
            s = self.example(field)
            s.status[field] = value
            r = s.run()
            self.assertFalse(r["accepted"])
            self.assertIn(flag, r["flags"])

    def test_reject_joined_stages_and_reward_command_reuse(self):
        for i, (key, before, after) in enumerate((
                ("stageId","map","other"), ("bossId","boss_3","boss_7"),
                ("disabledBonds",["a","b"],["a","c"]))):
            s = self.example("mixed"+str(i))
            s.rows[2]["state"]["match"][key] = before
            s.rows[-2]["state"]["match"][key] = after
            r = s.run()
            self.assertFalse(r["continuous"])
            self.assertIn("mixedMatch", r["flags"])
            s.rows[-2]["state"]["match"][key] = list(reversed(before)) if isinstance(before,list) else before
            self.assertTrue(s.run()["accepted"])
        s = self.example("reward")
        s.rows.insert(3, dict(t=START+14, mode="auto", decision="recruitment reward",
                              commandId="refresh1", round=1, result=dict(submitted=True)))
        self.assertIn("duplicateCommand", s.run()["flags"])

    def test_prep_time_limits_match_engine_catalog(self):
        path = ROOT/".runtime/ark-full/ArkHarness/data/catalog-newsim.json"
        if not path.exists():
            self.skipTest("engine catalog unavailable")
        modes = json.loads(path.read_text("utf8"))["raw"]["config"]["modes"]
        for mode in MODES:
            for rnd, data in modes[mode]["rounds"].items():
                self.assertEqual(prep_limit(mode, int(rnd)), data["prepTime"])

    def test_native_and_scan_clock_distinct_receipts(self):
        result = self.example().run(rotate=True)
        self.assertTrue(result["accepted"], result)
        self.assertEqual(result["passedSamples"], 1)
        self.assertEqual(result["acceptedRounds"], 14)
        self.assertEqual(result["timedRounds"], 14)
        self.assertEqual(result["deviceReady"], 14)
        self.assertEqual(result["durationSec"], 1430)
        self.assertEqual(result["minimumMarginSec"], 18.5)

    def test_interruption_without_evidence_is_neither_a_pass_nor_a_known_failure(self):
        for rnd in (2, 14, 15):
            s = self.example(str(rnd), outcome="interrupted", device="adb", scan=False, rounds=rnd)
            result = s.run()
            self.assertTrue(result["continuous"], result)
            self.assertNotIn("interruption", result["flags"])
            self.assertEqual(result["settlement"], "unverified")
            self.assertIn("unverifiedInterruption", result["flags"])
            self.assertFalse(result["accepted"])
            self.assertEqual(result["passedSamples"], 0)
            self.assertEqual(result["acceptedRounds"], rnd)

    def test_zero_life_settlement_allows_a_fair_defeat(self):
        for rnd in (14, 15):
            s = self.example(str(rnd), rounds=rnd, outcome="interrupted", device="adb", scan=False)
            s.life_zero()
            report = s.run()
            self.assertTrue(report["accepted"], report)
            self.assertEqual(report["settlement"], "defeat")
            self.assertEqual(report["passedRounds"], rnd-1)
        for i, patch in enumerate((dict(endSource="matchInterrupted"), dict(endLife=None, endLifeFromPreviousFrame=0),
                                  dict(endLife=False), dict(endLife=1), dict(modeId="mode_single_18"), dict(round=13),
                                  dict(lastLife=15), dict(lastLifeAt=START+3),
                                  dict(endedAt=START), dict(endedAt=START+2000), dict(outcome="cleared"))):
            with self.subTest(patch=patch):
                s = self.example(f"bad{i}", outcome="interrupted")
                s.life_zero().update(patch)
                self.assertFalse(s.run()["accepted"])
        s = self.example("missing_worker_evidence", outcome="interrupted")
        s.life_zero()
        s.run()
        path = s.path / "worker.log"
        path.write_text("".join(line for line in path.read_text("utf8").splitlines(True)
                                if "boss timing" not in line), encoding="utf8")
        report = audit_session(s.path)
        self.assertIn("workerMismatch", report["flags"])
        self.assertFalse(report["accepted"])

    def test_end_round_and_result_counters_must_agree(self):
        self.assertFalse(self.example("short", rounds=2).run()["accepted"])
        self.assertTrue(self.example("hidden", rounds=15).run()["accepted"])
        s = self.example("hiddenDefeat", rounds=15)
        s.life_zero()
        s.status["passedRounds"] = s.rows[-1]["result"]["passedRounds"] = 14
        self.assertTrue(s.run()["accepted"])
        for i, (outcome, passed) in enumerate((("completed", 13), ("interrupted", 14), ("interrupted", 12),
                                               ("completed", -1), ("unknown", 14), (None, 14), ("completed", None),
                                               ("completed", 15), ("completed", True), ("completed", 14.0))):
            s = self.example(f"mismatch{i}", outcome=outcome)
            s.status["passedRounds"] = s.rows[-1]["result"]["passedRounds"] = passed
            report = s.run()
            self.assertFalse(report["accepted"])
            self.assertIn("settlementMismatch", report["flags"])
        s = self.example("missing")
        s.rows[-1].pop("result")
        self.assertFalse(s.run()["accepted"])
        s = self.example("status")
        s.status["passedRounds"] = 13
        self.assertFalse(s.run()["accepted"])
        s = self.example("no_hidden_in_standard", rounds=15)
        s.rows[0]["action"]["mode"] = "mode_multi_funny"
        for row in s.rows:
            if "state" in row:
                row["state"]["config"]["modeId"] = "mode_multi_funny"
        self.assertIn("settlementMismatch", s.run()["flags"])

    def test_disconnect_or_leave_invalidates_otherwise_normal_results(self):
        for i, scene in enumerate(("disconnect", "leaveConfirm", "abandonConfirm")):
            s = self.example(f"screen{i}")
            s.rows.insert(-1, dict(t=s.rows[-1]["t"]-1, mode="auto", screen=scene, decision="snapshot"))
            report = s.run()
            self.assertFalse(report["continuous"])
            self.assertIn("interruption", report["flags"])
            self.assertFalse(report["accepted"])
        for i, node in enumerate(("Recovery.Acknowledge", "Recovery.Resume", "Interrupt.ConfirmLeave",
                                  "Interrupt.ConfirmAbandon")):
            s = self.example(f"native{i}", device="adb", outcome="interrupted")
            s.life_zero()
            s.native.append((s.rows[-1]["t"]-2, node, "Click"))
            report = s.run()
            self.assertEqual(report["settlement"], "interrupted")
            self.assertFalse(report["continuous"])
            self.assertFalse(report["accepted"])
        s = self.example("abandoned", outcome="interrupted")
        s.life_zero()
        s.rows[-1]["result"]["reason"] = "abandoned"
        self.assertFalse(s.run()["accepted"])
        s = self.example("old_reconnect")
        s.native.append((START-30, "Recovery.Resume", "LongPressKey"))
        self.assertTrue(s.run()["accepted"])

    def test_live_recovery_without_text_rows_breaks_continuity(self):
        # ArkLive recover can return without any Recovery.* input. Keep both
        # text logs clean and place only the callback in the native stream.
        for device in ("pc", "adb"):
            for name in ("Live.Disconnected", "Live.ResumeSaved", "Live.Interrupted"):
                with self.subTest(device=device, node=name):
                    s = self.example(device+name, device=device, scan=False)
                    s.native.insert(1, (START+20, name, "Custom"))
                    report = s.run(rotate=device == "adb")
                    self.assertEqual(report["flags"], ["interruption"])
                    self.assertFalse(report["continuous"])
                    self.assertFalse(report["accepted"])
                    self.assertEqual(report["deviceReady"], 14)
                    self.assertEqual(report["readyReceipts"], 14)

    def test_live_recovery_polling_and_failed_actions_are_not_completed_recoveries(self):
        s = self.example("polling", scan=False)
        s.native.extend([(START+20, "Live.Reconnect", "DoNothing"),
                         (START+21, "Live.Resume", "Custom"),
                         (START+22, "Live.Wait", "DoNothing")])
        for name in ("Live.Disconnected", "Live.ResumeSaved", "Live.Interrupted"):
            s.native.extend([(START+23, name, "DoNothing"), (START+24, name, "Custom", False),
                             (START+25, name, "Custom", 1)])
        report = s.run()
        self.assertTrue(report["accepted"], report["flags"])

    def test_live_recovery_needs_action_result_in_the_same_process_and_match(self):
        folder = Path(self.tmp.name)
        path = folder/"maafw.log"
        window = (START+10, START+20)
        def read(ms, *, pid=42, event="TaskBase::run_action", span=window):
            t = datetime.fromtimestamp(START, ZONE) + timedelta(milliseconds=ms)
            stamp = t.isoformat(" ", timespec="milliseconds")
            details = dict(name="Live.Disconnected", action="Custom", success=True,
                           action_id=7, detail={"text":"[Px42]"})
            path.write_text(f"[{stamp}][INF][Px{pid}][{event}] [result=" +
                            json.dumps(details, separators=(",", ":"))+"]\n", encoding="utf8")
            errors = set()
            self.assertEqual(native_events(folder, 42, ZONE, "adb", errors, span), ([], []))
            return errors
        for ms in (10000, 15000, 20000):
            self.assertEqual(read(ms), {"interruption"})
        for ms in (9999, 20001):
            self.assertEqual(read(ms), set())
        self.assertEqual(read(15000, pid=420), set())
        self.assertEqual(read(15000, span=None), set())
        for event in ("Node.Action.Starting", "Recognizer::recognize", "PipelineTask::run_next"):
            self.assertEqual(read(15000, event=event), set())

    def test_joint_native_abort_requires_a_selected_terminal(self):
        for i, (node, action) in enumerate((
                ("Live.WaitExpired", "StopTask"), ("Battle.WaitExpired", "StopTask"),
                ("Recovery.TimedOut", "DoNothing"), ("Live.StopRequested", "DoNothing"),
                ("Desktop.ReadyAborted", "DoNothing"), ("Battle.ResumeReady", "DoNothing"))):
            with self.subTest(node=node):
                s = self.example("abort"+str(i), scan=False)
                s.native.extend([(START+40, "Battle.WaitingForTeam", "DoNothing"),
                                 (START+45, node, action, False), (START-2, node, action)])
                self.assertTrue(s.run()["accepted"])
                s.native.append((START+41, node, action))
                result = s.run()
                self.assertFalse(result["continuous"])
                self.assertIn("interruption", result["flags"])
                self.assertEqual(result["readyReceipts"], 14)

    def test_worker_stop_without_a_json_row_breaks_the_match(self):
        s = self.example("workerStop", scan=False)
        self.assertTrue(s.run()["accepted"])
        path = s.path/"worker.log"
        text = path.read_text(encoding="utf8")
        for line in ("已停止", "已在任务边界停止", "  STOP: 请手动接手"):
            path.write_text(line+"\n"+text, encoding="utf8")
            report = audit_session(s.path)
            self.assertFalse(report["continuous"])
            self.assertIn("interruption", report["flags"])

    def test_062_mumu_supply_input_without_text_rows(self):
        from unittest.mock import patch
        with patch.object(sys, "path", [str(ROOT/"tests"), *sys.path]):
            import test_desktop_sequence57 as sequence

        standard = "mode_multi_funny"
        for i, (version, device, mode, blocked) in enumerate((
                ("v0.6.2", "adb", standard, True), ("v0.6.3", "adb", standard, True),
                ("v0.6.1", "adb", standard, False), ("v0.6.2", "pc", standard, False),
                ("v0.6.2", "adb", MULTI, False))):
            root = Path(self.tmp.name)/str(i)
            with patch.object(sequence.f, "MULTI", mode):
                sequence.sample(root, device, "direct")
            folder = root/(device+"-direct")
            for filename in ("request.json", "status.json"):
                path = folder/filename
                data = json.loads(path.read_bytes())
                data.update(clientVersion=version, modeId=mode)
                if filename == "status.json":
                    data.update(supplyPicks=0, supplyHandoffs=0, minReadyMarginSec=2.5)
                path.write_text(json.dumps(data), encoding="utf8")
            # Upgrade the old sequence fixture to the current HUD timing format.
            path = folder/"live/alpha-ark/game00/decisions.jsonl"
            rows = list(map(json.loads, path.read_text(encoding="utf8").splitlines()))
            rows[3]["readyTiming"].update(initialBeforeSec=38, beforeSec=4.5)
            rows[4]["result"]["ready"]["readyProof"]["hudSeconds"] = [5, 4]
            for row in rows[5:]:
                if row["decision"] == "prep":
                    row["result"]["readyProof"]["clickBudgetMs"] = 18700
            text = "".join(json.dumps(row)+"\n" for row in rows)
            path.write_text(text, encoding="utf8")
            (folder/"worker.log").write_text(text, encoding="utf8")
            extra = folder/"live/alpha-ark/maa/maafw.supply.log"
            stamp = datetime.fromtimestamp(START+250, ZONE).isoformat(" ", timespec="milliseconds")
            for name, action in (("Supply.ClickSlot", "Click"), ("Supply.SendConfirm", "LongPress")):
                with self.subTest(version=version, device=device, mode=mode, node=name):
                    node = dict(name=name, action=action, success=True, action_id=700)
                    extra.write_text(f"[{stamp}][INF][Px42][TaskBase::run_action] [result=" +
                                     json.dumps(node)+"]\n", encoding="utf8")
                    report = audit_session(folder)
                    self.assertEqual(report["flags"], ["supplyChain"] if blocked else [])
                    self.assertEqual(report["accepted"], not blocked)
                    self.assertEqual(report["continuous"], not blocked)
                    self.assertEqual(report["readyReceipts"], 14)

    def test_joint_supply_receipts_are_bound_to_their_controller(self):
        folder=Path(self.tmp.name)
        stamp=datetime.fromtimestamp(START+5,ZONE).isoformat(" ",timespec="milliseconds")
        for pc,mode in ((False,"standard"),(False,"abyss"),(True,"abyss")):
            for node,op in (("Draft.Supply","Custom"),("Supply.ClickSlot","Click"),
                            ("Supply.SendConfirm","LongPress")):
                for pid in (42,420):
                    details=dict(action=op,name=node,success=True)
                    line=f"[{stamp}][INF][Px{pid}][TaskBase::run_action] [result="+json.dumps(details)+"]\n"
                    (folder/"maafw.log").write_text(line,encoding="utf8")
                    errors=set()
                    native_events(folder,42,ZONE,"pc" if pc else "adb",errors,(START,START+4),
                                  supply_until=START+6,reject_mumu_supply=mode=="standard")
                    blocked=pid==42 and (mode=="standard" or (pc and node!="Draft.Supply"))
                    self.assertEqual(errors,{"supplyChain"} if blocked else set())

    def test_062_supply_non_inputs_and_other_drafts_do_not_count(self):
        folder = Path(self.tmp.name)
        lines = []
        for name, action, success, pid, offset in (
                ("Live.Supply", "DoNothing", True, 42, 5),
                ("Supply.ConfirmSlot", "DoNothing", True, 42, 5),
                ("Draft.MultiSupplySubmit", "Custom", True, 42, 5),
                ("Draft.Submitted", "DoNothing", True, 42, 5),
                ("Bounty.ConfirmSlot", "Click", True, 42, 5),
                ("Tactic.ClickSlot", "Click", True, 42, 5),
                ("Supply.ClickSlot", "Click", False, 42, 5),
                ("Supply.ClickSlot", "DoNothing", True, 42, 5),
                ("Supply.SendConfirm", "LongPress", True, 420, 5),
                ("Supply.SendConfirm", "LongPress", True, 42, 30)):
            stamp = datetime.fromtimestamp(START+offset, ZONE).isoformat(" ", timespec="milliseconds")
            details = dict(action=action, name=name, success=success)
            lines.append(f"[{stamp}][INF][Px{pid}][TaskBase::run_action] [result="+json.dumps(details)+"]\n")
        (folder/"maafw.log").write_text("".join(lines), encoding="utf8")
        errors = set()
        self.assertEqual(native_events(folder, 42, ZONE, "adb", errors, (START, START+20),
                                       reject_mumu_supply=True), ([], []))
        self.assertFalse(errors)

    def test_archived_boss_end_shape_and_timing_do_not_create_a_live_sample(self):
        path = ROOT/"runs/desktop/trial10-n18-r15b/live/alpha-ark/game00/decisions.jsonl"
        if not path.exists():
            self.skipTest("R15 boss archive unavailable")
        rows = list(map(json.loads, path.read_text("utf8").splitlines()))
        final = next(row for row in rows if row["decision"] == "match end")
        status = dict(round=final["round"], **final["result"])
        errors = set()
        # The only existing complete boss recording is solo. Exercise the
        # native settlement shape in memory without granting live provenance.
        self.assertEqual(_settlement(final, status, rows, MULTI, errors), "unverified")
        self.assertIn("settlementMismatch", errors)
        for row in rows:
            if row.get("decision") == "boss timing":
                row["result"]["modeId"] = MULTI
        errors.clear()
        self.assertEqual(_settlement(final, status, rows, MULTI, errors), "completed")
        self.assertFalse(errors)
        self.assertFalse(audit_session(path)["accepted"])

    def test_standard_briefing_uses_observed_mode_and_band(self):
        s = self.example(device="adb")
        s.req.update(modeId="", commander="")
        s.status.update(modeId="mode_multi_funny", commander="band_bonus")
        for row in s.rows:
            if row["decision"] == "match start":
                row["action"]["mode"] = "mode_multi_funny"
            if "state" in row:
                row["state"]["config"]["modeId"] = "mode_multi_funny"
        self.assertTrue(s.run()["accepted"])
        s.status["commander"] = "band_other"
        self.assertIn("matchIdentity", s.run()["flags"])

    def test_missing_duplicated_or_late_ready(self):
        for i, change in enumerate((
                lambda s: s.rows[6]["result"].update(submitted=False),
                lambda s: s.rows[4]["result"]["ready"].update(startedRound=2),
                lambda s: s.rows[6].update(deployed=0),
                lambda s: s.rows[6].update(timeLeftSec=None),
                lambda s: s.rows[4].update(commandId="refresh1"),
                lambda s: s.rows[5].pop("readyTiming"),
                lambda s: s.rows[5]["readyTiming"].update(beforeSec=.5),
                lambda s: s.rows.insert(5, s.rows[4].copy()),
                lambda s: s.rows.insert(6, s.rows[5].copy()),
                lambda s: s.rows.pop(6),
                lambda s: s.native.pop(),
                lambda s: s.native.append(s.native[1]),
                lambda s: s.native.pop(0),
                lambda s: s.status.update(pid=888),
                lambda s: s.status.update(actions=99),
                lambda s: s.status.update(readyRounds=[1, 1, 2]))):
            with self.subTest(case=i):
                s = self.example(str(i))
                change(s)
                self.assertFalse(s.run()["accepted"])

    def test_battle_wait_cannot_be_backfilled_by_later_ready(self):
        def wait(rnd,at):
            return dict(mode="auto",decision="waiting for battle result",screen="battle",t=START+at,round=rnd)
        for device in ("pc","adb"):
            s = self.example(device,device=device)
            s.rows[5:5] = [wait(1,40), wait(1,42)]
            self.assertTrue(s.run()["accepted"])
            s.rows.insert(7,wait(3,170))
            result = s.run()
            self.assertFalse(result["continuous"])
            self.assertIn("receiptOrder", result["flags"])
            s.rows.pop(7)
            s.rows.insert(8,wait(2,198.005))
            self.assertIn("receiptOrder", s.run()["flags"])
            s.rows.pop(8)
            self.assertTrue(s.run()["accepted"])
            with (s.path/"worker.log").open("a",encoding="utf8") as log:
                log.write(json.dumps(wait(14,1431))+"\n")
            self.assertIn("workerMismatch", audit_session(s.path)["flags"])

    def test_mixed_sessions_and_aborts(self):
        for i, change in enumerate((
                lambda s: s.rows[0]["action"].update(mode="mode_single_18"),
                lambda s: s.rows[2]["state"]["config"].update(modeId="mode_multi_funny"),
                lambda s: s.rows[2]["state"]["self"].update(bandId="band_other"),
                lambda s: s.rows.insert(2, dict(mode="auto", decision="prep cutoff", t=START+8, round=1)),
                lambda s: s.rows.insert(2, dict(mode="auto", decision="stop", t=START+8, error="failure")),
                lambda s: s.rows.insert(2, s.rows[0].copy()),
                lambda s: s.rows[2].update(t=START-1),
                lambda s: s.rows[2].update(mode="replay"),
                lambda s: s.req.update(replay=True),
                lambda s: s.status.update(mode="solo"),
                lambda s: s.status.update(state="stopped"),
                lambda s: s.rows.pop())):
            s = self.example(str(i))
            change(s)
            report = s.run()
            self.assertFalse(report["accepted"], i)
            if i == 3:
                self.assertEqual([r["round"] for r in report["rounds"] if r["prepCutoffs"]], [1])
                self.assertEqual(sum(r["prepCutoffs"] for r in report["rounds"]), report["cutoffs"])

    def test_partial_active_control_not_counted(self):
        s = self.example()
        s.req["start"] = "attach"
        r = s.rows[0]
        r.update(decision="match attached", round=1, result=r.pop("action"))
        check = s.run()
        self.assertTrue(check["controlled"])
        self.assertTrue(check["midMatch"])
        self.assertFalse(check["continuous"])
        self.assertEqual(check["passedSamples"], 0)

    def test_no_launch_and_malformed_logs(self):
        empty = audit_session(self.tmp.name)
        self.assertFalse(empty["controlled"])
        self.assertFalse(empty["accepted"])
        s = self.example()
        s.run()
        with (s.base/"game00/decisions.jsonl").open("a", encoding="utf8") as stream:
            stream.write('{"t":')
        self.assertIn("decisionsMalformed", audit_session(s.path)["flags"])

    def test_count_unique_retests(self):
        first, copy, second = self.example("a"), self.example("b"), self.example("c", offset=800)
        for s in (first, copy, second):
            s.run()
        result = audit_sessions([first.path, first.path, copy.path, second.path])
        self.assertEqual(result["passedSamples"], 2)
        self.assertEqual(result["unique"], 2)

    def test_bad_session_ids_cannot_abort_or_disappear_from_batch(self):
        before, after = self.example("before"), self.example("after", offset=3000)
        before.run()
        after.run()
        invalid = []
        for i, value in enumerate((["x"], [], {"x": 1}, {}, 23, True, None, " ")):
            path = Path(self.tmp.name)/f"broken-{i}"
            path.mkdir()
            (path/"request.json").write_text(json.dumps(dict(
                mode="joint", clientVersion="v0.5.7", session=value)), encoding="utf8")
            invalid.append(path)
        report = audit_sessions([before.path, *invalid, after.path])
        self.assertEqual((report["inputs"], report["unique"]), (len(invalid)+2, len(invalid)+2))
        self.assertEqual(report["passedSamples"], 2)
        self.assertTrue(report["sessions"][0]["accepted"] and report["sessions"][-1]["accepted"])
        for row in report["sessions"][1:-1]:
            self.assertIsNone(row["session"])
            self.assertFalse(row["accepted"])
            self.assertIn("sessionMismatch", row["flags"])

    def test_invalid_identity_or_worker_decision_is_excluded(self):
        for field, flag in (("session", "sessionMismatch"), ("device", "sessionMismatch"),
                            ("buildId", "buildMismatch"), ("clientVersion", "buildMismatch")):
            s = self.example(field)
            s.req[field] = s.status[field] = ["bad"]
            result = s.run()
            self.assertFalse(result["accepted"])
            self.assertIn(flag, result["flags"])
        s = self.example("worker")
        s.run()
        with (s.path/"worker.log").open("a", encoding="utf8") as stream:
            stream.write('{"decision": {"kind": "operator observed roster"}}\n')
        check = audit_session(s.path)
        self.assertIn("workerLogMalformed", check["flags"])
        self.assertFalse(check["accepted"])

    def test_one_real_game_after_pre_attach_warning_and_no_stitching(self):
        s = self.example()
        s.run()
        primary = s.base/"game00/decisions.jsonl"
        active = s.base/"game01"
        active.mkdir()
        primary.rename(active/"decisions.jsonl")
        self.assertTrue(audit_session(s.path)["accepted"])
        warning = dict(mode="auto", t=START-2, decision="shop observation warning")
        primary.write_text(json.dumps(warning)+"\n", encoding="utf8")
        result = audit_session(s.path)
        self.assertTrue(result["accepted"], result["flags"])
        self.assertEqual((result["gameLog"], result["preAttachWarnings"]), ("game01", 1))
        for extra in (dict(warning, commandId="x"), dict(warning, t=START+1),
                      dict(warning, decision="match attached"), dict(warning, decision="stop"),
                      dict(warning, decision="prep")):
            primary.write_text(json.dumps(extra)+"\n", encoding="utf8")
            result = audit_session(s.path)
            self.assertIn("multipleGames", result["flags"])
            self.assertFalse(result["accepted"])

    def test_manual_roster_is_disclosed_and_excluded(self):
        s = self.example()
        s.rows.insert(0, dict(mode="auto", t=START-1, decision="operator observed roster"))
        result = s.run()
        self.assertTrue(result["operatorAssisted"])
        self.assertTrue(result["controlled"])
        self.assertFalse(result["accepted"])

    def test_manual_roster_on_either_log_breaks_continuity(self):
        for device in ("pc", "adb"):
            for where in ("worker", "decisions", "both"):
                with self.subTest(device=device, where=where):
                    s = self.example(device+"-"+where, device=device)
                    self.assertTrue(s.run()["accepted"])
                    if where != "decisions":
                        with (s.path/"worker.log").open("a", encoding="utf8") as stream:
                            stream.write('{"decision": "operator observed roster"}\n')
                    if where != "worker":
                        with (s.base/"game00/decisions.jsonl").open("a", encoding="utf8") as stream:
                            stream.write(json.dumps(dict(mode="auto", t=s.rows[-1]["t"],
                                                        decision="operator observed roster"))+"\n")
                    result = audit_session(s.path)
                    self.assertTrue(result["operatorAssisted"])
                    self.assertIn("operatorAssisted", result["flags"])
                    self.assertEqual("workerMismatch" in result["flags"], where != "both")
                    self.assertFalse(result["accepted"] or result["continuous"] or result["passedSamples"])

    def test_real_joint_034_mid_match_diagnostics(self):
        path = ROOT/"runs/desktop/joint034-live-01-c"
        if not (path/"live/alpha-ark/maa/maafw.log").exists():
            self.skipTest("joint034 mid-match archive not available")
        check = audit_session(path)
        self.assertTrue(check["controlled"])
        self.assertTrue(check["midMatch"])
        self.assertTrue(check["operatorAssisted"])
        self.assertEqual(check["passedSamples"], 0)
        self.assertEqual(check["acceptedRounds"], 3)
        self.assertEqual(check["deviceReady"], 3)
        self.assertEqual(check["readyReceipts"], 3)
        rounds = check["rounds"]
        self.assertEqual([(r["round"], r["marginSec"]) for r in rounds],
                         [(4, 34.107), (5, 40.614), (6, 30.927), (7, None)])
        self.assertTrue(all(not r["flags"] and r["deviceReady"] == 1 and r["readyReceipt"] for r in rounds[:3]))
        self.assertEqual(rounds[3]["lastObservedDeployment"], 8)
        self.assertNotIn("noDeployment", rounds[3]["flags"])
        self.assertIn("roundInterrupted", rounds[3]["flags"])

    def test_real_joint_034_game01_unverified(self):
        path = ROOT/"runs/desktop/joint034-live-01-b"
        if not (path/"live/alpha-ark/maa/maafw.log").exists():
            self.skipTest("joint034 game01 archive not available")
        check = audit_session(path)
        self.assertEqual((check["gameLog"], check["preAttachWarnings"]), ("game01", 1))
        self.assertNotIn("multipleGames", check["flags"])
        self.assertEqual(check["actions"], 7)
        self.assertEqual(check["deviceReady"], 1)
        self.assertEqual(check["readyReceipts"], 0)
        self.assertEqual(check["rounds"][0]["readyUnverified"], 1)
        self.assertFalse(check["accepted"])

    def test_real_legacy_pc_controls_are_diagnostic_only(self):
        archived = ROOT/".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
        paths = sorted(archived.glob("game0[0-5]/decisions.jsonl"))
        if len(paths) != 6:
            self.skipTest("PC recordings not available")
        report = audit_sessions(paths)
        self.assertEqual(report["passedSamples"], 0)
        self.assertEqual(sum(s["cutoffs"] for s in report["sessions"]), 1)
        self.assertEqual(sum(s["readyReceipts"] for s in report["sessions"]), 5)
        self.assertEqual(sum(s["actions"] for s in report["sessions"]), 96)

    def test_real_solo_excluded(self):
        path = ROOT/"runs/desktop/trial10-n18-r15b"
        if not path.is_dir():
            self.skipTest("N18 recordings not available")
        check = audit_session(path)
        self.assertEqual(check["mode"], "solo")
        self.assertIn("notJoint", check["flags"])
        self.assertFalse(check["controlled"])
        self.assertFalse(check["accepted"])


if __name__ == "__main__":
    unittest.main()
