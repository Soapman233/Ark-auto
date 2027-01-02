"""Join synthetic identities, boards and clocks. No source of desktop evidence."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_move_policy import model
from test_ark_shift_budget import make_ready, make_window
from test_ark_shift_identity import BUILD, candidate, game
from test_ark_shift_receipt import fixture
import ark_shift_review as joined


def entry(i,cfg,*,device="pc",field="bossLeft",resume=False,summoner=False):
    session = game(i,model=cfg)
    session["actions"] = session["actions"][-1:]
    session["receipts"] = session["receipts"][-1:]
    act = session["actions"][0]
    base,target,before,motion,after = fixture(device,field=field,resume=resume)
    for record in (before,after,motion,motion["receipt"]):
        record["scope"].update({k:act[k] for k in ("session","taskId","commandId")})
    before["layout"]["scope"] = dict(before["scope"],commandId=before["layout"]["commandId"])
    for name,view in (("before",before),("after",after)):
        view["sha256"] = joined.fingerprint([i,name])
        for cell in view["cells"].values():
            cell["frameSha"] = view["sha256"]
    if not summoner:
        # Move an ordinary operator, not the token owner of the visual-only example.
        card = "chess_char_3_16_a"
        for b,f in ((base,before),(target,after)):
            b.pop(1)
            b[0][4] = card
            f["ledger"]["hand"][1] = None
            f["ledger"]["board"].pop(1)
            f["ledger"]["board"][0]["id"] = card
            f["cells"].pop("10,6")
            f["cells"][b[0][1]]["candidateIds"] = [card]
        motion["receipt"]["id"] = card
    scope = before["scope"]
    seen = joined.visual.verify(base,target,before,motion,after)
    window = make_window(motion,seen)
    ready = make_ready(motion,seen,confirm=bool(i%2))
    trace = dict(base=base,target=target,before=before,after=after,motion=motion,
                 window=window,ready=ready,links=[],
                 readyFrames=[joined.fingerprint([i,"ready",j]) for j in range(3)])
    for link in (act,session["receipts"][0]):
        link["commandSha256"] = joined.fingerprint(joined.command(scope,base,target,before,[],window))
    session["receipts"][0]["proofSha256"] = joined.proof_digest(act["commandSha256"],trace)
    return session,trace


def bundle(**kw):
    net = model()
    cfg = dict(candidate(),policySha256=joined.rule_digest(),weightsSha256=joined.fingerprint(net))
    sessions,traces = zip(*(entry(i,cfg,**kw) for i in (1,2,3)))
    return dict(candidate=cfg,model=net,sessions=list(sessions),traces=list(traces),build=BUILD)


class CombinedReview(unittest.TestCase):
    def test_three_consistent_examples_can_never_count_as_three_live_games(self):
        for device in ("pc","adb"):
            for field in ("bossLeft","bossRight"):
                for resumed in (True,False):
                    data = bundle(device=device,field=field,resume=resumed)
                    copy = deepcopy(data)
                    report = joined.review(**data)
                    self.assertEqual(report["status"],"consistent")
                    self.assertEqual(len(report["checks"]),3)
                    self.assertTrue(all(v["readyMarginMs"]>0 for v in report["checks"]))
                    self.assertTrue(report["offline"] and report["synthetic"])
                    for k in ("reviewCandidate","verifiedLive","releaseAllowed","samePolicyVerified"):
                        self.assertIs(report[k],False)
                    self.assertEqual(data,copy)

    def test_timing_and_visual_reports_do_not_overrule_protected_summons(self):
        data = bundle(summoner=True)
        self.assertEqual(joined.review(**data)["status"],"rejected")

    def test_same_task_number_does_not_let_a_different_session_supply_events(self):
        for k in ("ready","motion","window","first","post"):
            data = bundle()
            first,other = data["traces"][:2]
            if k=="ready":
                first["ready"]["events"] = other["ready"]["events"]
            elif k=="motion":
                first["motion"]["events"][1]["startMs"] -= 40
            elif k=="window":
                first["window"]["elapsedMs"] += 10
            elif k=="first":
                first["before"]["roundScore"] = .951
            else:
                first["after"]["roundScore"] = .951
            self.assertEqual(joined.review(**data)["status"],"rejected")

    def test_repeated_ready_captures_are_rejected_even_when_receipt_matches(self):
        for bad in ("duplicate","missing","zero","stale","drift"):
            data = bundle()
            trace = data["traces"][0]
            receipt = data["sessions"][0]["receipts"][0]
            if bad=="duplicate":
                trace["readyFrames"][1] = trace["readyFrames"][0]
            elif bad=="missing":
                trace["readyFrames"].pop()
            elif bad=="zero":
                trace["readyFrames"][2] = "0"*64
            elif bad=="drift":
                trace["ready"]["events"][0]["hudSec"] = 55
                trace["ready"]["events"][1]["hudSec"] = 53
            else:
                trace["after"]["observedMs"] += 700
                for event in trace["ready"]["events"]:
                    event["startMs"] += 700
                    event["atMs"] += 700
            receipt["proofSha256"] = joined.proof_digest(receipt["commandSha256"],trace)
            with self.subTest(bad=bad):
                self.assertEqual(joined.review(**data)["status"],"rejected")

    def test_earlier_success_cannot_hide_a_later_error(self):
        original = bundle()
        for key in ("weights","activeLink","layout","collision","ready","landing","reused","conflict","timing","sale","mixed"):
            data = deepcopy(original)
            r = data["traces"][-1]
            if key=="weights":
                data["model"]["full"]["coef"][0][0] += .00001
            elif key=="activeLink":
                r["links"] = [[1,3]]
            elif key=="layout":
                r["before"]["layout"]["scope"]["session"] = data["sessions"][0]["session"]
            elif key=="collision":
                data["traces"][-1] = data["traces"][0]
            elif key=="ready":
                r["ready"]["events"].pop()
            elif key=="landing":
                r["after"]["cells"]["11,6"]["dir"] = "DOWN"
            elif key=="reused":
                r["after"]["sha256"] = data["traces"][0]["after"]["sha256"]
                for cell in r["after"]["cells"].values():
                    cell["frameSha"] = r["after"]["sha256"]
            elif key=="conflict":
                r["window"]["issues"] = ["dirty hand"]
            elif key=="timing":
                r["window"].update(initialMs=30000)
            elif key=="sale":
                r["window"]["unresolvedSale"] = True
            else:
                data["traces"][-1] = bundle(device="adb")["traces"][-1]
                data["sessions"][-1] = bundle(device="adb")["sessions"][-1]
            with self.subTest(key=key):
                result = joined.review(**data)
                self.assertEqual((result["status"],result["checks"]),("rejected",[]))


if __name__=="__main__":
    unittest.main()
