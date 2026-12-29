"""Independent projection and immutable 0.7.9 digest. No client, game or account."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "tools"))
from desktop_policy_receipt import matches, receipt

SESSION = "synthetic"
COMMAND = "0"*12 + "40008000" + "0"*12
FIELDS = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")


def prep():
    return dict(decision="prep", round=1, action="ready", decisionSource="clock",
                command={"name": "ready"}, proposedAction="refresh", proposedActionId=1,
                proposedCommand={"name": "refresh"}, commandId=COMMAND, result={"submitted": True})


def worker(*rows):
    log = []
    for i, row in enumerate(rows, 1):
        log.append(deepcopy({k: row[k] for k in FIELDS if k in row}))
        log.append(dict(policyReceipt=receipt(row, SESSION, i)))
    return log


def verified(rows, log):
    return matches(rows, log, SESSION, require_integrity=True)


class PolicyIntegrity(unittest.TestCase):
    def test_079_digest_compatible_but_not_eligible_as_current(self):
        row = prep()
        log = worker(row)
        self.assertTrue(verified([row], log))
        self.assertEqual(log[1]["policyReceipt"]["version"], 2)
        del log[1]["policyReceipt"]["version"]
        self.assertFalse(verified([row], log))
        self.assertFalse(matches([row], log, SESSION))
        # Independently produced by the unmodified 0.7.9 implementation.
        log[1]["policyReceipt"] = dict(session=SESSION, seq=1, commandId=COMMAND, source="ordinary",
            sha256="9d5e7108ba7a304e05ed1b7b1b4c2ccb68c3a5371355b4744a0e2f9a368ad084")
        self.assertTrue(matches([row], log, SESSION))
        self.assertFalse(verified([row], log))
        another = dict(row, round=2, commandId="1"+COMMAND[1:])
        mixed = log + worker(row, another)[2:]
        self.assertFalse(matches([row, another], mixed, SESSION))
        log[0]["commandId"] = COMMAND
        self.assertFalse(matches([row], log, SESSION))

    def test_original_proposal_fields_are_bound_even_when_ready_is_unchanged(self):
        row = prep()
        for code, action in [(1, "refresh"), (200, "move"), (201, "equip")]:
            row.update(proposedActionId=code, proposedAction=action, proposedCommand=dict(name=action))
            log = worker(row)
            self.assertTrue(verified([row], log))
            for key, bad in (("proposedActionId", True), ("proposedActionId", float(code)),
                             ("proposedActionId", 999999), ("proposedAction", "sell")):
                with self.subTest(action=action, key=key, bad=bad):
                    changed = dict(row, **{key: bad})
                    self.assertFalse(verified([changed], log))
                    del changed[key]
                    self.assertFalse(verified([changed], log))

    def test_worker_types_extra_identity_and_missing_optional_fields(self):
        row = dict(prep(), screen="prep", error=None, screenshot="frame.png", fieldCheck={"ok": True})
        original = worker(row)
        self.assertTrue(verified([row], original))
        for delta in (dict(round=True), dict(round=1.), dict(result={"submitted": 1}),
                      dict(result={"submitted": False}), dict(commandId="f"*32), dict(commandId=COMMAND),
                      dict(alphaArk={}), dict(actionId=1), dict(fieldCheck={"ok": 1}), dict(t=1)):
            with self.subTest(delta=delta):
                log = deepcopy(original)
                log[0].update(delta)
                self.assertFalse(verified([row], log))
        for field in FIELDS:
            with self.subTest(missing=field):
                log = deepcopy(original)
                del log[0][field]
                self.assertFalse(verified([row], log))
        # Editing both copies of a visible field still conflicts with the independent receipt.
        original[0]["screen"] = row["screen"] = "other"
        self.assertFalse(verified([row], original))

    def test_order_and_types_on_identical_visible_actions(self):
        a, b = prep(), dict(prep(), commandId="1"+COMMAND[1:])
        one, proof, two, second = worker(a, b)
        self.assertEqual(one, two)
        self.assertTrue(verified([a, b], [one, {"diagnostic": 0}, proof, two, second]))
        for log in ([one, two, proof, second], [one, second, two, proof],
                    [one, proof, two, proof], [one, proof, two], [one, proof, two, second, second]):
            self.assertFalse(verified([a, b], log))
        for key, value in (("version", 2.), ("version", True), ("seq", True), ("seq", 1.),
                           ("session", "elsewhere"), ("commandId", b["commandId"])):
            envelope = dict(proof["policyReceipt"], **{key: value})
            self.assertFalse(verified([a], [one, dict(policyReceipt=envelope)]))

    def test_no_proposal_or_command_id_on_scan_clock(self):
        row = dict(decision="prep", action="ready", round=4, decisionSource="scan-clock",
                   command={"name": "ready"}, result={"startedRound": 4, "submitted": True})
        log = worker(row)
        self.assertTrue(verified([row], log))
        self.assertFalse(verified([dict(row, proposedActionId=None)], log))


if __name__ == "__main__":
    unittest.main()
