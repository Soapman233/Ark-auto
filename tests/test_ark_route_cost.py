"""Synthetic board and reserve checks. No archived records or harness required."""
from collections import namedtuple
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_route_cost as route
from ark_route_experiment import token_tiles
from ark_route_projection import requests


Step = namedtuple("Step","uid source target hand_slot direction")
WOLF = "token_10028_vigil_wolf"
OWNER = "chess_char_3_14_a"
TILES = {(10,5),(10,6),(10,7),(11,5),(11,6),(12,5)}
ORIGIN = [[1,"10,5","RIGHT","chess",OWNER,None],
          [2,"10,6","RIGHT","token",WOLF,1],
          [3,"11,5","UP","chess","chess_char_5_06_b",None]]
GOAL = [[1,"10,6","RIGHT","chess",OWNER,None],
        [50,"10,7","RIGHT","token",WOLF,1],ORIGIN[2]]
PATH = [Step(2,(10,6),None,9,None),Step(1,(10,5),(10,6),None,"RIGHT")]


class RouteCost(unittest.TestCase):
    def test_withdraw_then_move_then_deploy(self):
        origin = deepcopy(ORIGIN)
        c = route.estimate(origin,GOAL,[None]*10,PATH,TILES)
        self.assertEqual((c.steps,c.withdrawals,c.drops,c.kept),(2,1,1,0))
        self.assertEqual(c.milliseconds,36200)
        self.assertEqual(origin,ORIGIN)

    def test_identity_moves_without_change_in_owner(self):
        goal = deepcopy(GOAL)
        for n in (2,50,100):
            goal[1][0] = n
            self.assertEqual(route.estimate(ORIGIN,goal,[None]*10,PATH,TILES).drops,1)
        for i,v in ((5,3),(5,True),(4,"unknown"),(1,"10,6"),(2,None)):
            bad = deepcopy(GOAL)
            bad[1][i] = v
            with self.assertRaises(ValueError):
                route.estimate(ORIGIN,bad,[None]*10,PATH,TILES)

    def test_unused_whole_stack_retains_slot(self):
        original = [ORIGIN[0],ORIGIN[2]]
        hand = [None]*9+[dict(u=6,k="token",o=1,id=WOLF,n=1)]
        c = route.estimate(original,original,hand,[],TILES)
        self.assertEqual((c.kept,c.steps,c.drops,c.milliseconds),(1,0,0,26000))
        c = route.estimate(original,ORIGIN,hand,[],TILES)
        self.assertEqual((c.kept,c.steps,c.drops),(0,0,1))
        for field,bad in (("o",True),("n",2),("u",1),("n",0),("o",3)):
            with self.assertRaises(ValueError):
                route.estimate(original,ORIGIN,hand[:-1]+[dict(hand[-1],**{field:bad})],[],TILES)

    def test_never_silently_drop_a_deployed_summon(self):
        with self.assertRaises(ValueError):
            route.estimate(ORIGIN,[GOAL[0],GOAL[2]],[None]*10,PATH,TILES)

    def test_invalid_or_truncated_steps(self):
        for bad in (PATH[:-1], PATH[1:], PATH[::-1], PATH+PATH, [],
                    [PATH[0]._replace(hand_slot=8),PATH[1]],
                    [PATH[0]._replace(hand_slot=True),PATH[1]],
                    [PATH[0],PATH[1]._replace(source=(10.,5))],
                    [PATH[0],PATH[1]._replace(direction="LEFT")],
                    [PATH[0],PATH[1]._replace(uid=True)],
                    [PATH[0],PATH[1]._replace(target=(11,5))],
                    [PATH[0],Step(1,(10,5),None,8,None)]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                route.estimate(ORIGIN,GOAL,[None]*10,bad,TILES)
        with self.assertRaises(ValueError):
            route.estimate(ORIGIN,GOAL,[None]*10,PATH,TILES-{(10,7)})
        with self.assertRaises(ValueError):
            route.estimate(ORIGIN,GOAL,[dict(u=i+4,k="chess") for i in range(10)],PATH,TILES)

    def test_merge_and_split_preserves_three_units(self):
        bird = "token_10003_cgbird_bird"
        original = [[1,"10,5","RIGHT","chess","chess_char_4_22_a",None],
                    [4,"10,6","LEFT","token",bird,1],[5,"10,7","UP","token",bird,1]]
        hand = [None]*10
        hand[4] = dict(k="token",u=9,o=1,n=1,id=bird)
        path = [Step(4,(10,6),None,4,None),Step(5,(10,7),None,4,None)]
        goal = [*original,[10,"11,5","LEFT","token",bird,1]]
        c = route.estimate(original,goal,hand,path,TILES)
        self.assertEqual((c.steps,c.drops,c.withdrawals),(2,3,2))
        with self.assertRaises(ValueError):
            route.estimate(original,goal,hand,[path[0]._replace(hand_slot=9),path[1]],TILES)

    def test_remove_stale_edges_before_projection_only(self):
        pairs = [[1,3],[2,1],[3,15],[91,92],[3,1]]
        self.assertEqual(route.active_links(ORIGIN,pairs),[[1,3],[3,1]])
        self.assertEqual(len(pairs),5)
        for bad in (None,False,[],[1],[1,True],[1,1],[1,0],[1,3,2]):
            with self.assertRaises(ValueError):
                route.active_links(ORIGIN,[bad])

    def test_no_oracle_fields_or_cross_case_mutations(self):
        owner = dict(k="chess",u=1,id=OWNER,d="RIGHT",it=[dict(k="item",u=9)])
        partner = dict(k="chess",u=3,id=ORIGIN[2][4],d="UP")
        token = dict(k="token",u=2,id=WOLF,n=1,d="RIGHT",o=1)
        reserve = dict(k="chess",u=5,id=OWNER)
        st = dict(board=[["10,5",owner],["10,6",token],["11,5",partner]],
                  round=15,hidden=True,band="band_bonus",hand=[reserve]+[None]*9,temp=[None]*5,
                  econLinks=[[1,3],[2,1],[3,5],[6,9]],uidSeq=100,picks=list(range(16)),
                  seed=11,rng=[1],pool={},diyStock={},stats={},counters={"command:ally":4,"seen":2})
        initial = deepcopy(st)
        variants = dict(requests(dict(st=st,us=dict(steps=2))))
        self.assertEqual(st,initial)
        self.assertEqual(variants["held"]["st"]["econLinks"],[[1,3],[3,5]])
        self.assertEqual(variants["field"]["st"]["econLinks"],[[1,3]])
        self.assertEqual(variants["none"]["st"]["econLinks"],[])
        self.assertEqual(variants["raw"]["st"]["econLinks"],st["econLinks"])
        for entry in variants.values():
            safe = entry["st"]
            self.assertFalse(set(safe).intersection({"rng","seed","stats","pool","diyStock"}))
            self.assertEqual(safe["uidSeq"],9)
            self.assertEqual(safe["picks"],[None]*15+[15])
            self.assertEqual(safe["counters"],{"seen":2})
            self.assertFalse(entry["summons"] or entry["search"] or entry["trial"])

    def test_convert_owner_grid_from_each_facing(self):
        tables = dict(chess={OWNER:dict(ownerGrid=[[0,1]])},
                      tokens={WOLF:dict(place="melee",ownerRange=True,ownerRangeOutside=False)})
        for d,key in (("UP","11,5"),("DOWN","9,5"),("LEFT","10,4"),("RIGHT","10,6")):
            goal = deepcopy(ORIGIN[:2])
            goal[0][2],goal[1][1] = d,key
            token_tiles(goal,{key:"melee"},tables)
            with self.assertRaises(ValueError):
                token_tiles(goal,{key:"ranged"},tables)
            goal[1][1] = "12,5"
            with self.assertRaises(ValueError):
                token_tiles(goal,{"12,5":"melee"},tables)


if __name__=="__main__":
    unittest.main()
