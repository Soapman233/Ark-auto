"""Synthetic timing journal using the separate R15 visual evidence fixture."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_shift_receipt import fixture
from ark_shift_receipt import verify
from ark_shift_budget import budget, review
from desktop_clock import PrepClock


def make_window(motion, observed):
    """Example timings for the synthetic fixture, never a source of real HUD values."""
    return dict(scope=motion["scope"].copy(),initialMs=61000,elapsedMs=200,
                ageMs=motion["events"][0]["startMs"]-observed["beforeMs"],
                hudSec=60,score=.998,confirmed=True,legal=True,own=True,
                unresolvedSale=False,saleRequired=False,recovered=False,issues=[])


def make_ready(motion, observed, *, confirm=False):
    """Synthetic ready records on the same monotonic clock as the last observation."""
    scope = motion["scope"]
    origin = observed["observedMs"]
    def event(name,start,end,**fields):
        return dict(taskId=scope["taskId"],event=name,startMs=origin+start,
                    atMs=origin+end,ok=True,**fields)
    frame = dict(round=15,own=True,score=.99)
    first = dict(**frame,hudSec=observed["hudSec"],canReady=True)
    second = dict(first,hudSec=first["hudSec"]-1)
    events = [event("readyRead",50,100,**first), event("readyRead",250,340,**second),
              event("clickReady",355,425)]
    if confirm:
        events.append(event("confirmReady",620,740,score=.98))
    events.append(event("readyReceipt",900,1000,**frame,signal="Battle.MultiReadyWaiting"))
    return dict(scope=scope.copy(),events=events)


def trace(device="pc", *, field="bossLeft", resume=False, confirm=False):
    args = fixture(device,field=field,resume=resume)
    motion = args[3]
    observed = verify(*args)
    return make_window(motion,observed),motion,observed,make_ready(motion,observed,confirm=confirm)


class ShiftBudget(unittest.TestCase):
    def reject(self, *args, clock=None):
        answer = review(*args,clock=clock)
        self.assertEqual(answer["status"],"rejected")
        self.assertFalse(answer["verifiedLive"] or answer["releaseAllowed"])
        self.assertNotIn("marginMs",answer)

    def test_joint_receipt_both_devices_sides_and_optional_steps(self):
        for device in ("pc","adb"):
            for field in ("bossLeft","bossRight"):
                for resume in (False,True):
                    for confirm in (False,True):
                        args = trace(device,field=field,resume=resume,confirm=confirm)
                        original = deepcopy(args)
                        value = review(*args)
                        self.assertEqual(args,original)
                        self.assertEqual(value["status"],"bounded",value)
                        self.assertIs(value["confirmedPrompt"],confirm)
                        self.assertEqual(value["remainingMs"],59750)
                        self.assertEqual(value["gestureMs"],2500 if resume else 2250)
                        self.assertEqual(value["readbackMs"],350 if resume else 600)
                        self.assertEqual(value["deadlineMs"],60350)
                        self.assertEqual(value["marginMs"],55250)
                        self.assertTrue(value["offline"])
                        self.assertEqual(value["deviceInputs"],0)
                        self.assertFalse(any(value[k] for k in ("reviewCandidate","verifiedLive",
                                                               "samePolicyVerified","releaseAllowed")))

    def test_history_cannot_lower_or_replace_a_learned_reserve(self):
        pc,adb = budget("pc"),budget("adb")
        self.assertEqual((pc["observedMaxMs"],pc["requiredMs"]),(4297,31297))
        self.assertEqual((adb["observedMaxMs"],adb["requiredMs"]),(2128,31000))
        self.assertEqual(pc["clockReserveMs"],30000)
        self.assertEqual(adb["readbackReserveMs"],1000)
        clock = PrepClock()
        clock.observe(dict(decision="prep",command=dict(name="end"),
                           result=dict(layout=dict(actions=[dict(ms=5830)]))))
        self.assertEqual(budget("pc",clock=clock)["requiredMs"],32900)
        args = trace()
        args[0].update(initialMs=32500)
        self.assertEqual(review(*args)["status"],"bounded")
        self.reject(*args,clock=clock)

    def test_exact_entry_deadline_and_elapsed_time_are_strict(self):
        for device in ("pc","adb"):
            args = trace(device)
            window = args[0]
            window["initialMs"] = budget(device)["requiredMs"]+window["elapsedMs"]+window["ageMs"]
            self.reject(*args)
            window["initialMs"] += 1
            result = review(*args)
            self.assertEqual(result["remainingMs"],result["requiredMs"]+1)
            self.assertEqual(result["deadlineMs"],1000+window["initialMs"]-window["elapsedMs"])
            window["ageMs"] -= 1
            self.reject(*args)

    def test_only_the_shortest_deadline_survives_a_later_read(self):
        window,motion,seen,ready = trace()
        seen["hudSec"] = 56
        ready["events"][0]["hudSec"] = ready["events"][1]["hudSec"] = 56
        self.assertEqual(review(window,motion,seen,ready)["deadlineMs"],60000)
        ready["events"][1]["hudSec"] = 55
        self.assertEqual(review(window,motion,seen,ready)["deadlineMs"],59350)
        window["initialMs"] = 50000
        self.assertEqual(review(window,motion,seen,ready)["deadlineMs"],50800)
        for n in (57,50,0,True,55.):
            ready["events"][1]["hudSec"] = n
            self.reject(window,motion,seen,ready)

    def test_hard_stop_or_pending_sale_and_malformed_window(self):
        for key,value in (("own",False),("confirmed",False),("legal",False),("recovered",True),
                          ("unresolvedSale",True),("saleRequired",True),("issues",["duplicate"]),
                          ("issues",["stop"]),("score",True),("score",.949),("hudSec",False),
                          ("initialMs",215001),("elapsedMs",-1),("ageMs",1000)):
            args = trace()
            args[0][key] = value
            with self.subTest(field=key):
                self.reject(*args)
        for i in range(4):
            args = list(trace())
            args[i] = None
            self.reject(*args)

    def test_scope_mismatch_cannot_be_repaired_by_a_close_timestamp(self):
        for field,value in (("session","other"),("game",True),("round",14),("taskId",1),
                            ("stageId","act3autochess_m02"),("commandId","c"*32),
                            ("seat",False),("device","adb"),("deployField","bossRight")):
            args = trace()
            args[3]["scope"][field] = value
            with self.subTest(field=field):
                self.reject(*args)
        for i in range(5):
            args = trace(confirm=True)
            args[3]["events"][i]["taskId"] += 1
            self.reject(*args)

    def test_gesture_requires_the_actual_last_swipe_and_no_extra_inputs(self):
        for name in ("press","release","facing","resumeFacing","sell","recover"):
            args = trace(resume=True)
            journal = args[1]["events"]
            journal.append(dict(journal[-1],event=name,startMs=3800,atMs=3900))
            args[2]["lastGestureMs"] = 3900
            with self.subTest(name=name):
                self.reject(*args)
        for field,value in (("lastGestureMs",3500),("captureMs",3750),("minScore",.94),
                            ("observedMs",3999),("status","submitted"),("uid",True),
                            ("source",[10,6]),("target",[11,5]),("facing","UP")):
            args = trace(resume=True)
            args[2][field] = value
            with self.subTest(field=field):
                self.reject(*args)
        for key,value in (("facingSwipes",True),("resumed",False),("physicalFacing","RIGHT"),
                          ("submitted",False),("uid",8)):
            args = trace(resume=True)
            args[1]["receipt"][key] = value
            self.reject(*args)

    def test_overlapping_reordered_missing_or_unsuccessful_actions(self):
        for side in (1,3):
            args = trace(confirm=True)
            for event in args[side]["events"]:
                event["ok"] = False
                self.reject(*args)
                event["ok"] = True
            events = args[side]["events"]
            events[1]["startMs"] = events[0]["atMs"]-1
            self.reject(*args)
        for i in range(4):
            args = trace()
            del args[3]["events"][i]
            self.reject(*args)

    def test_a_completed_gesture_may_still_leave_too_little_ready_time(self):
        args = trace()
        args[0]["initialMs"] = 32000
        args[2].update(captureMs=6800,observedMs=6801,hudSec=54)
        final = make_ready(args[1],args[2])
        self.reject(*args[:3],final)
        args[2].update(captureMs=6798,observedMs=6799)
        self.assertEqual(review(*args[:3],final)["status"],"bounded")

    def test_terminal_requires_own_numbered_round_and_one_successful_click(self):
        for index,field,value in ((0,"canReady",False),(1,"round",14),(1,"score",.44),
                                  (2,"ok",False),(3,"score",.90),(4,"round",16),
                                  (4,"signal","Battle.Active"),(4,"own",False),(4,"score",.94)):
            args = trace(confirm=True)
            args[3]["events"][index][field] = value
            with self.subTest(index=index,field=field):
                self.reject(*args)
        for name in ("clickReady","confirmReady","resumeFacing","sale","recovery"):
            args = trace(confirm=True)
            events = args[3]["events"]
            events.insert(-1,dict(events[2],event=name,startMs=4900,atMs=4920))
            self.reject(*args)

    def test_late_click_confirmation_and_receipt(self):
        args = trace(confirm=True)
        events = args[3]["events"]
        events[-1].update(startMs=7000,atMs=7100)
        events[3]["atMs"] = events[2]["startMs"]+2001
        self.reject(*args)
        events[3]["atMs"] -= 1
        self.assertEqual(review(*args)["status"],"bounded")
        args = trace()
        events = args[3]["events"]
        events[-1].update(startMs=9800,atMs=events[2]["startMs"]+5500)
        self.reject(*args)
        events[-1]["atMs"] -= 1
        self.assertEqual(review(*args)["status"],"bounded")
        events[2].update(startMs=5400,atMs=5450)
        self.reject(*args)

    def test_hud_agreement_does_not_make_a_stale_first_read_fresh(self):
        args = trace()
        events = args[3]["events"]
        for event in events[1:]:
            event["startMs"] += 24000
            event["atMs"] += 24000
        events[1]["hudSec"] -= 24
        self.reject(*args)

    def test_missing_fields_in_any_link_cannot_grant_live_status(self):
        for i in range(4):
            for key in trace()[i]:
                args = trace()
                del args[i][key]
                with self.subTest(link=i,missing=key):
                    self.reject(*args)


if __name__=="__main__":
    unittest.main()
