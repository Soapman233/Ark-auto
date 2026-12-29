"""Synthetic HUD inputs only. Offline models carry no input permission."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
sys.path.insert(0,str(Path(__file__).resolve().parent))
try:
    import cv2
    import numpy as np
except ImportError:
    cv2=None
if cv2 is not None:
    import ark_hud_replay as replay
    import ark_hud_review as review
    import test_ark_joint_video as fixture


@unittest.skipUnless(cv2 is not None,"Local vision environment required")
class Replay(unittest.TestCase):
    def setUp(self):
        case=fixture.JointVideo()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.fixtures()
        self.case=case
        self.root=case.root
        self.recipe=self.root/"recipe.json"
        self.labels=self.root/"labels.json"
        self.recipe.write_bytes(replay.encoded(case.spec))
        self.labels.write_bytes(replay.encoded(case.labels))

    def train(self):
        return replay.crossfit(self.root,self.recipe,self.labels,self.case.dest)

    def test_fold_boundaries_and_replay(self):
        seen=[]
        original=replay.fit
        def observe(rows,mode):
            seen.append({r["creator"] for r in rows})
            return original(rows,mode)
        with patch.object(replay,"fit",side_effect=observe):
            report=self.train()
        self.assertEqual(seen,[{"b","c"},{"a","c"},{"a","b"},{"a","b","c"}])
        self.assertEqual(report["totals"]["replay"]["n"],16)
        self.assertFalse(report["allDataRefitEvaluated"])
        self.assertEqual(len(report["history"]),4)
        self.assertEqual(report["history"][0]["replayed"],0)
        self.assertLessEqual(max(f["maxMultiplier"] for f in report["history"]),4)
        for name in ("first.json","model.json"):
            model=json.loads((self.case.dest/name).read_bytes())
            self.assertFalse(model["canClick"] or model["verifiedLive"])
            with self.assertRaises(ValueError):
                replay.parameters(dict(model,canClick=True))
        with self.assertRaises(ValueError):
            self.train()

    def test_difficult_frames_do_not_outweigh_other_games(self):
        a=dict(label="battle",creator="a",match="one")
        b=dict(a,match="two")
        c=dict(a,creator="b",match="three")
        rows=[a,a,b,c]+[dict(a,label=k) for k in replay.CLASSES if k!="battle"]
        w=replay.balanced(rows,[4]+[1]*(len(rows)-1))
        self.assertAlmostEqual(sum(w),1)
        self.assertAlmostEqual(w[0]/w[1],4)
        self.assertAlmostEqual(w[0]+w[1],w[2])
        self.assertAlmostEqual(sum(w[:3]),w[3])
        with self.assertRaises(ValueError):
            replay.balanced(rows,[5]*len(rows))

    def test_wrong_annotation_digest_and_held_author(self):
        bad=self.case.labels.copy()
        bad[0]=dict(bad[0],sha256="0"*64)
        with self.assertRaisesRegex(ValueError,"原始画面"):
            replay.hud.load_rows(self.root,self.case.spec,bad)
        self.recipe.write_bytes(replay.encoded(dict(self.case.spec,heldOutCreators=["a"])))
        with self.assertRaisesRegex(ValueError,"预留作者"):
            self.train()

    def test_similarity_threshold_and_time_separation(self):
        def row(value):
            return dict(signature=np.full((18,32,3),value,np.uint8))
        self.assertEqual(replay.near_rows([row(20)],[row(20),row(23),row(24)]),[0,1])
        self.train()
        with self.assertRaisesRegex(ValueError,"时间点重叠"):
            replay.temporal(self.root,self.recipe,self.labels,self.labels,self.case.dest,self.root/"score.json")

    def test_transition_and_plain_background_cannot_imply_ready(self):
        x=replay.describe(np.full((720,1280,3),175,np.uint8))
        params=np.zeros((len(x),4)),np.array([2.,0.,0.,0.])
        self.assertEqual(replay.classify(params,x),"unknown")
        x[0]=x[2]=2
        self.assertEqual(replay.classify(params,x),"unknown")

    def test_shortlist_keeps_rare_changes_and_spaces_review(self):
        def point(second, priority=1, margin=.1, digest=None):
            return dict(second=second,priority=priority,margin=margin,sha256=digest or str(second))
        rows=[point(5),point(6),point(17),point(22,0,.7),point(31),
              point(32,digest="22"),point(40),point(42,1,.05)]
        chosen=review.shortlist(rows,[0],3)
        self.assertEqual([row["second"] for row in chosen],[6,22,42])
        with self.assertRaises(ValueError):
            review.shortlist(rows,[],True)

    def test_counter_stroke_must_be_in_normal_or_boss_header(self):
        blank=np.zeros((720,1280,3),np.uint8)
        x=replay.describe_counter(blank)
        self.assertEqual(x[-1],0)
        b=np.zeros(4)
        b[replay.CLASSES.index("battle")]=1.
        params=(np.zeros((len(x),4)),b)
        self.assertEqual(replay.classify(params,x),"unknown")
        for center in (520,665,930):
            image=blank.copy()
            cv2.line(image,(center-3,32),(center+3,19),(255,255,255),2)
            image[18:31,center-16:center-10]=(190,220,40)
            self.assertFalse(replay.has_counter(image))
            image[18:31,center-16:center-10]=(25,150,235)
            self.assertEqual(replay.has_counter(image),center!=930)
            if center!=930:
                self.assertEqual(replay.classify(params,replay.describe_counter(image)),"battle")

    def test_counter_fit_identifies_version_and_rejects_mismatched_features(self):
        dest=self.root/"counts"
        report=replay.crossfit(self.root,self.recipe,self.labels,dest,counter=True)
        model=json.loads((dest/"first.json").read_bytes())
        self.assertEqual(report["version"],replay.COUNTER_VERSION)
        self.assertEqual(model["version"],report["version"])
        self.assertIs(replay.extractor(model["version"]),replay.describe_counter)
        self.assertEqual(len(replay.parameters(model)[0]),replay.BASE_DIM+1)
        with self.assertRaises(ValueError):
            replay.parameters(dict(model,version=replay.VERSION))
        with self.assertRaises(ValueError):
            replay.extractor("unknown")

    @staticmethod
    def dim_control(x=1166,y=102,r=8,*,cutout=True,cells=4):
        image=np.full((720,1280,3),50,np.uint8)
        image[19:37,628:690:2]=195
        cv2.circle(image,(x,y),r,(110,)*3,-1,cv2.LINE_AA)
        if cutout:
            for sign in (-1,1):
                cv2.line(image,(x-3,y-3*sign),(x+3,y+3*sign),(50,)*3,2,cv2.LINE_AA)
        for i in range(cells):
            left=x+(2+2*i)*r
            image[y-r+2:y+r-1,left:left+2*r:3]=100
        return image

    def test_dim_cancel_requires_icon_text_and_title(self):
        for r,x,y in ((8,1166,102),(9,1152,114)):
            image=self.dim_control(x,y,r)
            self.assertEqual(replay.describe_counter(image)[3],0)
            row=replay.describe_cancel(image)
            self.assertEqual((row[2],row[3],row[-1]),(0,2,1))
            image[:55]=0
            self.assertEqual(replay.describe_cancel(image)[-1],0)
        for image in (self.dim_control(cutout=False),self.dim_control(cells=0),
                      self.dim_control(cells=3),self.dim_control(1174,111,9)):
            self.assertFalse(replay._cancel_control(image))
        image=self.dim_control()
        image[94:111,1182:1246,0]=180
        self.assertFalse(replay._cancel_control(image))

    def test_cancel_cannot_override_transition_or_counter(self):
        image=self.dim_control()
        image[312:388,644:810]=(15,65,230)
        x=replay.describe_cancel(image)
        self.assertTrue(x[0])
        self.assertEqual((x[3],x[-1]),(0,0))
        image=self.dim_control()
        with patch.object(replay,"has_counter",return_value=True):
            x=replay.describe_cancel(image)
        self.assertEqual((x[3],x[-2],x[-1]),(0,2,0))
        weights=np.zeros((len(x),4))
        bias=np.zeros(4)
        bias[replay.CLASSES.index("battle")]=1.
        self.assertEqual(replay.classify((weights,bias),x),"battle")
        self.assertEqual(replay.classify((weights,bias),replay.describe_cancel(image)),"unknown")

    def test_cancel_model_requires_explicit_version_and_is_offline(self):
        dest=self.root/"cancel"
        report=replay.crossfit(self.root,self.recipe,self.labels,dest,cancel=True)
        self.assertEqual(report["version"],replay.CANCEL_VERSION)
        model=json.loads((dest/"first.json").read_bytes())
        self.assertIs(replay.extractor(model["version"]),replay.describe_cancel)
        self.assertEqual(len(replay.parameters(model)[0]),replay.BASE_DIM+2)
        for change in (dict(version=replay.COUNTER_VERSION),dict(version=replay.VERSION),
                       dict(canClick=True),dict(verifiedLive=True),dict(offline=False)):
            with self.assertRaises(ValueError):
                replay.parameters(dict(model,**change))

    def test_scan_outputs_only_review_suggestions(self):
        self.train()
        old=self.root/"old"
        replay.hud.train(self.root,self.recipe,self.labels,old,crossfit=True)
        skip=self.root/"skip.json"
        skip.write_bytes(replay.encoded([dict(cid="s1",second=0)]))
        args=(self.root,self.recipe,"s0",old/"model.json",self.case.dest/"first.json")
        with patch.object(replay,"classify",return_value="unknown"):
            report=review.scan(*args,skip,self.root/"first-scan.json")
            self.assertEqual(report["stats"],dict(frames=4,changed=4,abstained=4))
            self.assertTrue(report["requiresReview"] and report["offline"])
            self.assertFalse(report["verifiedLive"] or report["canClick"])
            self.assertEqual(len(report["items"]),1)
            self.assertNotIn("label",report["items"][0])
            self.assertEqual(review.scan(*args,self.labels,self.root/"excluded.json")["items"],[])
            with self.assertRaises(ValueError):
                review.scan(*args,skip,self.root/"first-scan.json")


if __name__=="__main__":
    unittest.main()
