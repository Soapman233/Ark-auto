"""Opt-in, local snapshots from a single verified training deployment.

The caller supplies only R1 training frames. Buffer copies during the gesture,
then encode after release. A saved observation is never an action receipt.
"""
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic

_LIMITS = {"before": 2, "lift": 3, "direction": 2, "after": 2}


def open_session(req, report, guard):
    if req.get("lessonEvidence") is not True:
        return None
    report.doc["lessonEvidence"] = stats = dict(saved=0, state="unavailable")
    try:
        from desktop_course import validate
        validate(req)
        d = Path(report.directory)
        if (req.get("firstDeployment") is not True or guard.pc or guard.token != req["token"]
                or d.name != req.get("session") or d.resolve(strict=True) != d
                or d/"STOP" not in guard.markers or not d.is_dir()):
            return None
        rec = _Frames(d, guard, stats)
        return rec if rec.active() else None
    except Exception:
        return None


class _Frames:
    def __init__(self, directory, guard, stats):
        self.directory = directory
        self.guard = guard
        self.stats = stats
        self.frames = []
        self.started = monotonic()
        self.closed = False

    def active(self):
        return (not self.closed and not self.guard.event.is_set()
                and not any(p.exists() for p in self.guard.markers))

    def remember(self, stage, image, *, diagnostic=False):
        try:
            if (stage not in _LIMITS or not self.active() or image.shape != (720,1280,3)
                    or image.dtype != "uint8"):
                return
            # One rejected observation can use a spare slot, never displace
            # either member of the pair used by the deployment checks.
            rejected = stage+"_unverified"
            spare = next((i for i,(s,_,_) in enumerate(self.frames) if s==rejected), None)
            count = sum(s==stage for s,_,_ in self.frames)
            if count >= _LIMITS[stage] or (diagnostic and spare is not None):
                return
            if spare is not None and count+1 >= _LIMITS[stage]:
                del self.frames[spare]
            label = rejected if diagnostic else stage
            self.frames.append((label, round((monotonic()-self.started)*1000), image.copy()))
        except Exception:
            # Diagnostics must not change the gesture or the verification.
            self.stats["dropped"] = self.stats.get("dropped",0)+1

    def finish(self):
        if self.closed:
            return
        try:
            from PIL import Image
            folder = self.directory/"lesson-evidence"
            seen = set()
            self.stats["state"] = "empty"
            for stage, ms, image in self.frames:
                if not self.active():
                    self.stats["state"] = "stopped"
                    break
                key = sha256(image).hexdigest()
                if key in seen:
                    continue
                if not seen:
                    if self.directory.resolve(strict=True) != self.directory:
                        raise ValueError("Session changed")
                    folder.mkdir()
                if folder.resolve(strict=True) != folder:
                    raise ValueError("Evidence folder changed")
                name = f"{len(seen)+1:02}-{stage}.png"
                with (folder/name).open("xb") as file:
                    Image.fromarray(image[:,:,::-1]).save(file,format="PNG",compress_level=1)
                entry = dict(image=name, stage=stage, observedMs=ms, bgrSha256=key,
                             diagnosticOnly=stage.endswith("_unverified"))
                # Only append to a manifest we created for this session.
                mode = "a" if seen else "x"
                with (folder/"manifest.jsonl").open(mode,encoding="utf8") as log:
                    log.write(json.dumps(entry)+"\n")
                seen.add(key)
                self.stats.update(state="saved", saved=len(seen), path="lesson-evidence/manifest.jsonl")
        except Exception:
            self.stats["state"] = "error"
        finally:
            self.closed = True
            self.frames.clear()
