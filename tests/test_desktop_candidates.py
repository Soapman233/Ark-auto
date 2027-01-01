"""Offline PC R14 replay through the stock and joint-only AlphaArk sidecars."""
from collections import Counter
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import statistics
import sys
from time import perf_counter
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
ARCHIVE = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark/game04/decisions.jsonl"
sys.path[:0] = [str(BUNDLE / "tools"), str(KIT), str(Path(__file__).resolve().parent)]
from desktop_candidates import DICE, DesktopSidecar, Sidecar, SidecarError, validate_result
from test_desktop_economy import Replay


def _reference():
    prior = []
    for line, text in enumerate(ARCHIVE.read_text(encoding="utf8").splitlines(), 1):
        row = json.loads(text)
        if row.get("round") != 14 or row.get("decision") != "prep":
            continue
        act = row["alphaArk"]["action"]
        if act == {"kind": "equip", "item": 24, "target": 7}:
            assert row["state"]["self"]["temp"][4]["id"] == "chess_item_2_02_e_a"
            counts = Counter(a["kind"] for a in prior)
            stats = dict(buys=counts["buy"], sells=counts["sell"], refreshes=counts["refresh"], steps=len(prior))
            options = dict(stats=stats, frozen=bool(counts["freeze"]),
                           fielded=sorted({a["uid"] for a in prior if a["kind"] == "field"}),
                           benched=sorted({a["uid"] for a in prior if a["kind"] == "bench"}))
            return line, row, options
        prior.append(act)
    raise AssertionError("R14 equipment reference not found")


def _cases(original):
    def variant(item, *, extra=False, funds=0):
        view = deepcopy(original)
        own = view["self"]
        own["temp"][4]["id"] = item
        if extra:
            own["temp"][3] = dict(own["temp"][4], uid=25, id=DICE)
        own["funds"] = funds
        return view

    return {"archive": original,
            "dice": variant(DICE), "doubleDice": variant(DICE, extra=True),
            "diceWithFunds": variant(DICE, funds=3), "naturalRefresh": variant(DICE, funds=8),
            "pagerWithDice": variant("chess_item_4_01_e_a", extra=True),
            "couponWithDice": variant("chess_item_4_15_e_a", extra=True)}


def _stop(sc):
    sc.close()
    sc.p.wait(timeout=5)
    sc.p.stdin.close()
    sc.p.stdout.close()


