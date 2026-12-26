"""Offline solo wave tests. No emulator or game client is required."""
from pathlib import Path
import json
import sys
import tempfile
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import ladder_idle as idle
from ladder_performance import install_battle_wait


ROUTES = ['Live.StopRequested','Multi.Spectating','Battle.JointDefense',
          'Scene.BattleExit','Battle.BossTiming','[JumpBack]Scene.CloseMatchInfo',
          '[JumpBack]Scene.CloseEnemyPreview','[JumpBack]Scene.CloseOperator']
PIPELINE = {idle.WAVE: dict(next=ROUTES,rate_limit=650,timeout=240000,
                            on_error=['Battle.WaitExpired']), 'Battle.ResultText':{}}


class IdleWait(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kit = Path(tmp.name)
        folder = self.kit/'resource/pipeline'
        folder.mkdir(parents=True)
        (folder/'BATTLE.json').write_text(json.dumps(PIPELINE))
        self.call = Mock()
        self.native = Mock()
        self.frame = Mock()
        self.nodes = {'Battle.BadgeTop','Battle.BadgeBottom'}
        self.frame.hit.side_effect = self.nodes.__contains__
        self.rec = NS(action='wait-battle',boss_timing=None)
        self.flow = NS(run_task=self.call, NavigationRecognition=NS(analyze=self.native),
                       Frame=Mock(return_value=self.frame))
        install_battle_wait(self.flow, self.kit, False)
        idle.install(self.flow, self.kit, False)

    def recognize(self, kind, now):
        argv = NS(custom_recognition_param=json.dumps(kind),image=NS(shape=(720,1280,3)))
        with patch.object(idle.time, 'monotonic', return_value=now):
            return self.flow.NavigationRecognition.analyze(self.rec,None,argv)

    def test_fast_path_avoids_ocr_but_heartbeat_fires(self):
        self.assertTrue(self.recognize('idleProbe',10))
        self.assertTrue(self.recognize('idleProbe',12))
        self.assertIsNone(self.recognize('idleProbe',13))
        self.assertIsNone(self.recognize('idleSettle',13))
        self.assertFalse(any(c.args[0] in ('Battle.ResultText','Scene.CloseOperator')
                             for c in self.frame.hit.call_args_list))
        self.nodes.add('Battle.ResultText')
        self.assertTrue(self.recognize('idleProbe',12+idle.HEARTBEAT))
        self.assertTrue(self.recognize('idleSettle',12+idle.HEARTBEAT))

    def test_changed_hud_forces_checks_even_before_deadline(self):
        self.assertTrue(self.recognize('idleProbe',10))
        self.assertIsNone(self.recognize('idleProbe',11))
        self.nodes.clear()
        self.assertTrue(self.recognize('idleProbe',11.1))
        self.assertTrue(self.recognize('idleSettle',11.1))

    def test_boss_stop_and_snapshot_preserved(self):
        self.rec.boss_timing = NS(data={})
        self.nodes.clear()
        self.nodes.add('Battle.LeaderHud')
        self.assertTrue(self.recognize('idleProbe',10))
        self.assertIsNone(self.recognize('idleProbe',10.65))
        self.rec.boss_timing.data['endedAt']=11.2
        self.assertTrue(self.recognize('idleProbe',11.3))
        self.assertTrue(self.recognize('idleSettle',11.3))
        for kind in ('bossTiming','snapshot',{'screens':['preparation']}):
            self.assertIs(self.recognize(kind,11.4),self.native.return_value)
        self.assertEqual(self.native.call_count,3)
        for boss in (True, False):
            opts = {idle.TIMING:dict(enabled=boss),idle.WAIT:dict(timeout=6789)}
            self.flow.run_task(None,idle.WAIT,opts)
            overrides = self.call.call_args.args[2]
            self.assertNotIn(idle.WAVE,opts)
            self.assertEqual(overrides[idle.WAVE]['next'][:2],['Live.StopRequested',idle.TIMING])
            self.assertEqual(overrides[idle.WAVE]['rate_limit'],650 if boss else 1100)
            self.assertEqual(overrides[idle.EXIT]['all_of'],[idle.PROBE,'Scene.BattleExit'])
            self.assertEqual(overrides[idle.SETTLE]['next'],ROUTES)
            self.assertEqual(overrides[idle.SETTLE]['on_error'],['Battle.WaitExpired'])
            self.assertEqual(overrides[idle.WAIT]['timeout'],6789)

    def test_no_changes_outside_solo_or_for_conflicting_override(self):
        flow = NS(run_task=self.call)
        idle.install(flow, self.kit, True)
        self.assertIs(flow.run_task,self.call)
        installed = self.flow.run_task
        idle.install(self.flow, self.kit, False)
        self.assertIs(installed,self.flow.run_task)
        for entry in (idle.WAIT, 'Battle.StartBattle'):
            opts = {idle.WAVE: dict(rate_limit=123)}
            self.flow.run_task(None,entry,opts)
            self.assertIs(self.call.call_args.args[2],opts)
        unknown = {idle.WAVE:dict(next=ROUTES+['New.Exit'])}
        self.assertFalse(idle.overrides(unknown,False))


def replay():
    """Optional A/B with the portable interpreter and two saved frames.

    .runtime/ark-full/ArkHarness/runtime/python.exe -B -X utf8 tests/test_ladder_idle.py --replay
    """
    import os
    import time
    kit = ROOT/'.runtime/ark-full/ArkHarness'
    if Path(sys.executable).resolve().parent != kit/'runtime':
        raise SystemExit('Use the ark-full portable Python for --replay')
    sys.path.insert(0, str(kit))
    os.environ['PATH'] = str(kit/'runtime') + os.pathsep + os.environ['PATH']
    import numpy as np
    from PIL import Image
    from harness.screen.native import OfflineController
    from harness.screen import capture, flow

    def read_frame(number):
        with Image.open(ROOT/f'.runtime/live-steps/{number}.png') as source:
            return np.asarray(source.convert('RGB').resize((1280,720)))[:,:,::-1].copy()

    wave, prep = map(read_frame, (1797743936069,1797743966904))

    class Replay(OfflineController):
        def screencap(self):
            samples.append((time.perf_counter(),time.process_time()))
            return wave if len(samples) <= 15 else prep

    samples = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
            patch.object(capture,'connect',side_effect=AssertionError('offline only')), \
            patch('harness.screen.commander.build_card_templates',return_value=None):
        capture.configure_tasker(Path(folder))
        controller = Replay(wave)
        assert controller.set_screenshot_use_raw_size(True)
        assert controller.post_connection().wait().succeeded
        tasker = capture.session(controller=controller,log_dir=Path(folder)).tasker
        install_battle_wait(flow, kit, False)
        for optimized in (False,True):
            if optimized:
                idle.install(flow,kit,False)
            recorder = flow.NavigationRecognition({},'wait-battle',None,None)
            recorder.started_round = 1
            samples.clear()
            flow.run_navigation(tasker,recorder,6000)
            assert 'Battle.Wave' in recorder.steps and recorder.snapshot['screen']=='preparation'
            assert len(samples)==16
            # Skip the initial wave recognition/model warmup. Stop at the first
            # preparation capture, before OCR interprets that final frame.
            wall = samples[-1][0] - samples[1][0]
            cpu = samples[-1][1] - samples[1][1]
            print(json.dumps(dict(optimized=optimized,steps=recorder.steps,
                  seconds=round(wall,3),cpuSeconds=round(cpu,3),
                  cpuMachinePercent=round(100*cpu/wall/os.cpu_count(),2))),flush=True)


if __name__ == '__main__':
    if sys.argv[1:]==['--replay']:
        replay()
    else:
        unittest.main()
