"""Attach only to an existing PC joint game. Never enter matchmaking."""
from pathlib import Path
import os, re, sys, threading, time

root=Path(__file__).resolve().parents[1]
kit=root/'.runtime/ark-full/ArkHarness'
work=root/'.runtime/ladder'
if Path(sys.executable).resolve()!=kit/'runtime/python.exe':
    raise SystemExit('请用本地 ArkHarness Python 执行')
work.mkdir(exist_ok=True)
os.chdir(kit)
os.environ.update(PATH=str(kit/'runtime')+os.pathsep+os.environ['PATH'],
                  OMP_NUM_THREADS='2',MKL_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1',
                  OMP_WAIT_POLICY='PASSIVE',KMP_BLOCKTIME='0')
sys.path.insert(0,str(kit))
from harness.screen.device.win32 import windows,user,TARGET,selected_window,window_pid
import ctypes
from ctypes import wintypes

def run():
    user.SetProcessDPIAware()
    token=sys.argv[1]
    stage=sys.argv[2] if len(sys.argv)>2 else None
    if stage and not re.fullmatch(r'm[0-9]{2}',stage):
        raise SystemExit('地图编号无效')
    if list(windows().values())!=[token]:
        raise SystemExit('已选游戏窗口变更，未接管')
    os.environ[TARGET]=token
    h,p=selected_window()
    hwnd=wintypes.HWND(h)
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise SystemExit('请确认 Win32 游戏输入权限')
    import yaml
    cfg=yaml.safe_load((kit/'config.yaml').read_text(encoding='utf-8-sig'))
    cfg['device'].update(controller='win32',win32_input='seize',win32_ipc=False,ocr_provider='default')
    cfg['live'].update(mode='auto',multi=True,games=1,loop=False,restart=False,use_mumu=False,
                       commander=None,bond=None,save_battle_layout=False,backend='local',
                       policy='models/alpha-ark/econ-v0.3.0',recognition_overlay=False)
    for k in ('hud','doctor','recording'):
        cfg[k]['enabled']=False
    config=work/'pc-joint.yaml'
    config.write_text(yaml.safe_dump(cfg),encoding='utf8')
    sys.argv=[sys.argv[0],'--attach','--config',str(config)]
    if stage:
        sys.argv.extend(['--attach-stage',stage])
    from harness.launch import parse_launch
    launch=parse_launch(live=True)
    from harness.live import Live, main
    from harness.core.errors import Stop
    from harness.core.modes import MULTI_MODES
    event=threading.Event()
    stop=root/'.runtime/STOP-PC'
    def active():
        return (not stop.exists() and not user.IsIconic(hwnd) and window_pid(hwnd)==p
                and user.GetForegroundWindow()==h)
    def watch():
        while not event.wait(.16):
            if not active():
                print('停止标记或客户端失焦，停止操作')
                event.set()
    class Joint(Live):
        def run(self,games,**kw):
            if self.a.start!='attach' or not self.a.multi or games!=1 or self.a.loop:
                raise Stop('仅限接管正在进行的一局联合模拟')
            limit=time.monotonic()+250
            last=None
            while time.monotonic()<limit and active() and not event.is_set():
                screen=self.flow('observe').get('screen')
                if last!=screen:
                    print('观察',screen)
                    last=screen
                if screen=='preparation':
                    return super().run(1,**kw)
                if screen in ('privateRoom','matchCompleted','matchInterrupted','lobby','difficultySelection'):
                    break
                time.sleep(.45)
            raise Stop('未等到当前局的整备阶段')
        def use_mode(self, mode_id):
            if mode_id not in MULTI_MODES:
                raise Stop('未确认联合模拟')
            return super().use_mode(mode_id)
        def io_enter_briefing(self,entry):
            raise Stop('禁止开新局')
        def io_begin(self):
            raise Stop('禁止开新局')
        def io_multi_launch(self,entry):
            raise Stop('禁止开新局')
        def io_multi_briefing(self):
            raise Stop('禁止开新局')
        def io_decide(self):
            super().io_decide()
            deadline=self.state._deadline
            deployed=self.track.deployed_chess_count()
            if not deadline or not deployed:
                return
            seconds=deadline-time.perf_counter()
            proposed=self.command['name']
            self.row['timeLeftSec']=round(seconds,2)
            reserve=26 if self.state.round in (self.gd.boss_round,self.gd.hidden_round) else 12
            if proposed=='ready' or seconds>reserve or not self.model_state['self'].get('canReady'):
                return
            if (proposed=='move' and seconds>8 and
                    (self.command.get('to') or {}).get('area')=='board'):
                return
            self.command={'name':'ready'}
            self.row.update(proposedCommand=self.row['command'],command=self.command,
                            proposedAction=self.row['action'],action='ready',decisionSource='clock')
            self.facts.update(command='ready',moveVisits=0)
        def execute_end_layout(self,st,board,final,state,layout,receipts):
            deadline=self.state._deadline
            if deadline and self.track.deployed_chess_count():
                from harness.planning.layout import calibrated_layout_tiles,plan_layout
                steps=plan_layout(self.track,state,layout,calibrated_layout_tiles(board))
                if steps and deadline-time.perf_counter()<8+3.1*len(steps):
                    receipts['layout']={'actions':[],'skipped':'clock','moves':len(steps)}
                    return
            return super().execute_end_layout(st,board,final,state,layout,receipts)
        def io_result(self):
            super().io_result()
            event.set()
    if not active():
        raise Stop('游戏窗口未在前台或已要求停止')
    threading.Thread(target=watch,daemon=True).start()
    main(live_type=Joint,launch=launch,stop_event=event)

if __name__=='__main__':
    with (work/'pc-joint.log').open('a',encoding='utf8',buffering=1) as log:
        sys.stdout=sys.stderr=log
        try:
            print('PC 单局接管',time.strftime('%H:%M:%S'))
            run()
        except Exception:
            import traceback
            traceback.print_exc()
            raise SystemExit(1)