def replay(repeats=12):
    from harness.catalog import NEWSIM_VERSION
    from harness.config import settings
    from harness.decision import checkpoint_backend

    line, historic, options = _reference()
    baseline = historic["alphaArk"]
    cases = _cases(historic["state"])
    backend = checkpoint_backend(KIT / "models/alpha-ark/econ-v0.3.0")
    engine = str(settings("paths").newsim_engine)
    # Scope the upstream bare 'node' lookup to this offline reference launch.
    # DesktopSidecar itself always uses the portable executable by absolute path.
    with patch.dict(os.environ, PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"]):
        stock = Sidecar(engine, version=NEWSIM_VERSION, **backend.engine_options)
    joint = None
    try:
        joint = DesktopSidecar(engine, version=NEWSIM_VERSION, **backend.engine_options)
        assert stock.request("capabilities", {}) == joint.request("capabilities", {})
        report = {}
        for name, view in cases.items():
            snapshot = deepcopy(view)
            raw = backend.policy.predict(stock, view, "econ", **options)
            result = backend.policy.predict(joint, view, "econ", **options)
            assert view == snapshot and result["count"] == raw["count"] and result["value"] == raw["value"]
            if name == "archive":
                assert raw["action"] == baseline["action"] and raw["count"] == baseline["count"]
                assert abs(raw["probability"] - baseline["probability"]) < 1e-6
            guard = result.get("candidateGuard")
            if name in ("dice", "doubleDice", "diceWithFunds"):
                assert guard and guard["original"] == raw["action"]
                assert guard["originalProbability"] == raw["probability"]
                assert guard["blocked"] == (18 if name == "doubleDice" else 9)
                assert guard["itemUid"] == (25 if name == "doubleDice" else 24)
                assert result["action"]["kind"] == ("refresh" if name == "diceWithFunds" else "end")
                assert 0 < result["probability"] < raw["probability"]
            else:
                assert not guard and result == raw
            live = Replay(view, historic["timeLeftSec"], result, template="act3autochess_h07_03")
            timed = live.select()
            assert timed == "ready"  # The original 25.67s is below the boss floor.
            assert live.row.get("decisionSource") == "clock"
            if name == "dice":
                assert abs(result["probability"] - 0.00202753059) < 1e-6
            if name == "diceWithFunds":
                enough = Replay(view, 130, result, template="act3autochess_h07_03")
                assert enough.select() == "refresh"
                assert enough.backend.counts == {"buys": 0, "sells": 0, "refreshes": 1}
            report[name] = dict(raw=raw["action"], action=result["action"], count=result["count"],
                                probability=result["probability"], guard=guard, atArchiveSeconds=timed)
        # The hook is present in this process. A raw request without the
        # per-call flag must still reproduce the original top candidate.
        unflagged = Sidecar.request(joint, "alphaArk", cases["dice"], path=str(backend.policy.checkpoint),
                                    phase="econ", **options)
        assert "candidateGuard" not in unflagged and unflagged["action"] == report["dice"]["raw"]
        assert unflagged["probability"] == report["dice"]["guard"]["originalProbability"]

        def summary(samples):
            return {k: dict(medianMs=round(statistics.median(values), 3),
                            p95Ms=round(sorted(values)[math.ceil(.95*len(values))-1], 3))
                    for k, values in samples.items()}

        timings, elapsed = {}, {}
        for name, view in (("ordinary", cases["archive"]), ("dice", cases["dice"])):
            samples = {"stock": [], "joint": []}
            total = {"stock": [], "joint": []}
            for i in range(repeats):
                turns = [("stock", stock), ("joint", joint)]
                for label, sc in (turns if i % 2 == 0 else reversed(turns)):
                    start = perf_counter()
                    backend.policy.predict(sc, view, "econ", **options)
                    total[label].append((perf_counter() - start)*1000)
                    samples[label].append(sc.ms["alphaArk"][-1])
            timings[name], elapsed[name] = summary(samples), summary(total)
    finally:
        if joint:
            _stop(joint)
        _stop(stock)
        backend.close()
    return dict(offline=True, log=ARCHIVE.relative_to(ROOT).as_posix(), line=line, archiveSeconds=historic["timeLeftSec"],
                cases=report, unflaggedAction=unflagged["action"],
                warmIpcRepeats=repeats, warmIpc=timings, warmPredict=elapsed,
                caveat="Archive uses the recorded unmodified input. Other cases vary item IDs or funds, "
                       "with one extra rack item in some cases. No device, UI, actions or outcome evidence.")


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.state = {"config": {"modeId": "mode_multi_abyss"},
                      "self": dict(hand=[], board=[dict(uid=1, id="A", kind="chess")],
                                   temp=[dict(uid=2, id=DICE, kind="item"), None, None, None, None])}
        self.dice = dict(kind="equip", item=2, target=1)
        self.record = dict(action=dict(kind="end"), probability=.3, count=3, ok=True, candidateGuard=dict(
            reason="commandChoice", itemId=DICE, itemUid=2, original=self.dice, blocked=1,
            originalIndex=2, selectedIndex=1, originalProbability=.5))

    def test_isolated_process_and_options(self):
        env = dict(ARK_DIRECT_ROLLOUT_MODEL="unchanged")
        with patch.dict(os.environ, env), patch("desktop_candidates.subprocess.Popen") as launch:
            before = os.environ.copy()
            sc = DesktopSidecar("engine", version="v1", dynamic_upper=True, allow_direct=False, boss10_budget=2)
            args, kw = launch.call_args
            self.assertEqual(args[0], [str(KIT/"runtime/node.exe"), "--import",
                                       (BUNDLE/"tools/desktop_candidates.mjs").as_uri(),
                                       str(KIT/"bridge/sidecar.mjs"), "engine", "--version", "v1"])
            self.assertEqual(kw["cwd"], str(KIT))
            self.assertNotIn("ARK_DIRECT_ROLLOUT_MODEL", kw["env"])
            self.assertEqual((kw["env"]["ARK_BANDS"], kw["env"]["ARK_UPPER_EQUIP"],
                              kw["env"]["ARK_HARNESS_BOSS10_BUDGET"]), ("61", "1", "2"))
            self.assertEqual(os.environ.copy(), before)
            self.assertEqual((sc.seq, sc.ms), (0, {}))

    def test_joint_econ_only_and_no_control_leak(self):
        sc = object.__new__(DesktopSidecar)
        for op, phase, mode, expected in (("alphaArk", "econ", "mode_multi_abyss", True),
                                          ("alphaArk", "econ", "mode_multi_funny", True),
                                          ("alphaArk", "econ", "mode_single_18", False),
                                          ("alphaArk", "card", "mode_multi_abyss", False),
                                          ("alphaArk", "offer", "mode_multi_abyss", False),
                                          ("alphaLayout", "econ", "mode_multi_abyss", False),
                                          ("capabilities", None, None, False)):
            self.state["config"]["modeId"] = mode
            with patch.object(Sidecar, "request", return_value=self.record) as request:
                got = sc.request(op, self.state, phase=phase, jointCandidateGuard=not expected,
                                 jointBeaconTargets=[1], jointBeaconProtected=[2])
                self.assertIs(got, self.record)
                kwargs = request.call_args.kwargs
                self.assertEqual(kwargs, dict(phase=phase, jointCandidateGuard=True) if expected else dict(phase=phase))

    def test_only_pc_worker_can_exclude_right_field_tiles(self):
        sc = object.__new__(DesktopSidecar)
        self.state["match"] = dict(stageId="act3autochess_m06", round=15)
        self.state["self"]["deployField"] = "bossRight"
        with patch.object(Sidecar, "request", return_value=self.record) as request:
            for pc, phase, allowed in ((False,"econ",False),(True,"card",False),(True,"econ",True)):
                sc.pc_joint = pc
                sc.request("alphaArk", self.state, phase=phase, jointAvoidField=["2,2"])
                self.assertEqual(request.call_args.kwargs.get("jointAvoidField"),
                                 ["9,9","9,8","9,7"] if allowed else None)

    def test_joint_beacon_rejects_unverified_actor_and_protected_sale(self):
        sc = object.__new__(DesktopSidecar)
        self.state["self"]["temp"][0]["id"] = "chess_item_5_02_e_a"
        with patch.object(Sidecar, "request", return_value=dict(action=self.dice, ok=True)) as request:
            with self.assertRaisesRegex(SidecarError,"信标"):
                sc.request("alphaArk", self.state, phase="econ", jointBeaconTargets=[1])
            self.assertEqual(request.call_args.kwargs["jointBeaconTargets"], [])
            request.return_value = dict(action=dict(kind="sell",uid=1),ok=True)
            with patch("desktop_shop_orders.beacon_policy",return_value=([],[1])):
                with self.assertRaisesRegex(SidecarError,"最后一张"):
                    sc.request("alphaArk", self.state, phase="econ")

    def test_no_fallback_after_unsupported_command_leaks(self):
        sc = object.__new__(DesktopSidecar)
        with patch.object(Sidecar, "request", return_value=dict(action=self.dice, ok=True)) as request:
            with self.assertRaises(SidecarError):
                sc.request("alphaArk", self.state, phase="econ")
            request.assert_called_once()
            self.state["config"]["modeId"] = "mode_single_18"
            self.assertEqual(sc.request("alphaArk", self.state, phase="econ")["action"], self.dice)

    def test_reject_inconsistent_selection_and_ambiguous_equipment(self):
        validate_result(self.state, self.record)
        for fault in (
            lambda r: r["candidateGuard"].update(selectedIndex=2),
            lambda r: r["candidateGuard"].update(originalIndex=3),
            lambda r: r["candidateGuard"].update(blocked=3),
            lambda r: r["candidateGuard"].update(blocked=True),
            lambda r: r["candidateGuard"].update(originalProbability=.3),
            lambda r: r["candidateGuard"].update(reason="x"),
            lambda r: r["candidateGuard"].update(itemId="x"),
            lambda r: r["candidateGuard"].update(itemUid=4),
            lambda r: r["candidateGuard"]["original"].update(target=99),
            lambda r: r.update(action=self.dice),
            lambda r: r.update(probability=float("nan")),
        ):
            damaged = deepcopy(self.record)
            fault(damaged)
            with self.assertRaises(SidecarError):
                validate_result(self.state, damaged)
        self.state["self"]["temp"][3] = dict(self.state["self"]["temp"][0], id="ordinary")
        with self.assertRaises(SidecarError):
            validate_result(self.state, self.record)

    @unittest.skipUnless(ARCHIVE.is_file(), "PC R14 archive unavailable")
    def test_real_model_pair(self):
        report = replay(repeats=1)
        self.assertEqual(len(report["cases"]), 7)


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
    else:
        unittest.main()
