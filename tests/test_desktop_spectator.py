"""Same-frame spectator vetoes. Synthetic pixels and read-only callbacks only."""
from pathlib import Path
import json
import os
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get('ARK_DESKTOP_REPLAY_ROOT',ROOT)).resolve()
sys.path.insert(0,str(APP/'tools'))
import desktop_hud
import desktop_probe
import desktop_recovery as recovery
import desktop_spectator as spectator
from desktop_prep_link import PrepLink
try:
    import numpy as np
except ImportError:
    np = None

MODE = 'mode_multi_abyss'


def tile(y=183):
    image = np.zeros((720,1280,3),np.uint8)
    image[y-43:y+21,17:90] = 193
    image[y-24:y-19,42:65] = 78
    image[y-12:y-6,43:66] = 78
    image[y+3:y+14,24:80] = 107
    return image


def frame(y=183):
    return NS(image=tile(y),rows=Mock(return_value=[NS(text='返回战场',score=.89)]),
              text=Mock(return_value='42'))


@unittest.skipUnless(np is not None,'Requires numpy for same-frame pixel tests')
class SpectatorTests(unittest.TestCase):
    @staticmethod
    def banner(cx):
        image=np.zeros((720,1280,3),np.uint8)
        image[609:645,497:783]=(153,130,31)
        y,x=np.ogrid[-7:8,-12:13]
        eye=(abs(x)/14 + (y/8)**2 <= 1) & ((x*x+y*y>=19) | (x*x+y*y<=5))
        image[619:634,cx-12:cx+13][eye]=(225,200,35)
        return image

    def test_narrow_banner_blocks_own_receipt_without_ocr(self):
        from desktop_ready import observe_boundary
        for cx in (527,533):
            f=NS(image=self.banner(cx),rows=Mock(),hit=lambda name:name=="Battle.MultiReadyWaiting")
            self.assertTrue(spectator.is_spectator(f))
            with self.assertRaisesRegex(RuntimeError,"观战"):
                observe_boundary(NS(Frame=lambda *args:f),None,NS(image=f.image),12)
            f.rows.assert_not_called()

    def test_narrow_banner_needs_panels_eye_and_contrast(self):
        for patch,color in (
                ((slice(609,645),slice(722,778)),0),
                ((slice(609,645),slice(501,584)),0),
                ((slice(619,634),slice(515,540)),(153,130,31)),
                ((slice(624,629),slice(525,530)),(153,130,31)),
                ((slice(621,632),slice(522,533)),(225,200,35))):
            image=self.banner(527)
            image[patch]=color
            self.assertFalse(spectator.narrow_banner(image))
        for image in (None,self.banner(527)[:-1],self.banner(527).astype(np.float32)):
            self.assertFalse(spectator.narrow_banner(image))

    def test_no_ocr_for_plain_frames_and_no_cross_frame_reuse(self):
        f=frame()
        for value in (0,155,255):
            f.image.fill(value)
            self.assertFalse(spectator.is_spectator(f))
        f.rows.assert_not_called()
        for y in (183,352,427):
            f.image=tile(y)
            with self.assertRaisesRegex(RuntimeError,'返回战场'):
                spectator.require_own(f)
        self.assertEqual(f.rows.call_count,3)
        f.rows.assert_called_with('Screen.Mode',roi=[5,110,107,402],only_rec=False,expected='^返回战场$')
        f.image.fill(0)
        self.assertFalse(spectator.is_spectator(f))
        self.assertEqual(f.rows.call_count,3)

    def test_only_exact_visible_label_vetoes(self):
        f=frame()
        for text,score in [('回到战场',1),('返回战场外',1),('返回战场',.84),('返回战场',float('nan'))]:
            f.rows.return_value=[NS(text=text,score=score)]
            self.assertFalse(spectator.is_spectator(f))
        f.rows.return_value=[NS(text='返回战场',score=.85)]
        self.assertTrue(spectator.is_spectator(f))

    def test_weak_label_requires_one_strong_padded_read_at_the_same_arrow(self):
        label=NS(text='返回战场',score=.84,box=(22,181,69,24))
        for text,score,blocked in [('返回战场',.90,True),('返回战场',.899,False),('返回战',1,False),
                                   ('返回战场',float('nan'),False),('返回战场',1.01,False)]:
            with self.subTest(text=text,score=score):
                f=frame()
                f.rows.side_effect=[[label],[NS(text=text,score=score)]]
                self.assertEqual(spectator.is_spectator(f),blocked)
                self.assertEqual(f.rows.call_count,2)
                f.rows.assert_called_with('Screen.Mode',roi=[20,179,73,28],only_rec=True,expected='^返回战场$')
        for extra in ([],[label,label]):
            f=frame()
            f.rows.side_effect=[[label],extra]
            self.assertFalse(spectator.is_spectator(f))

    def test_do_not_retry_missing_duplicate_or_misplaced_return_text(self):
        label=NS(text='返回战场',score=.84,box=[22,181,69,24])
        for change in (dict(text='返回战'),dict(score=.799),dict(box=None),dict(box=[22,350,69,24]),
                       dict(box=[62,181,41,24]),dict(box=[22,181,69,True]),dict(box=[22,181,69])):
            f=frame()
            f.rows.return_value=[NS(**(vars(label)|change))]
            self.assertFalse(spectator.is_spectator(f))
            f.rows.assert_called_once()
        f=frame()
        f.rows.return_value=[label,label]
        self.assertFalse(spectator.is_spectator(f))
        f.rows.assert_called_once()

    def test_probe_never_returns_ready_or_foreign_units(self):
        f=frame()
        reader=NS(read_mode=Mock(return_value=dict(modeId=MODE)),resolve_stage=Mock())
        snap=dict(screen='preparation',round=5,canReady=True)
        modules={'desktop_training':NS(read_frame=lambda f:None,TRAINING='training'),
                 'harness.screen.state':NS(screen_snapshot=lambda _:snap),
                 'harness.screen.read':NS(screen_integer=Mock())}
        with patch.dict(sys.modules,modules):
            result=desktop_probe.inspect_frame(f,reader)
            self.assertFalse(result['ready'])
            self.assertEqual(result['owned'],[])
            self.assertEqual(result['scene'],'spectator')
            self.assertIn('返回战场',result['message'])
            reader.resolve_stage.assert_not_called()
            reader.read_mode.return_value=dict(modeId='mode_single_20')
            snap['screen']='readyWaiting'
            self.assertNotEqual(desktop_probe.inspect_frame(f,reader)['scene'],'spectator')
            f.rows.assert_called_once()

    def test_both_ready_reads_and_panel_close_veto_before_clock(self):
        f=frame()
        flow=NS(Frame=lambda _,im:im,integer=int)
        with patch.dict(sys.modules,{'harness.core.modes':NS(MODE_BY_LABEL={'终极模拟':MODE})}):
            for previous in (None,50):
                with self.assertRaisesRegex(RuntimeError,'观战'):
                    recovery._joint_ready_clock(flow,f,MODE,0,None,previous)
            with self.assertRaisesRegex(RuntimeError,'观战'):
                recovery._close_ready_panel(flow,None,NS(image=f),5,Mock(),None,mode=MODE)
        f.text.assert_not_called()

    def test_joint_observe_veto_restores_hook_and_passes_through_battle(self):
        for device,mode in [('pc',MODE),('adb',MODE),('adb','mode_multi_funny')]:
            f=frame()
            snap=dict(screen='preparation',round=3,canReady=True)
            original=Mock(return_value=NS(detail=dict(snapshot=snap)))
            nav=NS(analyze=original)
            owner=NS(req=dict(mode='joint',device=device),state=NS(mode_id=mode))
            session=NS(desktop_wait_owner=owner,_recognizers={'ArkNavigation':NS(active=nav)})
            def task(*args):
                nav.analyze(None,NS(image=f,custom_recognition_param='"snapshot"'))
                return NS(finished=lambda _:True)
            flow=NS(run_task=task,Frame=lambda _,im:im)
            recovery._install_ready(flow,Mock())
            with self.assertRaisesRegex(ValueError,'观战'):
                flow.run_task(NS(screen_recognizers=session),'Observe.Scene')
            self.assertIs(nav.analyze,original)
            snap['screen']='battle'
            flow.run_task(NS(screen_recognizers=session),'Observe.Scene')
            session.desktop_wait_owner=None
            snap['screen']='preparation'
            flow.run_task(NS(screen_recognizers=session),'Observe.Scene')
            f.rows.assert_called_once()

    def test_rank_recovery_rejects_before_hand_and_board_read(self):
        f=frame()
        reader=NS(read=Mock())
        live=NS(reader=reader,clock=object())
        live.read_observation=lambda **kw:live.reader.read(f)
        modules={'harness.screen.read':NS(integer=int),
                 'harness.screen.state':NS(screen_snapshot=lambda _:dict(screen='preparation'))}
        with patch.dict(sys.modules,modules), self.assertRaisesRegex(RuntimeError,'观战'):
            desktop_hud._capture(live,0,50,3,unsent=False)
        self.assertIs(live.reader,reader)
        reader.read.assert_not_called()

    def test_joint_takeover_checks_each_reader_capture_and_restores_callback(self):
        class Read:
            def read_observation(self, **kwargs):
                try:
                    return self.reader.read(self.frame)
                except RuntimeError:
                    # Simulate a native retry on a clean image after a rejection.
                    self.frame.image.fill(0)
                    self.frame.text.return_value = ''
                    self.frame.scene.return_value = 'preparation'
                    return self.reader.read(self.frame)

        class Session(PrepLink,Read):
            pass

        for device in ('adb','pc'):
            for entry in ('ReadScreen','Screen.ReadRoster','Screen.ReadPreparation'):
                for kind in ('own','watch','solo','current','cancel','left'):
                    attach = entry != 'Screen.ReadPreparation'
                    if not attach and kind in ('cancel','left','current'):
                        continue
                    with self.subTest(device=device,entry=entry,kind=kind):
                        w = Session()
                        joint = kind != 'solo'
                        w.req = dict(mode='joint' if joint else 'solo',device=device,modeId=MODE)
                        w.facts = dict(multi=joint,start='current' if not attach or kind=='current' else 'attach')
                        w.guard = NS(check=Mock())
                        w.state = NS(mode_id=MODE)
                        w.frame = frame()
                        w.frame.scene = Mock(return_value=None if kind=='left' else 'preparation')
                        if kind in ('own','cancel','left'):
                            w.frame.image.fill(0)
                        if kind=='cancel':
                            w.frame.text.return_value='取消准备'
                        original = Mock(return_value={})
                        w.reader = NS(read=original)
                        link = w._desktop_first_prep = object() if attach else None
                        reward = w._desktop_reward = object()
                        if kind in ('watch','cancel','left') or kind=='current' and entry=='Screen.ReadRoster':
                            with self.assertRaisesRegex(RuntimeError,'观战|已就绪|已离开整备'):
                                w.read_observation(entry=entry)
                            original.assert_not_called()
                        else:
                            w.read_observation(entry=entry)
                            original.assert_called_once_with(w.frame)
                        self.assertIs(w.reader.read,original)
                        self.assertIs(w._desktop_first_prep,link)
                        if attach:
                            self.assertIs(w._desktop_reward,reward)

    def test_information_panel_rejects_foreign_view_without_reviving_on_native_retry(self):
        for kind in ('matchInfo','closeMatchInfo'):
            for case in ('own','watch','solo','cancel','owner-changed','raised'):
                if case=='cancel' and kind=='closeMatchInfo':
                    continue
                with self.subTest(kind=kind,case=case):
                    f = frame()
                    if case in ('own','cancel','owner-changed','raised'):
                        f.image.fill(0)
                    if case=='cancel':
                        f.text.return_value='取消准备'
                    original = Mock(return_value=(1,1,1,1))
                    nav = NS(analyze=original)
                    owner = NS(req=dict(mode='solo' if case=='solo' else 'joint'))
                    session = NS(desktop_wait_owner=owner,_recognizers={'ArkNavigation':NS(active=nav)})
                    session.resource = NS(get_node_data=lambda _:dict(next=['Panel.CloseMatchInfo']))
                    args = NS(image=f,custom_recognition_param=json.dumps(kind))
                    override = {'untouched':{}}
                    def task(_,entry,options):
                        if case=='solo':
                            self.assertIs(options,override)
                        else:
                            self.assertEqual(options['Panel.OpenMatchInfo']['max_hit'],1)
                            for node in (*recovery._READY_PANELS,'Scene.ResumeFacing'):
                                self.assertFalse(options[node]['enabled'])
                        if case=='raised':
                            raise OSError('task failed')
                        if case=='owner-changed':
                            session.desktop_wait_owner=None
                        answer = nav.analyze(None,args)
                        if case in ('watch','cancel','owner-changed'):
                            self.assertIsNone(answer)
                            session.desktop_wait_owner=owner
                            f.image.fill(0)
                            f.text.return_value=''
                            self.assertIsNone(nav.analyze(None,args))
                            end = options['Panel.WaitMatchInfo']['next'][-1]
                            self.assertEqual(options[end]['action'],'DoNothing')
                            self.assertIsNotNone(nav.analyze(None,NS(custom_recognition_param=json.dumps(end))))
                        return answer
                    flow = NS(run_task=task,Frame=lambda _,im:im)
                    recovery._install_ready(flow,Mock())
                    def run():
                        return flow.run_task(NS(screen_recognizers=session),'Panel.InspectMatchInfo',override)
                    if case=='raised':
                        with self.assertRaisesRegex(OSError,'task failed'):
                            run()
                    elif case in ('watch','cancel','owner-changed'):
                        with self.assertRaisesRegex(RuntimeError,'观战|已就绪|已变化'):
                            run()
                        original.assert_not_called()
                    else:
                        self.assertEqual(run(),original.return_value)
                        original.assert_called_once()
                    self.assertIs(nav.analyze,original)
                    self.assertEqual(override,{'untouched':{}})


if __name__=='__main__':
    unittest.main()
