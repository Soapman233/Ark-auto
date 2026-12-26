"""One supervised MuMu run. Execute with the verified ArkHarness portable Python."""
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STOP = ROOT / '.runtime' / 'STOP-MUMU'
KIT = Path(sys.executable).resolve().parents[1]
if KIT not in (ROOT/'.runtime'/name/'ArkHarness' for name in ('ark-kit','ark-full')):
    raise RuntimeError('需要用本地 ArkHarness 环境运行')
os.chdir(KIT)
os.environ['PATH'] = str(KIT / 'runtime') + os.pathsep + os.environ['PATH']
from harness.launch import parse_launch
launch = parse_launch(live=True)
from harness.live import Live, main, settings
from harness.core.errors import Stop
from harness.screen import shop
from harness.screen.read import ScreenRecognition
from harness.core.modes import MULTI_MODES
from harness.core.actions import ACT
from harness.planning.layout import calibrated_layout_tiles, plan_layout
sys.path.insert(0,str(ROOT/'tools'))
from ladder_budget import next_command, fits_layout
from ladder_performance import Profile, PerformanceMixin, install_battle_wait, install_field_budget
from ladder_placement import guard_placement
from ladder_inventory import InventoryMixin
from ladder_vision import install as install_vision
import ladder_adb

event = threading.Event()
level = int(os.environ['ARK_LADDER_LEVEL'])
private = os.environ.get('ARK_PRIVATE_ROOM') == '1'
profile = Profile(os.environ.get('ARK_PROFILE', 'lean'), int(os.environ.get('ARK_THREADS', '2')))
if (not private and not 16 <= level <= 20) or launch.start not in ('new', 'current', 'resume','probe'):
    raise ValueError('需要指定 N16 到 N20 的单局操作')
if private and (level!=0 or launch.start not in ('current','probe')):
    raise ValueError('仅支持从已加入的私人房开始')
cfg = settings('live')
device = settings('device')
if cfg.restart or cfg.multi != private or cfg.loop or cfg.games != 1 or device.address != '127.0.0.1:16384':
    raise ValueError('只允许 MuMu 0 号设备，单局，不重开')

# Check the body of the green confirmation button as well as its thin bottom stripe.
# The latter can be clipped when a 1080p frame is downscaled by MaaFramework.
_task = shop.run_task
def calibrated(tasker, name, overrides=None, *args, **kwargs):
    if name=='Shop.Buy':
        overrides={**(overrides or {}),
            'InScene.PurchaseConfirmation':dict(roi_offset=[-49,66,97,30],
              lower=[0,143,102],upper=[93,255,236],count=530),
            'Scene.ReopenPurchase':dict(enabled=False),
            'Shop.BuySlot':dict(post_delay=320,rate_limit=80),
            'Shop.BuyPopup':dict(post_delay=330)}
    if name=='Shop.RequestRefresh':
        overrides={**(overrides or {}),'Shop.RefreshKnown':dict(post_delay=300)}
    return _task(tasker,name,overrides,*args,**kwargs)
shop.run_task=calibrated

def guard():
    if STOP.exists():
        raise Stop('STOP-MUMU')
    top = ladder_adb.foreground(device.adb, device.address, direct=profile.optimized)
    resumed = [s for s in top.splitlines() if b'topResumedActivity=' in s]
    if len(resumed) != 1 or b' com.hypergryph.arknights/' not in resumed[0]:
        raise Stop('官服明日方舟不在前台')

def watch():
    while not event.wait(.45):
        try:
            guard()
        except Exception as e:
            print('STOP:',e,flush=True)
            event.set()

if profile.optimized:
    from harness.screen import flow
    if not private:
        from ladder_shop_identity import install as install_shop_identity
        from harness.screen import board_read
        from ladder_inventory import install_level_reader
        install_level_reader(board_read)
        install_shop_identity()
        install_field_budget(profile.model_threads)
    install_battle_wait(flow, KIT, private)
    from ladder_idle import install as install_idle
    install_idle(flow, KIT, private)
    class SessionBase(InventoryMixin, Live):
        pass
else:
    SessionBase = Live


