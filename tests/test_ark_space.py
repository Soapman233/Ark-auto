"""Synthetic checks for training diagnostics. No files, simulator or devices required."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_space as space


def unit(code,z,key=0):
    return (1,code,0,0,0,key,0,0,0,0,0,z)


def observation():
    cells = [(0,)*12,unit(25,2),unit(12,2)]
    features = [[0.]*32 for _ in cells]
    for row,tier in zip(features[1:],(2,4)):
        row[1],row[2],row[8] = tier/6,.5,1/6
    return (cells,features,[0,2,2,6,7],[(-1,-1),(1,-1),(2,-1),(2,-1),(-1,-1)],
            [0,25,12,12,20],[0.,4.,9.,2.,1.],[],None)


class SpaceTests(unittest.TestCase):
    def test_zone_order_and_packed_ordinal(self):
        cards = [(3,16,3),(4,25,2),(5,25,2),(6,45,1)]
        ti = [(0,)*12,unit(45,1,14),unit(25,2),unit(25,2),unit(16,3)]
        numbered = space.bound_cards(cards,ti)
        self.assertEqual(numbered[1]["slot"],"10,6")
        self.assertEqual([numbered[k]["uid"] for k in range(1,5)],[6,4,5,3])
        self.assertIsNone(numbered[2]["slot"])
        self.assertEqual(numbered[3]["ordinal"],2)
        self.assertIsNone(numbered[4]["slot"])
        hand = [(i+1,70,2) for i in range(10)]
        self.assertEqual(space.bound_cards(hand,[unit(70,2)]*10)[9]["slot"],10)
        for invalid in (cards[:-1],cards+[(4,25,2)],cards[:-1]+[(5,45,1)],cards[:-1]+[(6,46,1)]):
            with self.assertRaises(ValueError):
                space.bound_cards(invalid,ti)

    def test_room_and_singletons_include_temporary_elite(self):
        book = {11:(11,12),12:(11,12),31:(31,32)}
        snapshot = dict(room=1,cards=[[1,11,2],[2,12,3],[3,31,1]])
        self.assertEqual(space.singles(snapshot,book),[3])
        self.assertTrue(space.available(snapshot,1))
        self.assertFalse(space.available(dict(snapshot,room=2),1))
        self.assertFalse(space.available(dict(snapshot,room=0),2))
        with self.assertRaises(ValueError):
            space.available(dict(snapshot,room=False),1)

    def test_legal_sales_are_not_automatically_low_cost(self):
        data = observation()
        cards = space.bound_cards([(8,25,2),(1,12,2)],data[0])
        result = space.choices(data,cards,set(),set())
        self.assertEqual([r["uid"] for r in result["sales"]],[8,1])
        self.assertEqual(result["fields"][0]["uid"],1)
        self.assertEqual((result["end"],result["bench"]),(0,1))
        self.assertFalse(space.options(result["sales"],2,strict=True))
        self.assertEqual(len(space.options(result["sales"],2,strict=False)),2)
        data[1][1][2]=1.
        self.assertFalse(space.options(space.choices(data,cards,set(),set())["sales"],1,strict=True))
        self.assertFalse(space.choices(data,cards,{25},{12})["sales"])
        for k in (0,4,5,10,17,18):
            d = observation()
            d[1][1][k]=1.
            self.assertFalse(space.choices(d,cards,{12},set())["sales"])

    def test_malformed_scores_candidate_pointers_and_duplicate_uids(self):
        for col,i,new in ((2,0,1),(3,2,(1,-1)),(3,1,(1,2)),(5,0,float("inf"))):
            data = observation()
            cards = space.bound_cards([(8,25,2),(1,12,2)],data[0])
            data[col][i]=new
            with self.assertRaises(ValueError):
                space.choices(data,cards,set(),set())
        with self.assertRaises(ValueError):
            space.options([dict(uid=5)]*2,2,strict=False)


if __name__=="__main__":
    unittest.main()
