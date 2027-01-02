"""Synthetic R15 layouts and training labels. Never compile or run an engine."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_personal import board, move
from ark_move_audit import outcomes, validate_boards
from ark_move_build import proposals


SEED = 43


def layouts():
    # Distinct operators may independently target the same initially empty cell.
    base = board()
    for uid,col in enumerate((5,6,7),5):
        base.append([uid,f"12,{col}","UP","chess","chess_char_5_06_a",None])
    choices = [base]
    for i,p in enumerate(base):
        if p[3]=="chess":
            after = deepcopy(base)
            after[i][1] = "11,6"
            choices.append(after)
    return choices


def labels(boards):
    options = [dict(index=i, board=deepcopy(b), victory=i%2==1,
                    damage=[0,2.25,3.,4.], share=.85, seconds=40+i, teamLp=5.)
               for i,b in enumerate(boards)]
    return dict(seed=SEED, chosen=0, pairs=[[1,0],[3,2]], teamLp=8., options=options)


class LayoutProposals(unittest.TestCase):
    def test_accept_base_alone_or_four_distinct_changes_relative_to_base(self):
        choices = layouts()[:5]
        choices[-1].reverse()
        old = deepcopy(choices)
        validate_boards(choices[:1])
        validate_boards(choices)
        self.assertEqual(choices,old)

    def test_no_missing_empty_duplicate_or_fifth_proposal(self):
        for bad in (None,[],[[]],[board(),board()],layouts()):
            with self.subTest(boards=bad), self.assertRaises(ValueError):
                validate_boards(bad)

    def test_same_operator_twice_even_with_different_targets(self):
        base = board()
        first,second = move(base),move(base,"11,7")
        validate_boards([base,first])
        validate_boards([base,second])
        with self.assertRaises(ValueError):
            validate_boards([base,first,second])

    def test_no_displacement_swap_or_facing_only_alternative(self):
        original = board()
        swap = board()
        swap[0][1],swap[1][1] = swap[1][1],swap[0][1]
        two = move(original)
        two[0][1] = "12,5"
        turn = board()
        turn[1][2] = "LEFT"
        for bad in (swap,two,turn,move(original,"10,5"),move(original,"10,6")):
            with self.subTest(board=bad), self.assertRaises(ValueError):
                validate_boards([original,bad])

    def test_no_new_identity_lost_summon_or_changed_owner(self):
        original = board()
        for row,key,value in ((1,0,9),(1,0,True),(1,4,"chess_char_4_22_b"),
                              (2,0,44),(2,5,2),(3,2,"UP")):
            changed = move(original)
            changed[row][key] = value
            with self.subTest(change=(row,key,value)), self.assertRaises(ValueError):
                validate_boards([original,changed])
        token = board()
        token[2][1] = "11,6"
        for bad in (token,move(original)[:-1]):
            with self.assertRaises(ValueError):
                validate_boards([original,bad])


class BranchLabels(unittest.TestCase):
    def setUp(self):
        self.boards = layouts()[:5]
        self.label = labels(self.boards)

    def test_return_only_ordered_victories_including_the_control(self):
        original = deepcopy(self.label)
        self.assertEqual(outcomes(self.label,self.boards,SEED),[False,True,False,True,False])
        self.assertEqual(self.label,original)
        one = self.boards[:1]
        self.assertEqual(outcomes(labels(one),one,SEED),[False])

    def test_wrong_seed_chosen_pairing_or_missing_branch(self):
        for key,value in (("chosen",1),("seed",SEED+1),("pairs",[[1,2],[3]]),
                          ("options",self.label["options"][:-1])):
            with self.subTest(field=key), self.assertRaises(ValueError):
                outcomes(dict(self.label,**{key:value}),self.boards,SEED)

    def test_swapped_labels_even_if_indices_renumbered(self):
        swapped = self.label["options"]
        swapped[2],swapped[1] = swapped[1],swapped[2]
        with self.assertRaises(ValueError):
            outcomes(self.label,self.boards,SEED)
        swapped[1]["index"],swapped[2]["index"] = 1,2
        with self.assertRaises(ValueError):
            outcomes(self.label,self.boards,SEED)

    def test_no_empty_decision_or_repeated_invalid_seats(self):
        with self.assertRaises(ValueError):
            outcomes(labels([]),[],SEED)
        for pairs in ([[0,4]],[[0,1],[2,1]],[[0,0]],[[0,-1]],[[False,1]]):
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                outcomes(dict(self.label,pairs=pairs),self.boards,SEED)

    def test_typed_label_identity_and_finite_numeric_fields(self):
        for key,value in (("chosen",False),("seed",float(SEED))):
            with self.subTest(field=key), self.assertRaises(ValueError):
                outcomes(dict(self.label,**{key:value}),self.boards,SEED)
        sample = deepcopy(self.label)
        sample["options"][1]["board"][0][0] = True
        with self.assertRaises(ValueError):
            outcomes(sample,self.boards,SEED)
        for key,value in (("damage",[0,True,2,3]),("teamLp",False),("share",True),("seconds",True)):
            sample = deepcopy(self.label)
            sample["options"][1][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                outcomes(sample,self.boards,SEED)

    def test_one_corrupt_nonselected_branch_invalidates_the_row(self):
        for key,value in (("index",True),("index",0),("victory",1),("damage",[1]*3),
                          ("damage",[1,2,3,-1]),("damage",[0,1,2,float("nan")]),
                          ("seconds",0),("seconds",float("inf")),("teamLp",-1),
                          ("teamLp",float("nan")),("share",1.01),("share",-.01)):
            sample = deepcopy(self.label)
            sample["options"][1][key] = value
            with self.subTest(field=key,value=value), self.assertRaises(ValueError):
                outcomes(sample,self.boards,SEED)


class RustProposalSource(unittest.TestCase):
    def test_include_only_the_proposal_function(self):
        for eol in (b"\r\n",b"\n"):
            body = b"fn moves(g: &Game) -> Vec<Plan> { vec![] }"+eol
            source = b"use super::*;"+eol+body+b"fn evaluate() {}"+eol
            self.assertEqual(proposals(source),body)

    def test_require_unique_ordered_boundaries(self):
        start,end = b"fn moves() {}\n",b"fn evaluate() {}\n"
        for src in (b"",start,end,end+start,start+start+end,start+end+end):
            with self.subTest(source=src), self.assertRaises(ValueError):
                proposals(src)


if __name__=="__main__":
    unittest.main()
