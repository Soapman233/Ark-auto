"""Check Windows counter timelines without a device or a running game."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import n17_resources as m
from n17_report import elapsed_table


def snapshot(time, cpu, worker=39):
    return dict(elapsed=time,time=time*1000,processes=[
        dict(kind=key,id=pid,cpuSeconds=cpu*factor,ramMiB=mb)
        for key,pid,factor,mb in [('vm',1,2,2500),('worker',worker,1,750),
                                 ('driver',4,0,90),('launcher',5,0,4),('sidecar',6,0,85)]])


class CounterTimelines(unittest.TestCase):
    def test_wall_includes_pause_and_excludes_partial_first_round(self):
        rows = [dict(round=5,decision='prep start',t=50,result={'prepMs':250}),
                dict(round=5,decision='starting battle',t=55),
                dict(round=6,decision='prep start',t=100,result={'prepMs':5000}),
                dict(decision='stop',t=120,error='The direction picker did not open'),
                dict(round=6,decision='starting battle',t=155,result={'activePrepMs':5000}),
                dict(decision='stop',screen='entrance',t=200)]
        doc = dict(rounds=[dict(round=i,activePrepMs=None,actions=4,budgetMs=50000,
                               excludedReasons=['handover'] if i==5 else ['stop']) for i in [5,6]])
        a,b = elapsed_table(rows,doc)
        self.assertIsNone(a['elapsedMs'])
        self.assertEqual(b['elapsedMs'],60000)
        self.assertEqual(b['interruptions'],['朝向选择未出现'])

    def test_detect_clock_resets_and_process_restarts(self):
        windows=[(1,20,'prep',7)]
        for frames in ([snapshot(2,1),snapshot(4,3,91)],
                       [snapshot(2,1),snapshot(4,0)],
                       [snapshot(2,1),snapshot(9,4)]):
            self.assertFalse(list(m.series(windows,frames,20)))

    def test_groups_core_share_and_member_working_sets(self):
        frames=[snapshot(2,1),snapshot(4,3),snapshot(7,3)]
        result=m.summarize(list(m.series([(1,8,'prep',6)],frames,20)))
        self.assertEqual(result['automation']['cpuMachinePercent']['mean'],2)
        self.assertEqual(result['vm']['cpuMachinePercent']['peak'],10)
        self.assertEqual(result['automation']['workingSetMiB']['mean'],929)
        self.assertIsNone(result['worker']['gpu3DPercent'])

    def test_final_boss_duplicate_does_not_double_count_or_imply_settlement(self):
        rows = [dict(round=15,decision='waiting for battle result',t=10)]
        rows.extend(dict(round=15,decision='boss timing',t=t,result={'phase':'end'}) for t in (80,81))
        windows,end=m.phases(rows,[15])
        self.assertIsNone(end)
        self.assertEqual(windows,[(12,78,'battle',15)])

    def test_phases_and_breaks(self):
        def ready(r,t):
            return dict(round=r,decision='starting battle',t=t,result={'activePrepMs':20000})
        def wait(r,t):
            return dict(round=r,decision='waiting for battle result',t=t)
        rows = [ready(5,42),wait(5,43),ready(6,99),wait(6,100),
                ready(7,160),wait(7,161),dict(decision='stop',t=175),
                ready(8,210),wait(8,210),ready(9,298),wait(9,298),dict(decision='match end',t=320)]
        windows,end=m.phases(rows,[6,7,9])
        self.assertEqual(end,320)
        self.assertEqual(windows,[(80,97,'prep',6),(102,137,'battle',6),
                                  (141,158,'prep',7),(279,296,'prep',9),(300,315,'battle',9)])
        frames=[snapshot(140,2),snapshot(142,4),snapshot(144,6)]
        samples=list(m.series(windows,frames,20))
        self.assertEqual([s[:2] for s in samples],[('other',None),('prep',7)])

if __name__=='__main__':
    unittest.main()
