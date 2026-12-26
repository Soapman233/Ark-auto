"""No external executable needed. Each team must contribute exactly one outcome."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import alpha_coop_eval as bench

def match(seed,win,hidden):
    members=[]
    for i,band in enumerate(bench.BANDS):
        c=dict(mode=bench.MODE,seat=i,seats=4,draft=list(enumerate(bench.BANDS)),lpSaved=2,
               hcDmg=.18,faDmg=.25,teamLp=40)
        r=dict(win=win,hid=win,hcl=hidden,dead=False,bonds=[["swiftShip",1,502]],coop=c)
        members.append(dict(seed=seed,band=band,n=150,err=None,real=r))
    return members

class TeamResult(unittest.TestCase):
    def test_count_paired_games_once(self):
        data={"games":match(1,True,True)+match(2,False,False)}
        result=bench.describe(list(bench.read_matches(data,2,1).values()))
        self.assertEqual([result[k] for k in ("n","main","hidden","over500")],[2,1,1,1])
    def test_unsuccessful_or_mixed_teams_reject_entire_sample(self):
        for change in (lambda g:g.pop(),lambda g:g[0].update(seed=2),lambda g:g[3].update(err="crash"),
                       lambda g:g[0].update(n=0),lambda g:g[1].update(band="other"),
                       lambda g:g[1]["real"].update(win=False),lambda g:g[3]["real"]["coop"].update(seat=0),
                       lambda g:g[2]["real"]["coop"].update(mode="mode_single_20"),
                       lambda g:g[3]["real"]["coop"].update(draft=[])):
            data=match(1,True,True)
            change(data)
            with self.assertRaises(ValueError):
                bench.read_matches({"games":data},1,1)
    def test_held_gear_limit_map_features_and_offline_only(self):
        config=bench.config(bench.HOME/"placement-v0.2.0.genrs")
        self.assertEqual(config["SH_EQUIP_BAN"],"chess_item_5_06:chess_")
        self.assertEqual(config["SH_MAP_FEAT"],"1")
        self.assertEqual(config["ECON_COOP_BANDS"].split(",")[0],"band_bonus")
        self.assertFalse(any("REMOTE" in k for k in config))
if __name__=="__main__":unittest.main()
