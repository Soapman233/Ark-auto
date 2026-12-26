"""Offline safeguards and regression checks; this test never contacts ADB."""
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import field
from field_learning import fit, predict
from field_vision import Vision, normalized


class Guards(TestCase):
    def test_navigation_checks(self):
        for scene, obs in [('shop',{'level':15}), ('difficulty',{'level':14}), ('unknown',{})]:
            with self.assertRaises(RuntimeError):
                field.check_step('start15',{'scene':scene, 'observation':obs})
        with self.assertRaises(RuntimeError):
            field.check_step('solo',{'scene':'lobby','observation':{}})
        field.check_step('start15',{'scene':'difficulty','observation':{'level':15}})

    def test_no_retap_or_out_of_scope_input(self):
        before = {'id':'a','scene':'difficulty','observation':{'level':15},'width':1920,'height':1080}
        with tempfile.TemporaryDirectory() as d, patch.object(field, 'FIELD',Path(d)), \
                patch.object(field,'capture',return_value=b'fake'),patch.object(field,'save',return_value=before), \
                patch.object(field,'record',return_value=before),patch.object(field,'foreground'), \
                patch.object(field.time,'sleep'),patch.object(field,'adb') as adb:
            with self.assertRaisesRegex(RuntimeError, '点击一次'):
                field.step(None, 'start15')
            adb.assert_called_once_with('shell','input','tap','1719','984')
            self.assertIsNone(json.loads(Path(d,'actions.jsonl').read_text())['after'])
            self.assertFalse(Path(d,'step.lock').exists())

    def test_broken_confirmation_stops(self):
        first={'scene':'difficulty','observation':{'level':15},'width':1920,'height':1080}
        second={**first,'observation':{'level':14}}
        with tempfile.TemporaryDirectory() as d, patch.object(field,'FIELD',Path(d)), \
                patch.object(field,'capture',return_value=b'fake'), patch.object(field,'record',side_effect=[first,second]), \
                patch.object(field.time,'sleep'),patch.object(field,'adb') as adb:
            with self.assertRaises(RuntimeError):
                field.step(None,'start15')
            adb.assert_not_called()

    def test_foreground(self):
        with patch.object(field,'adb',return_value=b'topResumedActivity=ActivityRecord{abc u0 other.app/.Home t1}'):
            with self.assertRaises(RuntimeError):
                field.foreground()

    def test_reprise_constraints(self):
        obs={'level':15,'candidate':'复奏','repriseButton':True,'seconds':9}
        for key,value in [('level',16),('candidate','昆图斯'),('repriseButton',False),('seconds',5),('seconds',90)]:
            with self.assertRaises(RuntimeError):
                field.check_step('confirm-reprise',{'scene':'strategy','observation':{**obs,key:value}})

    def test_scene_model(self):
        im = np.zeros((720,1280,3),dtype=np.uint8)
        a,b=im.copy(),im.copy()
        a[:100]=255
        b[600:]=255
        with tempfile.TemporaryDirectory() as d:
            path=Path(d,'sample.npz')
            fit([('a','terminal','m1',a),('b','shop','m1',b)],path)
            self.assertEqual(predict(a,path)['scene'],'terminal')
            self.assertEqual(predict(b,path)['scene'],'shop')
            self.assertEqual(predict(im,path)['scene'],'unknown')

    def test_recheck_first_session(self):
        files=list((ROOT/'field').glob('*.png'))
        opening={'215f4356d0ea45d49bb144372f773f56':'strategy','7e7b5b57418b4ca5b1d4437fc61f12a4':'shop',
                 '8d8bc60daf22418587980f0018aa70a4':'difficulty','3e21a153c2014902b5db46fe37ffac2c':'briefing'}
        if not set(opening).issubset({f.stem for f in files}):
            self.skipTest('no local N15 captures')
        v=Vision()
        for uid, scene in opening.items():
            im,_,_=normalized((ROOT/'field'/(uid+'.png')).read_bytes())
            tag, obs=v.observe(im)
            self.assertEqual(tag,scene)
            self.assertEqual(obs['level'],15)
            if tag=='shop':
                self.assertEqual(obs['strategy'],'昆图斯')
                self.assertEqual([obs[k] for k in ('hp','gold','slots','round','shop')],[24,4,8,1,1])
                self.assertEqual(obs['cards'],['随身身份牌（1）','杰克（2）','慕斯（2）','艾丝黛尔（2）'])
            if tag=='strategy':
                self.assertNotIn('strategy',obs)
                self.assertEqual(obs['candidate'],'复奏')
                self.assertEqual(obs['seconds'],9)
                field.check_step('confirm-reprise',{'scene':tag,'observation':obs})
