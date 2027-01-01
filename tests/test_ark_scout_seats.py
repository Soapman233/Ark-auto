"""Synthetic R15 records only. No model files, simulator or game connection."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_scout_seats as seats
import ark_scout_policy as policy


BANDS = ["band_bonus","b","c","d"]


def frames(hp=(10,12,0,18), pair=True):
    out = []
    for i,lp in enumerate(hp):
        if not lp:
            continue
        f = [0.]*192
        for off in range(3):
            other = hp[(i+off+1)%4]
            f[64*off+52:64*off+54] = [other/40,float(other>0)]
        unit = dict(u=10,k="chess",id="op",it=[dict(k="item",id="hat",u=70)])
        st = dict(lp=lp, pair=pair, round=15, band=BANDS[i], hidden=True, stage="m",
                  board=[["9,1",unit]], hand=[None]*10, temp=[None]*5, layers={}, shop={"level":6},
                  seed=9001, counters={"command:ally":1234}, rng={"private":1}, pool=[2])
        out.append(dict(q=dict(st=st,tm=dict(f=f)),a=dict(board=[[10,"9,1","UP","chess","op",None]],
                                                          links=[],sw=[])))
    return out


def token(uid,n=1,br=15):
    return dict(u=uid,k="token",id="bird",n=n,o=10,br=br,pc=0)


def layout(frame,*uids):
    frame["a"]["board"].extend([u,f"10,{i}","RIGHT","token","bird",10] for i,u in enumerate(uids))


def example(full):
    weights = [[int(i==0),0,0] for i in range(len(policy.NAMES))]
    model = dict(version=policy.VERSION, features=list(policy.NAMES), heads=list(policy.HEADS),
                 weights=weights, folds=[weights]*5, rules=policy.RULE, saves=5, offline=True, deployed=False)
    rows = []
    for i,bits in enumerate(("101010","111111","011111","101010")):
        rows.append(dict(kind="single" if i else "keep", moved=int(bool(i)),
                         board=[[1,f"9,{i}","RIGHT","chess","x",None]],
                         trials=[[.31,int(b),.24,2.] for b in bits]))
    ref = dict(options=rows,life=40,ways=4)
    tr = deepcopy([r["trials"] for r in rows])
    if not full:
        for i in (2,4):
            tr[2][i] = None
        for i in (0,2,4):
            tr[3][i] = None
    raw = dict(boards=[r["board"] for r in rows], trials=tr, life=40, active=[0,1,3], ways=4)
    data = dict(full=full, own=dict(pair=True), others=[dict(alive=x) for x in (True,False,True)])
    return dict(timeout=False,result=raw),data,ref,model


class ScoutSeatTests(unittest.TestCase):
    def test_confirm_seat_gaps_without_renumbering(self):
        for hp in [(10,9,8,7),(10,0,8,7),(10,9,0,7),(10,9,8,0),(10,0,8,0),(10,0,0,0)]:
            rows = frames(hp,pair=sum(v>0 for v in hp)>1)
            views = seats.positions(BANDS,rows)
            self.assertEqual([x["q"]["st"]["lp"] if x else 0 for x in views],list(hp))
            for i,x in enumerate(views):
                if not x:
                    self.assertEqual(seats._view(x,False),{"alive":False})

    def test_missing_live_board_or_swapped_seat(self):
        rows = frames()
        for unsafe in (rows[:2], [rows[0],rows[2],rows[1]], rows+rows[1:2]):
            with self.assertRaises(ValueError):
                seats.positions(BANDS,unsafe)
        with self.assertRaises(ValueError):
            seats.positions(BANDS,frames((10,0,0,0)))
        with self.assertRaises(ValueError):
            seats.positions(BANDS,frames((10,0,1,0),False))

    def test_conflicting_health_or_alive_bits(self):
        for i,field,bad in [(0,53,False),(0,117,1),(1,52,.1),(2,52,float("nan")),(1,53,-1)]:
            rows = frames()
            rows[i]["q"]["tm"]["f"][field] = bad
            with self.assertRaises(ValueError):
                seats.positions(BANDS,rows)

    def test_masking_and_peer_pair_independence(self):
        own,peer,_ = frames()
        v = seats._view(own,True)
        self.assertEqual(v["seed"],seats.PROBE)
        self.assertNotIn("command:ally",v["counters"])
        self.assertFalse({"rng","pool","tm"} & v.keys())
        a = seats._view(peer,False)
        peer["q"]["st"].update(seed=-1,pair=False)
        self.assertEqual(a,seats._view(peer,False))
        self.assertFalse({"pair","seed","hand","temp","tm","rng","stats"} & a.keys())
        self.assertNotIn("u",a["board"][0][1])
        self.assertNotIn("u",a["board"][0][1]["it"][0])

    def test_repeated_split_has_no_inferred_uid(self):
        f = frames()[0]
        f["q"]["st"]["hand"][3] = token(31,n=3)
        layout(f,58,61,52)
        v = seats._view(f,True)
        self.assertIsNone(v["hand"][3])
        self.assertEqual([p["u"] for _,p in v["board"]],[10,58,61,52])
        self.assertEqual(len(seats._view(f,False)["board"]),1)
        f["q"]["st"]["hand"][3]["br"] = 14
        with self.assertRaises(ValueError):
            seats._view(f,True)

    def test_older_token_survives_lift_and_remainder_stays_in_hand(self):
        f = frames()[0]
        f["q"]["st"]["board"] += [["10,0",token(21,br=14)],["10,1",token(22,br=12)]]
        layout(f,38,21)
        self.assertEqual([p["br"] for _,p in seats._view(f,True)["board"][1:]],[15,14])
        f["a"]["board"].pop()
        self.assertEqual(seats._view(f,True)["hand"][0],token(21,br=14))
        f["a"]["board"].pop()
        self.assertEqual(seats._view(f,True)["hand"][0],token(21,n=2,br=14))

    def test_ambiguous_tokens_owner_changes_and_gear_collisions(self):
        for uids in ((31,32,33,34),(31,32),(45,70,31),(44,45,46)):
            f = frames()[0]
            f["q"]["st"]["hand"][3] = token(31,n=3,br=12)
            layout(f,*uids)
            with self.assertRaises(ValueError):
                seats._view(f,True)
        f = frames()[0]
        f["q"]["st"]["hand"][3] = token(31)
        layout(f,31)
        f["a"]["board"][-1][-1] = 24
        with self.assertRaises(ValueError):
            seats._view(f,True)

    def test_no_capacity_or_overflow_guess(self):
        f = frames()[0]
        st = f["q"]["st"]
        st["board"].append(["10,0",token(20,br=14)])
        st["hand"] = [dict(u=i,k="chess",id="x") for i in range(101,111)]
        with self.assertRaises(ValueError):
            seats._view(f,True)
        st["hand"][0] = None
        st["temp"].append(token(29))
        with self.assertRaises(ValueError):
            seats._view(f,True)

    def test_incomplete_traces_are_not_scored(self):
        for full,count in [(True,24),(False,19)]:
            args = example(full)
            got = seats.confirm(*args)
            self.assertEqual((got["index"],got["probes"]),(1,count))
            self.assertEqual(got["complete"],list(range(4)) if full else [0,1])
            args[0]["result"]["trials"][1][3] = None
            with self.assertRaises(ValueError):
                seats.confirm(*args)

    def test_changed_numeric_probe_or_weights_on_wrong_schedule(self):
        args = example(False)
        args[0]["result"]["trials"][1][4][2] += 1e-8
        with self.assertRaises(ValueError):
            seats.confirm(*args)
        args = example(True)
        args[0]["result"]["ways"] = 6
        with self.assertRaises(ValueError):
            seats.confirm(*args)

    def test_stop_discards_answers_and_never_extends_the_deadline(self):
        with patch.object(seats.subprocess,"Popen") as spawn:
            for limit,cancel in ((0,None),(1500,0)):
                expired = seats.measure(None,{},dict(budgetMs=limit),cancel_ms=cancel)
                self.assertEqual(seats.confirm(expired,None,None,None),{"status":"expired"})
            with self.assertRaises(ValueError):
                seats.measure(None,{},dict(budgetMs=5),cancel_ms=6)
            spawn.assert_not_called()
        with self.assertRaises(ValueError):
            seats.confirm(dict(timeout=True,result={"index":1}),None,None,None)

    def test_killed_child_is_reaped_and_late_stdout_is_never_published(self):
        exe = Path(__file__)
        with patch.object(seats.subprocess,"Popen") as spawn, patch.object(seats.os,"name","posix"):
            child = spawn.return_value.__enter__.return_value
            child.communicate.side_effect = [seats.subprocess.TimeoutExpired("unused",1),
                                             (b'{"result":{"index":1}}',b'')]
            result = seats.measure(exe,{},dict(budgetMs=1000),cancel_ms=500)
            child.kill.assert_called_once()
            self.assertEqual(child.communicate.call_count,2)
            self.assertTrue(result["timeout"])
            self.assertIsNone(result["result"])


if __name__=="__main__":
    unittest.main()
