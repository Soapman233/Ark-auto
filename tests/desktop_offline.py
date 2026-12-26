"""Load the real desktop mixin, OCR resources and AlphaArk against stored frames only."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get('ARK_DESKTOP_REPLAY_ROOT', ROOT)).resolve()
FIXTURES = ROOT / '.runtime/ark-full/ArkHarness/logs/live'
sys.path.insert(0,str(BUNDLE/'tools'))
import desktop_worker as desk
from desktop_fastview import FastView
from desktop_probe import decode_frame


def exercise(temp, saved=None):
    sys.path.insert(0,str(desk.KIT))
    os.chdir(desk.KIT)
    os.environ.update(PATH=str(desk.KIT/'runtime')+os.pathsep+os.environ['PATH'],
                      OMP_NUM_THREADS='2',MKL_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1')
    if saved is None:
        path=next((FIXTURES/'strong/game00').glob('battle-layout-g00-r01*.png'))
        req=dict(device='adb',token='127.0.0.1:16384',mode='solo',modeId='mode_single_16',
                 commander='band_bonus',round=1,session='test',style='xiexu')
    else:
        req=json.loads((saved/'request.json').read_text(encoding='utf-8-sig'))
        assert req["device"]=="adb" and req["mode"]=="solo"
        path=next((saved/'live/alpha-ark/maa/on_error').glob('*_Command.Identify.png'))
    config=desk.prepare_config(req,temp,Path('C:/offline/adb.exe'))
    sys.argv=[sys.argv[0],'--attach','--config',str(config)]
    from harness.launch import parse_launch
    opts=parse_launch(live=True)
    from harness.config import settings
    from harness import live
    from harness.screen import capture
    from harness.core.modes import MULTI_MODES
    from harness.screen.native import OfflineController
    live.LOGS=temp/'logs'
    image=decode_frame(path)
    controller=OfflineController(image)
    assert controller.set_screenshot_use_raw_size(True)
    assert controller.post_connection().wait().succeeded
    build=capture.session

    def substitute(*args,**kwargs):
        kwargs.update(controller=controller,log_dir=temp/'ocr',save_on_error=False)
        return build(*args,**kwargs)

    def forbidden(*args,**kwargs):
        raise AssertionError('device access not allowed')

    class Replay(desk.DesktopLive,FastView,live.Live):
        multi_modes=MULTI_MODES
        def preparation_view(self,**kwargs):
            return self.observed

    Replay.req=req
    Replay.style=desk.select_style(req,json.loads(desk.STYLES.read_text('utf8')))
    Replay.report=desk.Report(temp,req)
    Replay.guard=desk.Guard(req,temp)
    desk.install_checks(Replay.guard)
    # This offline test never uses a real controller or the installation's stop files.
    Replay.guard.markers=(temp/'STOP',)
    options=settings('live')
    options.start=opts.start
    with patch.object(capture,'connect',forbidden),patch.object(capture,'session',substitute):
        sim=Replay(options)
        try:
            assert sim.controller is controller
            assert sim.backend.capabilities.adapter=='alpha-ark'
            sim.facts={'start':'attach','multi':False}
            sim.io_snapshot()
            assert sim.facts['screen']=='preparation'
            assert sim._verified_band==req['commander']
            print("stored image:",path.name,req["modeId"],"round",req["round"],sim._verified_band)
            if saved is not None:
                return
            # A different historical shop state exercises the actual inference path.
            rows=[json.loads(r) for r in (FIXTURES/'alpha-ark/game00/decisions.jsonl').read_text('utf8').splitlines()]
            row=next(r for r in rows if r.get('decision')=='prep' and r.get('state') is not None)
            sim.observed=row['state']
            sim.use_mode(sim.observed['config']['modeId'])
            sim.state.round=row['round']
            sim.state.band_id='band_bonus'
            sim.state._deadline=time.perf_counter()+99
            sim._shop_open=True
            sim.io_decide()
            print('historical R'+str(row['round']),row['action'],'=>',sim.row['action'],
                  sim.row.get('preferredName'),sim.row['inferMs'],'ms')
            assert sim.row['command']==sim.command
            assert sim.row['proposedAction']==row['action'] and sim.row['decisionSource']=='style'
            assert sim.row['preferredName']=='复奏' and sim.command==dict(name='buy',slot=0)
            # No second override in this round, even if the same state is shown again.
            sim.io_decide()
            assert sim.row.get('decisionSource')!='style'
        finally:
            sim.sc.close()

if __name__=='__main__':
    if len(sys.argv)>=3 and sys.argv[1]=="--child":
        exercise(Path(sys.argv[2]), Path(sys.argv[3]).resolve() if len(sys.argv)==4 else None)
    else:
        # Maa retains a native log handle until process exit.
        with tempfile.TemporaryDirectory(prefix='ark-desktop-replay-') as tmp:
            subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),'--child',tmp,*sys.argv[1:]],
                           check=True,timeout=60)
