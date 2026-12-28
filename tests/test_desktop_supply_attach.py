"""Offline MuMu attachment to read-only supply handoff. No device or window.

The default tests use generated data. --replay uses the selected ArkHarness
Attach.Finish body, local model and PowerShell 7.5+ for the actual C# contract.
No engine bootstrap, input graph, process ownership checks or user locks run.
"""
import ast
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP / "tools"))
import desktop_fastview as fast
import desktop_mumu_supply_view as supply_view
from desktop_supply import JointSupply
import desktop_worker as worker

MODE, STAGE = "mode_multi_funny", "act3autochess_m01"
PID = 4137


def request(first, squad):
    req = dict(mode="joint", device="adb", token="127.0.0.1:16384", style="leithanien",
               modeId=MODE, stageId=STAGE, round=first, commander="band_jesica",
               clientVersion="fixture", buildId="bundle-check", session="20261231-095959-ab1ced",
               boardEvidence=False, preferReward=False, allowPivot=False)
    if squad:
        req["squad10"] = True
    return req


def session(cls, req, report, guard, mode, style):
    live = cls()
    live.style, live.req, live.report, live.guard = style, req, report, guard
    live.clock = worker.JointClock(pc=False)
    live._observation = dict(prepSeconds=20)
    live._snapshot_at = worker.time.perf_counter()
    live.primary_poll = None
    live.events = NS(emit=lambda *args, **kwargs: None)
    live.a = NS(multi=True)
    live.tasker = NS(screen_recognizers=NS())
    live._verified_band = req["commander"]
    live.state = NS(game=0, mode_id=MODE, stage_id=STAGE, round=req["round"], shop_level=3,
                    band_id=req["commander"], reconnecting=False, pending_action=None, incomplete_bonds=[])
    live.gd = NS(mode=mode, raw={"bonds": {}}, mode_inactive_bonds=mode.get("inactiveBondIds", []))
    live.facts = dict(start="attach", multi=True, screen="preparation")
    return live


class AttachmentTests(unittest.TestCase):
    def prepared(self, first=2):
        req = request(first, False)
        live = session(NS, req, worker.Report(None, req), NS(pc=False),
                       dict(spRounds=[3, 9]), dict(id=req["style"]))
        live.facts["start"] = "current"
        supply_view.bind_attachment(live)
        return live

    def test_attachment_and_ready_are_separate(self):
        live = self.prepared()
        self.assertIsNotNone(live._supply_attached)
        self.assertIsNone(supply_view._after_ready(live))
        live._ready_attempt = (0, 2)
        self.assertIsNone(supply_view._after_ready(live))
        live._desktop_verified_ready = (0, MODE, 2)
        self.assertIs(supply_view._after_ready(live), live._supply_attached)
        live.state.game = 1
        self.assertIsNone(supply_view._after_ready(live))

    def test_non_special_or_stale_ready(self):
        live = self.prepared(1)
        for rnd in range(1, 14):
            live.state.round = rnd
            live._ready_attempt = (0, rnd)
            live._desktop_verified_ready = (0, MODE, rnd)
            self.assertEqual(supply_view._after_ready(live) is not None, rnd in (2, 8))
            live._desktop_verified_ready = (0, MODE, rnd - 1)
            self.assertIsNone(supply_view._after_ready(live))

    def test_only_rounds_one_through_eight_bind(self):
        for first in range(1, 15):
            with self.subTest(first=first):
                self.assertEqual(self.prepared(first)._supply_attached is not None, first <= 8)

    def test_tampered_request_or_status_cannot_renew_attachment(self):
        for field, value in (("device", "pc"), ("modeId", "mode_multi_normal"),
                             ("commander", "band_bonus"), ("round", 1), ("style", "other")):
            with self.subTest(field=field):
                live = self.prepared()
                live._ready_attempt = (0, 2)
                live._desktop_verified_ready = (0, MODE, 2)
                live.req[field] = value
                self.assertIsNone(supply_view._after_ready(live))
        live = self.prepared()
        live._ready_attempt = (0, 2)
        live._desktop_verified_ready = (0, MODE, 2)
        live.report.doc["session"] = "different"
        self.assertIsNone(supply_view._after_ready(live))


class Sink:
    """Replace the controller and clocks, leaving the ready validation in DesktopLive."""
    def start_prep_timer(self, rnd, *args):
        self.state._deadline = worker.time.perf_counter() + 10
        self.state.clock_round = rnd

    def log(self, row):
        pass

    def save(self):
        pass

    def flow(self, action, **kwargs):
        assert action == "ready-battle"
        rnd = kwargs["expected_round"]
        self.tasker.screen_recognizers.desktop_ready_proof = dict(round=rnd)
        return dict(startedRound=rnd, submitted=True)


def replay_class():
    # Avoid importing the engine's device initialization, while keeping
    # the native order of changes to facts, the log row and its return.
    src = KIT / "harness/runtime/opening.py"
    tree = ast.parse(src.read_text(encoding="utf8"))
    method, = (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "io_attach_finish")
    scope = {}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(src), "exec"), scope)
    class Native(Sink):
        io_attach_finish = scope["io_attach_finish"]

    class Session(worker.DesktopLive, JointSupply, Native):
        pass

    return Session


