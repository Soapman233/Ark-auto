"""Pure time-budget checks and simulated transitions. No device input."""
import unittest
from tempfile import TemporaryDirectory
import sys
from pathlib import Path
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import ladder
from ladder_budget import fits_layout, next_command

class Budget(unittest.TestCase):
    def test_no_deadline(self):
        self.assertEqual(next_command('sell',None,8),'sell')
        self.assertEqual(next_command('refresh',45,7),'refresh')
        self.assertTrue(fits_layout(None,11))

    def test_reserve(self):
        self.assertEqual(next_command('refresh',27,7),'end')
        self.assertEqual(next_command('buy',7,7),'ready')
        self.assertEqual(next_command('move',15,4,to_board=True),'move')
        self.assertEqual(next_command('move',15,4),'end')
        self.assertEqual(next_command('move',7,0,to_board=True),'move')
        self.assertFalse(fits_layout(20,8))
        self.assertTrue(fits_layout(25,8))
        self.assertTrue(fits_layout(5,0))

    def test_counterexamples(self):
        with self.assertRaises(ValueError):next_command('move',float('nan'),2)
        for left in (0,1,2,5):
            self.assertNotEqual(next_command('buy',left,0),'ready')

class Progress(unittest.TestCase):
    def test_scheduling_is_opt_in_limited_to_optimized_games(self):
        with patch.object(ladder.subprocess,'ABOVE_NORMAL_PRIORITY_CLASS',32768,create=True), \
             patch.dict(ladder.os.environ,{'ARK_MUMU_PRIORITY':'normal'}):
            self.assertFalse(ladder.worker_flags(ladder.Profile(),'new'))
            ladder.os.environ['ARK_MUMU_PRIORITY']='above'
            self.assertFalse(ladder.worker_flags(ladder.Profile(),'probe'))
            self.assertFalse(ladder.worker_flags(ladder.Profile('baseline'),'resume'))
            self.assertEqual(ladder.worker_flags(ladder.Profile(),'new'),32768)

    def test_court_uses_training_commander_only_for_new_solo(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            kit=root/'ark-full'/'ArkHarness'
            kit.mkdir(parents=True)
            original='live:\n  commander: null\n  multi: false\n'
            (kit/'config.yaml').write_text(original,encoding='utf8')
            with patch.object(ladder,'KIT',kit),patch.object(ladder,'WORK',root):
                config=ladder.prepare_config(False,court_opening=True)
                self.assertIn('commander: band_bonus',config.read_text())
                self.assertIn('commander: null',ladder.prepare_config(False).read_text())
                self.assertEqual((kit/'config.yaml').read_text(),original)
                with self.assertRaises(ladder.mumu_io.Paused):
                    ladder.prepare_config(True,court_opening=True)

    def test_wrong_result(self):
        z=dict(scene='result',level=16,outcome='hidden',confirmed=True,round=15)
        self.assertEqual(ladder.checked_result(z,16),'hidden')
        for override in (dict(confirmed=False),dict(level=15),dict(round=14),dict(scene='battle')):
            with self.assertRaises(ladder.mumu_io.Paused):ladder.checked_result({**z,**override},16)

    def test_no_skipping_or_non_solo(self):
        for z in (dict(scene='result',level=16,outcome='loss',confirmed=True,round=11),
                  dict(scene='lobby',hints=[]),dict(scene='difficulty',level=15),
                  dict(scene='shop')):
            d=Mock()
            with patch.object(ladder,'identify',return_value=z),self.assertRaises(ladder.mumu_io.Paused):
                ladder.advance(d,Mock(),17,prior=16)
            d.act.assert_not_called()

    def test_revalidate_same_level(self):
        d=Mock()
        frames=[dict(scene='result',level=17,outcome='main',confirmed=True,round=14,
                     texts=[dict(text='返回主页',x=1135,y=660)]),
                dict(scene='lobby',hints=['个人模拟已选中']),
                dict(scene='difficulty',level=17)]
        with patch.object(ladder,'identify',side_effect=frames):
            ladder.advance(d,Mock(),17,prior=17)
        self.assertEqual([c.args[0] for c in d.act.call_args_list],[[1135,660],[1140,658]])

    def test_verified_transition(self):
        d,v=Mock(),Mock()
        v.read.return_value='规程等级17'
        frames=[dict(scene='result',level=16,outcome='main',confirmed=True,round=14,
                     texts=[dict(text='返回主页',x=1135,y=660)]),
                dict(scene='lobby',hints=['个人模拟已选中']),
                dict(scene='difficulty',level=16),
                dict(scene='difficulty',level=17)]
        with patch.object(ladder,'identify',side_effect=frames):
            ladder.advance(d,v,17,prior=16)
        self.assertEqual([c.args[0] for c in d.act.call_args_list],[[1135,660],[1140,658],[1095,211]])
