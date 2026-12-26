"""Replay the R7 failure at Live.Step and reach a fresh decision on a scripted inventory."""
from copy import copy, deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"


def budget_probe(app, prior, counts, uid):
    """Keep the recovered inventory fixed. Vary only the local deadline."""
    import math
    from statistics import median
    from desktop_resolution import JointClock
    samples = []
    for pc,seconds in [(pc,s) for s in (36,12,18,16,17) for pc in (False,True)]*6:
        trial = copy(app)
        trial.clock = JointClock(pc=pc)
        trial.state, trial.facts = deepcopy(app.state), deepcopy(app.facts)
        trial.observed = deepcopy(app.observed)
        trial.backend = copy(app.backend)
        trial.backend.counts = dict(buys=counts["buy"],sells=counts["sell"],refreshes=counts["refresh"])
        trial.backend.fielded = {a["uid"] for a in prior if a["kind"]=="field"}
        trial.backend.benched = {a["uid"] for a in prior if a["kind"]=="bench"}
        start = perf_counter()
        trial.state._deadline = start+seconds
        trial.io_decide()
        ms = round((perf_counter()-start)*1000,3)
        row = trial.row
        assert row["alphaArk"]["action"]["uid"] == uid and row["alphaArk"]["action"]["kind"] == "field"
        assert row["reserveSec"] == (17.2 if pc else 16.5)
        if seconds <= row["reserveSec"]:
            assert trial.command == {"name":"ready"} and row["decisionSource"]=="clock"
        else:
            assert trial.command == app.command and trial.command["name"]=="move"
        samples.append(dict(profile="pc" if pc else "adb",budgetSec=seconds,
                            remainingSec=row["timeLeftSec"], reserveSec=row["reserveSec"],
                            command=trial.command["name"], inferMs=row["inferMs"], decisionMs=ms))
    times = sorted(r["decisionMs"] for r in samples)
    return dict(offline=True, deviceInputs=0, executed=False, distinctStates=1,
                samples=samples, medianMs=round(median(times),3), p95Ms=times[math.ceil(len(times)*.95)-1])


