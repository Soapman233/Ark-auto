"""Synthetic metadata and historical read-only review. Never connects to ADB."""
from hashlib import sha256
from importlib.util import find_spec
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0,str(APP/"tools"))
import desktop_supply_review as review
import desktop_supply_capture as capture
import desktop_supply_scene as scene

SID="2e671cc1ef09472b96a7da3bfb159996"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        redirected=patch.object(review,"ROOT",root)
        redirected.start()
        self.addCleanup(redirected.stop)
        self.folder=root/"runs/desktop/supply-samples"/SID
        self.folder.mkdir(parents=True)
        self.lines=[]
        self.info=dict(readOnly=True,deviceInputs=0,finished=True,reads=4,recorded=4,saved=3,
                       verifiedLive=False,elapsedMs=2011,bytes=3)
        for i,num in enumerate((0,0,1,2)):
            name=f"frame-{num:03d}.png"
            data=bytes([num%2])
            (self.folder/name).write_bytes(data)
            self.lines.append(dict(index=i+1,file=name,startMs=500*i,readMs=500*i+20,
                                   size=[1280,720],sha256=sha256(data).hexdigest()))
        self.save()

    def save(self):
        (self.folder/"sample.json").write_text(json.dumps(self.info))
        (self.folder/"frames.jsonl").write_text("".join(json.dumps(r)+"\n" for r in self.lines))

    def import_to_new(self):
        new=review.ROOT/"新 便携版"
        new.mkdir(exist_ok=True)
        with patch.object(review,"ROOT",new),patch.object(capture,"validated_size",return_value=[1280,720]), \
             patch.object(review,"checked_pixels"),patch.object(review,"offline_reader",side_effect=AssertionError):
            return review.import_session(str(self.folder/"sample.json"))

    def test_import_legacy_idempotent_and_local_only(self):
        del self.info["recorded"]
        self.info["reads"]+=1
        self.save()
        (self.folder/"other.txt").write_text("skip")
        first=self.import_to_new()
        self.assertTrue(first["imported"] and first["partial"])
        self.assertEqual(first["id"],SID)
        self.assertEqual(first["manifestSha"],review.manifest(SID)[1]["manifestSha"])
        self.assertEqual(self.import_to_new(),dict(first,imported=False))
        dest=review.ROOT/"新 便携版"/"runs/desktop/supply-samples"/SID
        self.assertEqual({p.name for p in dest.iterdir()},{r["file"] for r in self.lines}|{"sample.json","frames.jsonl"})
        for p in dest.iterdir():
            self.assertEqual(p.read_bytes(),(self.folder/p.name).read_bytes())

    def test_import_no_overwrite_on_id_collision_or_changed_destination(self):
        self.import_to_new()
        dest=review.ROOT/"新 便携版"/"runs/desktop/supply-samples"/SID
        original=(dest/"sample.json").read_bytes()
        with patch.dict(self.info,elapsedMs=2025):
            self.save()
            with self.assertRaises(review.Invalid):
                self.import_to_new()
        self.assertEqual(original,(dest/"sample.json").read_bytes())
        self.save()
        (dest/"frame-002.png").write_bytes(b"Q")
        with self.assertRaises(review.Invalid):
            self.import_to_new()
        self.assertEqual((dest/"frame-002.png").read_bytes(),b"Q")

    def test_import_bad_paths_rejected_before_access(self):
        file=str(self.folder/"sample.json")
        for bad in ("sample.json",file.replace(SID,".."),file.replace("supply-samples","runs"),
                    file+":data",file.replace(SID,"bad"),"//somehost/share/supply-samples/"+SID+"/sample.json",
                    "\\\\?\\C:\\supply-samples\\"+SID+"\\sample.json",str(self.folder/"frames.jsonl")):
            with self.subTest(bad=bad),patch.object(review,"regular",side_effect=AssertionError), \
                 self.assertRaises(review.Invalid):
                review.import_session(bad)

    def test_import_invalid_metadata_and_linked_frame(self):
        with patch.dict(self.lines[0],extra="unrelated"):
            self.save()
            with self.assertRaises(review.Invalid):
                self.import_to_new()
        self.save()
        os.link(self.folder/"frame-000.png",self.folder/"alias")
        with self.assertRaises(review.Invalid):
            self.import_to_new()

    def test_import_incomplete_copy_never_listed(self):
        frame=self.folder/"frame-002.png"
        frame.write_bytes(b"Q")
        with self.assertRaises(review.Invalid):
            self.import_to_new()
        dest=review.ROOT/"新 便携版"/"runs/desktop/supply-samples"
        self.assertEqual(list(dest.iterdir()),[])
        self.assertEqual(frame.read_bytes(),b"Q")

    def test_import_rechecks_manifest_before_publish(self):
        def change(folder,row):
            self.info["elapsedMs"]+=1
            self.save()
            return (folder/row["file"]).read_bytes()
        with patch.object(review,"image_bytes",side_effect=change),self.assertRaises((review.Invalid,PermissionError)):
            self.import_to_new()
        self.assertEqual(list((review.ROOT/"新 便携版"/"runs/desktop/supply-samples").iterdir()),[])

    def test_pending_import_is_a_hint_never_a_cleanup_instruction(self):
        self.assertFalse(review.listing()["pendingImports"])
        old=self.folder.parent/".import-older"
        old.mkdir()
        (old/"foreign").write_bytes(b"other process")
        info=review.listing()
        self.assertTrue(info["pendingImports"])
        self.assertEqual([x["id"] for x in info["samples"]],[SID])
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(review,"checked_pixels"):
            self.assertFalse(review.import_session(str(self.folder/"sample.json"))["imported"])
        self.assertEqual((old/"foreign").read_bytes(),b"other process")

    def test_flush_failure_aborts_before_publish(self):
        with patch.object(review.os,"fsync",side_effect=OSError("disk full")),self.assertRaises(OSError):
            self.import_to_new()
        self.assertEqual(list((review.ROOT/"新 便携版"/"runs/desktop/supply-samples").iterdir()),[])

    def test_concurrent_target_wins_even_when_empty(self):
        publish=review.publish_stage
        def race(stage,dst):
            dst.mkdir()
            publish(stage,dst)
        with patch.object(review,"publish_stage",side_effect=race),self.assertRaises(OSError):
            self.import_to_new()
        parent=review.ROOT/"新 便携版"/"runs/desktop/supply-samples"
        self.assertEqual(list(parent.iterdir()),[parent/SID])
        self.assertEqual(list((parent/SID).iterdir()),[])

    def test_rollback_never_removes_a_foreign_file_or_replacement(self):
        def replace(stage,dst):
            (stage/"frame-000.png").rename(stage/"moved")
            (stage/"frame-000.png").write_bytes(b"other frame")
            (stage/"frame-001.png").write_bytes(b"Q")
            (stage/"foreign").write_bytes(b"unrelated")
            raise OSError("unavailable")
        with patch.object(review,"publish_stage",side_effect=replace),self.assertRaises(OSError):
            self.import_to_new()
        parent=review.ROOT/"新 便携版"/"runs/desktop/supply-samples"
        stage,=parent.iterdir()
        self.assertTrue(stage.name.startswith(".import-"))
        self.assertEqual({f.name:f.read_bytes() for f in stage.iterdir()},
                         {"frame-000.png":b"other frame","frame-001.png":b"Q","foreign":b"unrelated","moved":b"\0"})

    def test_changed_after_publish_no_success_no_deletion(self):
        def changed(stage,dst):
            stage.rename(dst)
            (dst/"frame-001.png").write_bytes(b"Q")
        with patch.object(review,"publish_stage",side_effect=changed),self.assertRaises(review.Invalid):
            self.import_to_new()
        dst=review.ROOT/"新 便携版"/"runs/desktop/supply-samples"/SID
        self.assertEqual((dst/"frame-001.png").read_bytes(),b"Q")

    def test_force_exit_isolates_uncommitted_writes_and_keeps_the_source(self):
        # Only the isolated fixture process exits. No device, live history or CLI.
        program=r"""
import sys,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import desktop_supply_review as review
import desktop_supply_capture as capture
review.ROOT=Path(sys.argv[2])
capture.validated_size=lambda data,**kw:[1280,720]
review.checked_pixels=lambda data:None
sync,mark,publish=os.fsync,review.discard_on_close,review.publish_stage
fault=sys.argv[4]
writes=[]
def flush(fd):
    sync(fd)
    writes.append(fd)
    if fault=="copy" and len(writes)==3:
        os._exit(72)
def disposition(f,discard):
    if fault=="validated" and not discard:
        os._exit(72)
    mark(f,discard)
def commit(stage,dst):
    if fault=="pre":
        os._exit(72)
    publish(stage,dst)
    if fault=="post":
        os._exit(72)
os.fsync=flush
review.discard_on_close=disposition
review.publish_stage=commit
review.import_session(sys.argv[3])
"""
        source=self.folder/"sample.json"
        before={p.name:p.read_bytes() for p in self.folder.iterdir()}
        for fault in ("copy","validated","pre","post"):
            with self.subTest(fault=fault):
                root=review.ROOT/fault
                root.mkdir()
                proc=subprocess.run([sys.executable,"-B","-X","utf8","-c",program,
                                     str(APP/"tools"),str(root),str(source),fault],
                                    cwd=root,capture_output=True,timeout=15)
                self.assertEqual((proc.returncode,proc.stdout,proc.stderr),(72,b"",b""))
                with patch.object(review,"ROOT",root):
                    history=review.listing()
                    self.assertEqual(history["pendingImports"],fault!="post")
                    self.assertEqual([r["id"] for r in history["samples"]],[SID] if fault=="post" else [])
                    staged=[p for d in review.samples().glob(".import-*") for p in d.iterdir()]
                    # Windows marks each handle for deletion during copying.
                    # On POSIX os._exit leaves the fsynced prefix in the
                    # unpublished directory. It must not appear as a sample.
                    if os.name!="nt" and fault=="copy":
                        prefix={n:before[n] for n in ("sample.json","frames.jsonl","frame-000.png")}
                        self.assertEqual({p.name:p.read_bytes() for p in staged},prefix)
                    elif fault=="pre" or (os.name!="nt" and fault=="validated"):
                        self.assertEqual({p.name:p.read_bytes() for p in staged},before)
                    else:
                        self.assertEqual(staged,[])
                self.assertEqual({p.name:p.read_bytes() for p in self.folder.iterdir()},before)

    def test_listing_reads_only_metadata(self):
        with patch.object(review,"image_bytes",side_effect=AssertionError), \
             patch.object(review,"offline_reader",side_effect=AssertionError):
            self.assertTrue(review.listing()["samples"][0]["valid"])
        path,info,rows=review.manifest(SID)
        self.assertEqual(path,self.folder)
        self.assertFalse(info["partial"])
        self.assertEqual([r["index"] for r in rows],[1,3,4])
        self.assertEqual(rows[2]["sha256"],rows[0]["sha256"])

    def test_legacy_discarded_read_and_064_exact_count(self):
        self.info.pop("recorded")
        self.info["reads"]=5
        self.save()
        self.assertTrue(review.manifest(SID)[1]["partial"])
        self.info["recorded"]=5
        self.save()
        self.assertFalse(review.listing()["samples"][0]["valid"])
        with self.assertRaises(review.Invalid):
            review.manifest(SID)

    def test_unsupported_filesystem_date_does_not_hide_sessions(self):
        with patch.object(review,"datetime") as clock:
            for problem in (OSError,OverflowError,ValueError):
                clock.fromtimestamp.side_effect=problem
                result,=review.listing()["samples"]
                self.assertTrue(result["valid"])
                self.assertEqual(result["created"],"日期未知")

    def test_changed_timeline_on_same_image(self):
        name,digest=self.lines[0]["file"],self.lines[0]["sha256"]
        original=review.listing()["samples"][0]["manifestSha"]
        def edit(_):
            self.lines[1]["readMs"]+=1
            self.save()
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(
                review,"checked_pixels",side_effect=edit):
            with self.assertRaises(review.Invalid):
                review.preview(SID,name,digest)
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(review,"checked_pixels"):
            current=review.preview(SID,name,digest)
            self.assertNotEqual(current["manifestSha"],original)
            self.assertEqual(current["manifestSha"],review.listing()["samples"][0]["manifestSha"])

    def test_malformed_counts_and_foreign_sessions(self):
        for field,wrong in (("readOnly",False),("verifiedLive",True),("deviceInputs",False),("deviceInputs",1),
                            ("elapsedMs",100),("bytes",2),("reads",6),("saved",4),("finished",False)):
            with self.subTest(field=field),patch.dict(self.info,{field:wrong}):
                self.save()
                with self.assertRaises(review.Invalid):
                    review.manifest(SID)
        for bad in ("../"+SID, SID+"/x", "C:\\test",SID.upper(),"X"*32):
            with self.assertRaises(review.Invalid):
                review.manifest(bad)

    def test_local_manifest_rejects_foreign_context_before_collapsing_repeat_reads(self):
        digest=review.manifest(SID)[1]["manifestSha"]
        with patch.object(review,"offline_reader",side_effect=AssertionError):
            for row in (self.info,self.lines[0],self.lines[1]):
                for key,value in (("session","a"*32),("game",2),("round",9)):
                    with self.subTest(key=key,index=row.get("index")),patch.dict(row,{key:value}):
                        self.save()
                        self.assertFalse(review.listing()["samples"][0]["valid"])
                        with self.assertRaises(review.Invalid):
                            review.analyze(SID,manifest_sha=digest)
                        with self.assertRaises(review.Invalid):
                            review.analyze(SID)

    def test_bad_order_clock_and_size(self):
        for field,wrong in (("readMs",10),("index",True),("index",9),("file","../frame-001.png"),
                            ("file","frame-002.png"),("startMs",45000),("startMs",666),
                            ("size",[1920,1080]),("size",[1280,771]),("sha256","0")):
            with self.subTest(field=field),patch.dict(self.lines[2],{field:wrong}):
                self.save()
                with self.assertRaises(review.Invalid):
                    review.manifest(SID)

    def test_missing_extra_reused_or_changed_files(self):
        first=self.folder/"frame-000.png"
        path=self.folder/"frame-003.png"
        path.write_bytes(b"-")
        with self.assertRaises(review.Invalid):
            review.manifest(SID)
        path.unlink()
        first.write_bytes(b"Q")
        with patch.object(capture,"validated_size",return_value=[1280,720]):
            with self.assertRaises(review.Invalid):
                review.preview(SID,first.name,self.lines[0]["sha256"])
        first.unlink()
        with self.assertRaises(OSError):
            review.manifest(SID)

    def test_image_requests_require_exact_digest(self):
        name,digest=self.lines[0]["file"],self.lines[0]["sha256"]
        for file,sha in ((name,"0"*64),("../"+name,digest),("frame-001.png",digest),(name,"")):
            with self.assertRaises(review.Invalid):
                review.preview(SID,file,sha)
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(review,"checked_pixels"):
            value=review.preview(SID,name,digest)
            self.assertEqual((value["id"],value["file"],value["sha256"]),(SID,name,digest))
            self.assertEqual(base64.b64decode(value["png"]),b"\0")

    def test_keyframes_retain_transitions_and_endpoints(self):
        seq=[b"a"]*41+[b"z"]*49
        picked=review.keyframes(seq)
        self.assertEqual(len(picked),14)
        self.assertEqual(picked,sorted(set(picked)))
        self.assertTrue({0,40,41,89}.issubset(picked))
        self.assertEqual(review.keyframes([b"a",b"b"]),[0,1])

    def test_local_peaks_keep_context_and_collapse_persistent_strips(self):
        seq=[b"a",b"z"]*45
        strips=[[0]*6 for _ in seq]
        for i in range(20,39):
            strips[i][1]=301
        strips[29][1]=410
        for slot,i in enumerate((9,40,44,60,72,85)):
            strips[i][slot]=320
        picked=review.keyframes(seq,strips)
        self.assertEqual(len(picked),14)
        self.assertEqual(picked,sorted(set(picked)))
        self.assertTrue({0,18,36,53,71,89,29,9,40,44,60,72,85}.issubset(picked))
        self.assertEqual(review.keyframes(seq,[(0,)*6]*90),review.keyframes(seq))
        with self.assertRaises(review.Invalid):
            review.keyframes(seq,strips[:89])

    def test_quick_probe_needs_native_confirmation_and_checks_every_hash(self):
        self.lines=[]
        for i in range(24):
            data=bytes([i])
            name=f"frame-{i:03d}.png"
            (self.folder/name).write_bytes(data)
            self.lines.append(dict(index=i+1,file=name,startMs=500*i,readMs=500*i+10,
                                   size=[1280,720],sha256=sha256(data).hexdigest()))
        self.info.update(reads=24,recorded=24,saved=24,bytes=24,elapsedMs=12000)
        self.save()
        seen=[]
        def stripped(data,*,local):
            self.assertTrue(local)
            return b"same",(340 if data[0] in (12,17) else 0,)*6
        def scan(data):
            seen.append(data[0])
            return dict(phase="conflict",label="其他页面或提示冲突",taken=[],seconds=None,
                        promptHint=data[0]==17)
        with patch.object(capture,"validated_size",return_value=[1280,720]), \
             patch.object(review,"checked_pixels",side_effect=stripped),patch.object(review,"offline_reader",return_value=scan):
            rows=review.analyze(SID)["frames"]
            self.assertEqual(seen[:2],[12,17])
            self.assertEqual(len(seen),14)
            self.assertEqual([i for i,r in enumerate(rows) if "promptHint" in r],[17])
            self.assertIs(rows[17]["promptHint"],True)
            self.assertEqual(rows[12]["phase"],"conflict")
            missed=next(r for r in rows if r["phase"]=="unscanned")
            (self.folder/missed["file"]).write_bytes(b"Z")
            with self.assertRaises(review.Invalid):
                review.analyze(SID)
            self.assertEqual(len(seen),14)

    def full_request(self,*args):
        with patch.object(sys,"argv",["review","--session",SID,"--all-frames","--manifest-sha",
                                     review.manifest(SID)[1]["manifestSha"],*args]):
            return review.main()

    def test_full_scan_visits_every_saved_frame_even_when_signature_is_constant(self):
        self.lines=[]
        for i in range(90):
            data=bytes([i])
            name=f"frame-{i:03d}.png"
            (self.folder/name).write_bytes(data)
            self.lines.append(dict(index=i+1,file=name,startMs=500*i,readMs=500*i+20,
                                   size=[1280,720],sha256=sha256(data).hexdigest()))
        self.info.update(reads=90,recorded=90,saved=90,bytes=90,elapsedMs=45000)
        self.save()
        seen=[]
        def scan(data):
            seen.append(data[0])
            hit=data[0]==62
            return dict(phase="conflict" if hit else "unknown",label="待核对",taken=[],seconds=None,promptHint=hit)
        with patch.object(capture,"validated_size",return_value=[1280,720]), \
             patch.object(review,"checked_pixels",return_value=(b"same",(0,)*6)),patch.object(review,"offline_reader",return_value=scan):
            quick=review.analyze(SID)
            self.assertEqual(quick["reviewed"],14)
            self.assertNotIn("scanMode",quick)
            self.assertNotIn(62,seen)
            self.assertTrue(all("promptHint" not in r for r in quick["frames"]))
            seen.clear()
            full=self.full_request()
            self.assertEqual(seen,list(range(90)))
            self.assertEqual((full["reviewed"],full["scanMode"]),(90,"all"))
            self.assertEqual([r["index"] for r in full["frames"] if r["promptHint"]],[63])
            self.assertTrue(all(r["phase"]!="unscanned" for r in full["frames"]))

    def test_exact_png_reuse_does_not_erase_timing_or_cross_sessions(self):
        seen=[]
        def scan(data):
            seen.append(data)
            return dict(phase="unknown",label="待核对",taken=[],seconds=None,promptHint=False)
        with patch.object(capture,"validated_size",return_value=[1280,720]), \
             patch.object(review,"checked_pixels",return_value=b"x"),patch.object(review,"offline_reader",return_value=scan):
            for _ in range(2):
                report=self.full_request()
                self.assertEqual([r["index"] for r in report["frames"]],[1,3,4])
            self.assertEqual(seen,[b"\x00",b"\x01"]*2)

    def test_exhaustive_review_never_accepts_partial_processing_or_bad_hint(self):
        status=dict(phase="unknown",label="待查",taken=[],seconds=None,promptHint=False)
        now=[1.]
        def scan(data):
            now[0]+=review.ALL_SECONDS
            return status
        with patch.object(capture,"validated_size",return_value=[1280,720]), \
             patch.object(review,"checked_pixels",return_value=b"x"),patch.object(review.time,"monotonic",lambda:now[0]), \
             patch.object(review,"offline_reader",return_value=scan) as factory:
            with self.assertRaisesRegex(review.Invalid,"超时"):
                self.full_request()
            for field in (dict(promptHint=True),dict(promptHint=1,phase="conflict"),dict(phase="unscanned")):
                factory.return_value=lambda data:dict(status,**field)
                with self.assertRaises(review.Invalid):
                    self.full_request()

    def test_exhaustive_review_rejects_unbound_or_mixed_request(self):
        sha=review.manifest(SID)[1]["manifestSha"]
        for args in (["--list","--all-frames","--manifest-sha",sha],["--session",SID,"--all-frames"],
                     ["--session",SID,"--manifest-sha",sha],
                     ["--session",SID,"--all-frames","--manifest-sha","0"*64],
                     ["--session",SID,"--all-frames","--manifest-sha",sha,"--image","frame-000.png","--sha",sha]):
            with patch.object(sys,"argv",["review",*args]),patch.object(review,"offline_reader",side_effect=AssertionError), \
                 self.assertRaises(review.Invalid):
                review.main()


