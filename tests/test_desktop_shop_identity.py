"""Proof of joint shop identity on in-memory screenshots. Never issue device input."""
import json
from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path[:0]=[str(APP/"tools"),str(KIT)]
MODE="mode_multi_funny"
import desktop_shop


class JointShopTests(unittest.TestCase):
    def setUp(self):
        self.order=NS(reader=NS(mode_id_hint=MODE),expected_round=7)
        self.mode=NS(text="标准模拟",score=.98)
        self.seconds="34"
        self.frame=NS(rows=lambda *a,**kw:[self.mode],text=lambda *a,**kw:self.seconds,hit=lambda *a:False)

    def test_popup_requires_valid_selection(self):
        self.assertFalse(desktop_shop._shop_window(self.order,self.frame,True))
        self.assertFalse(desktop_shop._shop_window(self.order,self.frame,False))

    def test_reward_and_paid_each_need_visible_current_mode(self):
        for reward in (True,False):
            for mode,score in (("入门协议",1),("标准模拟",.94),("险境模拟",1),("标准模拟",1.01)):
                with self.subTest(reward=reward,mode=mode,score=score):
                    self.mode.text,self.mode.score=mode,score
                    shop=NS(shop_status=lambda f:(7,2,4),shop_reward_phase=lambda f:reward)
                    order=NS(reader=self.order.reader,reward_kind="chess" if reward else None,
                             expected_round=7,expected_price=0 if reward else 2)
                    self.frame.rows=lambda key,**kw:([self.mode] if key=="Screen.Mode" else
                                     [] if reward else [NS(text="2",score=1)])
                    self.assertFalse(desktop_shop._joint_target(shop,order,self.frame,7,2,4,dict(priceROI=[])))
                    self.assertTrue(order._shop_blocked)

    def test_timer_rejects_increased_or_unreliable_seconds(self):
        for invalid in ("35","216","3","0","4.5","1O","",None,True,9):
            with self.subTest(invalid=invalid):
                self.seconds="34"
                order=NS(reader=self.order.reader)
                self.assertTrue(desktop_shop._shop_window(order,self.frame,False))
                self.seconds=invalid
                self.assertFalse(desktop_shop._shop_window(order,self.frame,True))
                self.seconds="33"
                self.assertFalse(desktop_shop._shop_window(order,self.frame,True))

    def test_local_timer_only_shortens_and_never_revives(self):
        now=[12.]
        owner=NS(reader=self.order.reader,guard=NS(check=lambda:None),state=NS(mode_id=MODE,round=7),
                 gd=NS(mode={"rounds":{"7":{"prepTime":80}}}),prep_deadline=lambda:19.)
        self.order._shop_owner=owner
        with patch.object(desktop_shop,"perf_counter",side_effect=lambda:now[0]):
            self.assertTrue(desktop_shop._shop_window(self.order,self.frame,False))
            self.assertEqual(self.order._shop_clock[-1],19)
            now[0]=16.
            self.assertFalse(desktop_shop._shop_window(self.order,self.frame,True))