class TimedLive(PerformanceMixin, SessionBase):
    profile = profile
    vision = install_vision() if profile.optimized else None
    _estimate = None
    _refresh_base = None
    fast_reads = 0
    full_reads = 0

    def io_result(self):
        super().io_result()
        # The solo pipeline returns to the lobby by default. Preserve the
        # terminal screen for an independent level and outcome check.
        if not private and self.facts.get('limit'):
            event.set()

    def io_battle(self):
        # A second snapshot can already be the lobby. Consume the native
        # battle-exit observation while it still carries the result.
        if private:
            return super().io_battle()
        from harness.live import TIMEOUT_MS
        from harness.screen.flow import wait_battle_result
        self.state.disarm_prep_clock()
        rnd = self.state.round
        self.log(dict(screen=self.facts['screen'],round=rnd,decision='waiting for battle result'))
        receipt = wait_battle_result(self.tasker, self.slots['buttons'], rnd,
                                     TIMEOUT_MS, self.boss_clock(rnd))
        if receipt is None:
            self.save()
            return
        after = receipt['after']
        self.publish('phase', phase=after['screen'], battleEnded=True)
        if after['screen'] in ('matchCompleted','matchInterrupted') and after.get('result'):
            self._observation = after
            self.io_result()

    def io_phase_entry(self, entry, override=None):
        if not private and entry == 'Scene.ExitResult' and self.facts.get('limit'):
            self.facts['phaseNode'] = 'Live.Done'
            return
        return super().io_phase_entry(entry, override)

    def io_refresh(self):
        super().io_refresh()
        self._reuse_shop()

    def io_buy(self):
        super().io_buy()
        if not self.facts.get('purchaseMerge'):
            self._reuse_shop()

    def _reuse_shop(self):
        # Only the next observation can consume this state. A purchase that
        # could have changed the roster invalidates the snapshot.
        current=self.observed
        if (not self.state.dirty_areas and not self.state.shop_level_uncertain
                and current.get('unread') is not None and current['match']['round']==self.state.round
                and current['self'].get('deployCount')==self.track.deployed_chess_count()
                and current['self'].get('canReady') and current['self']['shop'].get('slots')):
            self._refresh_base=current

    def read_observation(self, *, screen_tasks=None, entry='ReadScreen'):
        base,self._refresh_base=self._refresh_base,None
        original=self.reader.read
        fast=False
        def read_current(frame):
            nonlocal fast
            if (frame.scene()=='preparation' and not frame.hit('Shop.DismissibleDetails')
                    and not frame.hit('Shop.ConfirmLevelText')):
                obs=ScreenRecognition(self.reader).read_shop_update(frame,base,self.reader.read_mode(frame))
                if obs is not None:
                    fast=True
                    return obs
            return original(frame)
        if (base is not None and entry=='Screen.ReadPreparation' and not self.state.dirty_areas
                and self.state.round==base['match']['round'] and self.state.round<14):
            self.reader.read=read_current
        t=time.perf_counter()
        try:
            return super().read_observation(screen_tasks=screen_tasks,entry=entry)
        finally:
            self.reader.read=original
            self.fast_reads+=int(fast)
            self.full_reads+=int(not fast)
            self._last_read={'incremental':fast,'ms':round((time.perf_counter()-t)*1000,1)}

    def log(self,row):
        if row.get('decision')=='prep':
            row['screenTiming']=getattr(self,'_last_read',None)
        if row.get('decision')=='starting battle':
            row.setdefault('result',{}).update(fastReads=self.fast_reads,fullReads=self.full_reads)
            row['result']['performance'] = self.round_telemetry()
            self.fast_reads=self.full_reads=0
        super().log(row)
    def run(self,games,**kwargs):
        guard()
        if private and self.flow('observe').get('screen')!='privateRoom':
            raise Stop('请先手动加入私人房，无需匹配')
        ten=os.getenv("ARK_COURT_TEN")=="1"
        if not ten and os.getenv("ARK_COURT_NINE")!="1":
            return super().run(games,**kwargs)
        if private or self.backend.capabilities.adapter!='strong':
            raise Stop('仅支持 Strong 独立模拟加载四合院模型')
        if launch.start=='new' and cfg.commander!='band_bonus':
            raise Stop('四合院训练策略要求复奏开局，未启动模拟')
        from ladder_court import Advisor
        advisor=Advisor(ten=ten)
        try:
            advisor.connect(self.backend,self.remaining_seconds)
            print('已加载 court-10 布阵评分与终局保护' if ten else
                  '已加载 court-09 confirm，按第 10 回合可见信息选择方案',flush=True)
            return super().run(games,**kwargs)
        finally:
            advisor.close()

    def use_mode(self, mode_id):
        if not (mode_id in MULTI_MODES if private else mode_id == f'mode_single_{level}'):
            raise Stop(f'规程不一致，期望 N{level}，读取到 {mode_id}')
        return super().use_mode(mode_id)

    def io_enter_briefing(self, entry):
        if private or self.facts['screen'] not in ('difficultySelection','briefing'):
            raise Stop('请先确认难度选择界面')
        guard()
        return super().io_enter_briefing(entry)

    def start_prep_timer(self, rnd, entered_at, remaining=None):
        super().start_prep_timer(rnd,entered_at,remaining)
        if private or not self._prep_timer or self._prep_timer[0]!=(self.state.game,rnd):
            return
        if os.environ.get('ARK_REHEARSE_CLOCK')=='1':
            seconds=self.gd.raw['config']['modes']['mode_multi_abyss']['rounds'][str(rnd)]['prepTime']
            self._estimate=self._prep_timer[1]+seconds

    def remaining_seconds(self):
        deadline=self.state._deadline if private else self._estimate
        return deadline-time.perf_counter() if deadline is not None else None

    @guard_placement
    def io_decide(self):
        super().io_decide()
        left=self.remaining_seconds()
        n=self.track.deployed_chess_count()
        proposed=self.command['name']
        strong=self.backend.capabilities.adapter=='strong'
        if proposed=='buy' and (left is None or left>20):
            sl=self.model_state['self']['shop']['slots'][self.command['slot']]
            if sl and sl.get('kind')=='chess' and len(self.track.hand)==10 and all(self.track.hand):
                # This client blocks even a third copy until a real slot is free.
                held=self.track.hand
                board_ids={p.id for p in self.track.board.values()}
                choices=[]
                for i,p in enumerate(held):
                    rec=self.gd.chess(p.id) or {}
                    if p.id==sl['id'] or p.id in board_ids or p.items or not rec or rec.get('isGolden'):
                        continue
                    pairs=sum(h.id==p.id for h in held)>1
                    choices.append((pairs,rec.get('tier',9),i))
                if choices and n and not self.state.dirty_areas:
                    i=min(choices)[2]
                    self.command={'name':'sell','uid':held[i].uid}
                    self.action=ACT['SELL']+i
                    self.row.update(proposedCommand=self.row['command'],command=self.command,
                                    action='sell'+str(i),actionId=self.action,decisionSource='hand_full')
                    self.facts.update(command='sell',moveVisits=0)
                    return
                if n:
                    verb='ready' if strong else 'end'
                    self.command={'name':verb}
                    self.model_state=self.backend.model_view(self.model_state,self.state)
                    self.row.update(proposedCommand=self.row['command'],command=self.command,
                                    action=verb,actionId=0 if strong else ACT['END'],decisionSource='hand_full')
                    self.facts.update(command=verb,moveVisits=0)
                    return
        if left is None:
            return
        chosen=next_command(proposed,left,n,to_board=(self.command.get('to') or {}).get('area')=='board',
                            boss=self.state.round in (self.gd.boss_round,self.gd.hidden_round))
        if strong and chosen=='end':
            chosen=proposed if left>14 else 'ready'
        self.row['timeLeftSec']=round(left,2)
        if proposed!=chosen:
            self.row.update(proposedActionId=self.row.pop('actionId',None),
                            proposedCommand=self.command,action=chosen,decisionSource='clock')
            self.command=self.row['command']={'name':chosen}
            self.facts.update(command=chosen,moveVisits=0)
            if chosen=='end':
                self.model_state=self.backend.model_view(self.model_state,self.state)

    def execute_end_layout(self, st, board, final, state, layout, receipts):
        left=self.remaining_seconds()
        if left is not None and self.track.deployed_chess_count():
            steps=plan_layout(self.track,state,layout,calibrated_layout_tiles(board))
            if not fits_layout(left,len(steps)):
                receipts['layout']={'actions':[],'skipped':'clock','moves':len(steps),'timeLeftSec':round(left,2)}
                return
        return super().execute_end_layout(st,board,final,state,layout,receipts)

if profile.optimized and not private:
    from ladder_recovery import install as install_recovery
    install_recovery(guard)

if __name__ == '__main__':
    guard()
    threading.Thread(target=watch,daemon=True).start()
    main(live_type=TimedLive,launch=launch,stop_event=event)
