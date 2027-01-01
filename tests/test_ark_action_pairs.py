"""Standard-library fixtures for matched, offline action labels. No simulator."""
from array import array
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_action_pairs as pairs
import alpha040_pair


def trajectory(rounds, gaps):
    """Each teacher decision ranks a sale over an equip by the supplied gap."""
    n = len(rounds)
    state = [0.] * 32
    state[2], state[3], state[5], state[9] = .5, .5, 1/3, .3
    state[10], state[12], state[16] = .6, 9/18, 4/6
    return SimpleNamespace(
        toff=list(range(n+1)), tn=[1]*n, ti={(i, j): v for i in range(n)
                                           for j, v in ((0, 0), (4, 1))},
        tf=[state[:] for _ in rounds], round=rounds,
        koff=list(range(0, 2*n+1, 2)), ct=array("B", [2, 8]*n),
        lg=array("f", (v for gap in gaps for v in (gap, 0))), a=[0]*n)


def config():
    return dict(purpose="preference-training-only", offline=True, deviceInputs=0,
                verifiedLive=False, range=[6, 13], maxFunds=2, types=[0, 2, 7, 8],
                start=41, size=1, blocks=2, trainBlocks=[0], validBlocks=[1], seedSalt="test")


def seats(seed):
    return [dict(seed=seed, band=band, hardBan=["ban"], err=None, start=2*i, n=2,
                 real=dict(win=True, hid=True, hcl=False, coop=dict(mode="mode_multi_abyss", seat=i)))
            for i, band in enumerate(("band_bonus", "band_amiya", "band_fund", "band_takecare"))]


