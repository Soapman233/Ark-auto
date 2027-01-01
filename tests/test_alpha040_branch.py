"""Data-only checks for the offline, one-action AlphaArk diagnostic."""
import json
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import alpha040_branch as branch


SEED = 118882086
BANDS = ("band_bonus", "band_amiya", "band_fund", "band_takecare")


def seats(seed=SEED):
    return [
        dict(seed=seed, band=band, hardBan=["ban"], err=None, start=i, n=1,
             kstart=2*i, k=2, real=dict(win=True, hid=True, hcl=False,
                 coop=dict(mode="mode_multi_abyss", seat=i),
                 lc=[dict(ms=1, layout=i)], sw=[dict(ms=2, swap=False)]))
        for i, band in enumerate(BANDS)
    ]


class BranchTests(unittest.TestCase):
    def test_only_the_target_may_override_exactly_one_greedy_action(self):
        plan = dict(step=1, round=2, count=6, expected=5, alternative=4)
        best = [0, 5, 3]
        branch.selection(best, best, True, None)
        branch.selection(best, best, False, plan)
        branch.selection([0, 4, 3], best, True, plan)
        for actual, target, use in ((best, True, plan), ([0, 4], True, plan),
                                    ([0, 4, 2], True, plan), ([1, 5, 3], True, plan),
                                    ([0, 3, 3], True, plan), ([0, 4, 3], False, plan),
                                    ([0, 4, 3], True, None),
                                    ([0, 4, 3], True, dict(plan, expected=2))):
            with self.subTest(actual=actual, target=target, plan=use), self.assertRaises(ValueError):
                branch.selection(actual, best, target, use)

    def test_choice_requires_identical_observation_round_and_candidate_order(self):
        left = dict(round=2, count=12, view="same", action=5, logits="teacher")
        right = dict(left, action=4, logits="student")
        self.assertEqual(branch.choice([left], [right], 0),
                         dict(step=0, round=2, count=12, expected=5, alternative=4))
        for change in (dict(view="reordered"), dict(round=3), dict(count=11), dict(action=5)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                branch.choice([left], [dict(right, **change)], 0)
        for step in (-1, 1, False, 0.0):
            with self.subTest(step=step), self.assertRaises(ValueError):
                branch.choice([left], [right], step)

    def test_team_counts_only_one_consistent_four_seat_outcome(self):
        rows = seats()
        ordered, result = branch.team(seats(SEED+1) + rows[::-1], SEED)
        self.assertEqual(ordered, rows)
        self.assertEqual(result, dict(win=True, hid=True, hcl=False))
        for bad in (rows[:3], rows[:3]+rows[:1], [dict(r, band="band_bonus") for r in rows],
                    [dict(r, err="failure") for r in rows],
                    [dict(r, real=dict(r["real"], win=False)) for r in rows],
                    [dict(r, real=dict(r["real"], hid=1)) for r in rows]):
            with self.assertRaises(ValueError):
                branch.team(bad, SEED)
        rows[-1]["real"]["hcl"] = True
        with self.assertRaises(ValueError):
            branch.team(rows, SEED)

    def test_control_checks_other_seats_and_offsets_but_ignores_solver_duration(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root/"base-run", root/"control"
            source.mkdir()
            target.mkdir()
            old = [dict(r, start=r["start"]+4, kstart=r["kstart"]+8) for r in seats()]
            branch.save(source/"games.json", dict(games=seats(SEED-1)+old))
            fields = {"a.i16": struct.pack("<4h", 0, 1, 0, 1),
                      "round.i16": struct.pack("<4h", 2, 2, 2, 2),
                      "kc.i32": struct.pack("<4i", 2, 2, 2, 2),
                      "lg.f32": struct.pack("<8f", 2, 1, 1, 2, 2, 1, 1, 2)}
            archive = source/"evaluation-tensors.zip"
            with ZipFile(archive, "w") as z:
                for name, raw in fields.items():
                    z.writestr(name, bytes(len(raw))+raw)
                    (target/name).write_bytes(raw)
            previous = branch.digest(archive)
            current = seats()
            current[2]["real"]["lc"][0]["ms"] += 3
            current[3]["real"]["sw"][0]["ms"] += 1
            branch.control(root, target, "base", SEED, current)
            for name, raw in fields.items():
                (target/name).write_bytes(raw[:-1]+bytes([raw[-1]^1]))
                with self.subTest(name=name), self.assertRaises(ValueError):
                    branch.control(root, target, "base", SEED, current)
                (target/name).write_bytes(raw)
            current[2]["real"]["lc"][0]["layout"] += 1
            with self.assertRaises(ValueError):
                branch.control(root, target, "base", SEED, current)
            self.assertEqual(branch.digest(archive), previous)

    def test_setting_binds_archive_to_greedy_seed_range_engine_and_model(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model, spec, engine = root/"base", root/"base.json", root/"engine"
            model.write_bytes(b"masked model")
            spec.write_bytes(b"metadata")
            engine.write_bytes(b"original engine")
            expected = {"model": "original", "model.json": branch.digest(spec)}
            branch.save(root/"pair.json", dict(greedy=True, seed=SEED, games=2, teacher="original",
                                               models=dict(base=branch.digest(model))))
            branch.save(root/"config.json", dict(environment={"ECON_REAL":"1"}, files={}))
            env = dict(ECON_REAL="1", ECON_COOP_NETS="band_bonus="+str(model))
            path = root/"base-run"/"plan.json"
            path.parent.mkdir()
            plan = dict(engine=branch.digest(engine), settings=env, models=expected,
                        args=["engine", "output", "policy", "2", str(SEED), str(root/"model"), "1"])
            branch.save(path, plan)
            with patch.multiple(branch, ENGINE=engine, CONFIG=root/"config.json"), \
                    patch.multiple(branch.ref, ROOT=root, WEIGHTS=root/"model", EXPECTED=expected):
                self.assertEqual(branch.setting(root, "base", SEED+1), env)
                for seed in (SEED-1, SEED+2):
                    with self.assertRaises(ValueError):
                        branch.setting(root, "base", seed)
                for change in (dict(engine="recompiled"), dict(args=plan["args"][:-1]+["0"]),
                               dict(settings=dict(env, ECON_COOP_NETS="band_fund="+str(model)))):
                    path.write_text(json.dumps(dict(plan, **change)), encoding="utf8")
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        branch.setting(root, "base", SEED)
                path.write_text(json.dumps(plan), encoding="utf8")
                model.write_bytes(b"another model")
                with self.assertRaises(ValueError):
                    branch.setting(root, "base", SEED)

    def test_simulator_plan_is_isolated_and_receipt_is_bound_to_one_step(self):
        plan = dict(step=8, round=2, count=12, expected=5, alternative=4)
        receipt = dict(plan, seed=SEED, band="band_bonus",
                       original='{"kind":"buy","idx":1}', appliedChoice='{"kind":"buy","idx":0}')
        status = dict(games=4, errors=0, gen=dict(fallback=0, applied=1, errors=0))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root/"offline"
            engine.write_bytes(b"fixture")
            def fake_run(args, *, env, stdout, **kw):
                self.assertEqual(args[2:5], ["policy", "1", str(SEED)])
                self.assertEqual(args[-2:], ["1", "1"])
                self.assertNotIn("SH_EXTRA", env)
                self.assertNotIn("ECON_EXTRA", env)
                self.assertEqual(json.loads(env[branch.KEY]), {} if use is None else {str(SEED): plan})
                for record in receipts:
                    stdout.write(b"ARK_BRANCH "+json.dumps(record).encode()+b"\n")
                stdout.write(json.dumps(status).encode()+b"\n")

            with patch.dict(os.environ, SH_EXTRA="1", ECON_EXTRA="1", ARK_OFFLINE_BRANCH="stale"), \
                    patch.object(branch, "setting", side_effect=lambda *args: {}), \
                    patch.object(branch.subprocess, "run", side_effect=fake_run):
                def launch(folder):
                    return branch.simulate(engine, root, root/folder, SEED, "base", use)

                use, receipts = None, []
                baseline, _ = launch("run")
                use, receipts = plan, [receipt]
                intervention, _ = launch("run")
                self.assertNotEqual(baseline, intervention)
                for folder in (baseline, intervention):
                    manifest = branch.read(folder/"plan.json")
                    self.assertIs(manifest["trainingEligible"], False)
                    self.assertEqual(manifest["deviceInputs"], 0)
                with self.assertRaises(FileExistsError):
                    launch("run")
                for i, receipts in enumerate(([], [receipt, receipt], [dict(receipt, step=9)],
                                               [dict(receipt, alternative=3)], [dict(receipt, seed=SEED+1)],
                                               [dict(receipt, band="band_fund")])):
                    with self.subTest(receipts=receipts), self.assertRaises(ValueError):
                        launch("invalid"+str(i))
                use, receipts = None, [receipt]
                with self.assertRaises(ValueError):
                    launch("leak")
                receipts = []
                status["gen"]["fallback"] = 1
                with self.assertRaises(ValueError):
                    launch("fallback")

    def test_run_case_exchanges_both_directions_only_on_a_matched_prefix(self):
        # Shortened version of the two R2/R7 changes in the 118882086 diagnosis.
        # D2 represents a later matching observation, after a divergent prefix.
        def offline(engine, folder, output, seed, arm, plan):
            target = output/arm
            if plan is None:
                return target, []
            calls.append((arm, plan["step"], plan["expected"], plan["alternative"]))
            return target, [dict(original='{"kind":"buy"}', appliedChoice='{"kind":"buy"}')]

        def recorded(target, games, plan=None):
            base = target.name == "base"
            actions = [5, 3, 13] if base else [4, 3, 24]
            line = [dict(action=a, count=12 if j<2 else 36, round=2 if j<2 else 7,
                         logits=target.name, view=target.name if j==1 else "matched"+str(j))
                    for j, a in enumerate(actions)]
            if plan is not None:
                j = plan["step"]
                line[j]["action"] = plan["alternative"]
                if drift == "prefix" and j == 2:
                    line[1]["view"] = "drift"
                if drift == "model":
                    line[j]["logits"] = "substituted"
            return line

        calls, drift = [], None
        with patch.object(branch, "simulate", side_effect=offline), \
                patch.object(branch, "read", return_value=dict(games=seats())), \
                patch.object(branch, "timeline", side_effect=recorded), \
                patch.object(branch, "control") as control:
            def run():
                return branch.run_case(None, Path("archive"), Path("scratch"), SEED, extra=[2])
            result = run()
            self.assertEqual(result["first"], 0)
            self.assertEqual(control.call_count, 2)
            self.assertEqual(calls, [("base",0,5,4), ("candidate",0,4,5),
                                     ("base",2,13,24), ("candidate",2,24,13)])
            for drift in ("prefix", "model"):
                with self.subTest(drift=drift), self.assertRaises(ValueError):
                    run()


if __name__ == "__main__":
    unittest.main()
