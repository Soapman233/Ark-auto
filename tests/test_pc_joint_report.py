import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from pc_joint_report import summarize,render


class JointReport(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(round=5,decision='match attached',result={'mode':'mode_multi_abyss','band':'band_bonus'}),
                   dict(round=5,decision='prep start'),
                   dict(round=5,decision='prep',action='buy',t=2,inferMs=42),
                   dict(round=5,decision='prep',action='refresh',t=5,inferMs=40),
                   dict(round=5,decision='prep cutoff'),
                   dict(round=6,decision='prep start'),
                   dict(round=6,decision='starting battle',result={'activePrepMs':54001}),
                   dict(round=6,decision='prep',t=99,action='end',inferMs=24,
                        result={'ready':{'submitted':True,'startedRound':6},
                                'layout':{'actions':[{},{}],'totalMs':5000}})]

    def test_cutoff_not_ready_or_match_end(self):
        report=summarize(self.rows)
        self.assertEqual(report['ready'],[6])
        self.assertEqual(report['cutoffs'],[5])
        self.assertIsNone(report['passed'])
        self.assertEqual(report['actionGapMs']['median'],3000)
        self.assertEqual(report['rounds'][1]['moves'],2)
        self.assertIn('没有结算回执',render(report))

    def test_ready_requires_matching_receipt(self):
        self.rows[-1]['result']['ready']['startedRound']=7
        self.assertFalse(summarize(self.rows)['ready'])
        self.rows[-1]['result']['ready']['startedRound']=6
        self.rows.append(dict(round=6,decision='ready unverified'))
        self.assertFalse(summarize(self.rows)['ready'])

    def test_no_single_player_or_fake_result(self):
        self.rows.append(dict(decision='match end',result={'outcome':'interrupted','passedRounds':8}))
        self.assertIn('模拟中断，通过 8 回合',render(summarize(self.rows)))
        self.rows[0]['result']['mode']='mode_single_17'
        with self.assertRaises(ValueError):
            summarize(self.rows)
