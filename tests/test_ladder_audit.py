import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from ladder_audit import verdict
import ladder_verify


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.events=[dict(decision='match start',action=dict(mode='mode_single_17'))]
        self.events.extend(dict(decision='starting battle',round=i) for i in range(1,16))
        self.events.append(dict(decision='match end',result=dict(outcome='completed',passedRounds=15)))
        for r in self.events:
            r['mode']='auto'
        self.screen=dict(scene='result',confirmed=True,level=17,round=15,outcome='hidden')
        self.elapsed=[dict(round=i,budgetMs=65000,activeMs=46000,elapsedMs=47000) for i in range(1,16)]

    def check(self,pids=(1,)):
        return verdict(self.events,17,self.screen,pids,self.elapsed)

    def test_independent_evidence(self):
        self.assertTrue(self.check()['unattendedClear'])
        self.assertFalse(self.check(())['unattendedClear'])
        self.assertFalse(self.check((1,2))['unattendedClear'])
        for override in (dict(level=18),dict(round=14),dict(confirmed=False),dict(outcome='loss')):
            self.assertFalse(verdict(self.events,17,{**self.screen,**override},[1],self.elapsed)['unattendedClear'])

    def test_excludes_restart_missing_or_duplicate(self):
        for data in (self.events[1:], self.events[:-1], self.events[:10]+self.events[11:],
                     self.events[:10]+self.events[9:], self.events[:10]+[dict(decision='stop',mode='auto')]+self.events[10:]):
            self.assertFalse(verdict(data,17,self.screen,[1],self.elapsed)['unattendedClear'])

    def test_automatic_recovery_does_not_reset_budget(self):
        self.events.insert(9,dict(decision='prep recovery',mode='auto',result=dict(reason='picker_missing')))
        self.elapsed[8]['elapsedMs']=91000
        check=self.check()
        self.assertTrue(check['unattendedClear'])
        self.assertFalse(check['rehearsalWithinBudget'])
        self.assertEqual(check['overBudget'],[9])
        self.assertEqual(check['recoveries'],{'picker_missing':1})
        self.assertEqual(check['prepRecoveryCount'],1)
        self.assertEqual(check['autoPrepRecoveryCount'],1)

    def test_manual_recovery_invalidates_clear(self):
        for override in (dict(mode='manual'),dict(decisionSource='manual'),
                         dict(result={'manual':True}),dict(result={'source':'manual'})):
            event=dict(mode='auto',decision='prep recovery',result={'reason':'picker_missing'})
            self.events.insert(9,{**event,**override})
            check=self.check()
            self.assertFalse(check['unattendedClear'])
            self.assertEqual(check['prepRecoveryCount'],1)
            self.assertEqual(check['autoPrepRecoveryCount'],0)
            self.events.pop(9)
        self.events.insert(9,dict(mode='auto',decision='manual recovery'))
        self.assertFalse(self.check()['unattendedClear'])

    def test_advisor_selection_is_not_an_edit(self):
        self.events[9:9]=[
            dict(mode='auto',round=9,decision='prep',strong={'court9':dict(stage='record')}),
            dict(mode='auto',round=10,decision='prep',strong={'court9':dict(stage='selected',plan='relay')}),
            dict(mode='auto',round=10,decision='prep',command=dict(name='buy',slot=0),
                 strong=dict(court9=dict(stage='selected',plan='relay',changed=True),
                             action=dict(t='g.buy',slot=0)),result={'submitted':True}),
            dict(mode='auto',round=11,decision='prep',command=dict(name='ready'),
                 strong=dict(court9=dict(stage='selected',plan='relay',changed=True),
                             action=dict(t='g.move',uid=23)),result={'submitted':True},
                 placementGuard='cycle')]
        check=self.check()
        self.assertTrue(check['unattendedClear'])
        nine=check['court9']
        self.assertEqual(nine['stages'],{'record':1,'selected':3})
        self.assertEqual(nine['plans'],{'relay':3})
        self.assertEqual(nine['selectedRounds'],[10,11])
        self.assertEqual((nine['calls'],nine['selected'],nine['changed'],nine['applied']),(4,3,2,1))
        self.assertEqual(check['court10']['calls'],0)
        self.assertEqual(check['placementGuardCount'],1)
        self.assertEqual(check['placementGuard'],{'cycle':1})

    def test_ten_requires_matching_target_and_receipt(self):
        action=dict(t='g.move',uid=11,to=dict(area='board',row=9,col=6),dir='RIGHT')
        for direction,submitted in [('RIGHT',True),('LEFT',True),('RIGHT',False)]:
            self.events.insert(10,dict(mode='auto',decision='prep',round=10,
                strong=dict(court10=dict(stage='selected',plan='field',changed=True),action=action),
                command=dict(name='move',uid=11,to=action['to'],dir=direction),
                result=dict(submitted=submitted)))
        self.events.insert(-1,dict(mode='auto',decision='prep',round=15,
            strong=dict(court10=dict(stage='selected',plan='protect',changed=True),
                        action=dict(t='g.ready',ready=True)),command=dict(name='ready'),
            result=dict(submitted=True)))
        ten=self.check()['court10']
        self.assertEqual(ten['changedRounds'],[10,15])
        self.assertEqual(ten['changedByPlan'],{'field':3,'protect':1})
        self.assertEqual(ten['appliedByPlan'],{'field':1,'protect':1})

    def test_main_boss_enough_for_client_clear(self):
        self.events[-1]['result']['passedRounds']=14
        self.screen.update(round=14,outcome='main')
        self.assertTrue(self.check()['unattendedClear'])
        self.events[-1]['result']['outcome']='interrupted'
        self.assertFalse(self.check()['unattendedClear'])

    def test_loss_does_not_imply_missing_rounds(self):
        self.events[-1].update(result=dict(outcome='interrupted',passedRounds=12))
        del self.events[14:16]
        self.screen.update(round=12,outcome='loss')
        self.assertEqual(self.check()['issues'],['第 13 回合战败'])

    def test_progression_never_skips_failed_level(self):
        with patch.object(ladder_verify,'latest',side_effect=[3,3,4]), \
             patch.object(ladder_verify,'STOP') as stop, \
             patch.object(ladder_verify,'run_measured') as play:
            stop.exists.return_value=False
            play.side_effect=[dict(level=17,unattendedClear=True,screen={'confirmed':True}),
                              dict(level=18,unattendedClear=False)]
            self.assertFalse(ladder_verify.series(17,20))
            self.assertEqual([call.args for call in play.call_args_list],
                             [('game04',17,None),('game05',18,17)])

    def test_progression_requires_evidence(self):
        with patch.object(ladder_verify,'latest',return_value=4), \
             patch.object(ladder_verify,'audit',return_value={'level':17,'unattendedClear':False}), \
             patch.object(ladder_verify,'run_measured') as play:
            with self.assertRaises(ValueError):
                ladder_verify.series(18,20)
            with self.assertRaises(RuntimeError):
                ladder_verify.series(18,20,4)
            play.assert_not_called()

if __name__=='__main__':
    unittest.main()
