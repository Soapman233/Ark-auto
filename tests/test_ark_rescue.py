"""Small adversarial schedules. The tests never call a game engine."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_rescue as r
import ark_rescue_speed as speed
import ark_rescue_window as window
from ark_rescue_trial import plan


def base():
    original = [[.4,0.,.01,2.],[.5,0.,.01,2.]] + [[1.,1.,.5,1.]]*4
    options = [dict(kind="keep",moved=0,board=[0],trials=original)]
    for i in range(1,5):
        trials = deepcopy(original)
        trials[1] = [1.,1.,.03,3.] if i==3 else [.5+.01*i,0.,.01,2.]
        options.append(dict(kind="single",moved=1,board=[i],trials=trials))
    return dict(ways=6,life=42.,options=options)


def models():
    model = dict(weights=[[int(i==0),0.] for i in range(len(r.TERMS))],
                 terms=list(r.TERMS),version=r.VERSION,offline=True,deployed=False,
                 regularization=r.REGULARIZATION,lossCost=r.LOSS_COST)
    w = [[int(i==0),0.,0.] for i in range(len(r.full.NAMES))]
    confirm = dict(weights=w,folds=[w]*5,rules=r.full.RULE,version=r.full.VERSION,
                   features=list(r.full.NAMES),heads=list(r.full.HEADS),saves=4,
                   offline=True,deployed=False)
    return model,confirm


class RescueTests(unittest.TestCase):
    def test_post_search_requires_fresh_full_route_and_protected_reserve(self):
        m,c = models()
        obs = base()
        q = dict(ways=6, life=42., active=[0,1,2,3],boards=[
            [[1,f"10,{i+3}","RIGHT","chess","chess_char_4_22_b",None],
             [2,"9,5","UP","token","token_10003_cgbird_bird",1]] for i in range(5)],
            trials=[[t if j in (0,3) or k==1 else None for k,t in enumerate(v["trials"])]
                    for j,v in enumerate(obs["options"])])
        response = dict(timeout=False,wallUs=2250000,result=q)
        route = window.Route(q["boards"][3],9,1,500,True)
        screen = window.Observation(100000,2500,94000,50,True,True,True,True,True,False,False,False,
                                    dict.fromkeys(window.SCORES,.95))
        def decide(reply=response,plan=route,**change):
            return window.review(m,c,reply,plan,replace(screen,**change))
        self.assertEqual(decide(),"review")
        for fault in (dict(own=False),dict(peers=False),dict(settled=None),dict(same=False),
                      dict(initial_ms=0),dict(hud_ms=215001),
                      dict(hud_ms=58450),dict(initial_ms=60950),dict(elapsed_ms=2249),dict(age_ms=1000),
                      dict(needs_sale=True),dict(pending_sale=None),dict(identity=False),dict(conflict=True)):
            self.assertNotEqual(decide(**fault),"review")
        for k in window.SCORES:
            for value in (.949,None,True,float("nan"),1.1):
                self.assertEqual(decide(scores=dict(screen.scores,**{k:value})),"recheck")
        self.assertEqual(decide(scores={"identity":1.}),"recheck")
        self.assertEqual(decide(dict(response,timeout=True)),"hold")
        self.assertEqual(decide(dict(response,wallUs=3000000)),"hold")
        for patch in (dict(checked=False),dict(drops=0),dict(steps=True),dict(target=q["boards"][0])):
            self.assertEqual(decide(plan=replace(route,**patch)),"recheck")
        q["boards"][3][0][4] = "chess_char_4_22_a"
        self.assertEqual(decide(),"recheck")

    def test_actual_read_schedule_and_no_double_charge(self):
        m,c = models()
        obs = base()
        for direct in (False,True):
            ticks = []
            def read(i,k):
                ticks.append((i,k))
                return obs["options"][i]["trials"][k]
            got = r.select(m,c,6,[1,2,3,4],read,direct=direct)
            self.assertEqual(got,dict(index=3,finalist=3,probe=1,cost=15))
            self.assertEqual(ticks,[(0,i) for i in range(6)]+[(i,1) for i in range(1,5)]
                             +[(3,i) for i in (0,2,3,4,5)])
        obs["options"][3]["trials"][4] = [.5,0.,.1,2.]
        self.assertEqual(plan(m,c,obs,False)["index"],0)

    def test_no_opportunity_and_unchosen_probes(self):
        m,c = models()
        obs = base()
        opts = obs["options"]
        for i in (1,2,4):
            for k in (0,2,3,4,5):
                opts[i]["trials"][k] = None
        self.assertEqual(plan(m,c,obs,False)["index"],3)
        opts[0]["trials"] = [[1.,1.,.5,2.]]*6
        self.assertEqual(plan(m,c,obs,False),dict(index=0,finalist=0,probe=None,cost=6))
        self.assertRaises(ValueError,r.near_win,opts[0]["trials"][:5])

    def test_invalid_trial_or_request_rejected(self):
        m,c = models()
        obs = base()
        for v in (None,[1.,2.,.3,3.],[float("nan"),1.,.5,3.],[1.,True,.5,3.]):
            self.assertRaises(ValueError,r.check,v)
        for candidates in ([2,1],[0,2],[True],[1,2,3,4,5],[1,1]):
            self.assertRaises(ValueError,r.select,m,c,6,candidates,lambda i,k:None)
        for patch in (dict(deployed=True),dict(regularization=0),dict(terms=[]),dict(weights=[])):
            self.assertRaises(ValueError,plan,dict(m,**patch),c,obs,False)

    def test_different_first_pass_and_tie_order(self):
        m,c = models()
        obs = base()
        m["weights"] = [[0.,0.] for _ in r.TERMS]
        self.assertEqual(plan(m,c,obs,False)["finalist"],1)
        self.assertEqual(plan(m,c,obs,True)["finalist"],3)
        obs["options"][1]["trials"][1] = obs["options"][3]["trials"][1]
        self.assertEqual(plan(m,c,obs,True)["finalist"],1)

    def test_runtime_requires_exactly_the_claimed_fights(self):
        m,c = models()
        obs = base()
        req = dict(others=[{"alive":True}]*3)
        result = dict(ways=6,life=42.,active=[0,1,2,3],boards=[v["board"] for v in obs["options"]],
                      trials=[[t if j in (0,3) or k==1 else None for k,t in enumerate(v["trials"])]
                              for j,v in enumerate(obs["options"])])
        response = dict(result=result,timeout=False)
        self.assertEqual(speed.check(response,req,obs,m,c)["index"],3)
        self.assertRaises(ValueError,speed.check,dict(response,timeout=True),req,obs,m,c)
        result["trials"][2][0] = obs["options"][2]["trials"][0]
        self.assertRaises(ValueError,speed.check,response,req,obs,m,c)
        result["trials"][2][0] = None
        result["trials"][3][0] = None
        self.assertRaises(ValueError,speed.check,response,req,obs,m,c)
        self.assertEqual(speed.source().count("ark_rescue_preview::finish("),1)


if __name__=="__main__":
    unittest.main()
