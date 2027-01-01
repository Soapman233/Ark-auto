"""Offline fixtures for the pair auditor. No engine, model or native files."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_pair_audit as audit


def curriculum():
    cohorts = audit.branch.ref.COHORTS
    return dict(start=9000, blocks=15, size=16, trainBlocks=list(range(10)), validBlocks=list(range(10, 15)),
                cohorts=list(cohorts)*3, rosters=cohorts, extraPerTrainSeed=2,
                purpose="preference-training-only", source="masked AlphaArk", range=[6, 13],
                maxFunds=2, types=[0, 2, 7, 8], main=.4, hiddenEntry=.1, hiddenWin=.5,
                seedSalt=120033, offline=True, verifiedLive=False, deviceInputs=0, reserved=[[1000, 8]])


class PairAuditTests(unittest.TestCase):
    def test_plan_requires_independent_digest_fixed_split_and_disjoint_seeds(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"config.json"
            cfg = curriculum()
            p.write_text(json.dumps(cfg), encoding="utf8")
            pinned = audit.digest(p)
            self.assertEqual(audit.split_plan(p, 9000, pinned), (cfg, False))
            for first, digest in ((9000, None), (9001, pinned), (9000, "untrusted")):
                with self.assertRaises(ValueError):
                    audit.split_plan(p, first, digest)
            for change in (dict(trainBlocks=[*range(11)]), dict(validBlocks=[11, 12, 13, 14]),
                           dict(cohorts=cfg["cohorts"][::-1]), dict(seedSalt=0), dict(extraPerTrainSeed=3),
                           dict(reserved=[[8999, 2]]), dict(reserved=[[9239, 2]]), dict(deviceInputs=False)):
                p.write_text(json.dumps(dict(cfg, **change)), encoding="utf8")
                with self.subTest(change=change), self.assertRaises(ValueError):
                    audit.split_plan(p, 9000, audit.digest(p))

    def test_all_seats_must_partition_actions_and_candidate_offsets(self):
        bands = ["bonus", "a", "b", "c"]
        rows = [dict(n=1, start=i, kstart=i*2, k=2, seed=123, band=band,
                     real=dict(win=True, hid=True, hcl=False,
                               coop=dict(seat=i, draft=list(enumerate(bands))[::-1])))
                for i, band in enumerate(bands)]
        def check(games):
            audit.layout(games, [123], bands, [0, 2, 4, 6, 8])
        check(rows)
        for change in (dict(start=1), dict(kstart=3), dict(k=1), dict(seed=124), dict(band="other"),
                       dict(real=dict(rows[0]["real"], win=1)),
                       dict(real=dict(rows[0]["real"], coop=dict(seat=0, draft=[])))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check([dict(rows[0], **change), *rows[1:]])
        with self.assertRaises(ValueError):
            check(rows[:-1])

    def test_curriculum_replays_two_extra_choices_without_outcome_access(self):
        sections = {s: (dict(seed=s), []) for s in (9, 10)}
        selected = dict(plan=dict(step=2))
        extras = [dict(plan=dict(step=j)) for j in (3, 1)]
        with patch.object(audit.pairs, "choose", return_value=selected), \
                patch.object(audit.pairs, "additional", return_value=extras) as more, \
                patch.object(audit.branch, "team", side_effect=AssertionError("Outcome leakage")):
            entire = list(audit.expected_rows(None, sections, 0, False, 2))
            self.assertEqual([s for s, _, _ in entire], [9, 10])
            more.assert_not_called()
            rows = list(audit.expected_rows(None, sections, 0, True, 2))
            self.assertEqual([(s, r["plan"]["step"]) for s,r,_ in rows], [(9,3), (9,1), (10,3), (10,1)])
            more.assert_called_with(None, sections[10][0], 2, 2)
            more.return_value = extras[:1]
            with self.assertRaises(ValueError):
                list(audit.expected_rows(None, sections, 0, True, 2))

    def test_matching_summaries_cannot_replace_native_state(self):
        row = dict(plan=dict(step=0, expected=2, alternative=0), state=dict(round=8, owned=9),
                   actions=[2, 0], gap=.25)
        selected = dict(seed=41, **row)
        before = dict(win=True, hid=True, hcl=False)
        label = dict(selected, view="native", before=before, after=before, original=dict(kind="sell", uid=7),
                     changed=dict(kind="end"), pairedOutcomeOnly=True, onPolicy=False)
        def check(change, legacy=False):
            audit.check_selection(dict(selected, **change), dict(label, **change), 41, row,
                                  [dict(view="native")], before, legacy)
        check({})
        old = dict(state=dict(round=8, deployed=9))
        check(old, legacy=True)
        for drift in (old, dict(state=dict(round=8, owned=8)), dict(gap=.2), dict(actions=[0, 2]),
                      dict(seed=42), dict(plan=dict(row["plan"], step=1))):
            with self.subTest(drift=drift), self.assertRaises(ValueError):
                check(drift)
        for drift in (dict(before=dict(before, hcl=True)), dict(view="forged"), dict(onPolicy=0)):
            with self.assertRaises(ValueError):
                audit.check_selection(selected, dict(label, **drift), 41, row,
                                      [dict(view="native")], before, False)

    def test_only_one_action_changes_at_same_observation(self):
        plan = dict(step=1, round=8, count=3, expected=0, alternative=2)
        base = [dict(round=r, action=0, view="v", count=3, logits="l") for r in (7, 8, 9)]
        new = [base[0], dict(base[1], action=2), dict(base[2], view="future")]
        audit.confirm_prefix(base, new, plan)
        for step, drift in ((0, dict(view="other")), (0, dict(action=2)), (1, dict(logits="changed")),
                            (1, dict(action=0)), (1, dict(view="different")), (1, dict(count=4))):
            changed = new[:]
            changed[step] = dict(changed[step], **drift)
            with self.subTest(drift=drift), self.assertRaises(ValueError):
                audit.confirm_prefix(base, changed, plan)
        for drift in (dict(step=-1), dict(expected=2), dict(alternative=0)):
            with self.assertRaises(ValueError):
                audit.confirm_prefix(base, new, dict(plan, **drift))

    def test_raw_receipt_must_match_label_and_be_absent_on_control(self):
        plan = dict(step=1, round=8, count=3, expected=0, alternative=2)
        row = dict(seed=41, plan=plan, actions=[2, 0], original=dict(kind="sell", uid=3), changed=dict(kind="end"))
        rec = dict(plan, seed=41, band="band_bonus", original=json.dumps(row["original"]),
                   appliedChoice=json.dumps(row["changed"]))
        status = dict(mode="policy", games=4, errors=0, gen=dict(applied=1, errors=0, fallback=0))
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            status.update(out=str(folder), N=12, K=16)
            (folder/"tok.json").write_text(json.dumps(dict(N=12, K=16)), encoding="utf8")
            def check(records, label=row):
                lines = ["ARK_BRANCH "+json.dumps(x) for x in records]+[json.dumps(status)]
                (folder/"engine.log").write_text("\n".join(lines), encoding="utf8")
                audit.check_log(folder, 1, label)
            check([], None)
            check([rec])
            for records in ([], [rec, rec], [dict(rec, alternative=0)], [dict(rec, expected=False)],
                            [dict(rec, original='{"kind":"sell","uid":9}')], [dict(rec, seed=43)]):
                with self.subTest(records=records), self.assertRaises(ValueError):
                    check(records)
            with self.assertRaises(ValueError):
                check([rec], None)
            status["gen"]["fallback"] = 1
            with self.assertRaises(ValueError):
                check([rec])


if __name__ == "__main__":
    unittest.main()
