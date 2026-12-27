"""Exercise the actual navigation callbacks with synthetic frames and no device."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path.insert(0,str(APP/"tools"))
import desktop_recovery as live


class WaitClockTests(unittest.TestCase):
    def setUp(self):
        self.now=100.
        self.hits=[]
        self.owner=NS(state=NS(game=0,round=3,band_id="a",stage_id="m",mode_id="mode_multi_funny",
                               reconnecting=False),
                      gd=NS(mode_id="mode_multi_funny",mode={"rounds":{
                          str(i):dict(prepTime=65 if i<=3 else 95 if i<=5 else 195)
                          for i in range(1,15)}}))
        self.nav=NS(started_round=3,analyze=lambda ctx,argv:NS(detail=dict(snapshot=argv.image.snapshot)))
        self.session=NS(resource=NS(get_node_data=self.node),desktop_wait_owner=self.owner,
                        _recognizers={"ArkNavigation":NS(active=self.nav)})
        self.tasker=NS(screen_recognizers=self.session)
        self.guard=lambda:None
        mock=patch.object(live,"perf_counter",side_effect=lambda:self.now)
        mock.start()
        self.addCleanup(mock.stop)
        mode=patch.object(live,"_joint_mode",side_effect=lambda frame,expected:frame.read())
        mode.start()
        self.addCleanup(mode.stop)

    @staticmethod
    def node(name):
        if name in live._WAIT_PANELS:
            return dict(recognition=dict(type="And",param=dict(all_of=["panel","x"])),
                        action=dict(type="Click"),repeat=1,pre_delay=0,next=[],on_error=[])
        return dict(next=[])

    def simulate(self, events):
        def task(tasker,entry,options):
            for i,event in enumerate(events):
                self.now=event.get("at",100.)
                terminal=event.get("terminal",False)
                key="Scene.CloseOperator" if i==0 else "Scene.CloseMatchInfo"
                kind=({"battleRound":["later"]} if terminal else
                      options[key]["all_of"][-1]["custom_recognition_param"])
                rnd,seconds=event["rnd"],event.get("seconds")
                frame=NS(text=lambda name,**kw:rnd if name=="Round.Number" else seconds,
                         hit=lambda name:name==event.get("signal"),
                         read=event.get("read",lambda:None),
                         snapshot=dict(round=rnd,screen="preparation",canReady=True))
                arg=NS(image=frame,task_detail=NS(task_id=event.get("task",42)),
                       custom_recognition_param=json.dumps(kind))
                result=self.nav.analyze(None,arg)
                if not terminal and result:
                    self.hits.append(key)
            return NS(finished=lambda name:name=="Scene.BattleExit",nodes=[])
        flow=NS(Frame=lambda ctx,image:image,integer=lambda v,*a:v,run_task=task)
        live._install_ready(flow,lambda:self.guard())
        with patch("desktop_draft.record_draft_exit"):
            flow.run_task(self.tasker,"Battle.WaitBattle")

    def test_no_standard_hidden_round_or_bad_round_limit(self):
        for old,rnd,seconds in ((14,15,50),(3,4,96),(3,3,66),(3,True,45)):
            with self.subTest(old=old,rnd=rnd),self.assertRaises(RuntimeError):
                self.nav.started_round=self.owner.state.round=old
                self.simulate([dict(rnd=rnd,seconds=seconds)])
            self.assertEqual(self.hits,[])

    def test_stale_panel_after_recognition_must_not_close(self):
        for mutate in (lambda:setattr(self.owner.state,"round",4),
                       lambda:setattr(self.owner.state,"reconnecting",True),
                       lambda:setattr(self.owner,"_desktop_ready_epoch",1),
                       lambda:setattr(self.session,"desktop_wait_owner",None),
                       lambda:setattr(self.owner.state,"band_id","b")):
            with self.subTest(change=mutate),self.assertRaises(RuntimeError):
                self.simulate([dict(rnd=4,seconds=25,read=mutate)])
            self.assertEqual(self.hits,[])
            self.owner.state.round=3
            self.owner.state.reconnecting=False
            self.owner.state.band_id="a"
            self.owner._desktop_ready_epoch=0
            self.session.desktop_wait_owner=self.owner

    def test_close_time_counts_through_final_guard(self):
        def read():
            self.guard=lambda:setattr(self,"now",101.2)
        with self.assertRaises(RuntimeError):
            self.simulate([dict(rnd=4,seconds=6,read=read)])
        self.assertEqual(self.hits,[])

    def test_earliest_panel_deadline_survives_terminal(self):
        self.simulate([dict(rnd=4,seconds=18),dict(rnd=4,seconds=17,at=102.),
                       dict(rnd=4,seconds=17,at=103.,terminal=True)])
        self.assertEqual(len(self.hits),2)
        link=self.owner._desktop_after_battle
        self.assertEqual(link[:3],(0,"mode_multi_funny",4))
        self.assertLessEqual(link[3]+link[4],118.)

    def test_clock_jump_or_task_change_denies_second_close(self):
        for second in (dict(rnd=4,seconds=19),dict(rnd=3,seconds=8),
                       dict(rnd=4,seconds=16,task=99),dict(rnd=4,seconds=15,at=113.1)):
            self.hits=[]
            with self.subTest(second=second),self.assertRaises(RuntimeError):
                self.simulate([dict(rnd=4,seconds=18),second])
            self.assertEqual(len(self.hits),1)

    def test_hidden_only_if_current_mode_contains_round_15(self):
        self.owner.state.round=self.nav.started_round=14
        self.owner.state.mode_id=self.owner.gd.mode_id="mode_multi_abyss"
        self.owner.gd.mode["rounds"]["15"]=dict(prepTime=215)
        self.simulate([dict(rnd=15,seconds=206),dict(rnd=15,seconds=204,at=101.,terminal=True)])
        self.assertEqual(len(self.hits),1)
        self.assertEqual(self.owner._desktop_after_battle[-1],204)

    def test_current_wave_keeps_wait_and_next_round_has_fresh_clock(self):
        self.simulate([dict(rnd=3,signal="Battle.InProgress"),
                       dict(rnd=4,seconds=90,at=115.,terminal=True)])
        self.assertEqual(len(self.hits),1)
        self.assertEqual(self.owner._desktop_after_battle[-2:],(115.,90))

    def observe(self,screen,folded,device="adb"):
        self.owner.req=dict(mode="joint",device=device,modeId="mode_multi_funny")
        def hit(key):
            self.hits.append(key)
            return folded
        frame=NS(snapshot=dict(screen=screen,round=4,canReady=True),hit=hit)
        def task(*a):
            self.nav.analyze(None,NS(custom_recognition_param='"snapshot"',image=frame))
            return NS(finished=lambda name:name=="Observe.Observed")
        flow=NS(run_task=task,Frame=lambda ctx,image:image)
        live._install_ready(flow,self.guard)
        original=self.nav.analyze
        try:
            flow.run_task(self.tasker,"Observe.Scene")
        finally:
            self.assertIs(self.nav.analyze,original)

    def test_folded_or_conflicting_decision_blocks_both_routes(self):
        for link in (None,(0,"mode_multi_funny",4,100.,18)):
            self.owner._desktop_after_battle=link
            for screen in ("decisionCollapsed","preparation"):
                with self.assertRaisesRegex(ValueError,"折叠决策"):
                    self.observe(screen,True)
                self.assertIs(self.owner._desktop_after_battle,link)
        self.assertEqual(self.hits,["Screen.ReturnToDecision"]*2)

    def test_only_mobile_standard_preparation_needs_the_extra_anchor(self):
        for screen in ("disconnect","matchCompleted","matchInterrupted","equipmentSelection"):
            self.observe(screen,True)
        self.observe("preparation",True,"pc")
        self.assertEqual(self.hits,[])
        self.observe("preparation",False)
        self.assertEqual(self.hits,["Screen.ReturnToDecision"])

    def test_both_passive_probes_reject_folded_prep_before_linking_a_timer(self):
        from contextlib import nullcontext
        from desktop_phase_watch import _fresh
        from desktop_prep_link import _draft_hud

        def hit(key):
            self.hits.append(key)
            return key == "Screen.ReturnToDecision"

        def recognize(_,label,probe):
            self.assertEqual(label,"ArkNavigation")
            probe.analyze(None,NS(image=NS(hit=hit)))
            return nullcontext()

        self.owner.tasker=self.tasker
        self.owner.guard=NS(check=self.guard)
        self.owner.state.check_prep_time=lambda reason:None
        self.owner.req=dict(mode="joint",device="adb")
        session=NS(run=lambda *a:NS(finished=lambda name:True),task_recognition=recognize)
        mocks={"harness.screen.native":NS(Frame=lambda ctx,image:image),
               "harness.screen.read":NS(integer=int),
               "harness.screen.session":session,
               "harness.screen.state":NS(screen_snapshot=lambda frame:dict(screen="preparation",round=3,canReady=True))}
        with patch.dict(sys.modules,mocks):
            with self.assertRaisesRegex(RuntimeError,"折叠决策"):
                _fresh(self.owner,3)
            with self.assertRaisesRegex(RuntimeError,"折叠决策"):
                _draft_hud(self.owner,(0,"mode_multi_funny",3,None))
        self.assertEqual(self.hits,["Screen.ReturnToDecision"]*2)
        self.assertIsNone(getattr(self.owner,"_desktop_first_prep",None))


if __name__=="__main__":
    unittest.main()
