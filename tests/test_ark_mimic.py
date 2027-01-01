"""Synthetic one-step mimic capacity decisions. Does not run a simulator."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_mimic as mimic
import ark_mimic_review as review


def unit(code, zone=2, kind=1):
    return (kind,code) + (0,)*9 + (zone,)


def row(extra=(), room=0, target=3, where=2):
    # Held core 7, item target family 3/4, other family 5/6.
    cells = [(0,)*12, unit(7,where), unit(target,1), unit(92,3,4), unit(17,3,4)] + list(extra)
    tf = [[0.]*32]
    tf[0][9] = room/10
    tf[0][26] = sum(u[0] == 1 and u[11] == 3 for u in cells)/5
    kinds = [0,2,8,8,3,9]
    ptr = [(-1,-1), (1,-1), (2,3), (2,4), (-1,-1), (-1,-1)]
    return cells,tf,kinds,ptr,[0,7,0,0,0,0],[0.,10.,6.,7.,0.,9.],[0,0,92,17,0,0],""


@patch.object(mimic.diagnostic,"families",return_value={3:(3,4),4:(3,4),5:(5,6)})
class MimicTests(unittest.TestCase):
    def test_same_target_pair_and_elite(self, _):
        self.assertIsNone(mimic.warning(row([unit(3)]),[7,8],2))
        self.assertIsNone(mimic.warning(row([unit(3),unit(3)],target=4),[7,8],2))
        self.assertTrue(mimic.warning(row([unit(4)]),[7,8],2))
        self.assertTrue(mimic.warning(row([unit(5),unit(5)]),[7,8],2))

    def test_capacity_accounts_for_existing_temporary_unit(self,_):
        self.assertIsNone(mimic.warning(row(room=1),[7,8],2))
        d = row([unit(5,3)],room=1)
        self.assertEqual(mimic.warning(d,[7,8],2),dict(room=1,temp=1,code=7,item=92,grant=1))
        d[1][0][26] = 0
        with self.assertRaises(ValueError):
            mimic.warning(d,[7,8],2)

    def test_only_single_protected_hand_copy(self,_):
        self.assertIsNone(mimic.warning(row(where=1),[7,8],2))
        self.assertIsNone(mimic.warning(row([unit(8)]),[7,8],2))
        self.assertIsNone(mimic.warning(row(),[11,12],2))

    def test_multiple_vetoes_non_sale_unique_end_and_tie(self,_):
        d = row()
        self.assertEqual(mimic.original.alternate(d,[7,8]),2)
        self.assertEqual(mimic.alternate(d,[7,8]),0)
        self.assertEqual(mimic.alternate(row([unit(3)]),[7,8]),2)
        d[2][0] = 3
        with self.assertRaises(ValueError):
            mimic.alternate(d,[7,8])

    def test_unknown_item_pointer_and_missing_score_fail_closed(self,_):
        d = row()
        d[3][2] = (2,4)
        with self.assertRaises(ValueError):
            mimic.warning(d,[7,8],2)
        d[5][1] = float("nan")
        with self.assertRaises(ValueError):
            mimic.alternate(d,[7,8])

    def test_checker_does_not_change_previous_trial(self,_):
        check = review.choice_checker()
        self.assertIs(check.__globals__["trial"],mimic)
        self.assertIs(mimic.review.trial,mimic.original)


if __name__ == "__main__":
    unittest.main()
