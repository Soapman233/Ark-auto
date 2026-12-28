"""Offline accounting and experiment boundaries. No simulator or PyTorch required."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import alpha_challenger as trial


def team(seed):
    seats = []
    for i, band in enumerate(trial.coop.BANDS):
        coop = dict(mode="mode_multi_abyss", seat=i, seats=4, draft=[seed, 7], teamLp=40,
                    faDmg=.25 if i == 0 else .125, hcDmg=.125, lpSaved=2)
        real = dict(coop=coop, win=True, hid=True, hcl=False, dead=False,
                    bonds=[["a", 2, 6], ["b", 3, 501]])
        seats.append(dict(real=real, seed=seed, n=120+i, band=band))
    return seats


def stats():
    return dict(games=4, errors=0, gen=dict(errors=0, fallback=0, applied=1))


def rows():
    return trial.coop.read_matches(dict(games=team(10)+team(11)), 2, 10)


class ChallengerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_reward_is_seat_zero_damage_plus_team_outcomes(self):
        first = rows()[10]
        self.assertEqual(trial.score(first), .1875)
        self.assertTrue(first["access"])
        self.assertFalse(first["hidden"])
        self.assertAlmostEqual(trial.reward(first), .1875 + .0015*40 + .00022*501 - .00018*120 + 1)
        for field, value, delta in (("decisionCount", 121, -.00018), ("hidden", True, .55),
                                    ("win", False, -1), ("teamLp", 41, .0015), ("layers", 999, .00022*99)):
            with self.subTest(field=field):
                self.assertAlmostEqual(trial.reward(dict(first, **{field:value})) - trial.reward(first), delta)

    def test_pairing_order_and_bootstrap_gate(self):
        base = rows()
        candidate = {s:dict(base[s], faDmg=.5) for s in reversed(base)}
        result = trial.comparison(base, candidate)
        self.assertEqual(result["candidate"]["n"], 2)
        self.assertEqual(result["ci95"], [.125, .125])
        self.assertEqual((result["better"], result["worse"], result["pairedDamage"]), (2, 0, .125))
        self.assertTrue(result["gate"])
        candidate[10]["faDmg"] = .25
        tied = trial.comparison(base, candidate)
        self.assertGreater(tied["pairedDamage"], 0)
        self.assertEqual(tied["ci95"][0], 0)
        self.assertFalse(tied["gate"])
        self.assertEqual(trial.comparison(base, dict(reversed(list(candidate.items())))), tied)
        base[10]["hidden"] = True
        candidate[10].update(win=False, access=False, faDmg=.5, hcDmg=0)
        lost = trial.comparison(base, candidate)
        self.assertGreater(lost["ci95"][0], 0)
        self.assertEqual(lost["lostMain"], [10])
        self.assertEqual(lost["lostHidden"], [10])
        self.assertFalse(lost["gate"])
        candidate[11]["draft"] = [99]
        with self.assertRaises(ValueError):
            trial.comparison(base, candidate)
        with self.assertRaises(ValueError):
            trial.comparison(base, {10:candidate[10]})

    def test_rejects_partial_mixed_or_fallback_evidence(self):
        for defect in ("valid", "games", "errors", "gen", "fallback", "applied", "draft", "seat", "seed", "mode"):
            with self.subTest(defect=defect):
                summary, seats = stats(), team(17)
                if defect == "games": summary["games"] = 3
                if defect == "errors": summary["errors"] = 1
                if defect == "gen": summary["gen"]["errors"] = 1
                if defect == "fallback": summary["gen"]["fallback"] = 1
                if defect == "applied": summary["gen"]["applied"] = 0
                if defect == "seed": seats[0]["seed"] = 16
                if defect in ("seat", "mode", "draft"):
                    seats[3]["real"]["coop"][defect] = 0
                (self.root/"engine.log").write_text("progress\n"+json.dumps(summary)+"\n", encoding="utf8")
                (self.root/"games.json").write_text(json.dumps(dict(games=seats)), encoding="utf8")
                if defect == "valid":
                    self.assertEqual(list(trial.read_rows(self.root, 1, 17)), [17])
                else:
                    with self.assertRaises(ValueError):
                        trial.read_rows(self.root, 1, 17)

    def test_plan_keeps_exploration_on_train_openings_only(self):
        with patch.object(trial.coop, "run") as runner:
            trial.collect(self.root, 3)
            calls = runner.call_args_list
            self.assertEqual(len(calls), 8)
            with self.assertRaises(FileExistsError):
                trial.collect(self.root, 3)
        plan = trial.read(self.root/"plan.json")
        train, val, test = [set(range(s, s+n)) for s,n in (plan[k] for k in ("train","validation","blind"))]
        self.assertEqual((len(train),len(val),len(test)), (512, 64, 128))
        self.assertFalse(train & val or train & test or val & test)
        observed = {True:[], False:[]}
        for call in calls:
            path, flags, policy, n, start, jobs, engine = call.args
            greedy = call.kwargs["greedy"]
            self.assertEqual(path.parent, self.root)
            self.assertTrue(path.name.startswith("train-" if greedy else "sample-"))
            self.assertEqual((policy, call.kwargs["teammate"], jobs, engine),
                             (trial.coop.TEST, trial.coop.TEST, 3, trial.coop.ENGINE))
            self.assertEqual((flags["SH_TOK"], flags["SH_LITE"], flags["SH_NO_OBS"]), ("1","0","1"))
            self.assertEqual(flags["ECON_MODE"], "mode_multi_abyss")
            self.assertEqual(flags["ECON_COOP_BANDS"].split(",")[0], "band_bonus")
            observed[greedy].extend(range(start,start+n))
        self.assertEqual(observed[True], sorted(train))
        self.assertEqual(observed[False], sorted(train))

    def test_environment_keeps_three_teammates_on_reference(self):
        def fake_process(argv, *, stdout, env, **kwargs):
            self.assertEqual(argv[2:], ["policy","1","17",str(trial.coop.TEST),"1","2"])
            self.assertEqual(env["ECON_COOP_NETS"], "band_bonus=challenger")
            self.assertEqual(env["ECON_MODE"], "mode_multi_abyss")
            self.assertFalse({"SH_REMOTE", "ECON_COOP_NETS_RELOAD", "SP_TEST", "UPEVAL_URL"} & env.keys())
            stdout.write(json.dumps(stats()).encode())
            trial.save(Path(argv[1])/"games.json", dict(games=team(17)))
            return SimpleNamespace(returncode=0)

        dirty = dict(SH_REMOTE="1", ECON_MODE="other", ECON_COOP_NETS_RELOAD="1", SP_TEST="x", UPEVAL_URL="x")
        with patch.dict(os.environ, dirty), patch.object(trial.coop.subprocess, "run", fake_process), patch("builtins.print"):
            result, _ = trial.coop.run(self.root/"sim", trial.coop.config(trial.GEN), Path("challenger"),
                                       1, 17, 2, trial.coop.ENGINE, teammate=trial.coop.TEST, greedy=True)
        self.assertEqual(list(result), [17])

    def test_grouped_reuses_only_training_openings_and_changes_policy_streams(self):
        trial.save(self.root / "plan.json", trial.SPLITS)
        with patch.object(trial.coop, "run", return_value=(rows(), 0)) as run, \
                patch.object(trial, "read_rows", return_value=rows()):
            trial.collect(self.root / "grouped", 3, grouped=True)
            self.assertEqual(len(run.call_args_list), 8)
            seen = set()
            for call in run.call_args_list:
                _, flags, model, n, seed, *_ = call.args
                self.assertEqual((n, model, call.kwargs["greedy"]), (128, trial.coop.TEST, False))
                seen.add((flags["ECON_SALT"], seed))
            self.assertEqual(seen, {(str(i), trial.SPLITS["train"][0] + j*128)
                                    for i in (1,2) for j in range(4)})
        used = set()
        for plan in (trial.SPLITS, trial.GROUP_SPLITS, trial.TEMPORAL_SPLITS):
            self.assertEqual(plan["train"], trial.SPLITS["train"])
            for split in ("validation","blind"):
                start, count = plan[split]
                self.assertTrue(used.isdisjoint(range(start, start+count)))
                self.assertGreater(start, sum(plan["train"]))
                used.update(range(start, start+count))

    def freeze(self):
        engine = self.root/"simulator"
        engine.write_bytes(b"synthetic engine")
        spec = self.root/"metadata"
        spec.write_text("{}", encoding="utf8")
        for key, value in (("ENGINE", engine), ("META", trial.coop.digest(spec))):
            mocked = patch.object(trial.coop, key, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        names = trial.CANDIDATES
        hashes = {}
        for name in names:
            path = self.root/"weights"/name/"model"
            path.parent.mkdir(parents=True)
            path.write_bytes(name.encode())
            path.with_suffix(".json").write_bytes(spec.read_bytes())
            hashes[name] = trial.coop.digest(path)
        trial.save(self.root/"fit.json", dict(source=trial.PT_HASH, engine=trial.coop.digest(engine),
                                              epochs=[dict(name=k,sha256=v) for k,v in hashes.items()]))
        reports = {k:dict(candidate=dict(main=w, hidden=h, teamLp=40), pairedDamage=d)
                   for k,w,h,d in zip(names,(61,62,62),(60,60,59),(.2,.05,.1))}
        (self.root/"validation").mkdir()
        trial.store_reports(self.root, "validation", reports, hashes)
        frozen = trial.read(self.root/"selection.json")
        self.assertEqual((frozen["name"], frozen["sha256"]), (names[1], hashes[names[1]]))
        self.assertIs(frozen["deployment"], False)
        self.assertEqual(frozen["reference"], trial.coop.HASHES[trial.coop.TEST])
        with self.assertRaises(FileExistsError):
            trial.store_reports(self.root, "validation", reports, hashes)
        return names, hashes, frozen

    def test_preflight_rejects_changes_before_opening_any_games(self):
        names, hashes, frozen = self.freeze()
        chosen = self.root/"weights"/names[1]/"model"
        validation = self.root/"validation"/"report.json"
        fit = trial.read(self.root/"fit.json")
        selection = self.root/"selection.json"
        for path, change in (
                (selection, dict(frozen, name=names[2], sha256=hashes[names[2]])),
                (selection, dict(frozen, reference="other")),
                (selection, dict(frozen, deployment=True)),
                (selection, dict(frozen, sha256=hashes[names[0]])),
                (validation, {names[1]:trial.read(validation)[names[1]]}),
                (self.root/"fit.json", dict(fit, source="other")),
                (self.root/"fit.json", dict(fit, epochs=fit["epochs"][:-1])),
                (trial.coop.ENGINE, "different"), (chosen, "different"), (chosen.with_suffix(".json"), [])):
            with self.subTest(path=path.name), patch.object(trial.coop, "run") as runner:
                original = path.read_bytes()
                path.write_text(json.dumps(change), encoding="utf8")
                try:
                    with self.assertRaises(ValueError):
                        trial.evaluate(self.root, "blind", 2)
                    runner.assert_not_called()
                    self.assertFalse((self.root/"blind").exists())
                finally:
                    path.write_bytes(original)

    def test_validation_freezes_one_candidate_and_replay_is_exclusive(self):
        names, _, frozen = self.freeze()
        # No real experiment paths, engine or actual weights in this test.
        def fake_run(folder, *args, **kwargs):
            folder.mkdir(parents=True, exist_ok=False)
            return rows(), 0
        with patch.object(trial.coop, "run", side_effect=fake_run) as runner, patch("builtins.print"):
            trial.evaluate(self.root, "blind", 2)
            self.assertEqual(runner.call_count, 2)
            chosen = self.root/"weights"/names[1]/"model"
            self.assertEqual([c.args[2] for c in runner.call_args_list], [trial.coop.TEST, chosen])
            for call in runner.call_args_list:
                self.assertEqual(call.args[3:5], tuple(reversed(trial.SPLITS["blind"])))
                self.assertTrue(call.kwargs["greedy"])
                self.assertEqual(call.kwargs["teammate"], trial.coop.TEST)
            with self.assertRaises(ValueError):
                trial.evaluate(self.root, "blind", 2)
            self.assertEqual(runner.call_count, 2)
            self.assertEqual(trial.read(self.root/"selection.json"), frozen)


if __name__ == "__main__":
    unittest.main()
