"""Synthetic cases only. No controllers, model calls or archive dependencies."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ark_sale_sequence import review_sequence

CORES = {"court": {"a": "a", "elite": "a"}, "other": {"c": "c"}}


def card(uid=1, name="a"):
    return dict(uid=uid, kind="chess", id=name, items=[])


def step(seq, *, session="archive-private", game=0, rnd=7, device="pc", style="court", sale=True):
    own = dict(bandId="band", board=[], hand=[None] * 9 + [card()], temp=[None] * 5)
    state = {"self": own, "config": dict(modeId="mode_multi_abyss"),
             "match": dict(round=rnd, stageId="stage"), "unread": []}
    row = dict(decision="prep", round=rnd, state=state, commandId=f"private-command-{seq}",
               styleCheck=dict(style=style), command=dict(name="ready"))
    if sale:
        row.update(command=dict(name="sell", uid=1),
                   result=dict(estimated=True, handSlot=9, price=1,
                               before=dict(round=rnd, funds=0), after=dict(round=rnd, funds=1)))
    return dict(session=session, game=game, seq=seq, device=device, row=row)


def evidence(event):
    row = event["row"]
    row.update(reserveSec=15, timeLeftSec=90)
    ev = dict(taskId=1, actionId=2, recognitionId=3, slot=9, uid=1, round=row["round"],
              commandId=row["commandId"], node="HandSale.Click", identityVerified=True,
              hudSec=20, leftMs=19500, spentMs=1000, requiredMs=14000, afterSec=12, localOnly=False,
              scores=dict(titleScore=.99, catalogNameScore=.98, levelScore=.96, buttonScore=.95,
                          timerScore=.99, roundScore=.97))
    if event["device"] == "pc":
        ev["pcPressChecked"] = True
    row["handSaleEvidence"] = ev
    return ev


def replay(event):
    raw = json.dumps(event["row"]["state"], ensure_ascii=False, separators=(",", ":"))
    event["replay"] = dict(session=event["session"], game=event["game"], seq=event["seq"],
                           stateHash=hashlib.sha256(raw.encode()).hexdigest(),
                           pair=dict(first=dict(action=dict(kind="sell", uid=1))))
    return event


def findings(*events):
    return review_sequence(events, cores=CORES)["findings"]


class SaleSequenceTests(unittest.TestCase):
    def test_first_and_next_without_receipt(self):
        a = step(1)
        del a["row"]["result"]
        report = review_sequence(iter((a, step(2, rnd=8))), cores=CORES)
        first, second = report["findings"]
        self.assertTrue({"missing-receipt", "missing-budget", "unverified-ocr", "missing-final-clock",
                         "missing-bound-identity", "core", "single-ledger-copy"} <= set(first["flags"]))
        self.assertIn("repeat-unverified-target", second["flags"])
        self.assertEqual(second["prior"], {"command": 1, "unverifiedOrder": 1, "core": 1})
        self.assertEqual(report["firstByGame"], [dict(command=1, commandCore=1, nextUnverifiedOrder=2)])
        self.assertNotIn("private", json.dumps(report))

    def test_non_submission_does_not_imply_a_press(self):
        a = step(1)
        a["row"]["result"]["submitted"] = False
        first, second = findings(a, step(2))
        self.assertIn("reported-not-sent", first["flags"])
        self.assertIn("receipt-conflict", first["flags"])
        self.assertNotIn("unverifiedOrder", second["prior"])
        self.assertNotIn("command", second["prior"])

    def test_overridden_and_reappearing_target(self):
        a = step(1, sale=False)
        proposal = dict(kind="sell", uid=1)
        a["row"].update(proposedCommand=dict(name="sell", uid=1),
                        alphaArk=dict(action=proposal, pairEvidence=dict(first=dict(action=proposal))))
        first, second = findings(a, step(2))
        self.assertEqual(first["source"], "overridden")
        self.assertIn("sale-after-override", second["flags"])
        self.assertNotIn("sale-after-unverified-order", second["flags"])

    def test_first_raw_candidate_is_not_the_final_order(self):
        a = step(1)
        a["row"]["state"]["self"]["hand"][0] = card(2, "c")
        a["row"]["alphaArk"] = dict(pairEvidence=dict(first=dict(action=dict(kind="sell", uid=2))))
        first, second = findings(a)
        self.assertEqual([first["source"], second["source"]], ["overridden", "command"])
        self.assertNotIn("sale-after-override", second["flags"])
        self.assertNotIn("core", first["flags"])

    def test_absent_final_command_is_not_an_override(self):
        a = step(1, sale=False)
        del a["row"]["command"]
        a["row"]["alphaArk"] = dict(action=dict(kind="sell", uid=1))
        first, second = findings(a, step(2))
        self.assertEqual(first["source"], "unresolved")
        self.assertIn("sale-after-unresolved-proposal", second["flags"])
        self.assertNotIn("sale-after-override", second["flags"])

    def test_replay_does_not_change_real_history(self):
        a, b = replay(step(1, sale=False)), replay(step(2))
        saved = deepcopy((a, b))
        _, command, suggestion = findings(a, b)
        self.assertEqual(command, findings(step(1, sale=False), step(2))[0])
        self.assertIn("repeat-replay-proposal", suggestion["flags"])
        self.assertNotIn("estimated-receipt", suggestion["flags"])
        self.assertEqual(saved, (a, b))

    def test_replay_is_bound_to_group_line_and_state(self):
        for key, value in (("session", "other"), ("game", False), ("seq", True), ("stateHash", "bad")):
            a = replay(step(1))
            a["replay"][key] = value
            with self.assertRaises(ValueError):
                findings(a)
        a = replay(step(1))
        a["row"]["state"]["self"]["hand"][9]["id"] = "replacement"
        with self.assertRaises(ValueError):
            findings(a)
        a = replay(step(1))
        del a["replay"]["pair"]["first"]
        with self.assertRaises(ValueError):
            findings(a)

    def test_interleaved_identity_scopes(self):
        rows = findings(step(1), step(1, game=1), step(1, session="other", device="adb"), step(2))
        self.assertEqual([f["group"] for f in rows], [0, 1, 2, 0])
        self.assertEqual(["command" in f["prior"] for f in rows], [False, False, False, True])

    def test_trace_resets_at_gap_attachment_and_missing_target(self):
        mid = step(2, sale=False)
        mid["row"]["state"]["self"]["hand"][9] = None
        attach = dict(step(2), row=dict(decision="match attached"))
        for between in ([], [mid], [attach]):
            last = findings(step(1), *between, step(3))[-1]
            self.assertNotIn("command", last["prior"])
            self.assertEqual("history-gap" in last["flags"], not between)

    def test_reject_duplicate_and_inconsistent_group(self):
        for error in (step(1), step(2, rnd=6), step(2, device="adb"), step(2, game=True),
                      step(2, session=""), step(False)):
            with self.assertRaises(ValueError):
                findings(step(1), error)
        for key, value in (("round", 6), ("commandId", "private-command-1")):
            a = step(2)
            a["row"][key] = value
            with self.assertRaises(ValueError):
                findings(step(1), a)

    def test_full_hand_clears_but_prior_core_persists_across_pivot(self):
        a = step(1, sale=False)
        a["row"]["state"]["self"]["hand"][:9] = [card(i, "filler") for i in range(2, 11)]
        full, pivot = findings(a, step(2, style="other"))
        self.assertEqual(full["source"], "transition")
        self.assertIn("full-hand", full["flags"])
        self.assertTrue({"pivot", "full-hand-cleared", "previous-core"} <= set(pivot["flags"]))
        self.assertEqual(pivot["prior"], dict(core=1, fullHand=1))

    def test_duplicate_uid_and_boolean_are_not_targets(self):
        for uid in (True, 1):
            a = step(1)
            if uid is True:
                a["row"]["command"]["uid"] = True
            else:
                a["row"]["state"]["self"]["board"].append(card(1))
            self.assertIn("ambiguous-target", findings(a)[0]["flags"])

    def test_same_name_twice_or_grade_changed(self):
        a = step(1)
        a["row"]["state"]["self"]["hand"][0] = card(2)
        b = step(2)
        b["row"]["state"]["self"]["hand"][9] = card(2)
        b["row"]["command"]["uid"] = 2
        first, second = findings(a, b)
        self.assertIn("duplicate-card", first["flags"])
        self.assertNotIn("repeat-unverified-target", second["flags"])
        a["row"]["state"]["self"]["hand"][9] = card(1, "elite")
        first, second = findings(a, step(2))
        self.assertIn("variant-in-family", first["flags"])
        self.assertNotIn("single-ledger-copy", first["flags"])
        self.assertIn("uid-identity-changed", second["flags"])
        self.assertNotIn("repeat-unverified-target", second["flags"])

    def test_unknown_style_unread_inventory_and_equipment(self):
        a = step(1, style=None)
        a["row"]["state"]["unread"] = ["self.hand.9"]
        a["row"]["state"]["self"]["hand"][9]["items"] = ["equipment"]
        self.assertTrue({"unknown-style", "unread-inventory", "equipped"} <= set(findings(a)[0]["flags"]))

    def test_final_press_is_never_evidence_of_removal(self):
        for device in ("pc", "adb"):
            a = step(1, device=device)
            ev = evidence(a)
            a["row"]["result"]["removalVerified"] = True
            report = review_sequence([a], cores=CORES)
            self.assertFalse(report["authorized"] or report["deviceInputs"] or report["removalVerified"])
            self.assertEqual(set(report["findings"][0]["flags"]),
                             {"core", "single-ledger-copy", "removal-unverified", "estimated-receipt"})
            ev["pcPressChecked"] = device != "pc"
            self.assertIn("missing-final-clock", findings(a)[0]["flags"])

    def test_budget_bound_clock_and_ocr_are_independent(self):
        a = step(1)
        ev = evidence(a)
        ev.update(leftMs=14000)
        ev["scores"]["timerScore"] = float("nan")
        a["row"]["timeLeftSec"] = 15
        self.assertTrue({"insufficient-final-clock", "unverified-ocr", "insufficient-budget"}
                        <= set(findings(a)[0]["flags"]))
        ev.update(leftMs=19000, requiredMs=1)
        self.assertIn("inconsistent-final-clock", findings(a)[0]["flags"])
        ev.update(uid=True)
        self.assertIn("missing-bound-identity", findings(a)[0]["flags"])

    def test_board_result_must_match_cell_and_round_and_price(self):
        a = step(1)
        row = a["row"]
        own = row["state"]["self"]
        own["hand"][9] = None
        own["board"].append(dict(card(), row=0, col=5))
        result = row["result"]
        del result["handSlot"]
        result.update(stageId="stage", row=0, col=5)
        self.assertNotIn("receipt-conflict", findings(a)[0]["flags"])
        for defect in (dict(row=False), dict(col=6), dict(price=0), dict(stageId="other"),
                       dict(handSlot=9), dict(after=dict(round=8, funds=1))):
            row["result"] = dict(result, **defect)
            self.assertIn("receipt-conflict", findings(a)[0]["flags"])


if __name__ == "__main__":
    unittest.main()
