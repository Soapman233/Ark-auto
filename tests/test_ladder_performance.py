"""Tests for the runtime profile, independently of a controller or model."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from ladder_performance import Profile, install_battle_wait, set_model_threads, PerformanceMixin
import mumu_display
import tempfile


class TestPerformance(unittest.TestCase):
    def test_display_guard_while_guest_running(self):
        active = dict(index='0',created_timestamp=117,is_process_started=True,is_android_started=True)
        with patch.object(mumu_display,'manager',return_value=active) as call:
            with self.assertRaises(RuntimeError):
                mumu_display.configure('lean')
            call.assert_called_once_with('info','-v','0')

    def test_display_backed_up_and_restored_once(self):
        old = dict(mumu_display.TARGET,max_frame_rate='200',resolution_mode='tablet.1')
        current = dict(old)
        def manager(command,*args):
            if command=='info':
                return dict(index='0',created_timestamp=117,is_process_started=False,is_android_started=False)
            for i, value in enumerate(args):
                if value=='-val':
                    current[args[i-1]] = args[i+1]
            return current.copy()
        with tempfile.TemporaryDirectory() as tmp, patch.object(mumu_display,'manager',side_effect=manager):
            path=Path(tmp)/'display.json'
            self.assertEqual(mumu_display.configure('lean',path),mumu_display.TARGET)
            self.assertEqual(mumu_display.configure('lean',path),mumu_display.TARGET)
            self.assertEqual(json.loads(path.read_text())['display'],old)
            self.assertEqual(mumu_display.configure('restore',path),old)
            self.assertFalse(path.exists())

    def test_profiles(self):
        self.assertEqual(Profile().model_threads, 2)
        self.assertEqual(Profile('lean', 1).environment()['OMP_NUM_THREADS'], '1')
        self.assertFalse(Profile().training_images(False))
        self.assertTrue(Profile('capture').training_images(False))
        self.assertTrue(Profile('baseline').training_images(False))
        self.assertFalse(Profile('baseline').training_images(True))
        self.assertEqual(Profile('baseline').model_threads, 4)
        with self.assertRaises(ValueError):
            Profile('lean', 8)
        with self.assertRaises(ValueError):
            Profile('unknown')

    def test_no_torch_for_alpha(self):
        backend = NS(capabilities=NS(adapter='alpha-ark'))
        with patch.dict(sys.modules, torch=None):
            self.assertIsNone(set_model_threads(backend,Profile()))

    def test_only_ordinary_wave(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/'resource/pipeline'
            folder.mkdir(parents=True)
            routes = ['Live.StopRequested','Scene.BattleExit','Battle.BossTiming']
            (folder/'BATTLE.json').write_text(json.dumps({
                'Battle.Wave': {'next':routes,'timeout':240000,'on_error':['Battle.WaitExpired']},
                'Battle.ResultText': {}}))
            for private, delay in [(True,900),(False,1100)]:
                original = Mock()
                flow = NS(run_task=original)
                install_battle_wait(flow, tmp, private)
                opts = {'Battle.WaitBattle':{'timeout':123}}
                flow.run_task('tasker','Battle.WaitBattle', opts)
                changed = original.call_args.args[2]
                self.assertEqual(changed['Battle.Wave']['rate_limit'], delay)
                self.assertEqual(changed['Ladder.Settling']['rate_limit'],450)
                self.assertEqual(changed['Ladder.Settling']['next'], routes)
                self.assertEqual(changed['Battle.Wave']['next'][0], 'Live.StopRequested')
                self.assertEqual(changed['Battle.WaitBattle']['timeout'],123)
                self.assertNotIn('Battle.Wave',opts)
                boss = {'Battle.BossTiming':{'enabled':True}}
                flow.run_task(None, 'Battle.WaitBattle', boss)
                self.assertIs(original.call_args.args[2],boss)
                flow.run_task(None, 'Battle.ReadyBattle', opts)
                self.assertIs(original.call_args.args[2],opts)
                for preview in ('Panel.InspectEnemies','Panel.InspectEnemiesScrolled'):
                    flow.run_task(None,preview,opts)
                    self.assertEqual(original.call_args.args[2]['Panel.OpenEnemyPreview']['max_hit'],2)
                    self.assertNotIn('Panel.OpenEnemyPreview',opts)

    def test_keep_receipts_and_one_keyframe_per_round(self):
        obj = PerformanceMixin()
        obj.profile, obj.vision = Profile(), None
        obj.track = NS(to_screen=lambda:{'self':{'board':[]}})
        obj.state, obj.a = NS(game=0,round=1), NS(multi=False)
        obj.gd = NS(boss_round=14, hidden_round=15)
        obj.screenshot, obj.log = Mock(return_value='frame.png'), Mock()
        obj.remaining_seconds = Mock(return_value=90)
        for rnd in [1,1,2,7,13,14,14,15]:
            obj.state.round = rnd
            obj.log_placement({'stageId':'test'})
        self.assertEqual(obj.log.call_count,8)
        self.assertEqual(obj.screenshot.call_count,3)
        self.assertEqual(obj.round_telemetry()['skippedLayoutPng'],5)
        self.assertEqual(obj.round_telemetry()['savedLayoutPng'],0)
        obj.state.game = 1
        obj.remaining_seconds.return_value = 20
        obj.log_placement({'stageId':'test'})
        obj.remaining_seconds.return_value = 40
        obj.a.multi = True
        obj.log_placement({'stageId':'test'})
        self.assertEqual(obj.screenshot.call_count,3)


if __name__ == '__main__':
    unittest.main()
