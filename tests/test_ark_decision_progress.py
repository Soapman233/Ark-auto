"""Synthetic, memory-only checks for the independent and desktop evidence gates."""
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_scout_trial import registered, score, trial
from test_ark_joint_progress import match, series
import ark_decision_progress as progress


ROOT = Path("synthetic-trial")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",",":")).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def sample(*, fallback=False):
    plan, rows = registered()
    plan.update(model="a"*64, original="b"*64, teacher="synthetic")
    for r in rows[:11]:
        r["searched"] = True
        r["pick"]["single"] = 1
        r["outcomes"] = {"1":dict(moved=1, hcl=True)}
    if fallback:
        rows[-1]["fallback"] = 1
    with patch.object(score, "PIN", digest(plan)):
        report = score.summarize(plan, rows)
    second = dict(registration=digest(plan), mode="sealed", replayCount=11,
                  superiority=report["superiority"], fallbacks=report["layoutFallbacks"],
                  overall=deepcopy(report["overall"]), teams=deepcopy(report["teams"]))
    for group in [second["overall"],*second["teams"].values()]:
        group["strategies"]["single"]["tokens"] = 0
    keys = ("seed","block","cohort","fallback","pick")
    choices = [{k:deepcopy(r[k]) for k in keys} for r in rows]
    return dict(frozen=plan, forecast=dict(plan=digest(plan), weights=plan["model"], rows=choices),
                complete=dict(plan=digest(plan), controls=2*len(rows), interventions=11),
                pairs=dict(rows=rows), report=report, sealed=second)


@contextmanager
def archive(docs, *, missing=None, modified=None):
    # Refresh synthetic hashes for semantic checks. Corrupt actual bytes only
    # after pinning in the file-integrity tests.
    docs["complete"]["predictions"] = digest(docs["forecast"])
    docs["pairs"]["complete"] = digest(docs["complete"])
    docs["report"]["pairs"] = digest(docs["pairs"])
    pins = {name:digest(doc) for name,doc in docs.items()}
    data = {}
    for name,doc in docs.items():
        path = ROOT/("stats" if name=="sealed" else "independent")/(name+".json")
        if name!=missing:
            data[path] = encode(doc)+(b" " if name==modified else b"")

    def fetch(path):
        if path not in data:
            raise FileNotFoundError(path)
        return data[path]

    with patch.object(score,"PIN",pins["frozen"]), patch.dict(progress.PINS,pins,clear=True), \
            patch.object(Path,"read_bytes",autospec=True,side_effect=fetch):
        yield


