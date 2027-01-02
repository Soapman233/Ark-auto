"""Synthetic input only. No device, archive or native model is accessed."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ark_shift_identity import identity_sha256, review
import desktop_alpha


BUILD = "Joint-Synthetic"
ABYSS = "mode_multi_abyss"
NORMAL = "mode_multi_normal"


def digest(text):
    return sha256(text.encode("ascii")).hexdigest()


def candidate():
    return dict(trialSha256=digest("registration"), policySha256=digest("rule"),
                weightsSha256=digest("checkpoint"), alphaModel="econ-v0.4.0",
                alphaModelSha256=desktop_alpha.HASHES["econ-v0.4.0"],
                scopes=[dict(modeId=ABYSS, seat=0), dict(modeId=ABYSS, seat=1),
                        dict(modeId=NORMAL, seat=0)])


def game(i=1, *, mode=ABYSS, seat=0, build=BUILD, model=None):
    # Encode the pin independently, including for intentionally invalid models.
    model = deepcopy(candidate() if model is None else model)
    pin = digest(json.dumps(model, separators=(",", ":"), sort_keys=True))
    context = dict(session=f"20270101-120000-{i:06x}", modeId=mode, seat=seat, build=build)
    actions, receipts = [], []
    for j, rnd in enumerate((14, 14, 15), start=1):
        link = dict(**context, identitySha256=pin, round=rnd, taskId=j,
                    commandId=f"{100*i+j:032x}", commandSha256=digest(f"move-{j}"))
        actions.append(dict(**link, policyUsed=True, submitted=True))
        receipts.append(dict(**link, applied=True, verified=True))
    return dict(**context, identity=model, source="desktop", offline=False, controlled=True,
                policyLoaded=True, alphaModelLoaded=True, actions=actions, receipts=receipts)


class ShiftIdentityTests(unittest.TestCase):
    def reject(self, *sessions, model=None):
        with self.assertRaises(ValueError):
            review(candidate() if model is None else model, list(sessions), build=BUILD)

    def test_exact_series_only_yields_a_synthetic_review(self):
        rows = [game(i) for i in (1, 2, 3)]
        original = deepcopy(rows)
        result = review(candidate(), rows, build=BUILD)
        self.assertEqual(original, rows)
        self.assertEqual(result, dict(
            status="manualReviewOnly", sessions=3, actions=9, synthetic=True,
            identitySha256=rows[0]["actions"][0]["identitySha256"], verifiedLive=False,
            reviewCandidate=False, releaseAllowed=False, samePolicyVerified=False))
        self.assertEqual(review(candidate(), [game(mode=NORMAL)], build=BUILD)["actions"], 3)

    def test_runtime_and_trial_must_pin_more_than_alpha(self):
        only = dict(alphaModel="econ-v0.4.0")
        self.reject(game(model=only))
        self.reject(game(model=only), model=only)
        for field in ("trialSha256", "policySha256", "weightsSha256", "alphaModelSha256"):
            with self.subTest(field=field):
                changed = candidate()
                changed[field] = digest("other")
                self.reject(game(model=changed))
                self.reject(game(), game(2, model=changed))
                for bad in (None, True, 1, "", "f"*63, "F"*64, "0"*64, "g"*64):
                    changed[field] = bad
                    self.reject(game(model=changed), model=changed)

    def test_legacy_model_is_not_a_candidate_even_if_reported_consistently(self):
        for version in ("econ-v0.3.0", "econ-v0.3.2"):
            old = candidate()
            old.update(alphaModel=version, alphaModelSha256=desktop_alpha.HASHES[version])
            self.reject(game(model=old), model=old)
        for weights in desktop_alpha.HASHES.values():
            old = dict(candidate(), weightsSha256=weights)
            self.reject(game(model=old), model=old)
        wrong = dict(candidate(), alphaModelSha256=digest("other"))
        self.reject(game(model=wrong), model=wrong)

    def test_unsupported_pairs_and_changes_within_supported_scope(self):
        self.reject(game(mode=NORMAL, seat=1))
        self.reject(game(), game(2, mode=NORMAL))
        self.reject(game(), game(2, seat=1))
        self.reject(game(), game(2, build="Joint-Older"))
        self.reject(game(build="Joint-Older"))
        for seat in (True, False, 0.0, -1, 4, "0", None):
            with self.subTest(seat=seat):
                self.reject(game(seat=seat))
                model = dict(candidate(), scopes=[dict(modeId=ABYSS, seat=seat)])
                self.reject(game(model=model, seat=seat), model=model)
        for scopes in ([], None, [{}], [dict(modeId="solo", seat=0)], candidate()["scopes"]*2):
            model = dict(candidate(), scopes=scopes)
            self.reject(game(model=model), model=model)
        wider = candidate()
        wider["scopes"].append(dict(modeId=ABYSS, seat=2))
        self.reject(game(model=wider))

    def test_no_records_duplicate_or_non_desktop_session(self):
        self.reject()
        self.reject(game(), game(2), game())
        for name, value in (("offline", True), ("offline", 0), ("source", "simulation"),
                            ("controlled", False), ("policyLoaded", False),
                            ("alphaModelLoaded", False), ("policyLoaded", 1),
                            ("session", ""), ("session", "  "), ("build", None)):
            with self.subTest(name=name, value=value):
                self.reject(dict(game(), **{name: value}))
        for build in ("", " ", None, False):
            with self.assertRaises(ValueError):
                review(candidate(), [game(build=build)], build=build)

    def test_missing_fields_at_every_level(self):
        for key in candidate():
            model = candidate()
            del model[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                identity_sha256(model)
        for part in (None, "identity", "actions", "receipts"):
            def target(row):
                if part is None:
                    return row
                return row[part] if part == "identity" else row[part][0]
            for key in target(game()):
                row = game()
                del target(row)[key]
                with self.subTest(part=part, missing=key):
                    self.reject(row)
        self.reject(dict(game(), simulated=True))

    def test_evidence_must_refer_to_this_policy_and_action(self):
        changes = dict(session=game(2)["session"], build="other", modeId=NORMAL, seat=1,
                       identitySha256=digest("other"), round=13, taskId=4,
                       commandId="a"*32, commandSha256=digest("other-command"))
        for part in ("actions", "receipts"):
            for key, value in changes.items():
                with self.subTest(part=part, key=key):
                    row = game()
                    row[part][0][key] = value
                    self.reject(row)
            for flag in (("submitted", "policyUsed") if part == "actions" else ("verified", "applied")):
                for value in (False, 1, "true"):
                    row = game()
                    row[part][0][flag] = value
                    self.reject(row)

    def test_relabeling_both_sides_cannot_transfer_a_receipt(self):
        for key, value in (("modeId", NORMAL), ("seat", False), ("seat", 1),
                           ("build", "other"), ("session", game(2)["session"]),
                           ("taskId", True), ("taskId", 0), ("round", True), ("round", 16),
                           ("commandId", ""), ("commandSha256", "abc"),
                           ("identitySha256", digest("other"))):
            with self.subTest(field=key, value=value):
                row = game()
                for part in ("actions", "receipts"):
                    row[part][0][key] = value
                self.reject(row)
        self.reject(dict(game(), receipts=game(2)["receipts"]))

    def test_empty_repeated_reordered_or_unconfirmed_commands(self):
        self.reject(dict(game(), actions=[], receipts=[]))
        for part in ("actions", "receipts"):
            row = game()
            row[part].pop()
            self.reject(row)
            row = game()
            row[part].reverse()
            self.reject(row)
        for key in ("commandId", "taskId"):
            row = game()
            for part in ("actions", "receipts"):
                row[part][1][key] = row[part][0][key]
            self.reject(row)
        row = game()
        for part in ("actions", "receipts"):
            row[part].reverse()
        self.reject(row)


if __name__ == "__main__":
    unittest.main()
