"""Check per-option evidence on synthetic confirmed layouts only."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_move_policy import model, frame
import ark_move_review as review


def sample():
    base = [[1,"10,4","RIGHT","chess","chess_char_3_14_a",None],
            [2,"11,4","UP","chess","chess_char_5_20_a",None]]
    boards, evidence = [base],[]
    for i,destination in enumerate(("10,5","11,5")):
        board = deepcopy(base)
        board[i][1] = destination
        boards.append(board)
        evidence.append(review.Evidence(i+1,base[i][1],destination,base[i][2],True,True,1.,1.,1.,1000))
    return dict(model=model(),boards=boards,frame=frame(),links=[],owners=[],evidence=evidence)


class Review(unittest.TestCase):
    def test_same_estimated_gain_prefers_shorter_or_more_certain_move(self):
        q = sample()
        self.assertEqual(review.evaluate(**q)["index"],1)
        for change in (dict(check_ms=2000),dict(source_score=.96),dict(target_score=.99),
                       dict(direction_score=.98),dict(empty=False),dict(legal=False)):
            trial = sample()
            trial["evidence"][0] = replace(trial["evidence"][0],**change)
            with self.subTest(change=change):
                self.assertEqual(review.evaluate(**trial)["index"],2)

    def test_safe_subset_preserves_original_indices(self):
        q = sample()
        self.assertEqual(review.evaluate(**dict(q,owners=[1]))["index"],2)
        self.assertEqual(review.evaluate(**dict(q,links=[[1,2]]))["index"],0)
        self.assertEqual(review.evaluate(**dict(q,links=[[1,8]]))["index"],1)
        for unknown in (None,[True],[3]):
            self.assertEqual(review.evaluate(**dict(q,owners=unknown))["reason"],"invalid")

    def test_mismatched_last_evidence_cannot_let_an_earlier_move_through(self):
        for bad in (dict(uid=True),dict(uid=1),dict(destination="10,5"),dict(source="9,4"),dict(facing="DOWN")):
            q = sample()
            q["evidence"][1] = replace(q["evidence"][1],**bad)
            self.assertEqual(review.evaluate(**q),dict(index=0,reason="unbound",ranking=[]))

    def test_time_cannot_be_renewed_by_a_high_second_clock(self):
        for updates in (dict(initial_ms=33500),dict(hud_ms=31500)):
            q = sample()
            q["frame"] = replace(q["frame"],**updates)
            r = review.evaluate(**q)
            self.assertEqual([x["veto"] for x in r["ranking"]],["deadline","deadline"])
            self.assertEqual(r["index"],0)

    def test_extreme_and_missing_scores_or_suspicious_sales_fail_closed(self):
        for updates in (dict(scores={"seat":10**400}),dict(scores={}),dict(confirmed=1),
                        dict(unresolved_sale=True),dict(sale_required=True)):
            q = sample()
            q["frame"] = replace(q["frame"],**updates)
            self.assertEqual(review.evaluate(**q)["index"],0)
        q = sample()
        q["model"]["full"]["losses"] = 0
        self.assertEqual(review.evaluate(**q)["reason"],"support")


if __name__=="__main__":
    unittest.main()