class DecisionProgress(unittest.TestCase):
    def setUp(self):
        # Keep five distinct cohorts and the actual paired arithmetic.
        team_size = patch.object(trial,"PER_TEAM",4)
        team_size.start()
        self.addCleanup(team_size.stop)
        self.docs = sample()

    def rejected(self, docs, **changes):
        with archive(docs,**changes):
            data = progress.combined(ROOT,{})
        self.assertEqual(data["independent"],{"checked":False})
        self.assertIs(data["reviewCandidate"],False)
        self.assertIs(data["releaseAllowed"],False)

    def test_recompute_primary_and_preserve_fallback(self):
        for fallback in (False,True):
            docs = sample(fallback=fallback)
            with self.subTest(fallback=fallback), archive(docs):
                result = progress.independent(ROOT)
                self.assertTrue(result["checked"])
                self.assertEqual(result["contender"],"single")
                self.assertEqual(result["model"],docs["frozen"]["model"])
                self.assertEqual((result["changed"],result["hcl"]["candidate"]),(11,11))
                self.assertEqual(result["fallbackSeeds"],docs["report"]["layoutFallbacks"])
                self.assertIs(result["superiority"],not fallback)
                self.assertIs(result["deployed"],False)

    def test_each_pinned_material_must_exist_and_match_exact_bytes(self):
        for name in self.docs:
            for reason in ("missing","modified"):
                with self.subTest(name=name,reason=reason):
                    self.rejected(self.docs,**{reason:name})

    def test_forecast_must_match_outcome_rows_even_if_rehashed(self):
        for field,value in (("pick",dict.fromkeys(trial.CANDIDATES,0)),("seed",-1),
                            ("cohort","other"),("block",8),("fallback",1)):
            docs = deepcopy(self.docs)
            docs["forecast"]["rows"][0][field] = value
            with self.subTest(field=field), archive(docs):
                with self.assertRaisesRegex(ValueError,"Forecast"):
                    progress.independent(ROOT)
                self.assertFalse(progress.combined(ROOT,{})["independent"]["checked"])
        self.docs["forecast"]["rows"].pop()
        self.rejected(self.docs)

    def test_registration_model_and_completion_counts_are_bound(self):
        for file,key,value in (("forecast","weights","c"*64),("complete","controls",39),
                               ("complete","interventions",12),("sealed","registration","d"*64),
                               ("sealed","mode","unfinished"),("sealed","replayCount",10)):
            docs = deepcopy(self.docs)
            docs[file][key] = value
            with self.subTest(file=file,key=key):
                self.rejected(docs)

    def test_boolean_values_cannot_stand_for_forecast_indices(self):
        for field in ("single","direct","block","fallback"):
            docs = deepcopy(self.docs)
            row = docs["forecast"]["rows"][0]
            mapping = row["pick"] if field in row["pick"] else row
            self.assertIn(mapping[field],(0,1))
            mapping[field] = bool(mapping[field])
            with self.subTest(field=field):
                self.rejected(docs)

    def test_primary_recalculated_even_if_two_reports_agree(self):
        for key in ("report","sealed"):
            self.docs[key]["overall"]["strategies"]["single"]["hcl"]["candidate"] += 1
        self.rejected(self.docs)

    def test_second_arithmetic_must_match_each_cohort_and_global_scope(self):
        team = next(iter(self.docs["sealed"]["teams"]))
        for where in ("overall",team):
            for key in ("lower95","gains","tokens","pieces","entry"):
                docs = deepcopy(self.docs)
                second = docs["sealed"]
                group = second["overall"] if where=="overall" else second["teams"][where]
                primary = group["strategies"]["single"]
                target = group if key=="entry" else primary if key in primary else primary["hcl"]
                target[key] += 1e-8 if key=="lower95" else 1
                with self.subTest(where=where,key=key):
                    self.rejected(docs)

    def test_second_counts_cannot_be_boolean_zeros(self):
        for field in ("tokens","losses","fallbacks"):
            docs = deepcopy(self.docs)
            group = docs["sealed"]["overall"]
            primary = group["strategies"]["single"]
            mapping = group if field in group else primary if field in primary else primary["hcl"]
            self.assertEqual(mapping[field],0)
            mapping[field] = False
            with self.subTest(field=field):
                self.rejected(docs)

    def test_three_sessions_do_not_prove_the_offline_policy_was_deployed(self):
        games = [match(n,alphaModel="base-only") for n in (1,2,3)]
        live = series(games)
        self.assertEqual(live["current"],3)
        self.assertIs(live["reviewCandidate"],True)
        locations = dict(singleFile=live)
        with archive(self.docs):
            result = progress.combined(ROOT,locations)
            self.assertIs(result["independent"]["superiority"],True)
            self.assertIs(result["liveSeries"],True)
            for key in ("samePolicyVerified","reviewCandidate","releaseAllowed"):
                self.assertIs(result[key],False)
            for invalid in ({},dict(singleFile=series(games[:2])),dict(singleFile={"reviewCandidate":1})):
                self.assertIs(progress.combined(ROOT,invalid)["liveSeries"],False)
        with archive(self.docs,missing="sealed"):
            partial = progress.combined(ROOT,locations)
            self.assertIs(partial["liveSeries"],True)
            self.assertEqual(partial["independent"],{"checked":False})
            self.assertIs(partial["releaseAllowed"],False)

    def test_missing_report_cannot_display_stale_win_totals(self):
        with archive(self.docs,missing="report"), redirect_stdout(StringIO()) as output:
            progress.display(progress.combined(ROOT,{}))
        self.assertIn("待核对",output.getvalue())
        self.assertNotIn("隐藏战胜场",output.getvalue())
        self.assertIn("暂缓发布",output.getvalue())

    def test_invalid_locations_do_not_hide_checked_offline_results(self):
        with archive(self.docs):
            for value in (None,[],True,"singleFile",{"singleFile":None},{"singleFile":[]},
                          {"singleFile":{"reviewCandidate":"true"}}):
                with self.subTest(locations=value):
                    report = progress.combined(ROOT,value)
                    self.assertIs(report["independent"]["checked"],True)
                    self.assertIs(report["liveSeries"],False)
                    self.assertIs(report["releaseAllowed"],False)


if __name__=="__main__":
    unittest.main()
