"""Offline review of completed MuMu samples. No device, input or live-session APIs."""
import argparse
import base64
from contextlib import ExitStack
from datetime import datetime
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(Path(__file__).resolve().parent))
SESSION = re.compile(r"[a-f0-9]{32}")
FILE = re.compile(r"frame-[0-9]{3}\.png")
DIGEST = re.compile(r"[a-f0-9]{64}")
MAX_FILE = 12 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
LIMIT = 14
# A full review can take over twenty minutes on a restricted CPU.
ALL_SECONDS = 30 * 60


class Invalid(ValueError):
    pass


def require(ok):
    if not ok:
        raise Invalid("采样文件不完整或已变化，请核对原始记录。")


def regular(path, *, directory=False):
    st = path.lstat()
    require(not (getattr(st,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
    return st


def samples(*, create=False):
    folder = ROOT
    for child in ("runs","desktop","supply-samples"):
        folder = folder / child
        if create:
            folder.mkdir(exist_ok=True)
        regular(folder, directory=True)
    return folder


def read(path, limit):
    # Reject links and check the identity of the file actually opened.
    st = regular(path)
    require(0 < st.st_size <= limit)
    with path.open("rb") as f:
        require(os.path.samestat(st, os.fstat(f.fileno())))
        data = f.read(limit+1)
    require(len(data) == st.st_size and os.path.samestat(st, regular(path)))
    return data


def integer(x, lo, hi):
    return type(x) is int and lo <= x <= hi


def parse(blob):
    def unique(entries):
        obj=dict(entries)
        require(len(entries)==len(obj))
        return obj
    v=json.loads(blob, object_pairs_hook=unique)
    require(type(v) is dict)
    return v


def manifest(sid, *, folder=None):
    require(bool(SESSION.fullmatch(sid)))
    if folder is None:
        folder = samples() / sid
    regular(folder,directory=True)
    summary_blob = read(folder / "sample.json", 8192)
    summary = parse(summary_blob)
    require(summary.keys() <= {"saved","reads","recorded","elapsedMs","bytes","readOnly",
                               "deviceInputs","verifiedLive","finished","message","provenance"})
    require(isinstance(summary.get("message",""),str))
    saved, reads, elapsed = summary["saved"], summary["reads"], summary["elapsedMs"]
    require(summary["finished"] is True and summary["readOnly"] is True and summary["verifiedLive"] is False
            and integer(summary["deviceInputs"],0,0) and integer(saved,1,90)
            and integer(reads,saved,90) and integer(elapsed,0,60000) and integer(summary["bytes"],1,MAX_TOTAL))
    events_blob=read(folder / "frames.jsonl", 128*1024)
    lines=events_blob.splitlines()
    require(saved <= len(lines) <= reads <= len(lines)+1)
    # 063 could count one final screenshot subsequently discarded at the
    # second foreground check. 064 also records the committed line count.
    if "recorded" in summary:
        require(integer(summary["recorded"],len(lines),len(lines)))
    fields = {"index","file","startMs","readMs","size","sha256"}
    tag = None
    if "provenance" in summary:
        from desktop_supply_capture import capture_tag
        # Check the ordered stream before filtering or collapsing any reads.
        # Older samples have neither provenance nor per-read capture tags.
        proof = summary["provenance"]
        require(type(proof) is dict and proof.keys()=={"version","handoffSha256","timelineSha256"}
                and "recorded" in summary and integer(proof["version"],1,1)
                and proof["timelineSha256"] == sha256(events_blob).hexdigest())
        handoff = proof["handoffSha256"]
        require(handoff is None or type(handoff) is str and DIGEST.fullmatch(handoff))
        tag = capture_tag(sid, handoff)
        fields.add("captureTag")
    previous = size = None
    rows = []
    total = 0
    for i,line in enumerate(lines,1):
        r = parse(line)
        # Reject foreign context even on a repeat read, before collapsing identical PNGs.
        require(r.keys()==fields and r.get("captureTag")==tag)
        require(integer(r["index"],i,i) and integer(r["startMs"],0,44999)
                and integer(r["readMs"],r["startMs"],min(elapsed,44999))
                and isinstance(r["size"],list) and len(r["size"])==2
                and integer(r["size"][0],640,3840) and integer(r["size"][1],360,2160)
                and r["size"][0]*9 == r["size"][1]*16 and (not size or size==r["size"])
                and type(r["sha256"]) is str and DIGEST.fullmatch(r["sha256"]))
        if previous:
            require(r["startMs"]>=max(previous["startMs"]+499, previous["readMs"]))
        if previous and previous["sha256"] == r["sha256"]:
            require(r["file"] == previous["file"])
        else:
            require(r["file"] == f"frame-{len(rows):03d}.png")
            length=regular(folder/r["file"]).st_size
            require(0 < length <= MAX_FILE)
            total+=length
            rows.append({k:r[k] for k in ("file","readMs","index","sha256","size")})
        size,previous = r["size"],r
    require(len(rows)==saved and total==summary["bytes"] and elapsed>=previous["readMs"])
    require({f.name for f in folder.iterdir() if f.suffix.lower()==".png"} == {r["file"] for r in rows})
    info=dict(id=sid, saved=saved, reads=reads, elapsedMs=elapsed, partial=len(lines)!=reads,
              manifestSha=sha256(summary_blob+b"\0"+events_blob).hexdigest())
    return folder,info,rows


def listing():
    try:
        parent=samples()
    except FileNotFoundError:
        return dict(samples=[],pendingImports=False)
    folders=[]
    pending=False
    for sub in parent.iterdir():
        if sub.name.startswith(".import-"):
            # May belong to a running process or an older interrupted copy.
            # Do not open, descend into or reclaim a stage discovered by name.
            pending=True
            continue
        if SESSION.fullmatch(sub.name):
            try:
                stamp=regular(sub,directory=True).st_mtime
                folders.append((stamp,sub.name))
            except (OSError,Invalid):
                continue
    result=[]
    for stamp,sid in sorted(folders,reverse=True)[:50]:
        try:
            created=datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M:%S")
        except (OSError, OverflowError, ValueError):
            # A copied directory can predate the Windows timestamp range.
            # Its display date is independent of the elapsed sampling clock.
            created="日期未知"
        try:
            _,info,_=manifest(sid)
            result.append(dict(**info,created=created,valid=True))
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            result.append(dict(id=sid,created=created,valid=False,reads=0,saved=0))
    return dict(samples=result,pendingImports=pending)


def image_bytes(folder,row):
    from desktop_supply_capture import validated_size
    data=read(folder/row["file"],MAX_FILE)
    # Review decodes the same bytes in checked_pixels or the offline reader.
    require(sha256(data).hexdigest()==row["sha256"] and list(validated_size(data,decode=False))==row["size"])
    return data


def _strip_scores(src):
    """Rank frames for OCR only. Never infer a prompt, role or action here."""
    from PIL import Image
    scale=src.width/1280
    def crop(x,y,w,h):
        box=tuple(round(v*scale) for v in (x,y,x+w,y+h))
        return src.resize((w//4,h//4),Image.Resampling.BOX,box=box)

    # Loose colour cue shared by several decision screens. A positive still
    # needs the exact title, panel, conflict checks and native prompt OCR.
    title=crop(166,20,184,64).convert("RGB").tobytes()
    mint=sum(g>130 and b>95 and r<115 for r,g,b in zip(title[::3],title[1::3],title[2::3]))
    if mint < .07*len(title)/3:
        return (0,)*6
    scores=[]
    for slot in range(6):
        # Inset the six native confirmation ROIs horizontally. Leave room
        # above and below the text for a moving or partially rendered strip.
        band=crop(197+342*(slot%3),295+297*(slot//3),240,88).convert("L").tobytes()
        bright=[sum(v>=180 for v in band[j:j+60]) for j in range(0,len(band),60)]
        ink=[sum(v<=120 for v in band[j+12:j+48]) for j in range(0,len(band),60)]
        # Horizontal light patch with darker lettering, not a border or flash.
        best=max((sum(bright[j:j+8]) for j in range(len(bright)-7)
                  if min(bright[j:j+8])>=20 and sum(ink[j:j+8])>=12),default=0)
        scores.append(best if best>=288 else 0)
    return tuple(scores)


def checked_pixels(data, *, local=False):
    from PIL import Image
    # RGB conversion alone would expose hidden pixels not seen by the player.
    with Image.open(io.BytesIO(data),formats=("PNG",)) as src:
        require(src.mode in ("RGB","RGBA") and "transparency" not in src.info)
        if src.mode=="RGBA":
            require(src.getchannel("A").getextrema()==(255,255))
        signature=src.resize((40,24)).convert("L").tobytes()
        return (signature,_strip_scores(src)) if local else signature


def pin(stack, path, directory):
    if os.name!="nt":
        regular(path,directory=directory)
        return

    # Do not traverse reparse points. Keep the ancestor chain open without
    # FILE_SHARE_DELETE. Selected files additionally deny writes while copied.
    import ctypes as c
    from ctypes import wintypes as w
    k = c.windll.kernel32
    create = k.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    h = w.HANDLE(create(str(path), 0x80 if directory else 0x80000000,
                        3 if directory else 1, None, 3, 0x02200000, None))
    require(h.value != w.HANDLE(-1).value)
    stack.callback(k.CloseHandle, h)
    attrs = (w.DWORD*2)()
    require(k.GetFileInformationByHandleEx(h, 9, attrs, c.sizeof(attrs))
            and not attrs[0] & (0x400 | 0x1000 | 0x40000 | 0x400000)
            and bool(attrs[0] & 0x10) == directory)
    buf = c.create_unicode_buffer(32768)
    require(0 < k.GetFinalPathNameByHandleW(h, buf, len(buf), 0) < len(buf)
            and buf.value.casefold() == ("\\\\?\\" + str(path)).casefold())
    regular(path, directory=directory)


def source_folder(raw, stack):
    # Validate the original path before following a junction, mapped drive or UNC.
    path=Path(raw)
    require(path.is_absolute() and not raw.startswith(("\\","//"))
            and path.name=="sample.json" and path.parent.parent.name=="supply-samples"
            and SESSION.fullmatch(path.parent.name) and ".." not in path.parts)
    if os.name=="nt":
        import ctypes
        require(re.fullmatch(r"[A-Za-z]:",path.drive)
                and not re.search(r'[<>:"|?*\x00-\x1f]', raw[3:])
                and all(":" not in part and not part.endswith((" ","."))
                        and not Path(part).is_reserved() for part in path.parts[1:]))
        require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2,3,6))
    for parent in reversed(path.parents):
        if parent!=Path(path.anchor):
            pin(stack,parent,True)
    return path.parent


def import_session(raw):
    """Copy one finished, user-selected local capture. Never replace an existing ID."""
    with ExitStack() as stack:
        src=source_folder(raw,stack)
        for name in ("sample.json","frames.jsonl"):
            pin(stack,src/name,False)
        _,info,rows=manifest(src.name,folder=src)
        for row in rows:
            pin(stack,src/row["file"],False)
        parent=samples(create=True)
        for node in (parent.parent.parent,parent.parent,parent):
            pin(stack,node,True)
        return copy_session(src,parent,info,rows)


def stage_file(path, *, create):
    if os.name!="nt":
        return path.open("x+b" if create else "r+b")
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt
    k=c.WinDLL("kernel32",use_last_error=True)
    open_file=k.CreateFileW
    open_file.argtypes=(w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE)
    open_file.restype=w.HANDLE
    # Exclusive handle with READ, WRITE and DELETE. Never truncate an existing
    # file or follow a reparse point, including on the rollback path.
    handle=open_file(str(path),0xC0010000,0,None,1 if create else 3,0x00200000,None)
    if handle==w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fd=msvcrt.open_osfhandle(handle,os.O_RDWR|os.O_BINARY)
    except BaseException:
        k.CloseHandle(w.HANDLE(handle))
        raise
    return os.fdopen(fd,"r+b")


def discard_on_close(stream,discard):
    if os.name=="nt":
        import ctypes as c
        from ctypes import wintypes as w
        import msvcrt
        handle=w.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
        flag=w.BOOL(discard)
        # FileDispositionInfo is reversible on this same open handle.
        k=c.WinDLL("kernel32",use_last_error=True)
        if not k.SetFileInformationByHandle(handle,4,c.byref(flag),c.sizeof(flag)):
            raise c.WinError(c.get_last_error())


def rollback_stage(stage,identity,owned):
    # Only files this invocation created. No recursive cleanup or stale-stage scan.
    try:
        with ExitStack() as guard:
            pin(guard,stage,True)
            require(os.path.samestat(identity,regular(stage,directory=True)))
            for path,(original,digest) in owned.items():
                try:
                    require(os.path.samestat(original,regular(path)))
                    with stage_file(path,create=False) as f:
                        current=os.fstat(f.fileno())
                        require(current.st_nlink==1 and os.path.samestat(original,current))
                        require(current.st_size<=MAX_FILE and sha256(f.read(MAX_FILE+1)).digest()==digest)
                        if os.name=="nt":
                            discard_on_close(f,True)
                    if os.name!="nt" and os.path.samestat(original,regular(path)):
                        path.unlink()
                except (OSError,Invalid):
                    continue
        if os.path.samestat(identity,regular(stage,directory=True)):
            stage.rmdir()  # Never remove unexpected contents.
    except (OSError,Invalid):
        pass  # Leave uncertain files alone. --list reports the pending directory.


def publish_stage(stage,dst):
    if os.name=="nt":
        stage.rename(dst)  # MoveFile without replacement, even for empty directories.
    elif sys.platform.startswith("linux"):
        import ctypes as c
        libc=c.CDLL(None,use_errno=True)
        if not hasattr(libc,"renameat2"):
            raise Invalid("本机不支持安全提交采样。")
        if libc.renameat2(-100,os.fsencode(stage),-100,os.fsencode(dst),1):  # RENAME_NOREPLACE
            raise OSError(c.get_errno(),"未能提交采样。")
    else:
        raise Invalid("本机不支持安全提交采样。")


def copy_session(src,parent,info,rows):
    sid=src.name
    dst=parent/sid

    def unchanged():
        require(manifest(sid,folder=src)[1]==info)
        require(os.path.samestat(parent_stat,regular(samples(),directory=True)))

    parent_stat=regular(parent,directory=True)
    try:
        dst.lstat()
    except FileNotFoundError:
        pass
    else:
        if manifest(sid)[1]!=info:
            raise Invalid("本机已有同编号的其他记录，未覆盖。")
        for row in rows:
            data=image_bytes(src,row)
            checked_pixels(data)
            require(read(dst/row["file"],MAX_FILE)==data)
        unchanged()
        require(manifest(sid)[1]==info)
        return dict(**info,imported=False)

    stage=Path(mkdtemp(dir=parent,prefix=".import-"))
    identity=regular(stage,directory=True)
    owned={}
    try:
        with ExitStack() as guard:
            pin(guard,stage,True)
            require(os.path.samestat(identity,regular(stage,directory=True)))
            streams=[]

            def copy(name,data):
                path=stage/name
                f=guard.enter_context(stage_file(path,create=True))
                owned[path]=(os.fstat(f.fileno()),sha256(data).digest())
                # Mark before the first sensitive byte. Forced termination while
                # copying or validating closes only these Windows handles.
                discard_on_close(f,True)
                streams.append(f)
                require(f.write(data)==len(data))
                f.flush()
                os.fsync(f.fileno())
                f.seek(0)
                require(f.read(len(data)+1)==data)

            summary=read(src/"sample.json",8192)
            events=read(src/"frames.jsonl",128*1024)
            require(sha256(summary+b"\0"+events).hexdigest()==info["manifestSha"])
            copy("sample.json",summary)
            copy("frames.jsonl",events)
            for row in rows:
                data=image_bytes(src,row)
                checked_pixels(data)
                copy(row["file"],data)
            unchanged()
            require(not os.path.lexists(dst) and set(stage.iterdir())==set(owned))
            # Windows cannot move a directory with open child handles. Defer
            # clearing disposition until every byte is flushed and verified.
            for f in streams:
                discard_on_close(f,False)
        require(os.path.samestat(identity,regular(stage,directory=True)))
        publish_stage(stage,dst)
    except BaseException:
        rollback_stage(stage,identity,owned)
        raise
    # A successful rename is not a receipt for a different or changed record.
    # Once published, never delete anything, even if final verification fails.
    require(os.path.samestat(identity,regular(dst,directory=True)))
    require(manifest(sid)[1]==info)
    for path,(original,_) in owned.items():
        require(os.path.samestat(original,regular(dst/path.name)))
    for row in rows:
        require(sha256(read(dst/row["file"],MAX_FILE)).hexdigest()==row["sha256"])
    return dict(**info,imported=True)


def preview(sid,name,digest):
    require(bool(FILE.fullmatch(name) and DIGEST.fullmatch(digest)))
    folder,info,rows=manifest(sid)
    row=next((r for r in rows if r["file"]==name and r["sha256"]==digest),None)
    require(row is not None)
    data=image_bytes(folder,row)
    checked_pixels(data)
    require(manifest(sid)[1]==info)
    return dict(id=sid,file=name,sha256=digest,png=base64.b64encode(data).decode("ascii"),
                manifestSha=info["manifestSha"])


def keyframes(signatures, strips=()):
    """Keep six context images, then short strip appearances and major transitions."""
    n=len(signatures)
    if n<=LIMIT:
        return list(range(n))
    keep={round(i*(n-1)/5) for i in range(6)}
    if strips:
        require(len(strips)==n)
        peaks=set()
        for slot in range(6):
            # Do not spend the entire budget on a strip that stays open.
            best=None
            for i,scores in enumerate(strips):
                if scores[slot]:
                    if best is None or scores[slot]>strips[best][slot]:
                        best=i
                elif best is not None:
                    peaks.add(best)
                    best=None
            if best is not None:
                peaks.add(best)
        for i in sorted(peaks,key=lambda j:(-max(strips[j]),j)):
            keep.add(i)
            if len(keep)==LIMIT:
                return sorted(keep)
    def delta(i):
        return sum(abs(a-b) for a,b in zip(signatures[i],signatures[i-1],strict=True))
    for i in sorted(range(1,n), key=delta, reverse=True):
        for j in (i,i-1):
            keep.add(j)
            if len(keep)==LIMIT:
                return sorted(keep)
    return sorted(keep)


def analyze(sid, *, manifest_sha=None):
    """An exhaustive review must match the selected list entry and finish every saved image."""
    full = manifest_sha is not None
    deadline = time.monotonic()+ALL_SECONDS if full else None

    def check_time():
        if deadline is not None and time.monotonic() >= deadline:
            raise Invalid("逐帧分析超时，未能核对全部图片。可使用快速分析或稍后再试。")

    folder,info,rows=manifest(sid)
    if full:
        require(type(manifest_sha) is str and DIGEST.fullmatch(manifest_sha) and manifest_sha==info["manifestSha"])
    signatures=[]
    strips=[]
    thumbnails={}
    for row in rows:
        check_time()
        data=image_bytes(folder,row)
        if not full and len(rows)>LIMIT:
            # Verify each file independently. Only identical bytes from this
            # manifest can reuse the small, already opacity-checked thumbnail.
            digest=row["sha256"]
            if digest not in thumbnails:
                thumbnails[digest]=checked_pixels(data,local=True)
            signature,scores=thumbnails[digest]
            signatures.append(signature)
            strips.append(scores)
        else:
            signatures.append(checked_pixels(data))
        row.update(phase="unscanned",label="可查看原图",seconds=None,taken=[])
    targets=range(len(rows)) if full else keyframes(signatures,strips)
    if strips:
        targets.sort(key=lambda i:-max(strips[i]))
    started=time.monotonic()
    reviewed=0
    if targets:
        scan=offline_reader()
        # Cache by full PNG digest only within this one manifest. The classifier
        # consumes a single image, never previous turn or inventory state.
        cache={}
        for i in targets:
            check_time()
            if not full and time.monotonic()-started>45:
                break
            row=rows[i]
            data=image_bytes(folder,row)
            digest=row["sha256"]
            if digest not in cache:
                cache[digest]=scan(data)
            info_row=dict(cache[digest])
            indication=info_row.pop("promptHint")
            require(type(indication) is bool and (not indication or info_row["phase"]=="conflict"))
            if full or indication:
                require(info_row["phase"]!="unscanned")
                row["promptHint"]=indication
            row.update(info_row)
            reviewed+=1
    require(manifest(sid)[1]==info)
    for row in rows:
        require(sha256(read(folder/row["file"],MAX_FILE)).hexdigest()==row["sha256"])
    check_time()
    hint="末次读取未保存。" if info["partial"] else ""
    if full:
        require(reviewed==len(rows)==info["saved"])
        message=f"{hint}已分析全部 {reviewed} 张保存的图片。确认文字仅供定位，需核对本人选择与到账。"
        return dict(**info,scanMode="all",reviewed=reviewed,frames=rows,message=message)
    message=f"{hint}已识别 {reviewed}/{len(rows)} 张。请对照原图核实本人选择与装备到账。"
    return dict(**info,reviewed=reviewed,frames=rows,message=message)


def _label(phase, *, seconds=None, taken=None, hint=False):
    labels={"peer":"队友决策中","supply_unknown":"补给轮次待核对","unknown":"画面待核对",
            "return_to_decision":"回到决策提示","conflict":"其他页面或提示冲突","preparation":"整备画面"}
    return dict(phase=phase,label=labels[phase],seconds=seconds,taken=taken or [],promptHint=hint)


def phase_info(row):
    """Keep ambiguous turns and short-lived prompts visible without inferring a selection."""
    from desktop_supply_scene import classify
    info=classify(row)
    phase=info["state"]
    taken=[]
    if phase=="peer":
        taken=[c["idx"]+1 for c in row["cards"] if c["soldOut"]]
    # The same confirmation text is used outside the supply page. A local
    # turn banner can overlap a real prompt; it never establishes whose turn.
    # Do not require all six cards to be readable underneath the prompt.
    hint=(phase=="conflict" and row.get("confirmationPrompt") is True
          and row.get("screen")=="equipmentSelection" and row.get("title")=="道具补给"
          and row.get("anchored") is False and row["flags"]["Supply.Screen"]
          and not any(row["flags"][key] for key in ("Screen.PrepHud","Rest.Text","Prep.ReadyText"))
          and set(info["reasons"]) <= {"confirmation_or_unchecked","Bounty.MultiTurn"})
    return _label(phase, seconds=info["seconds"] or info["prepSeconds"], taken=taken, hint=hint)


def offline_reader():
    """Bind one CPU recognizer to in-memory frames only, never a task graph."""
    sys.path.insert(0,str(KIT))
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",
                      OPENCV_FOR_THREADS_NUM="1",OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0")
    import numpy as np
    from maa.custom_recognition import CustomRecognition
    from maa.define import LoggingLevelEnum
    from maa.pipeline import JCustomRecognition
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.native import Frame, OfflineController
    from harness.screen.read import Reader, CATALOG
    from harness.screen.state import screen_snapshot
    from desktop_supply_scene import extract, decode_png, review_phase

    class Passive(OfflineController):
        attempts=0
        def reject(self,*args,**kwargs):
            self.attempts+=1
            return False
        click=click_key=press_key=swipe=touch_down=touch_move=touch_up=reject
        key_down=key_up=scroll=relative_move=start_app=stop_app=input_text=shell=reject
        def screencap(self):
            self.attempts+=1
            return self.image

    class Inspect(CustomRecognition):
        def analyze(self, context, argv):
            self.count+=1
            try:
                require(np.array_equal(argv.image,self.expected))
                frame=Frame(context,argv.image)
                snap=screen_snapshot(frame)
                phase=review_phase(frame,snap)
                self.row=(_label(phase) if phase else
                          phase_info(extract(frame,reader,client="mumu",snapshot=snap)))
            except Exception as exc:
                self.error=exc
            return self.AnalyzeResult((0,0,1,1),{})

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    memory=Passive(np.zeros((720,1280,3),dtype=np.uint8))
    require(memory.set_screenshot_use_raw_size(True) and memory.post_connection().wait().succeeded)
    resource=Resource()
    require(resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded)
    tasker=Tasker()
    require(tasker.bind(resource,memory))
    reader=Reader(CATALOG,json.loads((KIT/"calib/slots.json").read_bytes()))
    inspect=Inspect()
    require(resource.register_custom_recognition("Sample",inspect))

    def scan(data):
        image=decode_png(data)
        inspect.row,inspect.error,inspect.count,inspect.expected=None,None,0,image
        result=tasker.post_recognition("Custom",JCustomRecognition("Sample"),image).wait()
        if inspect.error:
            raise inspect.error
        require(memory.attempts==0 and result.succeeded and inspect.count==1 and inspect.row)
        return inspect.row
    return scan


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list",action="store_true")
    group.add_argument("--session")
    group.add_argument("--import-session")
    parser.add_argument("--image")
    parser.add_argument("--sha")
    parser.add_argument("--all-frames",action="store_true")
    parser.add_argument("--manifest-sha")
    args=parser.parse_args()
    if args.all_frames or args.manifest_sha is not None:
        require(args.all_frames and args.manifest_sha and args.session
                and args.image is None and args.sha is None and DIGEST.fullmatch(args.manifest_sha))
        return analyze(args.session,manifest_sha=args.manifest_sha)
    if args.image is not None or args.sha is not None:
        require(bool(args.image and args.sha and args.session))
        return preview(args.session,args.image,args.sha)
    if args.import_session is not None:
        return import_session(args.import_session)
    return listing() if args.list else analyze(args.session)


if __name__=="__main__":
    try:
        data=dict(ok=True,**main())
    except Exception as exc:
        reason=str(exc) if isinstance(exc,Invalid) else "无法复核采样，请检查本机目录、文件完整性和引擎。"
        data=dict(ok=False,message=reason)
    print(json.dumps(dict(**data,ready=False,verifiedLive=False,deviceInputs=0),ensure_ascii=False),flush=True)
