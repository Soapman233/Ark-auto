"""Own-board features from synthetic v3_1_1 rows only."""
from copy import deepcopy
from itertools import permutations
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_own_board as own


def unit(uid, tile, family, direction="RIGHT", grade="a"):
    return [uid, tile, direction, "chess", "chess_char_"+family+"_"+grade, None]


def bird(uid, tile, owner):
    return [uid, tile, "RIGHT", "token", "token_10003_cgbird_bird", owner]


def court():
    return [unit(1,"10,6","5_06","UP"), unit(2,"10,7","5_26","LEFT"),
            unit(3,"11,7","5_20"), unit(4,"9,6","5_08","UP","b")]


def strict(board):
    return dict(zip(own.NAMES,own.features(board),strict=True))


class OwnBoardTests(unittest.TestCase):
    def test_bounded_schema_and_partial_core(self):
        self.assertLessEqual(len(own.NAMES),24)
        self.assertEqual(len(set(own.NAMES)),len(own.NAMES))
        self.assertEqual(own.NAMES_UNDIRECTED,own.NAMES[:len(own.NAMES_UNDIRECTED)])
        board = [unit(1,"9,2","5_06"),unit(2,"12,10","5_06",grade="b")]
        v = strict(board)
        self.assertTrue(all(type(x) is float and 0<=x<=1 for x in v.values()))
        self.assertEqual(v["coreCoverage"],.25)
        self.assertEqual(v["tierMean"],5/6)
        self.assertEqual(v["distinctShare"],.5)
        self.assertEqual(v["highEliteShare"],.5)
        self.assertEqual(v["rowGap"],1.)
        self.assertEqual(v["colGap"],1.)
        self.assertEqual(v["isolatedShare"],1.)

    def test_court_facing_and_diagonals(self):
        board = court()
        v = strict(board)
        for name in ("coreCoverage","courtNeighborhood","courtGeometry","silverCourt"):
            self.assertEqual(v[name],1.)
        board[1][2]="RIGHT"
        self.assertEqual(strict(board)["courtGeometry"],0.)
        board[1][2]="LEFT"
        board[0][2]="DOWN"
        self.assertEqual(strict(board)["silverCourt"],0.)
        board[3][1]="11,6"
        self.assertEqual(strict(board)["silverCourt"],1.)
        board[2][1]="12,7"
        self.assertEqual(strict(board)["courtGeometry"],0.)

    def test_non_silver_rear_and_distinct_roles(self):
        board = court()
        board[3]=unit(4,"9,6","3_02")
        self.assertEqual(strict(board)["courtGeometry"],1.)
        self.assertEqual(strict(board)["silverCourt"],0.)
        # Amiya is at the rear and facing Pepe. A fourth distinct unit is absent.
        board[0][2]="LEFT"
        self.assertEqual(strict(board)["courtGeometry"],0.)
        board[3]=unit(4,"9,6","5_26","UP")
        self.assertEqual(strict(board)["courtGeometry"],1.)

    def test_two_centers_cannot_share_their_supports(self):
        board = [unit(1,"10,4","5_06"),unit(2,"10,3","5_08"),unit(3,"11,4","5_26","DOWN"),
                 unit(4,"11,8","5_06"),unit(5,"10,9","5_20")]
        self.assertEqual(strict(board)["coreCoverage"],1.)
        self.assertEqual(strict(board)["courtNeighborhood"],2/3)
        self.assertEqual(strict(board)["courtGeometry"],0.)

    def test_custom_slot_is_not_a_named_operator(self):
        board = [unit(1,"10,6","5_diy1"),unit(2,"9,8","6_diy6",grade="b")]
        self.assertEqual(strict(board)["diyShare"],1.)
        self.assertEqual(strict(board)["coreCoverage"],0.)

    def test_undirected_never_uses_known_or_missing_facings(self):
        board = court()
        expected = own.features(board)[:len(own.NAMES_UNDIRECTED)]
        for d in ("RIGHT","LEFT","UP","DOWN",None):
            for p in board:
                p[2] = d
            self.assertEqual(own.features_undirected(board),expected)
        with self.assertRaises(ValueError):
            own.features(board)
        for bad in ("","UP ","right",True,[],0):
            board[0][2] = bad
            with self.assertRaises(ValueError):
                own.features_undirected(board)

    def test_summoner_binding_and_numbering_are_order_independent(self):
        board = [unit(2,"9,2","4_22"),unit(9,"12,10","4_22",grade="b"),
                 bird(3,"9,3",2),bird(6,"10,3",2)]
        v = strict(board)
        self.assertEqual(v["tokenShare"],.5)
        self.assertEqual(v["summonerShare"],.5)
        self.assertEqual(v["tokenOwnerDistance"],3/22)
        saved = deepcopy(board)
        for order in permutations(board):
            remapped = [[100-u,t,d,k,s,100-o if o else None] for u,t,d,k,s,o in order]
            self.assertEqual(strict(remapped),v)
            self.assertEqual(own.features_undirected(remapped),own.features_undirected(saved))
        self.assertEqual(board,saved)
        board[-1][-1] = 9
        self.assertEqual(strict(board)["summonerShare"],1.)
        self.assertNotEqual(strict(board)["tokenOwnerDistance"],v["tokenOwnerDistance"])

    def test_reject_unbound_tokens_and_wrong_owner_family(self):
        for owner in (None,0,-1,True,2,3,"1"):
            with self.assertRaises(ValueError):
                own.features([unit(1,"9,2","4_22"),bird(2,"9,3",owner)])
        for family in ("5_06","5_diy1"):
            with self.assertRaises(ValueError):
                own.features([unit(1,"9,2",family),bird(2,"9,3",1)])

    def test_malformed_layout_rejected_in_both_modes(self):
        a = unit(1,"9,2","1_01")
        cases = [None,{},[],[a[1:]],[a+[0]],[a,a],[a,unit(2,"9,2","1_01")],
                 [a,unit(1,"9,3","1_01")],[bird(1,"9,3",1)]]
        for idx,values in [(0,(-1,0,True,3.,None)),(1,("9,11","13,4","9,1","8,5","09,2","9,２",[])),
                           (3,("item","Chess",None)),(4,("chess_char_6_21_a","chess_char_1_21_b",
                           "chess_char_5_diy7_b","chess_char_2_diy1_b","chess_char_2_01_foo",{})),
                           (5,(1,False,0))]:
            for value in values:
                p = list(a)
                p[idx] = value
                cases.append([p])
        for layout in cases:
            for formatter in (own.features,own.features_undirected):
                with self.assertRaises(ValueError):
                    formatter(layout)


if __name__=="__main__":
    unittest.main()
