"""One round-two lesson transaction. Reads screenshots only.

watch() observes at most four captures in one eight-second window. An optional
caller-supplied action(intent) records one input and returns its actual timestamp.
No timestamp is inferred. All times use milliseconds relative to started.
audit() accepts [before, before, action, after, after], with session and
actionId on every entry. The caller owns a shared seen set for the session.

The offline CLI takes a JSONL recording and --session. Each frame event needs
image (a PNG basename), bgrSha256 (of its normalized 1280x720 BGR pixels),
session, actionId, sequence and atMs. The middle event supplies session,
actionId, action and issuedMs. No stored OCR or state is trusted by the CLI.
"""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re

if __name__ == "__main__":
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parent))

import desktop_lesson_economy as eco
import desktop_lesson_follow as lesson

_TERMINALS = {"interrupted", "joint", "trainingMenu", "exitPrompt"}


def _plain_shop(image, read, obs):
    """A visible shop after the guide closes. Never used to authorize an input."""
    if (obs["kind"] != "trainingHud" or obs["round"] != 2 or obs["phase"] is not None
            or not eco._training_badge(image) or eco._panel(image, 45) or eco._panel(image, 484)
            or eco._outlined(image, lesson._REFRESH) or eco._outlined(image, lesson._UPGRADE)
            or not all(eco.marker(read(roi, True), text, .95) for roi, text in (
                ([128,16,115,39], "入门协议"), ([140,16,94,35], "入门协议"),
                ([443,21,74,24], "回合2"), ([591,12,112,33], "休息一下"),
                ([791,20,43,28], "25"), ([1164,97,84,34], "准备就绪"),
                ([1130,440,128,37], "刷新")))):
        return None
    funds = eco._text(read([1185,512,42,35], True))
    remaining, level = eco._capacity(read), eco._level(image, read)
    if not re.fullmatch("[0-9]", funds) or remaining is None or not level:
        return None
    slots = [eco._slot(image, read, x, i == 0) for i,x in enumerate(eco._CENTERS[level])]
    if not all(slots):
        return None
    return dict(kind="trainingHud", modeId=eco.TRAINING, round=2, frame=obs["frame"],
                phase="shop", funds=int(funds), remaining=remaining, cost=None,
                level=level, slots=slots)


def observe(tasker, image, *, after=False):
    """Read one current, uncached frame. An ambiguous shop cannot be a prompt."""
    if getattr(image, "shape", None) != (720,1280,3) or image.dtype != "uint8":
        return {"kind":"unresolved"}
    read = lesson.frame_ocr(tasker, image)
    obs = lesson.observe(image, read)
    if obs.get("frame") != sha256(image.tobytes()).hexdigest():
        return {"kind":"unresolved"}
    if obs["kind"] != "trainingHud" or obs["round"] != 2:
        return obs
    shop = eco.observe(image, read, observation=obs)
    if shop is None and after:
        shop = _plain_shop(image, read, obs)
    if shop and any(s["name"] in ("确认购买", "点击购买", "确认升级") for s in shop["slots"]):
        return {"kind":"unresolved", "frame":obs["frame"]}
    return shop or obs


