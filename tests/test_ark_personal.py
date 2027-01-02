"""One masked seat and synthetic layouts. No harness, archived games or worker."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_personal as personal


OWNER = "chess_char_4_22_a"
BIRD = "token_10003_cgbird_bird"


def board():
    # Two copies of the same operator cannot share their summons.
    return [[1, "10,5", "RIGHT", "chess", OWNER, None],
            [2, "11,5", "UP", "chess", OWNER, None],
            [3, "10,6", "RIGHT", "token", BIRD, 1],
            [4, "10,7", "LEFT", "token", BIRD, 1]]


def move(src, cell="11,6"):
    target = deepcopy(src)
    target[1][1] = cell
    return target


def query():
    field = []
    for uid, pos, facing, kind, name, owner in board():
        piece = dict(u=uid, d=facing, k=kind, id=name)
        if owner is not None:
            piece["o"] = owner
        field.append([pos, piece])
    field[0][1]["it"] = [dict(u=41, k="item", id="gear")]
    st = dict(board=field, hand=[dict(u=6, k="chess", id=OWNER)]+[None]*9,
              temp=[None]*4+[dict(u=8, k="item", id="gear")], round=15,
              band="band_bonus", boss=True, hidden=True, pair=True,
              econLinks=[[1,2],[3,1],[1,6],[2,8],[17,18],[2,1]],
              seed=123, rng=[123], pool={}, stats={"private":1}, diyStock={},
              uidSeq=999, counters={"command:ally":77,"seen":2},
              picks=list(range(16))+["later"])
    return dict(st=st, us=dict(steps=3, refreshes=1, buys=1, sells=0))


def reply(*boards):
    return dict(boards=list(boards), links=[[1,2]], check=dict(bonds=[],cap=0))


def expected(*boards):
    return dict(options=[dict(kind="single" if i else "keep",board=b) for i,b in enumerate(boards)])


class MaskedSeat(unittest.TestCase):
    def test_team_buff_is_a_boolean_only(self):
        q = query()
        q["st"]["effects"] = [dict(data=dict(team=True))]
        self.assertEqual(personal.prepare(q)["st"]["effects"], q["st"]["effects"])
        q["st"]["effects"][0]["data"]["team"] = 1
        with self.assertRaises(ValueError):
            personal.prepare(q)

    def test_visible_ids_links_and_current_preview_only(self):
        q = query()
        old = deepcopy(q)
        req = personal.prepare(q)
        self.assertEqual(q, old)
        self.assertEqual(set(req), {"st","us","trial","search","summons"})
        self.assertIs(req["summons"], True)
        self.assertIs(req["trial"], False)
        self.assertIs(req["search"], False)
        self.assertEqual(req["us"], q["us"])
        st = req["st"]
        self.assertFalse(set(st) & {"seed","rng","pool","stats","diyStock"})
        self.assertEqual(st["counters"], {"seen":2})
        self.assertEqual(st["picks"], [None]*15+[15])
        self.assertEqual(st["uidSeq"], 41)
        self.assertEqual(st["econLinks"], [[1,2],[2,1]])
        self.assertEqual(st["board"], old["st"]["board"])
        # Neither the seed nor a hidden historical ID can alter the request.
        q["st"].update(seed=777, rng=[5], uidSeq=2000, picks=[99]*15+[15])
        q["st"]["counters"]["command:ally"] = 91
        self.assertEqual(personal.prepare(q), req)

    def test_reject_unmasked_metadata_in_allowed_containers(self):
        for key in ("team","teammate","result","tm","trials","pairs","outcome","lifeEnd",
                    "hcl","labels","options","seed","pool","stats","rng","diyStock","command:ally"):
            q = query()
            q["st"]["hand"][0][key] = 1
            with self.subTest(nested=key), self.assertRaises(ValueError):
                personal.prepare(q)
        for key in ("team","teammate","result"):
            q = query()
            q["st"]["counters"][key] = 1
            with self.subTest(counter=key), self.assertRaises(ValueError):
                personal.prepare(q)

    def test_invalid_economy_or_unavailable_preview(self):
        for name, value in (("steps",True),("sells",-1),("buys",1.0),("refreshes","2"),("unknown",0)):
            q = query()
            q["us"][name] = value
            with self.subTest(counter=name), self.assertRaises(ValueError):
                personal.prepare(q)
        for name, value in (("round",14),("band","other"),("boss",1),("hidden",False),
                            ("picks",[None]*16),("future",123)):
            q = query()
            q["st"][name] = value
            with self.subTest(field=name), self.assertRaises(ValueError):
                personal.prepare(q)

    def test_filter_stale_links_but_reject_malformed_links(self):
        for link in ([1,1],[1,True],[0,2],["1",2],[2],[],None):
            q = query()
            q["st"]["econLinks"].append(link)
            with self.subTest(link=link), self.assertRaises(ValueError):
                personal.prepare(q)


class PersonalLayout(unittest.TestCase):
    def setUp(self):
        self.body = personal.prepare(query())
        self.base = board()
        self.plan = move(self.base)
        self.obs = expected(self.base,self.plan)

    def test_split_ids_are_local_but_owner_and_location_are_fixed(self):
        local = board()
        local[2][0],local[3][0] = 44,43
        layout = move(local)
        local.reverse()
        self.assertEqual(personal.signature(local), personal.signature(self.base))
        self.assertEqual(personal.compare(self.body,reply(local,layout),self.obs),
                         dict(status="ok",base=True,singles=True,literal=False))
        for i,j,v in ((2,5,2),(2,1,"9,6"),(2,2,"DOWN"),(0,1,"9,5"),(0,2,"LEFT")):
            alt = board()
            alt[i][j] = v
            with self.subTest(change=(i,j,v)):
                self.assertNotEqual(personal.signature(alt), personal.signature(self.base))
        swapped = board()
        swapped[0][1],swapped[1][1] = swapped[1][1],swapped[0][1]
        self.assertFalse(personal.compare(self.body,reply(swapped),self.obs)["base"])

    def test_direct_move_requires_one_operator_and_a_free_destination(self):
        personal.validate(self.base,self.plan)
        for bad in (self.base,self.base[:-1],move(self.base,"10,5"),move(self.base,"10,6")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                personal.validate(self.base,bad)
        for i,j,v in ((0,1,"12,5"),(1,0,17),(1,1,"99,5"),(1,2,"N"),
                      (1,4,"chess_char_4_22_b"),(1,5,1),(2,0,43),(2,5,2)):
            bad = deepcopy(self.plan)
            bad[i][j] = v
            with self.subTest(change=(i,j,v)), self.assertRaises(ValueError):
                personal.validate(self.base,bad)
        for index,field,value in ((1,2,"LEFT"),(2,1,"9,6")):
            bad = board()
            bad[index][field] = value
            with self.assertRaises(ValueError):
                personal.validate(self.base,bad)

    def test_boolean_is_not_an_alias_for_uid_one(self):
        after = board()
        after[0][0],after[0][1] = True,"12,5"
        for first,last in ((self.base,after),(after,self.base)):
            with self.subTest(uid=first[0][0]), self.assertRaises(ValueError):
                personal.validate(first,last)

    def test_no_duplicate_proposal_even_if_array_order_changes(self):
        for duplicate in (self.plan,list(reversed(self.plan))):
            with self.assertRaises(ValueError):
                personal.compare(self.body,reply(self.base,self.plan,duplicate),self.obs)

    def test_keep_only_and_ordered_single_moves_without_formation(self):
        reply2 = reply(self.base,self.plan)
        obs = expected(self.base)
        obs["options"].append(dict(kind="formation",board=move(self.base,"12,8")))
        self.assertEqual(personal.compare(self.body,reply2,obs),
                         dict(status="ok",base=True,singles=None,literal=True))
        self.assertFalse(personal.compare(self.body,reply(self.base),self.obs)["singles"])
        other = move(self.base,"12,6")
        obs["options"].extend(expected(self.base,self.plan,other)["options"][1:])
        good = reply(self.base,self.plan,other)
        self.assertTrue(personal.compare(self.body,good,obs)["singles"])
        self.assertFalse(personal.compare(self.body,reply(self.base,other,self.plan),obs)["singles"])

    def test_worker_rejection_is_not_a_success(self):
        self.assertEqual(personal.compare(self.body,{"error":"layout mismatch"},self.obs),
                         dict(status="layout mismatch",base=False,singles=None))

    def test_reject_bad_checks_links_and_roster(self):
        for pair in ([1,9],[1,6],[1,3],[1,1],[True,2],[1],[1,2,3],None):
            with self.subTest(link=pair), self.assertRaises(ValueError):
                personal.compare(self.body,dict(reply(self.base),links=[pair]),self.obs)
        for cap,bonds in ((False,[]),(1,[]),(0,["lost"]),(0,False)):
            result = dict(reply(self.base),check=dict(cap=cap,bonds=bonds))
            with self.subTest(check=result["check"]), self.assertRaises(ValueError):
                personal.compare(self.body,result,self.obs)
        other = board()
        other[1][0] = 6
        proposals = [move(self.base,k) for k in ("11,6","11,7","11,8","11,9","11,10")]
        for result in (reply(),reply(self.base,*proposals),dict(reply(other),links=[])):
            with self.assertRaises(ValueError):
                personal.compare(self.body,result,self.obs)


if __name__=="__main__":
    unittest.main()
