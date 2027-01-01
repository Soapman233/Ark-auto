"""No device. Synthetic router positives and the real interrupted R7 as a negative."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
sys.path.insert(1, str(ROOT/"tests"))
from desktop_shop_audit import recovery_errors, _native, _failed
from desktop_joint_audit import audit_session
from test_desktop_joint_audit import Session, START, MULTI

ZONE = timezone(timedelta(hours=8))
T = 1_797_930_000
MODE = "mode_multi_funny"


def fixture(*, short=False, paid=False, pre=False):
    board = dict(modeId=MODE,bandId="band_amiya",round=7,stageId="act3autochess_m01",
                 canReady=True,deployed=8,cap=8,funds=2,lp=25)
    selected = dict(fundsBefore=2,id="chess_char_4_01_a",kind="chess",
                    price=2 if paid else 0,round=7,screenSlot=4,shopLevel=3,slot=3)
    command = dict(name="buy" if paid else "reward",slot=3)
    result = dict(reason="shop_confirmation",command=command,selected=selected,
                  inputReplayed=False,confirmationSent=False,slotMap=dict(policy=command["slot"],engine=3,screen=4),
                  verifiedBoard=board,fullWindow=dict(baseSec=30,scanSec=30,readySec=12,reserveSec=42),
                  continuation="ready" if short else "rescan")
    if pre:
        result = dict(reason="shop_preflight",command=command,inputReplayed=False,dirtyAreas=["hand"])
    rows = [dict(decision="match start",t=T-32,action=dict(mode=MODE,band="band_amiya")),
            dict(decision="prep start",t=T-5,round=7),
            dict(decision="prep recovery",round=7,t=T+7,screen="preparation",result=result)]
    if not pre:
        rows[-1]["timeLeftSec"]=32 if short else 48
    events = [(0,"Prep.Dispatch" if paid else "Reward.Encode"),(1,"Shop.Buy"),(1,"Scene.ShopChoice")]
    if pre:
        events.append((4,"Observe.UnexpectedScreen"))
    else:
        events.extend([(2,"Shop.BuySlot"),(4,"Shop.ConfirmationUnavailable")])
    events.append((4,"Prep.Buy" if paid else "Reward.Submit"))
    if short:
        result.update(confirmedBoard=deepcopy(board),ready=dict(submitted=True,startedRound=7,readyProof=dict(
            signal="Battle.MultiReadyWaiting",round=7,clicks=1,confirmedPrompt=False)))
        rows.insert(-1,dict(decision="starting battle",round=7,t=T+6.9))
        events.append((6,"Battle.ClickReady"))
    else:
        events.extend(enumerate(("Live.Step","Live.Snapshot","Prep.Entry","Prep.Read","Prep.State",
                                 "Holdings.Start","Holdings.Board","Holdings.Hand","Holdings.Items","Holdings.Done"),8))
        rows.append(dict(decision="holdings refresh",round=7,t=T+18,
                         result=dict(boardSource="screen",reads=dict(hand=1,board=1,temp=1),scanMs=5200,
                                     shopReconciled=not pre)))
    return rows,events


def log(event, idx, origin=T):
    offset,name = event
    at = datetime.fromtimestamp(origin+offset,ZONE).isoformat(" ",timespec="milliseconds")
    action = "DoNothing" if name in ("Shop.Buy","Scene.ShopChoice","Live.Step","Prep.Dispatch",
                                     "Holdings.Start","Holdings.Done") else "Custom"
    if name in ("Shop.BuySlot","Shop.BuyPopup","Battle.ClickReady"):
        action="Click"
    if name in ("Shop.ConfirmationUnavailable","Observe.UnexpectedScreen","Desktop.ShopBlocked","Desktop.OperatorFull",
                "Desktop.BuyWindowClosed","Desktop.OperatorNameUnverified"):
        action="StopTask"
    info = dict(name=name,action=action,action_id=idx+1,success=name not in ("Reward.Submit","Prep.Buy"))
    if name=="Shop.BuySlot":
        info.update(detail=dict(point=[1013,617]),box=[1013,617,1,1])
    return f"[{at}][INF][Px42][TaskBase::run_action] [result="+json.dumps(info,separators=(",",":"))+"]\n"


class ShopAuditTests(unittest.TestCase):
    def check_run(self,rows,events,*,pid=42,strict=True):
        with TemporaryDirectory() as root:
            lines = [log(e,i) for i,e in enumerate(events)]
            with gzip.open(Path(root)/"maafw.bak.1.log.gz","wt",encoding="utf8") as stream:
                stream.writelines(lines[:3])
            (Path(root)/"maafw.log").write_text("".join(lines[3:]),encoding="utf8")
            return recovery_errors(rows,Path(root),pid,ZONE,"adb",strict=strict)

    def test_free_paid_preflight_and_emergency(self):
        for options in ({},{"short":True},{"paid":True},{"paid":True,"short":True},{"paid":True,"pre":True}):
            with self.subTest(options=options):
                self.assertFalse(self.check_run(*fixture(**options)))

    def test_revoked_popup_cannot_replace_an_unobserved_timeout(self):
        for paid in (False,True):
            rows,events=fixture(paid=paid)
            rows[2]["result"]["shopBlocked"]=True
            self.assertIn("shopRecoveryNative",self.check_run(rows,events))
            events[4]=(4,"Desktop.ShopBlocked")
            self.assertFalse(self.check_run(rows,events))
            for flag in (1,False,None):
                rows[2]["result"]["shopBlocked"]=flag
                self.assertIn("shopRecoveryNative",self.check_run(rows,events))
            del rows[2]["result"]["shopBlocked"]
            self.assertIn("shopRecoveryNative",self.check_run(rows,events))

    def test_window_expiry_cannot_hide_a_selection(self):
        rows,events=fixture(paid=True,pre=True)
        rows[2]["result"]["buyWindowClosed"]=True
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        events[3]=(4,"Desktop.BuyWindowClosed")
        self.assertFalse(self.check_run(rows,events))
        rows[2]["result"]["operatorFull"]=True
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        del rows[2]["result"]["operatorFull"]
        events.insert(3,(2,"Shop.BuySlot"))
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))

    def test_name_veto_requires_its_exact_trace(self):
        rows,events=fixture(paid=True,pre=True)
        rows[2]["result"]["operatorNameUnverified"]=True
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        events[3]=(4,"Desktop.OperatorNameUnverified")
        self.assertFalse(self.check_run(rows,events))
        for other in ("operatorFull","buyWindowClosed"):
            rows[2]["result"][other]=True
            self.assertIn("shopRecoveryNative",self.check_run(rows,events))
            del rows[2]["result"][other]
        events.insert(3,(2,"Shop.BuySlot"))
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))

    def test_full_notice_requires_its_own_passive_stop(self):
        rows,events=fixture(paid=True,pre=True)
        rows[2]["result"]["operatorFull"]=True
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        events[3]=(4,"Desktop.OperatorFull")
        self.assertFalse(self.check_run(rows,events))
        for value in (False,1,None):
            rows[2]["result"]["operatorFull"]=value
            self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        del rows[2]["result"]["operatorFull"]
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        # The public test has no ArkHarness calibration. Supply the single
        # fixture slot so both the mapping and the actual trace are checked.
        slot = dict(engineIndex=3,screenIndex=4,kind="chess",center=[1013,617])
        with patch("desktop_shop_audit._slots",return_value={"layouts":{"3":[slot]}}):
            for paid in (False,True):
                rows,events=fixture(paid=paid)
                self.assertFalse(self.check_run(rows,events))
                rows[2]["result"]["operatorFull"]=True
                self.assertEqual(self.check_run(rows,events),{"shopRecoveryNative"})

    def test_legacy_skips_new_fields_and_unknown_new_reason_rejected(self):
        rows,events=fixture()
        rows[2]["result"]=dict(reason="unknown",inputReplayed=False)
        self.assertEqual(self.check_run(rows,events),{"recoveryReason"})
        self.assertFalse(self.check_run(rows,events,strict=False))
        rows,events=fixture()
        rows.append(dict(rows[2],t=T+25))
        self.assertIn("recoveryReason",self.check_run(rows,events))

    def test_requires_no_replay_and_exact_original_trace(self):
        for injected in ("Shop.BuySlot","Shop.BuyPopup","Scene.ReopenPurchase",
                         "__ScenePrivate.Shop.OpenSlot","Shop.Submitted","Scene.ConfirmPurchase"):
            rows,events=fixture()
            events.insert(4,(3,injected))
            self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        rows,events=fixture(paid=True,pre=True)
        events.insert(3,(3,"Shop.BuySlot"))
        self.assertIn("shopRecoveryNative",self.check_run(rows,events))
        self.assertIn("shopRecoveryNative",self.check_run(*fixture(),pid=43))

    def test_wrong_mapping_round_slot_or_budget(self):
        for alter in (lambda r:r["slotMap"].update(policy=True), lambda r:r["slotMap"].update(engine=2),
                      lambda r:r["selected"].update(screenSlot=3),lambda r:r["selected"].update(round=8),
                      lambda r:r["selected"].update(price=2),lambda r:r.update(confirmationSent=True),
                      lambda r:r["verifiedBoard"].update(funds=1),lambda r:r["fullWindow"].update(scanSec=28),
                      lambda r:r["fullWindow"].update(readySec=26),lambda r:r.update(ready={})):
            rows,events=fixture()
            alter(rows[2]["result"])
            self.assertIn("shopRecovery",self.check_run(rows,events))

    def test_r7_alpha_reward_index_is_not_a_compact_visible_ordinal(self):
        sys.path.insert(0, str(APP/".runtime/ark-full/ArkHarness"))
        try:
            from harness.adapters.alpha import AlphaBackend
        finally:
            sys.path.pop(0)
        choices = [(index,dict(id=key)) for index,key in
                   ((1,"a"),(2,"b"),(3,"chess_char_4_01_a"))]
        backend = object.__new__(AlphaBackend)
        view = {"self":{"shop":{}}}
        phase, _, slots = backend.reward_view(view,choices)
        self.assertEqual(phase,"reward")
        self.assertEqual(slots,{1:1,2:2,3:3})
        offers = view["self"]["shop"]["rewardOffer"]["slots"]
        self.assertEqual(len(offers),6)
        for short in (False,True):
            rows,events=fixture(short=short)
            result=next(r["result"] for r in rows if r["decision"]=="prep recovery")
            self.assertEqual(offers[3]["id"],result["selected"]["id"])
            self.assertEqual(result["slotMap"],dict(policy=3,engine=3,screen=4))
            self.assertFalse(self.check_run(rows,events))
            result["command"]["slot"]=result["slotMap"]["policy"]=2
            self.assertIn("shopRecovery",self.check_run(rows,events))

    def test_amount_and_full_scan_before_another_decision(self):
        for change in (lambda r:r.update(round=8),lambda r:r["result"].update(applied=False),
                       lambda r:r["result"].pop("shopReconciled"),
                       lambda r:r["result"]["reads"].pop("temp"),lambda r:r["result"].update(rackSlots=[1]),
                       lambda r:r.update(decision="prep")):
            rows,events=fixture()
            change(rows[-1])
            self.assertIn("shopRecoveryScan",self.check_run(rows,events))
        for missing in ("Live.Snapshot","Prep.Read","Holdings.Hand","Holdings.Items","Holdings.Done"):
            rows,events=fixture()
            self.assertIn("shopRecoveryScan",self.check_run(rows,[e for e in events if e[1]!=missing]))

    def test_short_branch_needs_double_board_time_and_same_round(self):
        for change in (lambda r:r.update(timeLeftSec=5),lambda r:r.update(timeLeftSec=42.01),
                       lambda r:r["result"]["confirmedBoard"].update(lp=20),
                       lambda r:r["result"]["verifiedBoard"].update(deployed=6),
                       lambda r:r["result"]["ready"].update(startedRound=8),
                       lambda r:r["result"]["ready"]["readyProof"].update(clicks=2)):
            rows,events=fixture(short=True)
            change(rows[-1])
            self.assertIn("shopRecovery",self.check_run(rows,events))

    def test_learned_scan_cost_is_verified(self):
        rows,events=fixture()
        rows[1]["result"]=dict(boardSource="screen",prepMs=35000,scanMs=30000,reads=dict(hand=1,board=1,temp=1))
        self.assertIn("shopRecovery",self.check_run(rows,events))
        rows[2]["result"]["fullWindow"].update(scanSec=35,reserveSec=47)
        self.assertFalse(self.check_run(rows,events))

    def test_unresolved_rank_is_not_a_completed_scan(self):
        rows,events=fixture()
        scan=rows[-1]["result"]
        scan.update(applied=False)
        scan.pop("shopReconciled")
        scan.pop("boardSource")
        rows.insert(-1,dict(decision="calibration",round=7,t=T+17.5,
                            result=dict(applied=False,unresolvedBoard=[dict(row=12,col=5)])))
        self.assertIn("shopRecoveryScan",self.check_run(rows,events))
        fallback=fixture(short=True)[0][-1]
        fallback["result"]=dict(reason="rank_unverified",inputReplayed=False,
            verifiedBoard=fallback["result"]["verifiedBoard"],ready=fallback["result"]["ready"],
            continuation="ready",deployed=8)
        fallback["t"]=T+25
        rows.append(fallback)
        self.assertFalse(self.check_run(rows,events))
        fallback["result"]["verifiedBoard"]["deployed"]=7
        self.assertIn("shopRecoveryScan",self.check_run(rows,events))

    def test_scan_clock_cannot_claim_a_different_field(self):
        rows,events=fixture()
        rows[-1]=dict(round=7,t=T+18,decision="prep",decisionSource="scan-clock",start=False,
                      command=dict(name="ready"),deployed=8,deployCap=8,funds=2,stageId="act3autochess_m01")
        self.assertFalse(self.check_run(rows,events[:11]))
        rows[-1]["stageId"]="other"
        self.assertIn("shopRecoveryScan",self.check_run(rows,events[:11]))

    def test_archived_r7_reopened_a_second_time(self):
        base=ROOT/"runs/desktop/joint034-live-01-c"
        status=json.loads((base/"status.json").read_bytes())
        events=_native(base/"live/alpha-ark/maa",status["pid"],ZONE)
        last=max(i for i,(_,v) in enumerate(events) if v["name"]=="Reward.Encode")
        observed=[v for _,v in events[last:]]
        self.assertIn("__ScenePrivate.Shop.OpenSlot",[v["name"] for v in observed])
        self.assertFalse(_failed(observed,fixture()[0][2],"adb"))

    def test_complete_session_requires_action_and_native_agreement(self):
        # Synthetic full-session fixtures only. Do not export them as games.
        for short in (True,False):
            with TemporaryDirectory() as folder, self.subTest(short=short):
                session=Session(folder,device="adb",scan=False)
                session.status.update(recoveries=1,candidateChanges=0)
                session.req["clientVersion"]=session.status["clientVersion"]="0.4.5"
                rows,events=fixture(short=short)
                row=next(r for r in rows if r["decision"]=="prep recovery")
                result=row["result"]
                row.update(round=2,mode="auto",t=START+(198.01 if short else 157))
                result["selected"]["round"]=2
                result["verifiedBoard"].update(round=2,modeId=MULTI,stageId="map",bandId="band_bonus")
                if short:
                    result.update(confirmedBoard=deepcopy(result["verifiedBoard"]),ready=session.rows[6]["result"])
                    session.rows[6]=row
                    session.status["actions"]-=1
                    session.status["earlyReady"]-=1
                else:
                    session.rows[5:5]=[row,dict(rows[-1],round=2,mode="auto",t=START+168)]
                # Session.run writes the ordinary native and worker log fixtures.
                self.assertIn("shopRecoveryNative",session.run()["flags"])
                def extra_log(source):
                    with gzip.open(session.base/"maa/maafw.bak.1.log.gz","wt",encoding="utf8") as stream:
                        for i,event in enumerate(source):
                            if event[1]!="Battle.ClickReady":
                                stream.write(log(event,i+90,START+(191 if short else 150)))
                extra_log(events)
                report=audit_session(session.path)
                self.assertTrue(report["accepted"],(report["flags"],report["rounds"][1]["flags"]))
                events.insert(4,(3,"__ScenePrivate.Shop.OpenSlot"))
                extra_log(events)
                report=audit_session(session.path)
                self.assertFalse(report["accepted"])
                self.assertIn("shopRecoveryNative",report["flags"])


if __name__=="__main__":
    unittest.main()