def _identity(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.strip() == value


def _valid(row):
    try:
        return (isinstance(row,dict) and eco._valid(row) and row["atMs"] >= 0
                and row["phase"] in ("refresh","upgrade","shop")
                and (row["cost"] is None if row["phase"] == "shop" else type(row["cost"]) is int)
                and all(s["name"] not in ("确认购买", "点击购买", "确认升级") for s in row["slots"]))
    except (TypeError, KeyError, ValueError):
        return False


def _pair(rows, session, seen):
    a,b = rows
    if not all(_valid(r) and r.get("session") == session for r in rows):
        return "context"
    if (a["phase"] not in eco._PROMPTS or a["level"] != 1
            or (a["funds"],a["remaining"],a["cost"]) != eco._PROMPTS[a["phase"]]
            or any(a[k] != b[k] for k in ("phase","funds","remaining","cost","level","slots"))
            or a["phase"]=="refresh" and any(s["sold"] for s in a["slots"])):
        return "promptMismatch"
    if (a["frame"]==b["frame"] or any((session,"frame",r["frame"]) in seen for r in rows)):
        return "repeat"
    if b["sequence"]!=a["sequence"]+1 or not 200 <= b["atMs"]-a["atMs"] <= 2000:
        return "timing"
    return None


def _issued(event, session, aid, phase, latest):
    return (isinstance(event, dict) and event.get("session") == session and event.get("actionId") == aid
            and event.get("action") == phase and type(event.get("issuedMs")) is int
            and latest < event["issuedMs"] <= latest+1000 and event.get("submitted", True) is True)


def _out(status, reason, samples, reads, *, receipt=None):
    result = dict(status=status, reason=reason, verifiedTransition=receipt is not None, visualOnly=True,
                  reads=reads, samples=samples, round=None, phase=None)
    if receipt:
        result.update(receipt=receipt, round=2, phase="shop", economy=samples[-1])
    elif reason == "prompt":
        result.update(round=2, phase=samples[-1]["phase"], economy=samples[-1])
    return result


def audit(events, *, session, seen=None):
    """Verify a single in-order set of observations. Do not search for a passing subset."""
    seen = set() if seen is None else seen
    if (not _identity(session) or not isinstance(seen,set)
            or not isinstance(events,(list,tuple)) or len(events)!=5
            or not all(isinstance(e,dict) for e in events)):
        return _out("manual","incomplete",[],0)
    a,b,event,c,d = events
    samples = [a,b,c,d]
    aid = event.get("actionId")
    def reject(reason):
        return _out("manual",reason,samples,4)
    if (not _identity(aid) or any(r.get("session")!=session or r.get("actionId")!=aid for r in events)
            or not all(_valid(r) for r in samples)):
        return reject("context")
    reason = _pair([a,b],session,seen)
    if reason:
        return reject(reason)
    if not _issued(event,session,aid,a["phase"],b["atMs"]):
        return reject("action")
    if d["atMs"]-a["atMs"] >= 8000 or d["atMs"] >= 180000:
        return reject("timing")
    # An introductory refresh or upgrade prompt occurs only once per session.
    key = (session,"confirmed",a["phase"])
    if key in seen:
        return reject("repeat")
    receipt = eco.verify([a,b],[c,d],session=session,action_id=aid,action=a["phase"],
                         issued_ms=event["issuedMs"],seen=seen)
    if not receipt:
        return reject("transition")
    seen.add(key)
    return _out("confirmed","transition",samples,4,receipt=receipt)


def watch(controller, tasker, guard, foreground, *, session, clock, wait, started, action=None, seen=None):
    """Read two prompt frames and optionally observe a single recorded action.

    The action callback receives a copy of {session, actionId, action, before,
    latestMs, expiresMs}. It must enforce expiresMs itself and return a dict
    with the matching session, actionId, action and actual issuedMs. Reserve
    before calling, even if it raises or the visual check later fails. Neither
    callbacks nor screenshots are retried. STOP and focus errors propagate.
    """
    guard.check()
    begin = clock()
    reads = 0
    samples = []
    seen = set() if seen is None else seen
    if (not _identity(session) or not isinstance(seen,set) or action is not None and not callable(action)
            or not all(type(v) in (int,float) and isfinite(v) for v in (started,begin))
            or started > begin):
        return _out("manual","context",samples,reads)
    deadline = min(begin+8,started+180)
    previous = begin
    event = None
    def stamp():
        nonlocal previous
        guard.check()
        now = clock()
        if not previous <= now < deadline:
            return None
        previous = now
        return now
    def ms(t):
        return round((t-started)*1000)
    def finish(reason, status="manual"):
        guard.check()
        result = _out(status,reason,samples,reads)
        if event:
            result["recordedAction"] = event
        return result
    def expired():
        return finish("timeout","timeout")

    for i in range(4):
        if stamp() is None:
            return expired()
        foreground()
        at = stamp()
        if at is None or deadline-at < .75:
            return expired()
        reads += 1
        job = controller.post_screencap()
        for _ in range(105):
            now = stamp()
            if now is None or now-at >= 2:
                return expired()
            if job.done:
                break
            wait(min(.02,deadline-now))
        else:
            return expired()
        if not job.succeeded:
            return finish("capture")
        image = job.get()
        if stamp() is None:
            return expired()
        row = observe(tasker,image,after=i>=2)
        now = stamp()
        if now is None or now-at > 2:
            return expired()
        if row.get("kind") in _TERMINALS:
            return finish(row["kind"],"terminal")
        row = dict(row,session=session,sequence=i,atMs=ms(at))
        if not _valid(row) or row["frame"] != sha256(image.tobytes()).hexdigest():
            return finish("unresolved")
        if (any(s["frame"] == row["frame"] for s in samples) or (session,"frame",row["frame"]) in seen):
            return finish("repeat")
        samples.append(row)
        if i == 0 and row["phase"] not in eco._PROMPTS:
            return finish("promptMismatch")
        if i == 1:
            reason = _pair(samples,session,seen)
            if reason:
                return finish(reason)
            phase = row["phase"]
            aid = sha256((session+":"+phase+":"+samples[0]["frame"]+":"+row["frame"]).encode()).hexdigest()
            for s in samples:
                s["actionId"] = aid
            foreground()
            now = stamp()
            if now is None or now-at >= 1:
                return expired()
            if action is None:
                return finish("prompt")
            if deadline-now < 3:
                return expired()
            key = (session,"attempt",phase)
            if key in seen or (session,"confirmed",phase) in seen or (session,"action",aid) in seen:
                return finish("repeat")
            info = dict(session=session,actionId=aid,action=phase,before=deepcopy(samples),
                        latestMs=ms(at),expiresMs=ms(at)+1000)
            seen.add(key)
            record = action(info)
            done = stamp()
            if done is None or done-at > 1:
                return expired()
            if (not _issued(record,session,aid,phase,ms(at))
                    or not ms(now) <= record["issuedMs"] <= ms(done)):
                return finish("action")
            event = dict(session=session,actionId=aid,action=phase,issuedMs=record["issuedMs"])
        elif i >= 2:
            row["actionId"] = event["actionId"]
            if row["phase"] != "shop":
                return finish("transition")
            if i == 3:
                foreground()
                now = stamp()
                if now is None or now-at > 2:
                    return expired()
                result = audit([*samples[:2],event,*samples[2:]],session=session,seen=seen)
                result["recordedAction"] = event
                guard.check()
                return result
        wait(.35 if i == 1 else .25)
    return finish("incomplete")


def audit_images(events, *, session, folder, tasker, seen=None):
    """Rebuild economic observations from lossless, local PNGs before checking them."""
    from PIL import Image
    import numpy as np
    rows = []
    if not isinstance(events,(list,tuple)) or len(events)!=5:
        return _out("manual","incomplete",[],0)
    seen_files = set()
    folder = Path(folder).resolve()
    for i,entry in enumerate(events):
        if not isinstance(entry,dict) or entry.get("session")!=session:
            return _out("manual","context",[],len(seen_files))
        if i==2:
            rows.append(entry)
            continue
        name = entry.get("image")
        if (not isinstance(name,str) or not re.fullmatch(r"[\w.-]{1,128}\.png",name,re.I)
                or entry.get("diagnosticOnly", False) is not False):
            return _out("manual","image",[],len(seen_files))
        source = (folder/name).resolve()
        if source.parent!=folder or source in seen_files or not source.is_file():
            return _out("manual","image",[],len(seen_files))
        seen_files.add(source)
        try:
            with Image.open(source) as stream:
                if (stream.format!="PNG" or stream.size not in ((1280,720),(1920,1080))
                        or getattr(stream,"n_frames",1)!=1):
                    return _out("manual","image",[],len(seen_files))
                rgb = stream.convert("RGB").resize((1280,720), Image.Resampling.BILINEAR)
                image = np.asarray(rgb)[:,:,::-1].copy()
        except (ValueError, OSError, Image.DecompressionBombError):
            return _out("manual","image",[],len(seen_files))
        if entry.get("bgrSha256")!=sha256(image.tobytes()).hexdigest():
            return _out("manual","digest",[],len(seen_files))
        obs = observe(tasker,image,after=i>2)
        if obs.get("kind") in _TERMINALS:
            return _out("terminal",obs["kind"],[],len(seen_files))
        rows.append(dict(obs,**{k:entry.get(k) for k in ("session","actionId","sequence","atMs")}))
    return audit(rows,session=session,seen=seen)


def _offline():
    """Create a Maa OCR resource on a static in-memory image. No device adapter."""
    import os, sys
    kit = Path(__file__).resolve().parents[1]/".runtime/ark-full/ArkHarness"
    sys.path.insert(0,str(kit))
    os.environ["PATH"] = str(kit/"runtime")+os.pathsep+os.environ["PATH"]
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.native import OfflineController
    import numpy as np
    import desktop_text

    class ReadOnly(OfflineController):
        attempts = 0
        def refuse(self,*args):
            self.attempts += 1
            return False
        click = press_key = touch_down = touch_move = touch_up = swipe = refuse

    Tasker.set_log_dir("")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    ctl = ReadOnly(np.zeros((720,1280,3),dtype=np.uint8))
    resource, tasker = Resource(), Tasker()
    if not (ctl.set_screenshot_target_long_side(1280) and ctl.post_connection().wait().succeeded
            and resource.use_cpu() and resource.post_bundle(kit/"resource").wait().succeeded
            and tasker.bind(resource,ctl)):
        raise RuntimeError("无法加载本地离线识别资源")
    desktop_text.warm(tasker,tutorial=True)
    desktop_text.attach(tasker,kit)
    return tasker,ctl,resource


def main():
    import argparse
    parser = argparse.ArgumentParser(description="只读核对入门协议第 2 回合的一次消费记录")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--session",required=True)
    parser.add_argument("--images",type=Path,help="截图目录，默认与记录文件同目录")
    args = parser.parse_args()
    import sys
    # Native OCR dependencies may inspect the process command line on import.
    sys.argv = sys.argv[:1]
    if not args.manifest.is_file() or args.manifest.stat().st_size > 65536:
        parser.error("请选择单次操作的 JSONL 文件")
    rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8-sig").splitlines()]
    tasker, ctl, resource = _offline()
    result = audit_images(rows,session=args.session,folder=args.images or args.manifest.parent,tasker=tasker)
    result.update(offline=True,deviceInputs=0,verifiedLive=False)
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result["verifiedTransition"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
