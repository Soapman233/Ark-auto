"""Cold PC sale reservations and archived before/after countdown readings."""
import json
import os
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
BUNDLE=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path[:0]=[str(Path(__file__).parent),str(BUNDLE/"tools")]
from desktop_resolution import JointClock
from test_desktop_economy import example, sample


class SaleTests(unittest.TestCase):
    def test_sell_hand_board_and_returned_items(self):
        view=example()
        for area,uid,expected,with_rack in (("hand",9,24.9,33.4),("board",1,19.6,32.8)):
            command=dict(name="sell",uid=uid)
            c=JointClock(pc=True)
            self.assertEqual(c.reserve(command,35,rnd=9,boss=False,view=view),
                             expected if area=="hand" else 25.8)
            self.assertEqual(c.last_sale["reserveSec"],expected)
            self.assertEqual(c.last_sale["area"],area)
            self.assertFalse(c.last_sale["rack"])
            view["self"][area][0]["items"]=["chess_item_2_02_e_a"]
            self.assertEqual(c.reserve(command,35,rnd=9,boss=False,view=view),
                             with_rack if area=="hand" else 39)
            self.assertEqual(c.last_sale["reserveSec"],with_rack)
            self.assertTrue(c.last_sale["rack"])
            self.assertEqual(JointClock().reserve(command,35,rnd=9,boss=False,view=view),
                             18.2 if area=="hand" else 36.9)

    def test_budget_boundary_and_action_replacement(self):
        for rnd,floor in ((9,24.9),(14,38.9)):
            for seconds,want in ((floor,"ready"),(floor+.01,"sell")):
                view=example(rnd)
                view["self"]["deployCap"]=9
                worker=sample(seconds,op="sell",view=view)
                worker.clock=JointClock(pc=True)
                self.assertEqual(worker.select(),want)
                self.assertEqual(worker.row["pcSaleWindow"]["reserveSec"],floor)

    def test_adaptation_follows_the_correct_area(self):
        c=JointClock(pc=True)
        def sell(uid,left):
            return c.reserve(dict(name="sell",uid=uid),left,rnd=9,boss=False,view=example())
        sell(9,85)
        self.assertEqual(sell(1,67),25.8)
        self.assertEqual(c.last_sale["reserveSec"],19.6)
        self.assertEqual(sell(9,63),30)
        self.assertEqual(sell(9,None),12)
        self.assertIsNone(c.last_sale)

    def test_reward_sale_and_ambiguous_uid_are_not_shortened(self):
        c=JointClock(pc=True)
        view=example()
        view["self"]["hand"][0]["id"]="chess_char_3_18_a"
        for uid in (9, 42):
            self.assertEqual(c.reserve(dict(name="sell",uid=uid),60,rnd=9,boss=False,view=view),39)
            self.assertIsNone(c.last_sale)


def replay():
    out=[]
    for seq in (0,2,3,4,5):
        folder=ROOT/".runtime/ark-full/ArkHarness/logs/live/alpha-ark"/f"game{seq:02d}"
        prior=None
        for row in map(json.loads,(folder/"decisions.jsonl").read_text(encoding="utf8").splitlines()):
            if row["decision"] in ("ready unverified","prep cutoff","stop"):
                prior=None
            if row["decision"]!="prep":
                continue
            if prior and row.get("round")==prior.get("round") and row.get("timeLeftSec") is not None:
                rnd=prior["round"]
                kwargs=dict(rnd=rnd,boss=rnd in (14,15),view=prior["state"])
                left=prior["timeLeftSec"]
                clock=JointClock(pc=True)
                new=clock.reserve(prior["command"],left,**kwargs)
                cold=JointClock().reserve(prior["command"],left,**kwargs)
                elapsed=round(left-row["timeLeftSec"],3)
                assert clock.last_sale and elapsed>=0
                out.append(dict(game=seq,round=rnd,area=clock.last_sale["area"],seconds=elapsed,
                                generalSec=cold,pcSec=new,beforeSec=left,afterSec=row["timeLeftSec"],
                                covered=clock.last_sale["costSec"]>=elapsed))
            prior=row if row["command"]["name"]=="sell" and row.get("timeLeftSec") else None
    assert len(out)==10 and all(a["covered"] for a in out),out
    assert sum(a["area"]=="hand" for a in out)==7
    print(json.dumps(dict(live=False,deviceInputs=0,rows=out,
          note="Same intervals used to select the cold limits. No independent PC validation or changed outcome inferred.")))


if __name__=="__main__":
    replay() if sys.argv[1:]==["--replay"] else unittest.main()
