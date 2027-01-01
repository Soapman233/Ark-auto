"""Registration, interventions and scoring on synthetic four-seat fixtures only."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_scout_trial as trial
import ark_scout_score as score


def fixture():
    from test_ark_scout import model, observation
    obs = dict(observation(), ways=6)
    obs["options"][1]["trials"][-1][1] = 0
    obs["options"][3]["trials"] = [[1, 1, .31, 2] for _ in range(6)]
    return model(), obs


def example(g):
    return dict(**g, fallback=0, probes=True, searched=False, core=None, win=True,
                hid=True, hcl=False, pick=dict.fromkeys(trial.CANDIDATES, 0), outcomes={})


def registered():
    groups = [dict(seed=trial.FIRST+5*i+j, cohort=c, block=j) for i in range(trial.PER_TEAM)
              for j, c in enumerate(trial.branch.ref.COHORTS)]
    return dict(groups=groups, contender="single"), [example(g) for g in groups]


class ScoutTrialTests(unittest.TestCase):
    def test_identical_corruption_across_seats_still_fails(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            log = home/"engine.log"
            end = dict(games=4, faWin=1, hidden=1, hcClear=1, fa=1, hc=1)
            games = [dict(real=dict(win=True, hid=True, hcl=True, fa=1, hc=1,
                                    coop=dict(hcSec=179.))) for _ in range(4)]
            log.write_text(json.dumps(end), encoding="utf8")
            score.settlement(home, games)
            for g in games:
                g["real"]["hcl"] = False
            with self.assertRaisesRegex(ValueError, "outcomes disagree"):
                score.settlement(home, games)
            log.write_text(json.dumps(dict(end, hcClear=0)), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "boss timer"):
                score.settlement(home, games)
            for g in games:
                g["real"]["coop"]["hcSec"] = None
            score.settlement(home, games)

    def test_comparators_cannot_change_primary(self):
        model, obs = fixture()
        picks = trial.choices(model, obs)
        self.assertEqual(picks, dict(single=1, learned=3, direct=3, directSingle=1))
        self.assertEqual(trial.choices(model, None), dict.fromkeys(trial.CANDIDATES, 0))
        self.assertEqual(trial.choices(dict(model, saves=0), obs),
                         dict(single=0, learned=0, direct=3, directSingle=1))
        score.primary_receipt(obs, 1)
        with self.assertRaises(ValueError):
            score.primary_receipt(obs, 3)
        obs["options"][1]["board"][0][1] = "9,3"
        with self.assertRaises(ValueError):
            score.primary_receipt(obs, 1)

    def test_action_deduplication_is_local_to_one_opening(self):
        g = dict(seed=1, cohort="a", block=0)
        h = dict(g, seed=2)
        selections = dict(single=1, learned=1, direct=3, directSingle=1)
        rows = [dict(example(x), pick=selections) for x in (g, h)]
        plan = dict(groups=[g, h])
        self.assertEqual(trial.changes(plan, dict(rows=rows)), [(g, 1), (g, 3), (h, 1), (h, 3)])
        for bad in (dict(rows[0], seed=9), dict(rows[0], fallback=1),
                    dict(rows[0], pick=dict(selections, single=True)),
                    dict(rows[0], pick=dict(selections, learned=11)), dict(rows[0], pick={})):
            with self.assertRaises(ValueError):
                trial.changes(plan, dict(rows=[bad, rows[1]]))

    def test_same_moves_cannot_establish_learned_advantage(self):
        row = example(dict(seed=1))
        row["pick"].update(single=1, directSingle=1)
        row["outcomes"]["1"] = dict(hcl=True)
        diag = score.ablation([row])
        self.assertEqual(diag["choices"], dict(sameMove=1))
        self.assertEqual(diag["learnedVersusDirectSingle"]["gains"], 0)
        row["pick"].update(directSingle=2)
        row["outcomes"]["2"] = dict(hcl=False)
        diag = score.ablation([row])
        self.assertEqual(diag["choices"], dict(differentMove=1))
        self.assertEqual(diag["learnedVersusDirectSingle"]["gains"], 1)

    def test_no_access_to_outcomes_before_seal(self):
        with TemporaryDirectory() as folder, patch.object(trial, "run") as launch:
            with self.assertRaisesRegex(ValueError, "Wait for all"):
                score.run(None, None, Path(folder), 1, False)
            launch.assert_not_called()

    def test_extra_unknown_or_unfinished_files_cannot_be_scored(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            groups = [dict(seed=1)]
            for arm in ("original", "observe"):
                home = root/arm/"1"
                home.mkdir(parents=True)
                (home/"games.json").touch()
            score.folders(root, groups, [])
            with self.assertRaises(ValueError):
                score.folders(root, groups, [(groups[0], 1)])
            (root/"observe"/"2").mkdir()
            with self.assertRaises(ValueError):
                score.folders(root, groups, [])

    def test_pass_requires_primary_advantage_without_any_fallback(self):
        plan, rows = registered()
        for r in rows[:11]:
            r["pick"]["direct"] = 1
            r["outcomes"] = {"1": dict(moved=1, hcl=True)}
        direct_only = score.summarize(plan, rows)
        self.assertFalse(direct_only["superiority"])
        self.assertGreater(direct_only["overall"]["strategies"]["direct"]["hcl"]["lower95"], 0)
        for r in rows[:11]:
            r["pick"]["single"] = 1
        result = score.summarize(plan, rows)
        self.assertTrue(result["superiority"])
        self.assertFalse(result["releaseAllowed"] or result["verifiedLive"] or result["deployed"])
        self.assertEqual(result["overall"]["r14"]["missing"], 4100)
        rows[-1]["fallback"] = 1
        self.assertFalse(score.summarize(plan, rows)["superiority"])
        rows[0]["fallback"] = 1
        with self.assertRaises(ValueError):
            score.summarize(plan, rows)

    def test_no_substitute_for_missing_opening_or_lost_match(self):
        plan, rows = registered()
        for invalid in (rows[:-1], rows[1:]+rows[:1], rows[:-1]+rows[:1]):
            with self.assertRaises(ValueError):
                score.summarize(plan, invalid)
        with self.assertRaises(ValueError):
            score.summarize(dict(plan, contender="direct"), rows)
        for change in (dict(win=False), dict(hid=1), dict(pick={}), dict(outcomes={"9": {}})):
            edited = deepcopy(rows[0])
            edited.update(change)
            with self.assertRaises(ValueError):
                score.summarize(plan, [edited]+rows[1:])


if __name__ == "__main__":
    unittest.main()