def replay(prior=False):
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      ARK_HARNESS_CONFIG=str(ROOT/"runs/desktop/joint034-live-01-c/config.yaml"),
                      OMP_NUM_THREADS="2",MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",
                      OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    sys.argv=sys.argv[:1]
    os.chdir(KIT)
    from harness.config import settings
    from harness.catalog import load
    from harness.screen import capture,commander,shop
    from harness.screen.native import OfflineController
    from desktop_worker import install_checks
    from desktop_probe import decode_frame
    import desktop_text
    import ladder_recovery
    import desktop_shop

    files={"start":"joint034-r1","buy":"joint034-buy","tutorial":"training034-f40",
           "early":"joint034-r9late","wrongRound":"joint034-r4c"}
    images={k:decode_frame(ROOT/".runtime/trial10"/(name+".png")) for k,name in files.items()}
    def substitute(base,sub,x,y,w,h):
        img=images[base].copy()
        img[y:y+h,x:x+w]=images[sub][y:y+h,x:x+w]
        return img
    for name in ("start","buy"):
        images[name+"Training"]=substitute(name,"tutorial",120,10,144,50)
    images["clockJump"]=substitute("buy","early",1096,21,101,54)
    if not prior and hasattr(desktop_shop,"_CAPACITY"):
        for label, filename, sha in (
              ("Full","1404500.jpg","753a31007eddce6d36c1184fe40c065492d4ea4253dc4448654d13bcf3bb7b87"),
              ("Equipment","2408500.jpg","66a47459ab4d9b54bba6609b001f6c99784fcbb93b040dadf4d00687fee81ba0")):
            path=ROOT/"runs/desktop/assessment101/coverage-guard/44208031153"/filename
            assert sha256(path.read_bytes()).hexdigest()==sha
            files[label]=filename
            images[label]=decode_frame(path)
            for base in ("start","buy"):
                images[base+label]=substitute(base,label,430,500,420,45)

    class Static(OfflineController):
        captures=0
        def screencap(self):
            self.captures+=1
            return images[self.after if self.inputs else self.before]
        def click(self,x,y,*args):
            self.inputs.append([x,y])
            return len(self.inputs)<=2
        def touch_down(self,contact,x,y,*args):
            return self.click(x,y)
        def touch_up(self,*args):
            return True

    ctrl=Static(images["start"])
    ctrl.before,ctrl.after,ctrl.inputs="start","buy",[]
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    cases={}
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
          patch.object(capture,"connect",side_effect=AssertionError("no devices")),
          patch.object(commander,"build_card_templates",return_value=None)):
        session=capture.session(controller=ctrl,catalog=settings("paths").catalog,log_dir=Path(tmp))
        tasker,reader=session.tasker,session.reader
        guard=NS(pc=False,check=lambda:None)
        install_checks(guard)
        assert desktop_text.warm_joint(tasker)["shopWarm"]
        native=desktop_shop._joint_target
        seen=[]
        def trace(module,order,frame,*args,**kwargs):
            result=native(module,order,frame,*args,**kwargs)
            seen.append(dict(popup=kwargs.get("popup",False),passTarget=result,
                             mode=[[r.text,round(r.score,4)] for r in frame.rows(
                                 "Screen.Mode",roi=[140,16,94,35],only_rec=True)],
                             clock=frame.text("Screen.PrepSeconds",min_score=.95)))
            return result
        catalog=load()
        def test(label,before,after,mode=MODE,budget=65):
            ctrl.before,ctrl.after,ctrl.inputs=before,after,[]
            ctrl.captures=0
            blocked=False
            seen.clear()
            reader.mode_id_hint,reader.shop_level_hint,reader.band_id_hint=mode,1,"band_amiya"
            deadline=perf_counter()+budget
            caps=[]
            owner=NS(reader=reader,guard=guard,state=NS(mode_id=mode,round=1),
                     gd=catalog.for_mode(mode),
                     prep_deadline=lambda:deadline,start_prep_timer=lambda rnd,at,left:caps.append([rnd,round(left,3)]))
            if not prior:
                # This frame test calls buy_slot directly. Supply the same R1
                # quote to both callbacks, independent of the OCR under test.
                import desktop_shop_debit as debit
                if hasattr(debit,"current_purchase"):
                    card=dict(kind="chess",id="chess_char_1_10_a",price=2,sold=False)
                    view=dict(match=dict(round=1),self=dict(funds=4,
                              shop=dict(level=1,slots=[card],rewardPhase=False)))
                    owner.observed=owner.model_state=view
                    owner.clock,owner.track=None,NS()
                    owner.command=dict(name="buy",slot=0)
                    owner.row=dict(commandId=label,decision="prep",command=owner.command,round=1,state=view)
                    owner.state=NS(mode_id=mode,round=1,clock_round=1,game=1,actions=0,shop_level=1,
                                   stage_id="act3autochess_m01",band_id="band_amiya")
                    binding=debit._Binding(owner.state,reader,owner.track,owner.row,dict(owner.command),None)
                    owner._debit_order=debit.Pending(debit.quote(view,0),label,debit._turn(owner.state),
                                                      owner.clock,deadline,view,1,0,binding)
            tasker.screen_recognizers.desktop_wait_owner=owner
            started=perf_counter()
            try:
                with patch.object(desktop_shop,"_joint_target",side_effect=trace):
                    receipt=shop.buy_slot(tasker,reader,0,expected_id="chess_char_1_10_a",
                                          expected_price=2,expected_round=1)
                assert receipt["submitted"] is True and len(ctrl.inputs)==2
                status="submitted"
            except ladder_recovery._NoPurchaseInput as exc:
                assert not ctrl.inputs
                status="operatorFull" if getattr(ladder_recovery,"_OperatorFull",None) is type(exc) else "noInput"
            except ladder_recovery._SelectedOnly as exc:
                assert len(ctrl.inputs)==1
                status="selectedOnly"
                blocked=getattr(exc,"blocked",False)
            except RuntimeError as exc:
                if label!="priorPopup" or "商店已有待确认的购买" not in str(exc):
                    raise
                assert not ctrl.inputs
                status="pending"
            finally:
                tasker.screen_recognizers.desktop_wait_owner=None
            cases[label]=dict(before=before,after=after,expectedMode=mode,inputs=ctrl.inputs,
                              status=status,localBudgetSec=budget,appliedClockBounds=caps,blocked=blocked,
                              captures=ctrl.captures,elapsedMs=round((perf_counter()-started)*1000,1),
                              targetReads=len(seen),
                              uniqueHudReads=list({json.dumps(i,sort_keys=True):i for i in seen}.values()))
            print(label,status,cases[label]["uniqueHudReads"],flush=True)
            return status

        assert test("valid","start","buy")=="submitted"
        assert test("wrongRound","start","wrongRound")=="selectedOnly"
        a=test("wrongMatch","start","buy","mode_multi_normal")
        b=test("trainingBefore","startTraining","buy")
        c=test("trainingAtPopup","start","buyTraining")
        assert (a,b,c)==(("submitted",)*3 if prior else ("noInput","noInput","selectedOnly"))
        assert test("clockJump","start","clockJump")==("submitted" if prior else "selectedOnly")
        assert test("localCutoff","start","buy",budget=2)==("submitted" if prior else "noInput")
        if not prior:
            cap,=cases["valid"]["appliedClockBounds"]
            assert cap[0]==1 and 0<cap[1]<=19
            if hasattr(desktop_shop,"_BLOCKED"):
                assert {name for name,c in cases.items() if c["blocked"]}=={"trainingAtPopup","clockJump"}
                for name in ("trainingAtPopup","clockJump"):
                    assert cases[name]["targetReads"]==2 and cases[name]["captures"]==2,cases[name]
            if hasattr(desktop_shop,"_CAPACITY"):
                assert test("fullBefore","startFull","buy")=="operatorFull"
                assert cases["fullBefore"]["captures"]==1 and not cases["fullBefore"]["inputs"]
                assert test("fullAtPopup","start","buyFull")=="selectedOnly"
                assert cases["fullAtPopup"]["captures"]==2 and cases["fullAtPopup"]["blocked"]
                # The existing equipment obstruction check is independent of the new veto.
                with patch.object(desktop_shop,"_capacity_veto",return_value=False):
                    equipment=test("equipmentBaseline","startEquipment","buyEquipment")
                assert equipment=="noInput"
                assert test("equipmentOnly","startEquipment","buyEquipment")==equipment
                assert test("cleanAfterFull","start","buy")=="submitted"
                if hasattr(desktop_shop,"_PENDING"):
                    assert test("priorPopup","buy","buy")=="pending"
                    assert cases["priorPopup"]["captures"]==1 and not cases["priorPopup"]["inputs"]
        ctrl.before,ctrl.after,ctrl.inputs="start","buy",[]
        recovery={}
        for mode in (MODE,"mode_multi_normal"):
            reader.mode_id_hint=mode
            recovery[mode]=desktop_shop.clear_paid_shop(NS(tasker=tasker,reader=reader),
                                         dict(round=1,slot=0,shopLevel=1,fundsBefore=4))
        assert not ctrl.inputs and recovery[MODE] and recovery["mode_multi_normal"]==prior,recovery
    out=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment050"))/"shop"
    out.mkdir(exist_ok=True,parents=True)
    target=out/("prior.json" if prior else "source.json" if APP==ROOT else "bundle.json")
    target.write_text(json.dumps(dict(deviceInputs=0,offline=True,live=False,cases=cases,files=files,recovery=recovery,
                injected="Training copies the training label. ClockJump copies R10 timer. Full and Equipment paste real archived warning bands into scripted views. Budgets, modes and all transitions are scripted."),indent=2,ensure_ascii=False)+"\n",encoding="utf8")


if __name__=="__main__":
    if sys.argv[1:] in (["--frames"],["--prior"]):
        replay("--prior" in sys.argv)
    else:
        unittest.main()