if find_spec("PIL") is not None:
    class LocalStrips(unittest.TestCase):
        def test_opaque_pixels_at_six_slots_and_different_scales(self):
            import io
            from PIL import Image, ImageDraw
            for slot in range(6):
                img=Image.new("RGB",(1280,720),(35,35,35))
                pen=ImageDraw.Draw(img)
                x,y=197+342*(slot%3),302+297*(slot//3)
                pen.rectangle((x,y,x+239,y+47),"white")
                for left in range(x+83,x+163,20):
                    pen.rectangle((left,y+8,left+9,y+39),"black")
                self.assertEqual(review._strip_scores(img),(0,)*6)
                pen.rectangle((170,30,239,72),(20,225,190))
                for size in ((640,360),(1280,720),(1920,1080)):
                    buf=io.BytesIO()
                    img.resize(size).save(buf,format="PNG")
                    data=buf.getvalue()
                    sig,scores=review.checked_pixels(data,local=True)
                    self.assertEqual(sig,review.checked_pixels(data))
                    self.assertEqual([i for i,s in enumerate(scores) if s],[slot])
                hidden=img.convert("RGBA")
                hidden.putpixel((0,0),(0,0,0,0))
                buf=io.BytesIO()
                hidden.save(buf,format="PNG")
                with self.assertRaises(review.Invalid):
                    review.checked_pixels(buf.getvalue(),local=True)


class SceneTests(unittest.TestCase):
    def test_short_review_only_projects_definitive_non_action_labels(self):
        from types import SimpleNamespace
        import itertools
        for flags in itertools.product((False,True),repeat=5):
            back,grid,prep,turn,prompt=flags
            for block in (None,*scene.BLOCKERS[1:]):
                active=dict.fromkeys(scene.NODES,False)
                active.update({"Screen.ReturnToDecision":back,"Supply.Screen":grid,
                               "Screen.PrepHud":prep,"Bounty.MultiTurn":turn})
                if block:
                    active[block]=True
                frame=SimpleNamespace(hit=active.__getitem__,first_hit=active.get,
                                      rows=lambda *a,**kw:[SimpleNamespace(text="确认选择")] if prompt else [])
                short=scene.review_phase(frame,self.obs)
                if short is None:
                    self.assertTrue(grid or prep)
                    continue
                self.assertIn(short,{"unknown","return_to_decision","conflict"})
                row=dict(self.obs,flags=active,confirmationPrompt=prompt,cards=self.obs["cards"] if grid else [])
                self.assertEqual(review._label(short),review.phase_info(row))

    def test_short_review_keeps_possible_confirmation_and_return_priority(self):
        from unittest.mock import Mock
        frame=Mock()
        for active in ({"Supply.Screen","Bounty.MultiTurn"},{"Screen.PrepHud"}):
            frame.hit.side_effect=active.__contains__
            self.assertIsNone(scene.review_phase(frame,{}))
        self.assertEqual(scene.review_phase(frame,dict(round=15)),"conflict")
        frame.hit.side_effect={"Screen.ReturnToDecision","Battle.Active"}.__contains__
        self.assertEqual(scene.review_phase(frame,dict(round=15)),"return_to_decision")
        frame.rows.assert_not_called()

    def test_pc_clock_reports_only_verified_same_frame_seconds(self):
        from desktop_probe import pc_clock_reading
        from unittest.mock import Mock
        mode={"rounds":{"1":{"prepTime":65}}}
        for text,expected in [("", "unreadable"), ("65",None),("66","unreadable"),("6", None),
                              ("5","short"),("0","short"),("5s","unreadable"),(None,"unreadable")]:
            frame=Mock()
            frame.text.return_value=text
            result=pc_clock_reading(frame,mode,1)
            self.assertEqual(result.get("clockWarning"),expected)
            self.assertEqual(result.get("clockSeconds"),None if expected=="unreadable" else int(text))
            frame.text.assert_called_once_with("Screen.PrepSeconds",min_score=.95)
        self.assertEqual(pc_clock_reading(frame,mode,2),dict(clockWarning="unreadable"))

    def setUp(self):
        flags=dict.fromkeys(scene.NODES,False)
        flags["Supply.Screen"]=True
        self.obs=dict(client="mumu",flags=flags,title="道具补给",fold="收起",screen="equipmentSelection",
                      cards=[dict(idx=i,name="A",id="item",tier=2,soldOut=i in (0,3)) for i in range(6)],
                      canClick=False,anchored=False,seconds=15,peerText="正在决策",confirmationPrompt=False)

    def test_conflicting_cues_cannot_grant_control(self):
        self.assertTrue(scene.classify(self.obs)["peerPositive"])
        for name in scene.BLOCKERS+("Screen.ReturnToDecision","Rest.Text","Screen.PrepHud"):
            with self.subTest(name=name),patch.dict(self.obs["flags"],{name:True}):
                result=scene.classify(self.obs)
                self.assertFalse(any(result[k] for k in
                    ("peerPositive","canClick","canReady","receiptVerified","confirmed")))

    def test_missing_turn_is_not_local(self):
        for change in (dict(peerText=""),dict(seconds=0),dict(seconds=True),dict(canClick=True),
                       dict(confirmationPrompt=True),dict(cards=self.obs["cards"][:5])):
            out=scene.classify(dict(self.obs,**change))
            self.assertFalse(out["peerPositive"])
            self.assertEqual(out["turn"],"unknown")
            self.assertFalse(out["canClick"] or out["canReady"] or out["confirmed"])

    def test_confirmation_text_outside_supply_cannot_be_featured(self):
        prompt=dict(self.obs,confirmationPrompt=True)
        for change in (dict(title="机密商店"),dict(title="战术决策"),dict(title=None),
                       dict(screen="tacticSelection"),dict(screen="preparation"),dict(screen="battle"),
                       dict(client="pc"),dict(anchored=True),dict(canClick=True),dict(round=15),
                       dict(confirmationPrompt=1),dict(confirmationPrompt=None),dict(flags={})):
            with self.subTest(change=change):
                self.assertIs(review.phase_info(dict(prompt,**change))["promptHint"],False)
        for name in scene.NODES:
            if name=="Bounty.MultiTurn":
                continue
            with self.subTest(name=name),patch.dict(prompt["flags"],{name:name!="Supply.Screen"}):
                self.assertIs(review.phase_info(prompt)["promptHint"],False)

    def test_supply_prompt_with_obscured_card_is_only_a_conflict_hint(self):
        for turn in (False,True):
            with self.subTest(turn=turn),patch.dict(self.obs["flags"],{"Bounty.MultiTurn":turn}):
                row=dict(self.obs,confirmationPrompt=True,cards=self.obs["cards"][:5])
                self.assertEqual(review.phase_info(row),dict(phase="conflict",label="其他页面或提示冲突",
                                                              seconds=None,taken=[],promptHint=True))
                self.assertFalse(scene.classify(row)["confirmed"])


def timeline():
    """Six short artificial prompts across a 90-image sequence, never a turn or receipt."""
    import io
    from PIL import Image
    sys.path.insert(0,str(ROOT/"tests"))
    import test_desktop_supply_capture as fixture
    import test_desktop_supply_confirm as confirmations
    assert __debug__ and all(Path(m.__file__).resolve().parent==APP/"tools" for m in (scene,capture,review))
    def png(frame):
        buf=io.BytesIO()
        Image.fromarray(frame[:,:,::-1]).save(buf,format="PNG")
        return buf.getvalue()
    a,b=[scene.decode_png((ROOT/".runtime/trial10"/f"joint034-{tag}.png").read_bytes())
         for tag in ("r3","mid3")]
    series=[png(a),png(b)]*45
    indices=[9,24,39,54,69,84]
    for slot,i in enumerate(indices):
        series[i]=png(confirmations.synthetic(a,slot))
    with TemporaryDirectory() as temp,patch.object(review,"ROOT",Path(temp)):
        folder=Path(temp)/"runs/desktop/supply-samples"/SID
        folder.mkdir(parents=True)
        queue=iter(series)
        def source(cmd):
            if cmd==capture.FOCUS:
                return fixture.WINDOW
            assert cmd==capture.FRAME
            return next(queue)
        status=fixture.run(folder,source)
        assert status["saved"]==status["recorded"]==90 and not status["deviceInputs"]
        digest=review.manifest(SID)[1]["manifestSha"]
        signatures={data:review.checked_pixels(data) for data in set(series)}
        legacy=review.keyframes([signatures[data] for data in series])
        legacy_missed=[i+1 for i in indices if i not in legacy]
        assert legacy_missed==[10,25,40,70]
        fast=review.analyze(SID)
        assert fast["reviewed"]==14 and "scanMode" not in fast
        quick_hints=[i+1 for i,row in enumerate(fast["frames"]) if row.get("promptHint") is True]
        missed=[i+1 for i in indices if i+1 not in quick_hints]
        assert not missed and quick_hints==[i+1 for i in indices]
        with patch.object(sys,"argv",["review","--session",SID,"--all-frames","--manifest-sha",digest]):
            full=review.main()
        assert full["manifestSha"]==digest and full["reviewed"]==90 and full["scanMode"]=="all"
        assert [i for i,r in enumerate(full["frames"]) if r["promptHint"]]==indices
        for i,row in enumerate(full["frames"]):
            expected="conflict" if i in indices else ("peer" if i%2==0 else "preparation")
            assert row["index"]==i+1 and row["phase"]==expected and row["sha256"]==sha256(series[i]).hexdigest()
        report=dict(offline=True,synthetic=True,receipt=False,deviceInputs=0,images=90,distinct=len(set(series)),
                    fastReviewed=fast["reviewed"],fastMissed=missed,legacyFastMissed=legacy_missed,
                    fastHints=quick_hints,fullReviewed=full["reviewed"],hints=[i+1 for i in indices])
    out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT",ROOT/"runs/desktop/assessment069"))/"supply-review"
    out.mkdir(parents=True,exist_ok=True)
    label="timeline-source" if APP==ROOT else "timeline-bundle"
    (out/(label+".json")).write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print(report)


def replay():
    if not __debug__ or any(Path(m.__file__).resolve().parent!=APP/"tools" for m in (scene,capture,review)):
        raise RuntimeError("Wrong review runtime")
    sys.path.insert(0,str(ROOT/"tests"))
    import test_desktop_supply_capture as fixture
    images=[(ROOT/".runtime/trial10"/f"joint034-{tag}.png").read_bytes()
            for tag in ("r3","r3","pick","mid3","9check","4start")]
    clock=fixture.Clock()
    with TemporaryDirectory() as temp,patch.object(review,"ROOT",Path(temp)):
        folder=Path(temp)/"runs/desktop/supply-samples"/SID
        folder.mkdir(parents=True)
        queue=iter(images)
        def source(cmd):
            if cmd==capture.FOCUS:
                return fixture.WINDOW
            assert cmd==capture.FRAME
            return next(queue)
        def observe(row):
            if row["reads"]==len(images):
                clock.stopped=True
        status=fixture.run(folder,source,clock,observe)
        assert status["saved"]==5 and status["recorded"]==6, status
        review.ROOT=Path(temp)/"新 便携包"
        review.ROOT.mkdir()
        with patch.object(sys,"argv",["review","--import-session",str(folder/"sample.json")]):
            imported=review.main()
            assert imported["imported"] and imported["saved"]==5 and not review.main()["imported"]
        data=review.analyze(SID)
        assert data["manifestSha"]==imported["manifestSha"]
        rows=data["frames"]
        assert data["reviewed"]==5 and data["partial"] is False
        assert [r["index"] for r in rows]==[1,3,4,5,6]
        assert [r["phase"] for r in rows]==["peer","peer","preparation","conflict","conflict"],rows
        assert [r["seconds"] for r in rows][:3]==[20,15,18]
        assert [r["taken"] for r in rows]==[[],[1,4],[],[],[]]
        full=review.analyze(SID,manifest_sha=imported["manifestSha"])
        assert full["scanMode"]=="all" and full["reviewed"]==len(rows)==5
        for fast,checked in zip(rows,full["frames"],strict=True):
            hint=checked["promptHint"]
            assert type(hint) is bool and (not hint or checked["phase"]=="conflict")
            assert fast.get("promptHint",False)==hint and dict(fast,promptHint=hint)==checked
        for row in rows:
            op=review.preview(SID,row["file"],row["sha256"])
            assert (op["id"],op["file"],op["sha256"])==(SID,row["file"],row["sha256"])
            assert base64.b64decode(op["png"])==images[row["index"]-1]
        # Replay timing is synthetic. No same-match or action assertion.
        report=dict(offline=True,deviceInputs=0,verifiedLive=False,receipt=False,syntheticTiming=True,importResult=imported,frames=rows)
    out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT",ROOT/"runs/desktop/assessment064"))/"supply-review"
    out.mkdir(parents=True,exist_ok=True)
    label="source" if APP==ROOT else "bundle"
    (out/(label+".json")).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("PASS",label,"5 archived screens, synthetic sequence, no input")


if __name__=="__main__":
    if sys.argv[1:]==["--replay"]:
        replay()
    elif sys.argv[1:]==["--timeline"]:
        timeline()
    else:
        unittest.main()
