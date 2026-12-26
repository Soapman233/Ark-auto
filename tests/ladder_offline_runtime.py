"""Integration smoke test in each portable interpreter. Never opens a real controller."""
from pathlib import Path
import sys
import os
import time
import json
import tempfile
import subprocess
import runpy
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))


def check():
    kit = Path(sys.executable).resolve().parents[1]
    sys.path.insert(0,str(kit))
    sys.argv = [str(ROOT/'tools/ladder_worker.py'), '--config', os.environ['ARK_HARNESS_CONFIG'], '--probe']
    m = runpy.run_path(sys.argv[0], run_name='ladder_offline')
    import numpy as np
    from PIL import Image
    from harness.screen.native import OfflineController
    from harness.screen import flow, capture
    from harness.live import Live
    tmp = Path(os.environ['BENCH_DIR'])
    ids = [1797743936069,1797743966904]
    def load_frame(number):
        with Image.open(ROOT/f'.runtime/live-steps/{number}.png') as im:
            return np.asarray(im.convert('RGB').resize((1280,720)))[:,:,::-1].copy()
    first, last = map(load_frame,ids)

    class Replay(OfflineController):
        def __init__(self):
            super().__init__(first)
            self.events = []

        def screencap(self):
            self.events.append(time.perf_counter())
            if len(self.events) <= 3:
                return first
            if len(self.events) <= 5:
                return result_frame
            return last

    # Trigger the stock end-of-wave text branch on demand. Reuse a real
    # screenshot and a stock color test for this one signal in the test only.
    result_frame = first.copy()
    result_frame[0:10,0:10] = (2,37,191)
    emulator = Replay()
    assert emulator.set_screenshot_use_raw_size(True)
    assert emulator.post_connection().wait().succeeded
    real_session = capture.session
    def session(*args,**kw):
        kw.update(controller=emulator, log_dir=tmp, save_on_error=False)
        return real_session(*args, **kw)
    def forbidden(*a, **kw):
        raise AssertionError('real device calls are forbidden')
    cfg = m['cfg']
    cfg.start = 'current'
    with patch.object(capture,'connect',forbidden), patch.object(capture,'session',session):
        live = m['TimedLive'](cfg)
        try:
            assert isinstance(live, Live)
            if m['private']:
                assert live._threads is None
            else:
                assert live._threads['intra'] == 2
            tasker = live.tasker
            original = flow.run_task
            recorder = flow.NavigationRecognition({}, 'wait-battle',None,None)
            recorder.started_round = 1
            # Override stock timeouts and inject the fixture only for this replay.
            def timed(tasker, entry, override=None):
                return original(tasker,entry,{**(override or {}),
                    'Battle.WaitBattle':{'timeout':6000},
                    'Battle.ResultText':dict(recognition='ColorMatch',roi=[0,0,10,10],
                         method=4,lower=[191,37,2],upper=[191,37,2],count=90)})
            emulator.events.clear()
            with patch.object(flow, 'run_task', timed):
                flow.run_navigation(tasker, recorder, 6000)
            intervals = [round(b-a,2) for a,b in zip(emulator.events,emulator.events[1:])]
            print(json.dumps(dict(kit=kit.parent.name, steps=recorder.steps, times=intervals,
                             snapshot=recorder.snapshot['screen'], threads=live._threads)),flush=True)
            assert 'Battle.Wave' in recorder.steps and 'Ladder.Settling' in recorder.steps
            assert recorder.snapshot['screen']=='preparation'
            assert len(intervals) >= 5
            assert max(intervals[1:3]) >= (.8 if m['private'] else 1.0)
            assert .37 <= intervals[4] < .86
            assert getattr(live.reader, 'rack_samples', None) is None
        finally:
            live.sc.close()


def both():
    import ladder
    from ladder_performance import Profile
    for name in ('ark-kit','ark-full'):
        private = name == 'ark-kit'
        kit = ROOT/'.runtime'/name/'ArkHarness'
        with tempfile.TemporaryDirectory(prefix='ladder-replay-') as temp:
            with patch.object(ladder,'KIT',kit), patch.object(ladder,'WORK',Path(temp)):
                cfg = ladder.prepare_config(private)
            env = dict(os.environ,ARK_HARNESS_CONFIG=str(cfg),ARK_PRIVATE_ROOM=str(int(private)),
                       ARK_LADDER_LEVEL='0' if private else '17',BENCH_DIR=temp,**Profile().environment())
            subprocess.run([str(kit/'runtime/python.exe'),'-B','-X','utf8',str(Path(__file__).resolve()),'--child'],
                           cwd=temp,env=env,check=True,timeout=45)


if __name__=='__main__':
    if sys.argv[1:]==['--child']:
        check()
    else:
        both()
