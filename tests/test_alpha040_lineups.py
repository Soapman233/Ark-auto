"""Four-seat Rust training contracts without the engine, PyTorch or saved models."""
import copy
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha040_lineups as campaign
from alpha040_campaign import campaign as execute
from alpha040_lineup_report import outcomes, compare
from alpha040_ppo import proxy


def match(seed=12):
    bands = campaign.bands("D")
    seats = []
    for seat, band in enumerate(bands):
        coop = dict(mode="mode_multi_abyss",seat=seat,draft=list(enumerate(bands))[::-1],
                    faDmg=.2,hcDmg=.3)
        result = dict(coop=coop,win=True,hid=True,hcl=True,lp=[[4,19,2,8,8,27]],bonds=[])
        seats.append(dict(band=band,seed=seed,real=result,err=None,start=2*seat,n=2))
    return seats


class FourSeatTests(unittest.TestCase):
    def test_campaign_preview_is_read_only_and_counts_games_not_seats(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp)/"private"
            for training,holdout,isolated,total in ((24,8,True,280),(32,16,True,496),(32,16,False,256)):
                stream = io.StringIO()
                with redirect_stdout(stream):
                    execute(target,102600000,training,holdout,"cpu",4,True,isolated,preview=True)
                row = json.loads(stream.getvalue())
                self.assertEqual(row["matches"],total)
                self.assertFalse(row["verifiedLive"])
                self.assertFalse(target.exists())

    def test_campaign_never_overwrites_existing_data(self):
        with TemporaryDirectory() as tmp, self.assertRaises(FileExistsError):
            execute(Path(tmp),102600000,32,16,"cpu",4,True,False)

    def test_fifteen_specialists_and_one_frozen_teammate(self):
        self.assertEqual(len(campaign.styles()),15)
        all_names = [sid for party in campaign.PARTIES.values() for sid in party]
        self.assertEqual(len(set(all_names)),16)
        self.assertEqual(all_names.count(None),1)
        self.assertEqual(campaign.bands("D")[-1],"band_amiya")
        for name in campaign.PARTIES:
            self.assertEqual(len(set(campaign.bands(name))),4)

    def test_disjoint_seeds_shared_only_by_evaluation_arms(self):
        taken = set()
        for party in campaign.PARTIES:
            def seeds(split):
                s,n = campaign.schedule(party,split,102600000,32,16)
                return set(range(s,s+n))
            self.assertEqual(seeds("base"),seeds("trial"))
            for part in (seeds("train"),seeds("trial")):
                self.assertTrue(taken.isdisjoint(part))
                taken.update(part)
        self.assertEqual(len(taken),192)
        for args in ((-1,24,8),(2**32-10,24,8),(2,1,8),(2,24,0)):
            with self.assertRaises(ValueError):
                campaign.schedule("A","train",*args)

    def test_mismatched_draft_seats_or_cursor_fail(self):
        original = match()
        for mutate in (lambda r:r.pop(),
                       lambda r:r[2].update(band=r[1]["band"]),
                       lambda r:r[1].update(start=1),
                       lambda r:r[0].update(seed=16),
                       lambda r:r[2]["real"]["coop"].update(seat=False),
                       lambda r:r[3]["real"]["coop"].update(draft=[])):
            rows = copy.deepcopy(original)
            mutate(rows)
            with self.assertRaises(ValueError):
                campaign.checked(rows,"D",12,1)

    def test_count_matches_once_keep_gains_and_losses(self):
        rows = match()
        result = campaign.checked(rows,"D",12,1)
        self.assertEqual(outcomes(result),{12:(True,True,True)})
        rows[0]["real"]["hcl"] = False
        with self.assertRaises(ValueError):
            outcomes(result)
        x, y = (True,True,False),(True,True,True)
        comp = compare({12:x,13:y},{12:y,13:x})
        self.assertEqual(comp["clear"],dict(base=1,trial=1,gains=[12],losses=[13]))
        with self.assertRaises(ValueError):
            compare({12:x},{11:y})

    def test_proxy_counts_distinct_core_and_never_claims_reverse_profit(self):
        row = match()[1]
        style = campaign.styles()["meter"]
        early = proxy(style,row,["锡人","锡人"])
        self.assertEqual(early["core"],["锡人"])
        self.assertFalse(early["active"])
        row["real"]["bonds"] = [["investShip",1,100],["miraShip",1,328]]
        late = proxy(style,row,["锡人"])
        self.assertGreater(late["alignment"],early["alignment"])
        self.assertTrue(late["active"])
        self.assertNotIn("profit",late)

    def test_single_seat_cannot_replace_fixed_teammate_or_training_policy(self):
        for party, split, seat in (("D","trial",3),("A","base",0),("C","train",2)):
            with self.assertRaisesRegex(ValueError,"No candidate"):
                campaign.check_seat(party,split,seat)


if __name__ == "__main__":
    unittest.main()