class ActionPairTests(unittest.TestCase):
    def test_rotating_teammates_is_balanced_and_requires_actual_in_game_draft(self):
        cohorts = pairs.branch.ref.COHORTS
        cfg = dict(config(), blocks=15, size=16, trainBlocks=list(range(10)), validBlocks=list(range(10,15)),
                   rosters=cohorts, cohorts=list(cohorts)*3, extraPerTrainSeed=2)
        rows = [r for seed in range(41,57) for r in seats(seed)]
        info = dict(seed=41, games=16, cohort="standard")
        for row in rows:
            row["real"]["coop"]["draft"] = list(reversed(list(enumerate(cohorts["standard"].split(",")))))
        with patch.object(pairs, "read", return_value=info):
            check = lambda plan=cfg: pairs.verify_cohort(plan, 0, Path("block0"), rows)
            check()
            for bad in (dict(cohorts=list(reversed(cfg["cohorts"]))), dict(rosters={}), dict(extraPerTrainSeed=3),
                        dict(validBlocks=[11]), dict(size=17)):
                with self.assertRaises(ValueError):
                    check(dict(cfg, **bad))
            with self.assertRaises(ValueError):
                check(config())
            rows[-1]["band"] = "band_ursus"
            with self.assertRaises(ValueError):
                check()
            rows[-1]["band"] = "band_takecare"
            rows[-1]["real"]["coop"]["draft"].append((1, "band_amiya"))
            with self.assertRaises(ValueError):
                check()

    def test_curriculum_reserves_all_240_seeds_before_starting(self):
        with TemporaryDirectory() as tmp, patch.object(pairs.branch, "build") as build:
            root = Path(tmp)/"data"
            for seed, reserved in ((0, [[239,1]]), (500, [[499,2]]), (2**32-239, [[0,1]])):
                with self.assertRaises(ValueError):
                    pairs.initialize(root, seed, 1, reserved, curriculum=True)
            build.assert_not_called()
            self.assertFalse(root.exists())

    def test_receipt_kinds_must_match_both_ranked_actions_in_order(self):
        actions = [dict(kind="end"), dict(kind="buy", idx=1), dict(kind="sell", uid=3),
                   dict(kind="refresh"), dict(kind="level"), dict(kind="freeze"),
                   dict(kind="field", uid=3), dict(kind="bench", uid=3),
                   dict(kind="equip", item=5, target=3)]
        for i, action in enumerate(actions):
            j = 8 if i != 8 else 2
            with self.subTest(kind=i):
                pairs.validate_actions([i, j], action, actions[j])
                with self.assertRaises(ValueError):
                    pairs.validate_actions([i, j], actions[j], action)
        # Rust can encode a destruction with the sale token. It cannot label a sale.
        destroy = dict(kind="destroy", uid=3)
        for original, changed in (({}, actions[8]), (None, actions[8]), (actions[2], []),
                                  (destroy, actions[8]),
                                  (actions[2], dict(kind="buy", idx=0)), (actions[2], actions[2])):
            with self.subTest(original=original, changed=changed), self.assertRaises(ValueError):
                pairs.validate_actions([2, 8], original, changed)
        with self.assertRaises(ValueError):
            pairs.validate_actions([8, 2], actions[8], destroy)
        for kinds in ((2,), [2, 8, 1], [2, -1], [2, 9], [2., 8], [True, 8]):
            with self.subTest(kinds=kinds), self.assertRaises(ValueError):
                pairs.validate_actions(kinds, actions[1 if kinds[0] is True else 2], actions[8])

    def test_proposal_uses_stable_highest_different_economic_kind(self):
        self.assertEqual(pairs.proposal([8, 2, 2, 7], [2., 4., 3., 2.]), (1, 0))
        self.assertEqual(pairs.proposal([0, 8, 2], [1., 1., 1.]), (0, 1))
        self.assertEqual(pairs.proposal([1, 14, 7], [5., 4., 3.]), (0, 2))
        for kinds in ([], [0], [8, 8], [9, 0], [2, 10], [1, 3, 8]):
            with self.subTest(kinds=kinds):
                self.assertIsNone(pairs.proposal(kinds, list(range(len(kinds), 0, -1))))
        for logits in ([1.], [1., float("nan")], [float("inf"), 1.]):
            with self.assertRaises(ValueError):
                pairs.proposal([1, 2], logits)

    def test_pre_action_features_and_greedy_identity(self):
        run = trajectory([5, 6, 13, 14, 7], [1]*5)
        run.tf[2][1] = .1
        run.tf[4][1] = .15
        for i in (0, 3, 4):
            self.assertIsNone(pairs.feature_row(run, i, i))
        self.assertEqual(pairs.feature_row(run, 1, 0)["state"]["gold"], 0)
        row = pairs.feature_row(run, 2, 1)
        self.assertEqual(row["plan"], dict(step=1, round=13, count=2, expected=0, alternative=1))
        self.assertEqual(row["actions"], [2, 8])
        self.assertEqual(row["state"], dict(round=13, gold=2, life=20, level=3,
                                            room=3, owned=9, freeRefresh=1))
        run.a[2] = 1
        with self.assertRaises(ValueError):
            pairs.feature_row(run, 2, 1)
        run.ti[1, 0] = 1
        with self.assertRaises(ValueError):
            pairs.feature_row(run, 1, 0)

    def test_initial_choice_depends_on_salt_seed_and_local_step_only(self):
        run = trajectory([6, 7, 8, 9, 10], [4, 3, 2, 1, 0])
        game = dict(start=1, n=4, seed=41)
        expected = min(range(4), key=lambda j: hashlib.sha256(f"test/41/{j}".encode()).digest())
        row = pairs.choose(run, game, "test")
        self.assertEqual(row["plan"]["step"], expected)
        self.assertEqual(row, pairs.choose(run, dict(game, real=dict(hcl=True)), "test"))
        run.round = [14]*5
        with self.assertRaises(ValueError):
            pairs.choose(run, game, "test")

    def test_enrichment_skips_initial_step_and_prefers_round_diversity_then_gap(self):
        run = trajectory([6, 6, 6, 7, 8, 7, 9], [0, 1, 2, 3, 3, 4, 0])
        game = dict(start=1, n=6, seed=41)
        rows = pairs.additional(run, game, skip=5, count=4)
        self.assertEqual([r["plan"]["step"] for r in rows], [0, 2, 3, 1])
        self.assertEqual([r["plan"]["round"] for r in rows], [6, 7, 8, 6])
        self.assertEqual(len(pairs.additional(run, game, skip=5, count=20)), 5)

    def test_enrichment_rechecks_archived_training_label_and_accepts_legacy_count(self):
        run = trajectory([6, 7], [2, 1])
        run.games = seats(41)
        line = [dict(round=r, view=f"view{r}", action=0, count=2, logits="scores") for r in (6, 7)]
        row = pairs.choose(run, run.games[0], "test")
        step = row["plan"]["step"]
        before = dict(win=True, hid=True, hcl=False)
        label = dict(seed=41, before=before, after=before, onPolicy=False, pairedOutcomeOnly=True,
                     view=line[step]["view"], original=dict(kind="sell", uid=3),
                     changed=dict(kind="equip", item=5, target=3), **row)
        prior = dict(split="train", deviceInputs=0, onPolicy=False, labels=[label])
        folder = Path("block0")
        info = dict(seed=41, games=1, models=dict(base="teacher"))
        records = {folder/"pair.json": info, folder/"outcomes.json": prior}
        with patch.dict(sys.modules, numpy=SimpleNamespace()), patch.object(sys, "path", sys.path[:]), \
                patch.object(pairs, "read", side_effect=records.__getitem__), \
                patch.object(pairs.branch, "setting"), patch.object(pairs.branch, "timeline", return_value=line), \
                patch.multiple(pairs.branch.ref, read_verified=lambda p: b"", verify_choices=lambda *a: None,
                               load_run=lambda *a: (run, [], [])), \
                patch.object(alpha040_pair, "export", return_value="teacher"):
            def prepare(**updates):
                records[folder/"outcomes.json"] = dict(prior, **updates)
                return pairs.prepare(folder, "test", enrich=True)

            samples = prepare()
            self.assertEqual([(s[0], s[2]["plan"]["step"]) for s in samples], [(41, 1-step)])
            legacy = dict(label["state"])
            legacy["deployed"] = legacy.pop("owned")
            self.assertEqual(prepare(labels=[dict(label, state=legacy)]), samples)
            for change in (dict(split="validation"), dict(onPolicy=True), dict(deviceInputs=1),
                           dict(labels=[]), dict(labels=[label, label])):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    prepare(**change)
            for change in (dict(seed=42), dict(pairedOutcomeOnly=False), dict(view="other"),
                           dict(before=dict(before, hcl=True)), dict(state=dict(legacy, deployed=4)),
                           dict(original=dict(kind="destroy", uid=3)), dict(changed=dict(kind="end")),
                           dict(state=dict(row["state"], owned=4)), dict(state=dict(row["state"], gold=1)),
                           dict(state=dict(row["state"], life=10)), dict(state=dict(row["state"], deployed=4)),
                           dict(plan=dict(row["plan"], step=1-step)), dict(gap=42), dict(actions=[8, 2])):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    prepare(labels=[dict(label, **change)])
            with patch.object(pairs, "additional", return_value=[row]), self.assertRaises(ValueError):
                prepare()

    def test_enrichment_never_visits_validation_and_duplicate_steps_fail_before_launch(self):
        row = pairs.feature_row(trajectory([7], [1]), 0, 0)
        with TemporaryDirectory() as tmp, patch.object(pairs.branch, "build"), \
                patch.object(pairs, "prepare") as prep, patch.object(pairs, "intervene") as launch:
            root = Path(tmp)
            block = root/"block0"
            block.mkdir()
            pairs.branch.save(root/"config.json", config())
            sample = (41, block, row, [], [], {})
            prep.return_value = [sample, sample]
            with self.assertRaises(ValueError):
                pairs.collect(root, 1, enrich=True)
            launch.assert_not_called()
            self.assertFalse((block/"enriched").exists())
            prep.reset_mock()
            prep.return_value = [sample]
            launch.return_value = dict(seed=41, pairedOutcomeOnly=True, onPolicy=False, **row)
            with redirect_stdout(StringIO()):
                pairs.collect(root, 1, enrich=True)
            prep.assert_called_once_with(block, "test", enrich=True)
            record = pairs.read(block/"enriched.json")
            self.assertEqual(record["split"], "train")
            self.assertIs(record["onPolicy"], False)
            self.assertFalse((root/"block1").exists())

    def test_plan_must_be_training_only_offline_and_split_before_build(self):
        for change in (dict(purpose="benchmark"), dict(offline=False), dict(verifiedLive=True),
                       dict(deviceInputs=1), dict(validBlocks=[0, 1]), dict(blocks=3)):
            with self.subTest(change=change), patch.object(pairs.branch, "build") as build, \
                    patch.object(pairs, "read", return_value=dict(config(), **change)):
                with self.assertRaises(ValueError):
                    pairs.collect(Path("split"), 1, enrich=True)
                build.assert_not_called()

    def test_pair_binds_receipt_and_entire_prefix_to_a_single_intervention(self):
        row = pairs.feature_row(trajectory([6, 7], [1, 1]), 1, 1)
        original = [dict(round=r, count=2, action=0, view=f"view{r}", logits="scores")
                    for r in (6, 7)]
        games, before = pairs.branch.team(seats(41), 41)
        team = [(g["band"], g["hardBan"]) for g in games]
        receipt = dict(row["plan"], seed=41, band="band_bonus",
                       original='{"kind":"sell","uid":3}', appliedChoice='{"kind":"equip","item":5,"target":3}')

        def recorded(args, *, env, stdout, **kwargs):
            self.assertEqual(json.loads(env[pairs.branch.KEY]), {"41": row["plan"]})
            pairs.branch.save(Path(args[1])/"games.json", dict(games=games))
            for rec in receipts:
                stdout.write(b"ARK_BRANCH "+json.dumps(rec).encode()+b"\n")
            stdout.write(b'{"games":4,"errors":0,"gen":{"fallback":0,"applied":1,"errors":0}}\n')

        with TemporaryDirectory() as tmp, patch.object(pairs.branch, "setting", side_effect=lambda *a: {}), \
                patch.object(pairs.branch.subprocess, "run", side_effect=recorded), \
                patch.object(pairs.branch, "timeline") as timeline:
            root = Path(tmp)
            engine = root/"stub"
            engine.write_bytes(b"fixture")
            pairs.branch.save(root/"config.json", config())
            sample = (41, root/"block0", row, original, team, before)
            valid = [original[0], dict(original[1], action=1)]
            receipts = [receipt]
            timeline.return_value = valid
            record = pairs.intervene(engine, root/"ok", sample)
            self.assertTrue(record["pairedOutcomeOnly"])
            self.assertFalse(record["onPolicy"])
            self.assertEqual(record["changed"], dict(kind="equip", item=5, target=3))
            self.assertEqual(record["view"], "view7")
            for i, receipts in enumerate(([], [receipt, receipt], [dict(receipt, step=0)],
                                          [dict(receipt, expected=1)], [dict(receipt, alternative=0)],
                                          [dict(receipt, seed=42)], [dict(receipt, round=8)],
                                          [dict(receipt, original='{"kind":"end"}')],
                                          [dict(receipt, appliedChoice='{"kind":"refresh"}')])):
                with self.subTest(receipts=receipts), self.assertRaises(ValueError):
                    pairs.intervene(engine, root/f"receipt{i}", sample)
                self.assertFalse((root/f"receipt{i}"/"41"/"base-at-1"/"outcome.json").exists())
            receipts = [receipt]
            for i, (j, drift) in enumerate(((0, dict(action=1)), (0, dict(view="new")),
                                            (1, dict(action=0)), (1, dict(view="other")),
                                            (1, dict(logits="other")), (1, dict(count=3)))):
                changed = valid.copy()
                changed[j] = dict(changed[j], **drift)
                timeline.return_value = changed
                with self.subTest(step=j, drift=drift), self.assertRaises(ValueError):
                    pairs.intervene(engine, root/f"drift{i}", sample)
                self.assertFalse((root/f"drift{i}"/"41"/"base-at-1"/"outcome.json").exists())
            timeline.return_value = valid
            games[2]["hardBan"] = ["different"]
            with self.assertRaises(ValueError):
                pairs.intervene(engine, root/"teammate", sample)


if __name__ == "__main__":
    unittest.main()