def replay(motion=None):
    sys.path[:0] = [str(APP/"tools"),str(KIT),str(ROOT/"tests")]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      ARK_HARNESS_CONFIG=str(ROOT/"runs/desktop/joint034-live-01-c/config.yaml"))
    from test_desktop_shop_recovery import archive, worker_session, fixture, inventory, selected
    from harness.config import settings
    from harness.screen import capture, commander, shop, live_bridge
    from harness.screen.hand import bench_matches
    from harness.screen.native import OfflineController
    from desktop_probe import decode_frame
    from desktop_worker import install_checks
    from ladder_performance import install_field_budget
    import desktop_joint
    import desktop_rank

    case = archive.trace()
    app = fixture(case,worker_session())
    assert selected(case).purchase == case["selected"]
    shot = decode_frame(archive.BASE / case["screenshot"])
    class Static(OfflineController):
        taps = 0
        playback = None
        def refuse(self,*args):
            self.taps += 1
            return False
        def record(self, kind, *args):
            if self.playback:
                return self.playback(kind,*args)
            return self.refuse(*args)
        click = press_key = refuse
        def touch_down(self,*args): return self.record("TouchDown",*args)
        def touch_move(self,*args): return self.record("TouchMove",*args)
        def touch_up(self,*args): return self.record("TouchUp",*args)
        def swipe(self,*args): return self.record("Swipe",*args)

    controller = Static(shot)
    assert controller.set_screenshot_use_raw_size(True)
    assert controller.post_connection().wait().succeeded
    install_field_budget(2)
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp,
          patch.object(capture,"connect",side_effect=AssertionError("No device")),
          patch.object(commander,"build_card_templates",return_value=None)):
        session = capture.session(controller=controller,catalog=settings("paths").catalog,log_dir=Path(temp))
        app.reader, app.tasker = session.reader, session.tasker
        app.reader.mode_id_hint = app.state.mode_id
        app.reader.band_id_hint, app.reader.shop_level_hint = app.state.band_id,3
        app.reader.reward_kind_hint = "chess"
        app.slots = app.reader.slots
        from harness.screen.deploy import read_board
        board = read_board(KIT/"calib/board.m01.json")
        app.stages = app.reader.stages
        app.board_calibration = lambda stage: board
        resources = app.tasker.screen_recognizers.resource
        assert desktop_joint.install(resources)
        desktop_rank.install()
        # Original task returned a repeat open and a second click. Inject only
        # the single-selection branch here, with the actual archived card.
        old_task = shop.run_task
        def respond(tasker,entry,override=None):
            if entry != "Shop.Buy":
                return old_task(tasker,entry,override)
            assert not override["Scene.ReopenPurchase"]["enabled"]
            assert not override["Scene.ConfirmPurchase"]["enabled"]
            return archive.as_job(case["nodes"][:3]+case["nodes"][5:])
        original = shop.completed_data
        def prior(nodes,*names):
            if names == ("Shop.BuySlot",):
                return dict(purchase=case["selected"],position=case["position"])
            return original(nodes,*names)
        shop.run_task = respond
        shop.completed_data = prior
        install_checks(app.guard)
        bench = bench_matches(app.reader,shot,view="shopExpanded")
        assert [r["screenSlot"] for r in bench] == list(range(9))
        assert bench[8]["id"] == app.offer["id"] and bench[8]["confidence"] >= .8
        assert all(b["status"]=="empty" for b in bench[:8])
        assert app.track.deployed_chess_count() == 8 and app.track.hand[8] is None
        routes = [v["name"] for v in resources.get_node_data("Live.Step")["next"]]
        assert resources.override_pipeline({"Live.Step":{"next":["Reward.Submit"]}})
        app.state._deadline = perf_counter() + 54
        app._step_started = 0
        started = perf_counter()
        terminal = live_bridge.dispatch(app,"Live.Step",app.facts)
        first = app.log.call_args.args[0]
        assert terminal=="Live.Yield" and first["result"]["continuation"]=="rescan"
        assert first["result"]["verifiedBoard"]["deployed"]==7 and first["result"]["slotMap"]["policy"]==3
        assert app.state.pending_action is None and app.state.dirty_areas==["board","hand","temp"]
        assert app.track.deployed_chess_count()==8 and app.track.hand[8] is None
        assert app.reader.reward_kind_hint is None and app._shop_rescan
        # No post-interruption R7 details were saved for the seven deployed
        # operators, token or rack. Use a clearly labelled fixture for them.
        scan = inventory(app,deepcopy(bench))
        assert resources.override_pipeline({
            "Live.Step":{"next":routes},
            "Prep.Decide":{"custom_action_param":["inspect_inventory"],"next":["Live.Yield"]}})
        decision = []
        def inspect_inventory():
            assert not app._shop_rescan and not app.state.dirty_areas
            assert app.track.deployed_chess_count()==app.observed["self"]["deployCount"]==7
            assert app.track.hand[8].id==app.offer["id"]
            decision.append(app.state.round)
        app.io_inspect_inventory = inspect_inventory
        app.facts.update(previous=terminal,screen="unknown",rewardEffect=None)
        with patch("harness.screen.holdings.scan_holdings",return_value=scan) as reads:
            assert live_bridge.dispatch(app,"Live.Step",app.facts)=="Live.Yield"
            reads.assert_called_once()
            assert reads.call_args.kwargs["saved_ids"]=={} and reads.call_args.kwargs["rack_slots"] is None
        assert controller.taps==0 and decision==[7]
        rows = [call.args[0] for call in app.log.call_args_list]
        assert [r["decision"] for r in rows]==["prep recovery","holdings refresh"]
        assert rows[-1]["result"]["shopReconciled"] is True
        model = None
        if "--policy" in sys.argv or "--curve" in sys.argv or motion is not None:
            from harness.decision import checkpoint_backend
            from harness.catalog import NEWSIM_VERSION
            from desktop_candidates import DesktopSidecar
            from collections import Counter
            app.backend = checkpoint_backend(KIT / "models/alpha-ark/econ-v0.3.0")
            app.sc = DesktopSidecar(str(KIT/"engines/newsim-lifted"), version=NEWSIM_VERSION,
                                    **app.backend.engine_options)
            try:
                app.backend.bind_engine(app.sc)
                prior = [row["alphaArk"]["action"] for row in map(json.loads,
                    (archive.BASE/"game00/decisions.jsonl").read_text("utf8").splitlines())
                    if row.get("round")==7 and row.get("decision")=="prep"]
                counts = Counter(a["kind"] for a in prior)
                app.backend.turn=(app.state.game,7)
                app.backend.counts=dict(buys=counts["buy"],sells=counts["sell"],refreshes=counts["refresh"])
                app.backend.fielded={a["uid"] for a in prior if a["kind"]=="field"}
                app.backend.benched={a["uid"] for a in prior if a["kind"]=="bench"}
                app.io_decide()
                assert app.row["alphaArk"]["ok"] is True and controller.taps==0
                assert app.model_state["self"]["deployCount"]==7
                assert app.model_state["self"]["hand"][8]["id"]==app.offer["id"]
                uid = app.model_state["self"]["hand"][8]["uid"]
                assert app.command["name"]=="move" and app.command["uid"]==uid
                dest = app.command["to"]
                assert dest["area"]=="board" and (str(dest["row"])+","+str(dest["col"])) in app.model_state["self"]["deployTiles"]
                assert not any((p["row"],p["col"])==(dest["row"],dest["col"]) for p in app.model_state["self"]["board"])
                assert app.row["timeLeftSec"] > app.row["reserveSec"]
                model = dict(name="AlphaArk 0.3.0", issued=False, proposal=app.row["alphaArk"]["action"],
                             benchUid=uid, benchId=app.offer["id"], destinationVacant=True,
                             command=app.command, left=app.row["timeLeftSec"], reserve=app.row["reserveSec"],
                             inferMs=app.row["inferMs"])
                if motion is not None:
                    return motion(app,controller,resources,model,Path(temp))
                if "--curve" in sys.argv:
                    report = budget_probe(app,prior,counts,uid)
                    assert controller.taps == 0
                    report["model"] = model
                    dest = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment046"))/"step"
                    dest.mkdir(exist_ok=True,parents=True)
                    target = dest/("curve.json" if APP==ROOT else "bundle-curve.json")
                    target.write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
                    print(target,report["medianMs"],report["p95Ms"])
                    return
            finally:
                app.sc.close()
                app.sc.p.wait(timeout=5)
                app.sc.p.stdin.close()
                app.sc.p.stdout.close()
                app.backend.close()
        result=dict(offline=True,deviceInputs=0,controllerInputs=controller.taps,archivedInputs=2,
                    historicalDoubleClickRejected=True,injectedSelectionCount=1,distinctScreens=1,
                    syntheticAreas=["board","token","rack"],purchaseCredited=False,
                    stoppedBeforePolicy=model is None,model=model,readyVerified=False,verifiedBench=bench[8],
                    ledgerBefore=8,ledgerAfter=7,roundAtDecision=decision,log=rows,
                    wallMs=round((perf_counter()-started)*1000))
        dest=Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment046"))/"step"
        dest.mkdir(exist_ok=True,parents=True)
        path=dest/(("source" if APP==ROOT else "bundle")+("-policy" if model else "")+".json")
        path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        print(path,bench[8],first["result"]["slotMap"],result["wallMs"])


if __name__=="__main__" and any(v in sys.argv for v in ("--frames","--policy","--curve")):
    replay()