def exercise(root, cls, catalog, style, name, squad=False, first=2, rnd=2):
    req = request(first, squad)
    changes = {"otherToken": dict(token="127.0.0.1:16416"), "clientFlagInWorker": dict(captureAfterSupply=True),
               "pivot": dict(allowPivot=True), "attachAlias": dict(start="attach")}
    req.update(changes.get(name, {}))
    result = dict(name=name, squad=squad, req=req.copy(), after=rnd, expected=name == "ok")
    mode = catalog["config"]["modes"][MODE]

    def launch(req, report, guard):
        live = session(cls, req, report, guard, mode, worker.select_style(req, [style]))
        live.gd.raw = catalog
        live.squad10 = worker.desktop_squad.load(req, live.style, report)
        live.io_attach_finish()
        result["bound"] = bool(getattr(live, "_supply_attached", None))
        if name == "reconnectThenReady":
            live.flow("ready-battle", expected_round=first)
            live.log(dict(screen="disconnect", decision="disconnect"))
            live.log(dict(screen="battle", decision="reconnect", round=first))
        live.state.round = rnd
        live.start_prep_timer(rnd, worker.time.perf_counter(), 10)
        if name != "noReady":
            live.flow("ready-battle", expected_round=rnd)
            live.log(dict(screen="preparation", round=rnd, decision="starting battle"))
        live.log(dict(screen="battle", round=rnd, decision="waiting for battle result"))
        if name == "reconnect":
            live.log(dict(screen="disconnect", decision="disconnect"))
        if name == "changeGame":
            live.state.game += 1
        if name == "modelHash":
            report.doc["squad10Sha256"] = "wrong"
        if name == "modelDisabled":
            live.squad10 = None
        live.facts["screen"] = "equipmentSelection"
        page = dict(mumuSupplyTitle="道具补给",
                    state=dict(config=dict(modeId=MODE), match=dict(round=None), equipmentOffers=[]))
        try:
            with patch.object(fast, "_supply_frame", return_value={} if name == "noPage" else page):
                live.io_supply_encode()
        except RuntimeError as err:
            assert str(err) == supply_view.HANDOFF, err
            live.log(dict(screen="equipmentSelection", decision="stop", error=str(err), screenshot=None))
        else:
            raise AssertionError("no handoff")
        if name == "cancel":
            guard.reason = "cancelled"
        raise SystemExit(2)

    with (patch.object(worker.Guard, "check", return_value=None),
          patch.object(worker.Guard, "watch_owner", return_value=contextlib.nullcontext()),
          patch.object(worker.desktop_control, "claim"), patch.object(worker, "launch", side_effect=launch),
          patch.object(worker, "os", NS(getpid=lambda: PID))):
        result["exit"] = worker.run(req, root)
    row = json.loads((root / "status.json").read_bytes())
    row["active"] = False
    result["status"] = row
    assert result["exit"] == (0 if name == "cancel" else 2)
    assert row["message"] == supply_view.HANDOFF and row["state"] == ("stopped" if name == "cancel" else "error")
    if first > 8:
        assert not result["bound"]
    assert ("equipmentStopMs" in row) == result["expected"], result
    return result


def replay():
    if not __debug__ or any(Path(m.__file__).resolve().parent != APP / "tools"
                            for m in (worker, worker.desktop_squad, supply_view, fast)):
        raise RuntimeError("Use the selected desktop root with assertions enabled")
    cls = replay_class()
    catalog = json.loads((KIT / "data/catalog-newsim.json").read_bytes())["raw"]
    mode = catalog["config"]["modes"][MODE]
    assert mode["spRounds"] == [3, 9] and mode["stages"] == [STAGE]
    styles = json.loads((APP / "client/data/styles.json").read_text(encoding="utf-8-sig"))
    style = next(x for x in styles if x["id"] == "leithanien")
    bundle = APP != ROOT
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        def case(*args):
            return exercise(root, cls, catalog, style, *args)
        rows = [case("ok", squad, first, rnd) for squad in (False, True)
                for rnd in (2, 8) for first in range(1, rnd + 1)]
        rows.append(case("reconnectThenReady", False, 1, 2))
        rows += [case(name) for name in ("noReady", "noPage", "cancel", "reconnect",
                                         "changeGame", "otherToken", "clientFlagInWorker", "attachAlias", "pivot")]
        rows += [case(name, True) for name in ("modelHash", "modelDisabled")]
        rows += [case("wrongRound", False, r, r) for r in range(1, 14) if r not in (2, 8)]
        path = root / "cases.json"
        path.write_text(json.dumps(rows), encoding="utf8")
        args = ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(ROOT / "tests/desktop_supply_attach.ps1"),
                "-Cases", str(path)]
        if bundle:
            args.extend(["-Assembly", str(APP / "ArkAuto.dll")])
        check = subprocess.run(args, cwd=root, capture_output=True, timeout=60, encoding="utf8",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if check.returncode:
            raise AssertionError(check.stderr or check.stdout)
        summary = json.loads(check.stdout)
    assert summary["accepted"] == 20 and summary["rejected"] == len(rows)-20
    dest = Path(os.environ.get("ARK_REPLAY_OUTPUT", os.environ.get(
        "ARK_EVIDENCE_OUTPUT", ROOT / "runs/desktop/assessment072"))) / "supply-attach"
    dest.mkdir(parents=True, exist_ok=True)
    label = "bundle" if bundle else "source"
    report = dict(offline=True, deviceInputs=0, verifiedLive=False, simulatedReady=True, simulatedPage=True,
                  source=label, cases=len(rows), squad10Loaded=True, squad10Scored=False,
                  positivesWithSquad10=sum(r["squad"] and r["expected"] for r in rows), contract=summary)
    (dest / (label+".json")).write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    print("PASS", label, len(rows), "supply attachment cases, zero device inputs")


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        unittest.main()
