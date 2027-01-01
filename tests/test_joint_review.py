"""Synthetic logs through audit and assess. collect() uses isolated temporary roots."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tests")]
with patch.dict(os.environ, ARK_DESKTOP_REPLAY_ROOT=str(ROOT)):
    import ark_joint_progress as progress
    import test_desktop_joint_audit as fixture
    import test_desktop_sequence57 as sequence
    import test_desktop_supply_native as supplies


VERSION = "v0.5.7"  # Native task evidence format emitted by sequence.sample.
BUILD = "offline-fixture"
NAMES = [f"20261226-0{i}0000-00000{i}" for i in (1, 2, 3)]
WORKER_FIELDS = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")


def populate(root, device, hidden=None, *, with_supply=False):
    for i, name in enumerate(NAMES):
        # Session timestamps must remain distinct and non-overlapping. Keep
        # the middle game's confirmation and split native log in every case.
        session = fixture.Session(root, name, offset=i*3600, device=device, scan=False,
                                  rounds=15 if hidden else 14,
                                  outcome="interrupted" if hidden and i == 1 else "completed")
        if hidden and i != 2:
            # Both possible hidden-loss settlement labels, followed by one win.
            session.life_zero()
            session.status["passedRounds"] = session.rows[-1]["result"]["passedRounds"] = 14
        with patch.object(sequence.f, "Session", return_value=session):
            sequence.sample(root, device, "confirmed" if i == 1 else "direct")
        if with_supply:
            # 0.5.8 carries the same Ready records plus two separate supply tasks.
            version="v0.5.8"
            session.req["clientVersion"]=session.status["clientVersion"]=version
            session.status.update(supplyPicks=1,supplyHandoffs=1)
            for filename,obj in (("request",session.req),("status",session.status)):
                (session.path/(filename+".json")).write_text(json.dumps(obj),encoding="utf8")
            selected,events=supplies.fixture(slot=i+2)
            draft,handoff=selected[1:3]
            draft["state"]["match"]["stageId"]="map"
            position=next(k for k,r in enumerate(session.rows) if r.get("round")==11)
            offset=session.rows[position]["t"]-50-draft["t"]
            for r in (draft,handoff):
                r.update(mode="auto",t=r["t"]+offset)
            session.rows[position:position]=[draft,handoff]
            (session.base/"game00/decisions.jsonl").write_text(
                "".join(json.dumps(r)+"\n" for r in session.rows),encoding="utf8")
            # This fixture's session timestamps are UTC+8. lines() renders UTC.
            adjusted=[]
            for when,node in events:
                node["action_id"]+=1000
                if "task_id" in node:
                    node["task_id"]+=1000
                adjusted.append((when+offset+8*3600,node))
            (session.base/"maa/maafw.supply.log").write_bytes(b"".join(supplies.lines(adjusted,pid=42)))
        # Match Live.log's stdout projection. Decisions retain the complete state.
        (session.path/"worker.log").write_text("".join(
            json.dumps({k: row[k] for k in WORKER_FIELDS if k in row})+"\n"
            for row in session.rows), encoding="utf8")


class JointReview(unittest.TestCase):
    def test_061_review_rejects_stale_margin_despite_matching_status(self):
        self.check_current_review("v0.6.1")

    def test_062_manual_supply_cannot_pass_an_otherwise_clean_session(self):
        self.check_current_review("v0.6.2")

    def test_063_breaks_the_streak_on_a_single_conflicting_receipt(self):
        self.check_current_review("v0.6.3")

    def test_064_input_after_ready_breaks_an_otherwise_complete_streak(self):
        self.check_current_review("v0.6.4")

    def test_065_unclaimed_sale_breaks_the_streak(self):
        self.check_current_review("v0.6.5")

    def test_066_missing_sale_input_breaks_the_streak_without_disconnect(self):
        self.check_current_review("v0.6.6")

    def test_067_duplicate_sale_uid_breaks_the_streak(self):
        self.check_current_review("v0.6.7")

    def test_068_missing_late_style_check_breaks_the_streak(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.6.8")

    def test_069_prior_game_command_cannot_extend_a_streak(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.6.9")

    def test_070_worker_tail_loss_preserves_verified_command_identity(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", NAMES + ["20261226-040000-000004"]):
            self.check_current_review("v0.7.0")

    def check_worker_tail(self, root, version, build):
        first = root/NAMES[0]
        log = "live/alpha-ark/game00/decisions.jsonl"
        status = json.loads((first/"status.json").read_bytes())
        original = list(map(json.loads, (first/log).read_bytes().splitlines()))
        second = root/NAMES[1]/log
        other = list(map(json.loads, second.read_bytes().splitlines()))
        other[2]["commandId"] = original[2]["commandId"]
        second.write_text("".join(json.dumps(r)+"\n" for r in other), encoding="utf8")
        for stop in (False, True):
            rows = original
            if stop:
                rows = original[:7] + [dict(t=original[6]["t"]+1, mode="auto", round=2,
                                           decision="operator observed roster", screen="prep")]
                status.update(state="stopped", round=2, actions=3, readyRounds=[1, 2],
                              timedReady=2, earlyReady=1, styleStats=fixture.synthetic_style_rows(rows))
                for field in ("outcome", "passedRounds"):
                    status.pop(field)
            (first/log).write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
            worker = [json.dumps({k:r[k] for k in WORKER_FIELDS if k in r})+"\n" for r in rows[:-1]]
            for change in ("tail", "replay", "unknown", "wrongBuild", "otherDevice", "gap"):
                with self.subTest(stop=stop, change=change):
                    override = {"replay":dict(replay=True), "unknown":dict(pid=None),
                                "wrongBuild":dict(buildId="B"*16), "otherDevice":dict(device="pc")}
                    (first/"status.json").write_text(json.dumps(dict(status, **override.get(change, {}))),
                                                     encoding="utf8")
                    projection = worker[:2]+worker[3:] if change == "gap" else worker
                    (first/"worker.log").write_text("".join(projection), encoding="utf8")
                    result = progress.assess(root, version, build, check_entry=True)
                    self.assertEqual(result["reviewCandidate"], change != "tail", result)
                    self.assertEqual(result["lastSessions"], NAMES[2:] if change == "tail" else NAMES[1:])
                    if change == "tail":
                        self.assertIn("workerMismatch", result["failures"][0]["flags"])
                        self.assertIn("reusedCommand", result["failures"][1]["flags"])

    def test_071_ready_reserve_excludes_logging_delay(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.1")

    def test_072_handoff_cannot_count_as_a_finished_middle_game(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.2")

    def test_073_handoff_and_ready_time_are_bound_to_the_same_session(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.3")

    def test_074_selection_and_prediction_agree_across_the_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.4")

    def test_075_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.5")

    def test_081_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.8.1")

    def test_082_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.8.2")

    def test_083_shared_short_suffix_allows_only_distinct_launches(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.3")

    def test_084_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.4")

    def test_085_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.5")

    def test_096_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.6")

    def test_113_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.11.3")

    def test_112_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.11.2")

    def test_111_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.11.1")

    def test_110_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.11.0")

    def test_109_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.9")

    def test_108_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.8")

    def test_107_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.7")

    def test_106_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.6")

    def test_105_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.5")

    def test_104_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.4")

    def test_103_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.3")

    def test_102_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.2")

    def test_101_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.1")

    def test_100_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.10.0")

    def test_099_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.9")

    def test_098_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.8")

    def test_097_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.7")

    def test_095_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.5")

    def test_094_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.4")

    def test_093_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.3")

    def test_092_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.2")

    def test_091_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.1")

    def test_090_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.9.0")

    def test_089_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.9")

    def test_088_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.8")

    def test_087_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.7")

    def test_086_current_series(self):
        names = [NAMES[0], NAMES[1][:-6] + NAMES[0][-6:], NAMES[2]]
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool), \
                patch.object(sys.modules[__name__], "NAMES", names):
            self.check_current_review("v0.8.6")

    def test_085_tactic_submit_and_terminal_bounds(self):
        from datetime import datetime, timezone
        import desktop_joint_audit as audit
        import test_desktop_tactic_dispatch as dispatch
        sample=dispatch.NativeTacticReceipts()
        sample.setUp()
        rows=sample.rows
        read=rows[1]["t"]-1
        def accepted(lines,ordered):
            errors,events,bounds=set(),[],{}
            with TemporaryDirectory() as temp:
                folder=Path(temp)
                (folder/"maafw.log").write_bytes(b"".join(lines))
                audit.native_events(folder,42,timezone.utc,"adb",errors,tactics=events,
                                    window=(rows[0]["t"],rows[-1]["t"]),check_tactic_origin=True,
                                    check_tactic_receipts=True,strict_tactics=True,
                                    ordered_tactics=ordered,tactic_bounds=bounds)
            return not errors and audit._tactic_chain(rows,events,fixture.MULTI,"band_bonus",{"map"},
                            require_dispatch=True,bounds=bounds,strict=True,ordered=ordered)
        def shifted(**times):
            lines=sample.lines.copy()
            for name,ms in times.items():
                pos={"submit":1,"seen":2,"start":3,"pickDone":5}[name]
                stamp=datetime.fromtimestamp(read+ms/1000,timezone.utc).isoformat(" ",timespec="milliseconds")
                lines[pos]=b"["+stamp.encode()+b"]"+lines[pos].split(b"]",1)[1]
            return lines
        # Two independent integer-ms spans can differ by two rounding ticks.
        for good in (sample.lines,shifted(submit=153,seen=250,start=250),shifted(seen=197),
                     shifted(pickDone=652),sample.lines+[sample.terminal(offset=1.)]):
            self.assertTrue(accepted(good,True))
        for bad in (shifted(submit=248),shifted(submit=154,seen=250,start=250),shifted(seen=196),
                    shifted(pickDone=653),sample.lines+[sample.terminal(offset=2.)],
                    sample.lines+[sample.terminal("Tasker.Task.Succeeded",offset=2.)]):
            self.assertTrue(accepted(bad,False))
            self.assertFalse(accepted(bad,True))

    def test_084_tactic_receipts_and_timing(self):
        from copy import deepcopy
        from datetime import timezone
        import desktop_joint_audit as audit
        import test_desktop_tactic_dispatch as dispatch
        sample = dispatch.NativeTacticReceipts()
        sample.setUp()
        rows = sample.rows
        def observed(lines):
            errors, events, bounds = set(), [], {}
            with TemporaryDirectory() as temp:
                folder = Path(temp)
                (folder/"maafw.log").write_bytes(b"".join(lines))
                audit.native_events(folder,42,timezone.utc,"adb",errors,tactics=events,
                                    window=(rows[0]["t"],rows[-1]["t"]),check_tactic_origin=True,
                                    check_tactic_receipts=True,strict_tactics=True,tactic_bounds=bounds)
            return errors,events,bounds
        errors,events,bounds = observed(sample.lines)
        self.assertFalse(errors)
        def accepted(data):
            return audit._tactic_chain(data,events,fixture.MULTI,"band_bonus",{"map"},
                                       require_dispatch=True,bounds=bounds,strict=True)
        self.assertTrue(accepted(rows))
        self.assertEqual(audit._tactic_times(rows),[dict(round=9,readMs=99,pickMs=99,confirmMs=99,
                         dispatchWaitMs=10,throughConfirmMs=854,remainingMs=6145)])
        for change in (
                lambda r:r[1]["state"]["match"]["sp"]["cards"][0].update(idx=False),
                lambda r:r[1]["result"]["card"].update(soldOut=0),
                lambda r:r[2]["result"].update(slot=5.0),
                lambda r:r[1].update(inferMs=2000),
                lambda r:r[1].update(t=r[1]["t"]-.23),
                lambda r:r[1]["result"]["tacticTiming"]["checks"][2].update(observedMs=354),
                lambda r:r[2].update(commandId="different"),
                lambda r:r.insert(1,dict(r[1],decision="card",result={})),
        ):
            altered = deepcopy(rows)
            change(altered)
            self.assertFalse(accepted(altered))
        done = [s.replace(b'"completed":true',b'"completed":false,"completed":true') for s in sample.lines]
        self.assertNotEqual(done,sample.lines)
        for bad in (done,[sample.terminal()], [sample.terminal("Node.Action.Succeeded")],
                    [*sample.lines,sample.terminal("Node.Action.Failed",name=dispatch.PICK)],
                    [*sample.lines,sample.terminal("Node.Action.Succeeded",action_id=904)]):
            self.assertIn("tacticChain",observed(bad)[0])
        self.assertFalse(observed([*sample.lines,sample.terminal(),sample.terminal("Node.Action.Succeeded")])[0])

    def test_085_prewarm_cannot_click_search_or_launch_private_room(self):
        from datetime import datetime, timezone
        import gzip
        import desktop_joint_audit as audit
        start=1797866600
        def check(name, offset, pid=42, action="Click", success=True):
            timestamp=datetime.fromtimestamp(start+offset,timezone.utc).isoformat(" ",timespec="milliseconds")
            details=dict(action=action,action_id=1000,name=name,success=success)
            data=f"[{timestamp}][INF][Px{pid}][TaskBase::run_action] [data.repeat=1] [result={json.dumps(details)}]\n"
            with TemporaryDirectory() as temp:
                folder=Path(temp)
                (folder/"maafw.bak.1.log.gz").write_bytes(gzip.compress(data.encode()))
                errors=set()
                audit.native_events(folder,42,timezone.utc,"adb",errors,window=(start,start+100),
                                    briefing_wait=480,check_ready_origin=True)
                return "readyOrigin" in errors
        for node in ("Multi.LaunchPrivate","Multi.ReadyGuest","Multi.OpenSearch","Multi.StartSearch"):
            self.assertTrue(check(node,-480))
            self.assertTrue(check(node,.1))
            self.assertFalse(check(node,-481))
            self.assertFalse(check(node,-1,pid=43))
            self.assertFalse(check(node,-1,success=False))
            self.assertFalse(check(node,-1,action="DoNothing"))

    def check_085_receipts(self, root, version, build):
        d=root/NAMES[1]
        def reject(file, data, expected):
            path=d/file
            original=path.read_bytes()
            try:
                path.write_bytes(data)
                result=progress.assess(root, version, build, check_entry=True)
                self.assertFalse(result["reviewCandidate"])
                self.assertIn(expected,result["failures"][0]["flags"])
            finally:
                path.write_bytes(original)
        fields=[
            ("status.json","message","本局已结算，结果未识别，通过 14 回合，未开启下一局","settlementMismatch"),
            ("status.json","message","本局已结算，结果未识别，未开启下一局","settlementMismatch"),
            ("status.json","message","正在战斗","settlementMismatch"),
            ("status.json","reverse",True,"readyOrigin"),
            ("status.json","alliance13Enabled",True,"readyOrigin"),
            ("status.json","attachedRound",1.0,"readyOrigin"),
            ("request.json","ownerCreatedUtcFileTime",134424266000000000,"readyOrigin")]
        for file,key,value,flag in fields:
            with self.subTest(field=key,value=value):
                source=json.loads((d/file).read_bytes())
                source[key]=value
                reject(file,json.dumps(source).encode(),flag)
        lines=(d/"worker.log").read_bytes().splitlines(keepends=True)
        for index in (1,-1):
            value=json.loads(lines[index])
            if index==1:
                self.assertEqual(value["round"],1)
                value["round"]=True
            else:
                self.assertEqual(value["result"]["passedRounds"],14)
                value["result"]["passedRounds"]=14.0
            altered=lines.copy()
            altered[index]=json.dumps(value).encode()+b"\n"
            reject("worker.log",b"".join(altered),"workerMismatch")

    def check_083_launches(self, root, version, build):
        first = json.loads((root/NAMES[0]/"request.json").read_bytes())["runId"]
        middle = root/NAMES[1]
        files = [middle/name for name in ("request.json","status.json","worker-exit.json")]
        original = {p:p.read_bytes() for p in files}
        for p in files:
            doc = json.loads(original[p])
            self.assertEqual(doc["runId"][:6],first[:6])
            self.assertNotEqual(doc["runId"],first)
            p.write_text(json.dumps(dict(doc,runId=first)),encoding="utf8")
        result = progress.assess(root,version,build,check_entry=True)
        self.assertEqual(result["lastSessions"],NAMES[2:])
        self.assertEqual(result["verifiedWins"],2)
        self.assertIn("reusedRun",result["failures"][0]["flags"])
        for p in files:
            p.write_bytes(original[p])
        with TemporaryDirectory(dir=root) as folder:
            extra = root/"20261226-013000-00ffff"
            Path(folder).rename(extra)
            try:
                for mode in ("training","solo"):
                    (extra/"request.json").write_text(
                        '{"mode":"joint","mode":"'+mode+'"}',encoding="utf8")
                    result = progress.assess(root,version,build,check_entry=True)
                    self.assertEqual(result["unreadable"],[extra.name])
                    self.assertEqual(result["current"],0)
                    self.assertFalse(result["reviewCandidate"])
            finally:
                extra.rename(folder)

    def test_082_tactic_projection_preserves_types(self):
        import desktop_joint_audit as audit
        import test_desktop_tactic_dispatch as dispatch
        sample = dispatch.NativeTacticReceipts()
        sample.setUp()
        rows = sample.rows[1:3]
        def project():
            return json.loads(json.dumps([{k:r[k] for k in WORKER_FIELDS if k in r} for r in rows],
                                         sort_keys=True))
        self.assertTrue(audit._same_tactic_projection(rows,project()))
        for field in ("submitted", "actionId", "slot"):
            changed = project()
            if field == "submitted":
                changed[0]["result"]["submitted"] = 1
            elif field == "actionId":
                check = changed[0]["result"]["tacticTiming"]["inputChecks"][0]
                check["actionId"] = float(check["actionId"])
            else:
                changed[1]["result"]["slot"] = float(changed[1]["result"]["slot"])
            self.assertEqual(audit._worker_trace(rows), audit._worker_trace(changed))
            self.assertFalse(audit._same_tactic_projection(rows,changed))

    def test_082_tactic_prediction_and_native_interval(self):
        from datetime import timezone
        import desktop_joint_audit as audit
        import test_desktop_tactic_dispatch as dispatch
        sample = dispatch.NativeTacticReceipts()
        sample.setUp()
        rows = sample.rows
        draft = rows[1]
        errors, events, bounds = set(), [], {}
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/"maafw-old.log").write_bytes(b"".join(sample.lines[:5]))
            (folder/"maafw.log").write_bytes(b"".join(sample.lines[5:]))
            audit.native_events(folder,42,timezone.utc,"adb",errors,tactics=events,
                                window=(rows[0]["t"],rows[-1]["t"]), check_tactic_origin=True,
                                check_tactic_receipts=True, reject_failed_task=True, tactic_bounds=bounds)
        self.assertFalse(errors)
        self.assertEqual(len(bounds),2)
        def accepted(timing):
            return audit._tactic_chain(rows,events,fixture.MULTI,"band_bonus",{"map"},
                                       require_dispatch=True,bounds=timing)
        self.assertTrue(accepted(bounds))
        submit = min(at for at,e in events if e["name"]=="Desktop.TacticSubmit")
        first,last = sorted(bounds)
        edge = {first:(submit,bounds[first][1]), last:(bounds[last][0],draft["t"])}
        self.assertTrue(accepted(edge))
        self.assertFalse(accepted({first:(submit-.002,bounds[first][1]),last:edge[last]}))
        self.assertFalse(accepted({first:edge[first],last:(bounds[last][0],draft["t"]+.002)}))
        self.assertFalse(accepted({first:edge[first]}))
        for probability in (0,1,0.5,False,-.001,1.001,float("nan"),None):
            draft["alphaArk"]["probability"] = probability
            self.assertEqual(accepted(bounds),type(probability) in (int,float) and 0 <= probability <= 1)
        draft["alphaArk"]["probability"] = .5
        if (ROOT/".runtime/ark-full/ArkHarness/harness/core/actions.py").is_file():
            audit._kit_path()
            from harness.core.actions import ACT
            aid = ACT["CARD"]+draft["command"]["slot"]
            draft["actionId"] = aid
            self.assertTrue(accepted(bounds))
            for bad in (aid-1,aid+1,float(aid),None):
                draft["actionId"] = bad
                self.assertFalse(accepted(bounds))
                self.assertTrue(accepted(None))  # 081 did not check the optional policy fields.

    def test_080_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.8.0")

    def test_079_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.9")

    def test_078_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.8")

    def test_077_current_series(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.7")

    def test_076_all_ready_inputs_need_native_dispatch_proof(self):
        with patch("desktop_joint_audit._briefing_pool", fixture.synthetic_briefing_pool):
            self.check_current_review("v0.7.6")

    def write_projection(self, folder, rows, version):
        release = tuple(map(int, version.removeprefix("v").split(".")))
        projection, seq = [], 0
        for row in rows:
            projection.append({k:row[k] for k in WORKER_FIELDS if k in row})
            if release >= (0,7,9) and row.get("decision") == "prep":
                from desktop_policy_receipt import receipt
                seq += 1
                projection.append(dict(policyReceipt=receipt(row, folder.name, seq)))
        (folder/"worker.log").write_text("".join(json.dumps(x)+"\n" for x in projection), encoding="utf8")

    def check_dispatch(self, root, version, build):
        folder = root/NAMES[1]
        path = folder/"live/alpha-ark/game00/decisions.jsonl"
        original = path.read_bytes().splitlines()
        for fault in ("absent", "missingConfirm", "wrongTask", "wrongClick", "wrongRecognition",
                      "bool", "negWait", "slow", "short", "giveBack", "inflated", "understated"):
            rows = list(map(json.loads, original))
            proof = rows[4]["result"]["ready"]["readyProof"]
            checks = proof["inputChecks"]
            changes = dict(wrongTask=dict(taskId=2), wrongClick=dict(actionId=3),
                           wrongRecognition=dict(recognitionId=2), bool=dict(taskId=True),
                           negWait=dict(waitMs=-1), slow=dict(waitMs=350), short=dict(remainingMs=3000),
                           inflated=dict(remainingMs=3300), understated=dict(remainingMs=3100))
            if fault == "absent":
                del proof["inputChecks"]
            elif fault == "missingConfirm":
                checks.pop()
            elif fault == "giveBack":
                checks[0]["waitMs"] = 10
            else:
                checks[1].update(changes[fault])
            path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
            self.write_projection(folder, rows, version)
            with self.subTest(fault=fault):
                result = progress.assess(root, version, build, check_entry=True)
                self.assertFalse(result["reviewCandidate"])
                self.assertEqual(result["lastSessions"], NAMES[2:])
                self.assertIn("readySequence", result["failures"][0]["flags"])

    def check_alpha_session(self, root, version, build):
        import desktop_alpha as models
        path = root / NAMES[1]
        req, status = (json.loads((path / name).read_bytes()) for name in ("request.json", "status.json"))
        previous = "econ-v0.3.0"
        other = dict(alphaModel=previous, alphaModelSha256=models.HASHES[previous])

        def check(request, report):
            (path / "request.json").write_text(json.dumps(request), encoding="utf8")
            (path / "status.json").write_text(json.dumps(report), encoding="utf8")
            return progress.assess(root, version, build, check_entry=True)

        for change in (dict(alphaModelLoaded=False), dict(alphaModelLoaded=1),
                       dict(alphaModelSha256="0"*64), dict(model=models.label(previous)), other):
            bad = check(req, dict(status, **change))
            self.assertFalse(bad["reviewCandidate"])
            self.assertIn("alphaModelMismatch", bad["failures"][0]["flags"])
        for change in (dict(alphaModel=["econ-v0.3.2"]), dict(alphaModelSha256=None), other):
            bad = check(dict(req, **change), status)
            self.assertIn("alphaModelMismatch", bad["failures"][0]["flags"])
        mixed = check(dict(req, **other), dict(status, **other, model=models.label(previous)))
        self.assertEqual(mixed["failures"], [])
        self.assertEqual(mixed["current"], 1)
        self.assertFalse(mixed["reviewCandidate"])
        self.assertTrue(check(req, status)["reviewCandidate"])

    def check_handoff_status(self, root, version, build):
        path = root/NAMES[1]/"status.json"
        status = json.loads(path.read_bytes())
        for key, value in (("equipmentStopMs", 1797866845000), ("squad10Enabled", True),
                           ("attachedRound", 1), ("equipmentAfterRound", 2)):
            with self.subTest(key=key):
                path.write_text(json.dumps(dict(status, **{key: value})), encoding="utf8")
                result = progress.assess(root, version, build, check_entry=True)
                self.assertFalse(result["reviewCandidate"], key)
                self.assertEqual([r["session"] for r in result["failures"]], [NAMES[1]])
        path.write_text(json.dumps(status), encoding="utf8")
        self.assertTrue(progress.assess(root, version, build, check_entry=True)["reviewCandidate"])

    def check_hud_gap(self, root, version, build):
        folder = root/NAMES[1]
        path = folder/"live/alpha-ark/game00/decisions.jsonl"
        original = path.read_bytes()
        rows = list(map(json.loads, original.splitlines()))
        proof = rows[4]["result"]["ready"]["readyProof"]
        # 1.1 s would fit this pair of HUD values in isolation, but the
        # actual native click was already started after just 1 second.
        for first,gap,ok in ((5,200,True),(5,None,False),(5,False,False),(5,1100,False),
                             (8,200,False),(5,0,False),(6,200,True)):
            proof["hudSeconds"] = [first,4]
            if gap is None:
                proof.pop("hudGapMs",None)
            else:
                proof["hudGapMs"] = gap
            path.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf8")
            self.write_projection(folder,rows,version)
            result = progress.assess(root,version,build,check_entry=True)
            self.assertEqual(result["reviewCandidate"],ok,(first,gap,result))
            self.assertEqual(result["lastSessions"],NAMES if ok else NAMES[2:])
        path.write_bytes(original)
        self.write_projection(folder,list(map(json.loads,original.splitlines())),version)

    def check_verified_at(self, root, version, build):
        # In R1 of the middle game the native confirmation starts 1.300 s
        # after the apparent start. Only verification time varies below.
        folder = root/NAMES[1]
        path = folder/"live/alpha-ark/game00/decisions.jsonl"
        rows = list(map(json.loads, path.read_bytes().splitlines()))
        at = rows[3]["t"]
        timing = rows[3]["readyTiming"]
        timing["beforeSec"] = 4.308
        proof = rows[4]["result"]["ready"]["readyProof"]
        self.assertTrue(proof["confirmedPrompt"])
        proof["clickBudgetMs"] = 3308
        status = json.loads((folder/"status.json").read_bytes())
        status["minReadyMarginSec"] = 2.308
        (folder/"status.json").write_text(json.dumps(status), encoding="utf8")
        (folder/"worker.log").write_text("".join(
            json.dumps({k:r[k] for k in WORKER_FIELDS if k in r})+"\n" for r in rows), encoding="utf8")
        for value, ok in ((at, True), (at-.007, True), (at-.008, False), (at-.020, False),
                          (at+.001, False), (at-1, False), (True, False), (str(at), False),
                          (0, False), (None, False)):
            with self.subTest(verifiedAt=value):
                if value is None:
                    timing.pop("verifiedAt")
                else:
                    timing["verifiedAt"] = value
                path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                result = progress.assess(root, version, build, check_entry=True)
                self.assertEqual(result["reviewCandidate"], ok, result)
                self.assertEqual(result["lastSessions"], NAMES if ok else NAMES[2:])
                if not ok:
                    self.assertEqual([f["session"] for f in result["failures"]], NAMES[1:2])
                    self.assertIn("readySequence", result["failures"][0]["flags"])

    def check_source(self, root, version, build):
        from desktop_joint_audit import audit_session
        folder = root/NAMES[1]
        row = audit_session(folder)
        self.assertGreater(row["observedSec"], 0)
        self.assertTrue(row["accepted"], row["flags"])
        worker = folder/"worker.log"
        original = worker.read_bytes()
        for marker in (dict(dryRun=True),dict(offline=True),dict(replay=True),
                       dict(mode="offline"),dict(mode="replay")):
            with self.subTest(marker=marker):
                worker.write_bytes(original+json.dumps(marker).encode()+b"\n")
                result = progress.assess(root,version,build,check_entry=True)
                self.assertFalse(result["reviewCandidate"])
                self.assertEqual(result["lastSessions"], NAMES[2:])
                self.assertIn("notLive", result["failures"][0]["flags"])
        worker.write_bytes(original)

    def check_exit(self, root, version, build):
        path = root/NAMES[1]/"worker-exit.json"
        request = path.parent/"request.json"
        good, req = path.read_bytes(), request.read_bytes()
        item = json.loads(good)
        for change in (None, {}, dict(item, session=NAMES[0]), dict(item, pid=item["pid"]+1),
                       dict(item, pid=True), dict(item, extra=1), dict(item, exitCode=False),
                       dict(item, exitCode=0.0), dict(item, exitCode=-1073741819),
                       dict(item, exitCode=2), dict(item, exitCode=None), "downgrade",
                       "duplicate", "unfinished"):
            with self.subTest(change=change):
                if change is None:
                    path.unlink()
                elif change == "downgrade":
                    request.write_text(json.dumps(dict(json.loads(req), workerExitRequired=False)), encoding="utf8")
                elif change == "duplicate":
                    path.write_bytes(b'{"exitCode":1,'+good[1:])
                elif change == "unfinished":
                    (path.parent/"worker-exit.json.tmp").write_bytes(good)
                else:
                    path.write_text(json.dumps(change), encoding="utf8")
                result = progress.assess(root, version, build, check_entry=True)
                self.assertFalse(result["reviewCandidate"])
                self.assertEqual(result["lastSessions"], NAMES[2:])
                self.assertIn("workerExit", result["failures"][0]["flags"])
                path.write_bytes(good)
                request.write_bytes(req)
                if change == "unfinished":
                    (path.parent/"worker-exit.json.tmp").unlink()

    def check_082_origin(self, root, version, build):
        folder = root/NAMES[1]
        request = folder/"request.json"
        status = folder/"status.json"
        path = folder/"live/alpha-ark/game00/decisions.jsonl"
        saved = {f:f.read_bytes() for f in (request,status,path,folder/"worker.log")}
        for value, expected in (("a"*32,None),("zz","readyOrigin"),("A"*32,"readyOrigin"),
                                (None,"readyOrigin"),(True,"readyOrigin")):
            with self.subTest(stopChannel=value):
                request.write_text(json.dumps(dict(json.loads(saved[request]),stopChannel=value)),encoding="utf8")
                result = progress.assess(root,version,build,check_entry=True)
                self.assertEqual(result["reviewCandidate"],expected is None)
                if expected:
                    self.assertIn(expected,result["failures"][0]["flags"])
        request.write_bytes(saved[request])
        status.write_text(json.dumps(dict(json.loads(saved[status]),message="无法核对停止通道，已停止接管")),
                          encoding="utf8")
        result = progress.assess(root,version,build,check_entry=True)
        self.assertEqual(result["lastSessions"], NAMES[2:])
        self.assertIn("interruption",result["failures"][0]["flags"])
        status.write_bytes(saved[status])
        for value in (True,1,1.0,"true"):
            rows = list(map(json.loads,saved[path].splitlines()))
            prep = next(r for r in rows if r["decision"]=="prep" and r["action"]=="refresh")
            prep["state"]["self"]["canReady"] = value
            path.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf8")
            self.write_projection(folder,rows,version)
            result = progress.assess(root,version,build,check_entry=True)
            self.assertEqual(result["reviewCandidate"],value is True)
            if value is not True:
                self.assertIn("clockMismatch",result["failures"][0]["flags"])
        for f,contents in saved.items():
            f.write_bytes(contents)

    def check_082_run_id(self, root, version, build):
        folder = root/NAMES[1]
        files = ("request.json","status.json","worker-exit.json")
        originals = {key:json.loads((folder/key).read_bytes()) for key in files}
        ids = [json.loads((root/name/"request.json").read_bytes())["runId"] for name in NAMES]
        self.assertEqual(len(set(ids)),3)
        run_id = ids[1]
        self.assertTrue(all(obj["runId"]==run_id for obj in originals.values()))
        stale = run_id[:-1]+("a" if run_id[-1]!="a" else "b")
        # Session, PID and short directory suffix are all unchanged.
        variants = [((key,),value) for key in files for value in (None,stale)]
        variants.extend((files,value) for value in (
            None,run_id.upper(),run_id[:-1],run_id+"1",run_id[:-1]+"z",ids[0],1))
        for changed,value in variants:
            with self.subTest(changed=changed,run_id=value):
                for key in changed:
                    doc = originals[key].copy()
                    if value is None:
                        del doc["runId"]
                    else:
                        doc["runId"] = value
                    (folder/key).write_text(json.dumps(doc),encoding="utf8")
                result = progress.assess(root,version,build,check_entry=True)
                self.assertEqual(result["lastSessions"], NAMES[2:])
                self.assertFalse(result["reviewCandidate"])
                reused = changed == files and value == ids[0] and ids[0][:6] == run_id[:6]
                self.assertIn("reusedRun" if reused else "workerExit",result["failures"][0]["flags"])
                for key in changed:
                    (folder/key).write_text(json.dumps(originals[key]),encoding="utf8")
        self.assertTrue(progress.assess(root,version,build,check_entry=True)["reviewCandidate"])

    def check_ready_echo(self, root, version, build):
        from datetime import datetime
        folder=root/NAMES[1]
        status=json.loads((folder/"status.json").read_bytes())
        updated=datetime.fromisoformat(status["updatedAt"])
        path=folder/"live/alpha-ark"
        trace=path/"maa/maafw.ready-echo.log"
        rows=list(map(json.loads,(path/"game00/decisions.jsonl").read_bytes().splitlines()))
        end=rows[-1]["t"]
        after=updated.timestamp()
        self.assertGreater(after,end)
        strict=tuple(map(int,version.removeprefix("v").split("."))) >= (0,9,0)
        try:
            # One extra, otherwise plausible success after the final Ready.
            # Its same-PID command has no matching start, run_action or done.
            for name,when,pid,success,blocked in (
                    ("Battle.ClickReady",end-1,status["pid"],True,strict),
                    ("Battle.ConfirmReady",after,status["pid"],True,strict),
                    ("Battle.ClickReady",after+.1,status["pid"],True,False),
                    ("Battle.ClickReady",end-1,status["pid"]+1,True,False),
                    ("Multi.OpenSearch",end+.001,status["pid"],True,strict),
                    ("Multi.StartSearch",after,status["pid"],True,strict),
                    ("Multi.ReadyGuest",after,status["pid"],True,strict),
                    ("Multi.LaunchPrivate",after,status["pid"],True,strict),
                    ("Multi.StartSearch",after+.1,status["pid"],True,False),
                    ("Multi.StartSearch",after,status["pid"],False,False),
                    ("Multi.StartSearch",after,status["pid"]+1,True,False)):
                with self.subTest(node=name,when=when,pid=pid,success=success):
                    action=dict(name=name,action_id=500000300,action="Click",success=success)
                    if name.startswith("Battle."):
                        action["detail"]=dict(point=[1192,121] if name=="Battle.ClickReady" else [960,483])
                        data=dict(name=name,task_id=21,reco_id=13,action_id=action["action_id"],
                                  parent=dict(kind="node",id=15),reason="completed",action_details=action)
                        head="[msg=Node.Action.Succeeded] [details="
                        flag="readySequence"
                    else:
                        data,head,flag=action,"[TaskBase::run_action] [result=","readyOrigin"
                    ts=datetime.fromtimestamp(when,updated.tzinfo).isoformat(" ",timespec="milliseconds")
                    trace.write_text(f"[{ts}][INF][Px{pid}]{head}{json.dumps(data)}]\n",encoding="utf8")
                    result=progress.assess(root,version,build,check_entry=True)
                    self.assertEqual(result["reviewCandidate"],not blocked)
                    self.assertEqual(result["current"],1 if blocked else 3)
                    if blocked:
                        self.assertIn(flag,result["failures"][0]["flags"])
        finally:
            trace.unlink(missing_ok=True)

    def check_supply_handoff(self,root,version,build):
        from datetime import datetime
        folder=root/NAMES[1]
        status=json.loads((folder/"status.json").read_bytes())
        updated=datetime.fromisoformat(status["updatedAt"])
        path=folder/"live/alpha-ark"
        trace=path/"maa/maafw.supply.log"
        rows=list(map(json.loads,(path/"game00/decisions.jsonl").read_bytes().splitlines()))
        first,last=rows[0]["t"],rows[-1]["t"]
        self.assertGreater(updated.timestamp(),last)
        try:
            for name,kind,ok,when,blocked in (
                ("Draft.Supply","Custom",False,first+2,True),
                ("Draft.Supply","Custom",True,first+2,True),
                ("Supply.ClickSlot","Click",True,last+.001,True),
                ("Supply.SendConfirm","LongPress",True,updated.timestamp(),True),
                ("Draft.Supply","Custom",False,updated.timestamp()+1,False),
                ("Supply.ConfirmSlot","DoNothing",True,last,False),
                ("Draft.Submitted","DoNothing",True,first+1,False)):
                with self.subTest(node=name,success=ok,when=when):
                    details=dict(name=name,action=kind,success=ok,action_id=400000001)
                    ts=datetime.fromtimestamp(when,updated.tzinfo).isoformat(" ",timespec="milliseconds")
                    trace.write_text(f"[{ts}][INF][Px{status['pid']}][TaskBase::run_action] [result="+
                                     json.dumps(details)+"]\n",encoding="utf8")
                    result=progress.assess(root,version,build,check_entry=True)
                    self.assertEqual(result["reviewCandidate"],not blocked)
                    self.assertEqual(result["current"],1 if blocked else 3)
                    if blocked:
                        self.assertIn("supplyChain",result["failures"][0]["flags"])
        finally:
            trace.unlink(missing_ok=True)

    def check_current_review(self, version):
        release = tuple(map(int, version.removeprefix("v").split(".")))
        with TemporaryDirectory() as tmp, patch.object(fixture, "MULTI", "mode_multi_funny"):
            root = Path(tmp)
            build = "A"*16
            populate(root, "adb")
            for name in NAMES:
                folder = root/name
                request = dict(device="adb", token="127.0.0.1:16384", mode="joint", start="jointBriefing",
                               style="leithanien", clientVersion=version, buildId=build, session=name, ownerPid=1234,
                               ownerCreatedUtcFileTime=134270000000000001,
                               allowPivot=False, preferReward=False, boardEvidence=False)
                if release >= (0, 7, 4):
                    import desktop_alpha as models
                    model = models.DEFAULT if release >= (0, 9, 7) else "econ-v0.3.2"
                    request.update(alphaModel=model, alphaModelSha256=models.HASHES[model])
                if release >= (0, 8, 0):
                    request["workerExitRequired"] = True
                if release >= (0, 8, 2):
                    request["runId"] = name[-6:]+sha256(name.encode()).hexdigest()[:26]
                (folder/"request.json").write_text(json.dumps(request), encoding="utf8")
                status = json.loads((folder/"status.json").read_bytes())
                if release >= (0, 8, 0):
                    end = dict(session=name, pid=status["pid"], exitCode=0)
                    if release >= (0, 8, 2):
                        status["runId"] = end["runId"] = request["runId"]
                    (folder/"worker-exit.json").write_text(
                        json.dumps(end), encoding="utf8")
                status.update(clientVersion=version, buildId=build, modeId=fixture.MULTI, supplyPicks=0,
                              supplyHandoffs=0, minReadyMarginSec=2.5)
                if release >= (0, 7, 4):
                    status.update(alphaModel=request["alphaModel"], alphaModelSha256=request["alphaModelSha256"],
                                  alphaModelLoaded=True, model=models.label(model))
                if release >= (0, 6, 7):
                    status.update(style=request["style"],requestedStyle=request["style"],styleFallbackReason=None)
                (folder/"status.json").write_text(json.dumps(status), encoding="utf8")
                path = folder/"live/alpha-ark/game00/decisions.jsonl"
                rows = [json.loads(line) for line in path.read_bytes().splitlines()]
                if release >= (0, 6, 7):
                    rows[0]["action"].update(incompleteBonds=[],styleSelection=dict(
                        requested=request["style"],chosen=request["style"],reason=None))
                if release >= (0, 6, 9):
                    status.update(start="jointBriefing", waitingBriefing=False)
                    rows[0]["screen"] = "briefing"
                    for index, row in enumerate(rows):
                        if release >= (0, 7, 1) and row["decision"] == "starting battle":
                            row["readyTiming"]["verifiedAt"] = row["t"]
                        if "commandId" in row:
                            row["commandId"] = f"{NAMES.index(name):012x}40008000{index:012x}"
                if release >= (0, 6, 8):
                    status.update(styleStats=fixture.synthetic_style_rows(rows))
                    (folder/"status.json").write_text(json.dumps(status), encoding="utf8")
                # ClickReady is 1 second into R1's 2-second Ready, with 3500 ms
                # remaining. The second observation tightens the initial 38 s.
                rows[3]["readyTiming"].update(initialBeforeSec=38, beforeSec=4.5)
                rows[4]["result"]["ready"]["readyProof"]["hudSeconds"] = [5, 4]
                for row in rows[5:]:
                    if row["decision"] == "prep":
                        row["result"]["readyProof"]["clickBudgetMs"] = 18700
                if release >= (0, 7, 6):
                    # sequence.sample emits action id k+1 and recognition id k,
                    # one task per round, with a 300 ms prompt in game two.
                    k = 2
                    for row in rows:
                        if row["decision"] != "prep":
                            continue
                        result = row["result"]
                        proof = result.get("ready", result).get("readyProof")
                        if not proof:
                            continue
                        count = 2 if proof["confirmedPrompt"] else 1
                        if release >= (0,9,2):
                            proof["hudGapMs"] = 200
                        proof["inputChecks"] = [
                            dict(actionId=k+i+1, taskId=row["round"], recognitionId=k+i, waitMs=0,
                                 remainingMs=proof["clickBudgetMs"]-i*300) for i in range(count)]
                        k += 2+count
                path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                self.write_projection(folder, rows, version)
            clean = progress.assess(root, version, build, check_entry=True)
            self.assertTrue(clean["reviewCandidate"], clean)
            self.assertEqual(clean["readySummary"]["leastMargin"]["marginSec"], 2.5)
            if release >= (0,9,2):
                self.check_hud_gap(root,version,build)
            if release >= (0,8,9):
                self.check_supply_handoff(root,version,build)
                self.check_ready_echo(root,version,build)
            if release >= (0, 8, 5):
                self.check_085_receipts(root, version, build)
            if release >= (0, 8, 3):
                self.check_083_launches(root, version, build)
            if release >= (0, 8, 2):
                self.check_082_origin(root, version, build)
                self.check_082_run_id(root, version, build)
            if release >= (0, 8, 0):
                self.check_source(root, version, build)
                self.check_exit(root, version, build)
            if release >= (0, 7, 6):
                return self.check_dispatch(root, version, build)
            if release >= (0, 7, 4):
                return self.check_alpha_session(root, version, build)
            if release >= (0, 7, 3):
                self.check_handoff_status(root, version, build)
                return self.check_verified_at(root, version, build)
            if version == "v0.7.2":
                return self.check_handoff_status(root, version, build)
            if version == "v0.7.1":
                return self.check_verified_at(root, version, build)
            if version == "v0.7.0":
                return self.check_worker_tail(root, version, build)
            if version == "v0.6.9":
                path = root/NAMES[1]/"live/alpha-ark/game00/decisions.jsonl"
                rows = list(map(json.loads, path.read_bytes().splitlines()))
                for bad_id in ("refresh1", "0"*32, "a"*32):
                    rows[2]["commandId"] = bad_id
                    path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                    bad = progress.assess(root, version, build, check_entry=True)
                    self.assertFalse(bad["reviewCandidate"])
                    self.assertIn("invalidCommandId", bad["failures"][0]["flags"])
                rows[2]["commandId"] = f"{0:012x}40008000{2:012x}"
                path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                bad = progress.assess(root, version, build, check_entry=True)
                self.assertFalse(bad["reviewCandidate"])
                self.assertEqual(bad["lastSessions"], NAMES[2:])
                self.assertIn("reusedCommand", bad["failures"][0]["flags"])
                return
            if version == "v0.6.8":
                path = root/NAMES[1]/"live/alpha-ark/game00/decisions.jsonl"
                rows = list(map(json.loads, path.read_bytes().splitlines()))
                next(r for r in rows if r.get("round") == 14 and r["decision"] == "prep").pop("styleCheck")
                path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                bad = progress.assess(root, version, build, check_entry=True)
                self.assertFalse(bad["reviewCandidate"])
                self.assertEqual(bad["lastSessions"], NAMES[2:])
                self.assertIn("openingStyle", bad["failures"][0]["flags"])
                return
            if version == "v0.6.7":
                folder = root/NAMES[1]
                log = folder/"live/alpha-ark/game00/decisions.jsonl"
                worker, status = folder/"worker.log", folder/"status.json"
                original = {p:p.read_bytes() for p in (log, worker, status)}
                # Even three complete matches cannot cover a mismatched style.
                wrong = json.loads(original[status])
                wrong["style"] = "yan"
                status.write_text(json.dumps(wrong),encoding="utf8")
                mismatch = progress.assess(root,version,build,check_entry=True)
                self.assertFalse(mismatch["reviewCandidate"])
                self.assertEqual(mismatch["lastSessions"],NAMES[2:])
                status.write_bytes(original[status])
                rows = list(map(json.loads, original[log].splitlines()))
                start = rows[0]["t"]
                extra = folder/"live/alpha-ark/maa/maafw.extra.log"
                with extra.open("w", encoding="utf8") as stream:
                    for i, offset in enumerate((12, 23)):
                        stamp = fixture.datetime.fromtimestamp(start+offset, fixture.ZONE)
                        node = dict(action="Click", name="HandSale.Click", action_id=801+i, success=True)
                        stream.write(f"[{stamp.isoformat(' ',timespec='milliseconds')}][INF][Px42]"
                                     "[TaskBase::run_action] [result="+json.dumps(node)+"]\n")
                sale = dict(rows[2], t=start+13, commandId="sell3", action="sell0",
                            command=dict(name="sell", uid=3), result=dict(handSlot=0, after=dict(round=1)))
                rows.insert(3, sale)
                info = json.loads(original[status])
                info["actions"] += 1
                status.write_text(json.dumps(info), encoding="utf8")
                for uid in (4, 3):
                    rows[5]["result"]["tail"] = [dict(op="sell", uid=uid,
                                                      receipt=dict(handSlot=1, after=dict(round=1)))]
                    log.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                    worker.write_text("".join(json.dumps({k:r[k] for k in WORKER_FIELDS if k in r})+"\n"
                                              for r in rows), encoding="utf8")
                    report = progress.assess(root, version, build, check_entry=True)
                    self.assertEqual(report["reviewCandidate"], uid == 4, report)
                    if uid == 3:
                        self.assertEqual(report["lastSessions"], NAMES[2:])
                        self.assertIn("duplicateSaleUid", report["failures"][0]["flags"])
                extra.unlink()
                for p, data in original.items():
                    p.write_bytes(data)
            if version == "v0.6.6":
                folder = root/NAMES[1]
                paths = (folder/"live/alpha-ark/game00/decisions.jsonl", folder/"worker.log")
                originals = [p.read_bytes() for p in paths]
                for path, data in zip(paths, originals):
                    rows = list(map(json.loads, data.splitlines()))
                    rows[4]["result"]["tail"] = [dict(op="sell", uid=4, receipt=dict(
                        handSlot=0, before=dict(round=1), after=dict(round=1)))]
                    path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
                report = progress.assess(root, version, build, check_entry=True)
                self.assertFalse(report["reviewCandidate"])
                self.assertEqual(report["lastSessions"], NAMES[2:])
                flags = report["failures"][0]["flags"]
                self.assertIn("receiptInputMissing", flags)
                self.assertNotIn("interruption", flags)
                for path, data in zip(paths, originals):
                    path.write_bytes(data)
            if version in ("v0.6.4", "v0.6.5"):
                path = root/NAMES[1]/"live/alpha-ark/maa/maafw.extra.log"
                sale = version == "v0.6.5"
                stamp = fixture.datetime.fromtimestamp(fixture.START+3600+(23 if sale else 1399),fixture.ZONE)
                stamp = stamp.isoformat(" ",timespec="milliseconds")
                for node, blocked in (("Scene.CloseMatchInfo", False), ("HandSale.Click" if sale else "Shop.RefreshKnown", True)):
                    event = dict(action="Click", name=node, action_id=801, success=True,
                                 detail=dict(point=[1190,458]))
                    path.write_text(f"[{stamp}][INF][Px42][TaskBase::run_action] [result="+
                                    json.dumps(event)+"]\n", encoding="utf8")
                    report = progress.assess(root, version, build, check_entry=True)
                    self.assertEqual(report["reviewCandidate"], not blocked)
                    if blocked:
                        self.assertEqual(report["lastSessions"], NAMES[2:])
                        self.assertIn("inputReceipt" if sale else "inputAfterReady", report["failures"][0]["flags"])
                path.unlink()
            if version == "v0.6.3":
                folder = root/NAMES[1]
                worker = folder/"worker.log"
                original = worker.read_bytes()
                rows = list(map(json.loads, original.splitlines()))
                ready = next(r for r in rows if r.get("round") == 3 and r.get("action") == "ready")
                rows.insert(rows.index(ready)+1, dict(ready, decision="move cycle"))
                for evidence in (b"".join(json.dumps(r).encode()+b"\n" for r in rows),
                                 "已在任务边界停止\n".encode()+original):
                    worker.write_bytes(evidence)
                    failed = progress.assess(root, version, build, check_entry=True)
                    self.assertFalse(failed["reviewCandidate"])
                    self.assertEqual(failed["lastSessions"], NAMES[2:])
                worker.write_bytes(original)
            if version == "v0.6.2":
                folder = root/NAMES[1]
                paths = (folder/"live/alpha-ark/game00/decisions.jsonl",folder/"worker.log")
                original_logs = [p.read_bytes() for p in paths]
                for kind in ("supply observed", "supply draft", "supply handoff"):
                    for mask in (1,2,3):
                        with self.subTest(kind=kind, mask=mask):
                            for i,path in enumerate(paths):
                                rows = [json.loads(line) for line in original_logs[i].splitlines()]
                                if mask & (1<<i):
                                    event = dict(round=3, screen="equipmentSelection", decision=kind,
                                                 result=dict(canClick=False,submitted=False))
                                    if i==0:
                                        event.update(mode="auto",t=rows[1]["t"])
                                    rows.insert(1,event)
                                path.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf8")
                            failed = progress.assess(root,version,build,check_entry=True)
                            self.assertFalse(failed["reviewCandidate"])
                            self.assertIn("supplyChain",failed["failures"][0]["flags"])
                for path,log in zip(paths,original_logs):
                    path.write_bytes(log)
            middle = root/NAMES[1]/"status.json"
            original = json.loads(middle.read_bytes())
            for flag in (dict(stopReason="focus lost"),dict(unverified=True)):
                with self.subTest(flag=flag):
                    middle.write_text(json.dumps(dict(original, **flag)), encoding="utf8")
                    failed = progress.assess(root, version, build, check_entry=True)
                    self.assertEqual(failed["lastSessions"], NAMES[2:])
                    self.assertIn("interruption",failed["failures"][0]["flags"])
            middle.write_text(json.dumps(original), encoding="utf8")
            request_path = root/NAMES[1]/"request.json"
            request = json.loads(request_path.read_bytes())
            for bad in (dict(ownerPid=0),dict(ownerCreatedUtcFileTime=None),dict(ownerCreatedUtcFileTime=True)):
                with self.subTest(bad=bad):
                    request_path.write_text(json.dumps(dict(request,**bad)),encoding="utf8")
                    failed = progress.assess(root,version,build,check_entry=True)
                    self.assertEqual(failed["lastSessions"], NAMES[2:])
                    self.assertIn("unsupportedOpening",failed["failures"][0]["flags"])
            request_path.write_text(json.dumps(request),encoding="utf8")
            # Restoring the original budget in both logs cannot outweigh Maa evidence.
            folder = root/NAMES[1]
            path = folder/"live/alpha-ark/game00/decisions.jsonl"
            rows = [json.loads(line) for line in path.read_bytes().splitlines()]
            rows[3]["readyTiming"] = dict(beforeSec=38, elapsedMs=2000)
            path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
            status = json.loads((folder/"status.json").read_bytes())
            status.update(minReadyMarginSec=18.5)
            (folder/"status.json").write_text(json.dumps(status), encoding="utf8")
            bad = progress.assess(root, version, build, check_entry=True)
            self.assertFalse(bad["reviewCandidate"])
            self.assertEqual(bad["lastSessions"], NAMES[2:])
            self.assertEqual(bad["failures"][0]["rounds"], [1])
            self.assertEqual(bad["failures"][0]["flags"], ["readySequence", "roundChecks"])

    def test_collect_accepts_only_supported_standard_briefings(self):
        # Match Controller.BriefingRequest + StartWorker on the single-file path.
        # Give the extracted path valid PC logs of the *same* standard mode to
        # ensure the mode check alone cannot qualify an impossible PC briefing.
        with TemporaryDirectory() as tmp, patch.object(progress, "ROOT", Path(tmp)), \
                patch.dict(os.environ, LOCALAPPDATA=tmp), patch.object(fixture, "MULTI", "mode_multi_funny"):
            root = Path(tmp)
            pack = "A"*16
            bundle = root/"runs/desktop/assessment059/bundle"
            bundle.mkdir(parents=True)
            exe = root/"dist/ArkAuto-Joint059-Alliance13-win-x64.exe"
            exe.parent.mkdir()
            exe.write_bytes(b"offline package fixture")
            (root/"启动卫戍助手.cmd").write_text(exe.name, encoding="utf8")
            summary = dict(exe=exe.name, version="0.5.9", sha256=sha256(exe.read_bytes()).hexdigest().upper(),
                           zipSha256=pack+"B"*48, passed=True, offline=True, verifiedLive=False, deviceInputs=0)
            smoke = dict(passed=True, engine=True, native=True, exe=f"{pack}/ArkAuto.exe")
            for name, doc in (("summary", summary), ("check", smoke)):
                (bundle/f"{name}.json").write_text(json.dumps(doc), encoding="utf8")
            single = root/"ArkAuto/packs"/pack/"runs/desktop"
            extracted = exe.with_suffix("")/"runs/desktop"
            for folder, device, build in ((single, "adb", pack), (extracted, "pc", "C"*12)):
                populate(folder, device)
                for name in NAMES:
                    req = dict(device=device, token="127.0.0.1:16384" if device=="adb" else "23456:789",
                               mode="joint", start="jointBriefing", style="leithanien", clientVersion="v0.5.9",
                               buildId=build, ownerPid=1234, allowPivot=False, preferReward=False,
                               boardEvidence=True, session=name)
                    (folder/name/"request.json").write_text(json.dumps(req), encoding="utf8")
                    status = folder/name/"status.json"
                    data = json.loads(status.read_bytes())
                    data.update(buildId=build, clientVersion=req["clientVersion"], modeId=fixture.MULTI,
                                supplyPicks=0, supplyHandoffs=0)
                    status.write_text(json.dumps(data), encoding="utf8")
            clean = progress.collect()["locations"]
            self.assertTrue(clean["singleFile"]["reviewCandidate"], clean)
            self.assertEqual(clean["singleFile"]["lastSessions"], NAMES)
            self.assertEqual(clean["extracted"]["current"], 0)
            self.assertEqual([f["flags"] for f in clean["extracted"]["failures"]], [["unsupportedOpening"]]*3)

            middle = single/NAMES[1]/"request.json"
            original = json.loads(middle.read_bytes())
            changes = [dict(style=s) for s in ("unknown", "meter", "limit", "court", "assist", "victoria", "", [])]
            changes += [{key: True} for key in ("squad10", "alliance13", "reverse", "allowPivot", "preferReward")]
            changes += [{key: ""} for key in ("round", "commander", "modeId", "stageId")]
            changes += [dict(reverse=0), dict(squad10="false"), dict(boardEvidence="true"),
                        dict(token="127.0.0.1:16416"), dict(start="attach")]
            for change in changes:
                with self.subTest(change=change):
                    middle.write_text(json.dumps(dict(original, **change)), encoding="utf8")
                    result = progress.collect()["locations"]["singleFile"]
                    self.assertFalse(result["reviewCandidate"])
                    self.assertEqual(result["current"], 1)
                    self.assertEqual(result["lastSessions"], NAMES[2:])
                    self.assertEqual([f["session"] for f in result["failures"]], NAMES[1:2])
                    self.assertIn("unsupportedOpening", result["failures"][0]["flags"])

    def test_local_package_checks_real_opening_separately_from_log_format(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate(root,"pc",with_supply=True)
            # Even complete PC traces cannot come from this build's briefing route.
            result = progress.assess(root,"v0.5.8",BUILD,check_entry=True)
            self.assertEqual(result["current"],0)
            self.assertTrue(all("unsupportedOpening" in r["flags"] for r in result["failures"]))
        with TemporaryDirectory() as tmp, patch.object(fixture,"MULTI","mode_multi_funny"):
            root = Path(tmp)
            populate(root,"adb")
            for name in NAMES:
                req = root/name/"request.json"
                data = json.loads(req.read_bytes())
                data.pop("commander")
                data.update(style="leithanien",token="127.0.0.1:16384")
                req.write_text(json.dumps(data),encoding="utf8")
            def review():
                return progress.assess(root,VERSION,BUILD,check_entry=True)
            clean = review()
            self.assertTrue(clean["reviewCandidate"],clean)
            req = root/NAMES[1]/"request.json"
            req.write_text(json.dumps(dict(json.loads(req.read_bytes()),style="court")),encoding="utf8")
            self.assertEqual(review()["current"],1)

    def test_prep_intervals_exclude_combat_and_ready_wait(self):
        from desktop_joint_audit import _prep_intervals
        t=1800000000
        rows=[dict(t=t+offset,decision=kind) for offset,kind in
              [(0,"match start"),(50,"prep start"),(51,"prep"),(54,"holdings refresh"),
               (56,"prep"),(68,"starting battle"),(68.01,"prep"),(120,"match end")]]
        self.assertEqual(_prep_intervals(rows,t+57),dict(intervals=4,longestMs=3000,
                         startEvent="prep",endEvent="holdings refresh"))
        for bad in (rows[2:], rows[:1], rows[:3]+rows[1:], rows[:4]+rows[2:]):
            self.assertIsNone(_prep_intervals(bad,t+57))
        self.assertIsNone(_prep_intervals(rows,t+55))
        self.assertIsNone(_prep_intervals(rows,None))

    def test_supply_trace_model_and_commander_are_required(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate(root, "pc", with_supply=True)
            middle = root/NAMES[1]
            worker = middle/"worker.log"
            decisions = middle/"live/alpha-ark/game00/decisions.jsonl"
            original_trace, original_rows = worker.read_bytes(), decisions.read_bytes()
            for defect in ("supply draft", "supply handoff", "alphaArk", "config", "self",
                           "temp", "bandId", "action", "legacy"):
                with self.subTest(defect=defect):
                    trace = [json.loads(line) for line in original_trace.splitlines()]
                    rows = [json.loads(line) for line in original_rows.splitlines()]
                    draft = next(r for r in rows if r["decision"] == "supply draft")
                    if defect.startswith("supply "):
                        trace = [r for r in trace if r["decision"] != defect]
                    elif defect == "alphaArk":
                        del draft["alphaArk"]
                    elif defect in ("config", "self"):
                        del draft["state"][defect]
                    elif defect == "temp":
                        del draft["state"]["self"]["temp"]
                    elif defect == "bandId":
                        draft["state"]["self"]["bandId"] = "other"
                    elif defect == "action":
                        draft["action"] = "card0"
                        next(r for r in trace if r["decision"] == "supply draft")["action"] = "card0"
                    else:
                        # Additional three-slot submission has no timing, handoff or action task.
                        # A valid receipt elsewhere in this session must not hide it.
                        legacy = dict(draft, commandId="extra", result={"steps": ["Supply.Select"]},
                                      state={"self": draft["state"]["self"],
                                             "match": {"sp": {"cards": [None]*3}}})
                        rows.insert(rows.index(draft), legacy)
                        trace.insert(next(i for i,r in enumerate(trace) if r["decision"] == "supply draft"),
                                     {k: legacy[k] for k in WORKER_FIELDS if k in legacy})
                    for path, data in ((worker, trace), (decisions, rows)):
                        path.write_text("".join(json.dumps(r)+"\n" for r in data), encoding="utf8")
                    report = progress.assess(root, "v0.5.8", BUILD)
                    self.assertFalse(report["reviewCandidate"])
                    self.assertEqual(report["current"], 1)
                    flag = "workerMismatch" if defect.startswith("supply ") else "supplyChain"
                    self.assertIn(flag, report["failures"][0]["flags"])

    def test_supply_requires_both_native_and_handoff_evidence(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            populate(root,"pc",with_supply=True)
            def assess():
                return progress.assess(root,"v0.5.8",BUILD)
            clean=assess()
            self.assertTrue(clean["reviewCandidate"],clean)
            self.assertEqual(clean["readySummary"]["rounds"],42)
            self.assertEqual(clean["readySummary"]["supplyHandoffs"],3)
            self.assertEqual(clean["readySummary"]["prepMeasuredRounds"],3)
            self.assertEqual(clean["readySummary"]["longestPrepInterval"]["round"],1)
            middle=root/NAMES[1]
            native=middle/"live/alpha-ark/maa/maafw.supply.log"
            original=native.read_bytes()
            native.write_bytes(b"".join(line for line in original.splitlines(keepends=True)
                                        if b"Desktop.SupplyConfirm" not in line))
            broken=assess()
            self.assertFalse(broken["reviewCandidate"])
            self.assertEqual(broken["current"],1)
            self.assertEqual(broken["readySummary"]["rounds"],14)
            self.assertEqual(broken["readySummary"]["supplyHandoffs"],1)
            self.assertIn("supplyChain",broken["failures"][0]["flags"])
            native.write_bytes(original)
            status=middle/"status.json"
            data=json.loads(status.read_bytes())
            status.write_text(json.dumps(dict(data,supplyHandoffs=0)),encoding="utf8")
            self.assertEqual(assess()["current"],1)
            status.write_text(json.dumps(data),encoding="utf8")
            for path in [middle/"live/alpha-ark/game00/decisions.jsonl",middle/"worker.log"]:
                path.write_bytes(b"".join(line for line in path.read_bytes().splitlines(keepends=True)
                                          if b"supply handoff" not in line))
            self.assertEqual(assess()["current"],1)

    def review(self, root):
        # Both production entry points run unchanged, reading only this test's files.
        self.assertEqual(Path(sequence.audit.__file__).resolve().parent, ROOT/"tools")
        self.assertIs(progress.audit_sessions, sequence.audit.audit_sessions)
        result = progress.assess(root, VERSION, BUILD)
        self.assertEqual(result["attempts"], 3)
        return result

    def test_three_games_and_worker_only_manual_roster(self):
        for device in ("pc", "adb"):
            with self.subTest(device=device), TemporaryDirectory() as tmp:
                root = Path(tmp)
                populate(root, device)
                clean = self.review(root)
                self.assertEqual((clean["current"], clean["longest"], clean["verifiedWins"]), (3, 3, 3))
                self.assertEqual(clean["lastSessions"], NAMES)
                self.assertTrue(clean["reviewCandidate"])
                self.assertEqual(clean["failures"] + clean["unreadable"], [])
                with (root/NAMES[1]/"worker.log").open("a", encoding="utf8") as stream:
                    stream.write('{"decision":"operator observed roster"}\n')
                failed = self.review(root)
                self.assertEqual((failed["current"], failed["longest"], failed["verifiedWins"]), (1, 1, 2))
                self.assertEqual(failed["lastSessions"], NAMES[2:])
                self.assertFalse(failed["reviewCandidate"])
                self.assertEqual(failed["unreadable"], [])
                self.assertEqual([f["session"] for f in failed["failures"]], NAMES[1:2])
                self.assertIn("operatorAssisted", failed["failures"][0]["flags"])

    def test_bad_request_breaks_the_longest_sequence(self):
        for device in ("pc", "adb"):
            with self.subTest(device=device), TemporaryDirectory() as tmp:
                root = Path(tmp)
                populate(root, device)
                path = root/NAMES[1]/"request.json"
                valid = json.loads(path.read_bytes())
                for body in (json.dumps(dict(valid, session=["x"])), json.dumps(dict(valid, session=[])), "{"):
                    with self.subTest(request=body):
                        path.write_text(body, encoding="utf8")
                        report = self.review(root)
                        self.assertEqual(report["unreadable"], NAMES[1:2])
                        self.assertEqual(report["failures"], [])
                        self.assertEqual((report["longest"], report["verifiedWins"]), (1, 2))
                        self.assertEqual((report["current"], report["lastSessions"]), (0, []))
                        self.assertIsNone(report["readySummary"])
                        self.assertFalse(report["reviewCandidate"])

    def test_hidden_losses_keep_main_round_wins(self):
        for device in ("pc", "adb"):
            with self.subTest(device=device), TemporaryDirectory() as tmp:
                root = Path(tmp)
                populate(root, device, hidden=True)
                result = self.review(root)
                self.assertEqual(result["failures"] + result["unreadable"], [])
                self.assertEqual(result["current"], 3)
                self.assertTrue(result["reviewCandidate"])
                self.assertEqual((result["verifiedWins"], result["hiddenAttempts"], result["hiddenWins"]),
                                 (3, 3, 1))


if __name__ == "__main__":
    unittest.main()
