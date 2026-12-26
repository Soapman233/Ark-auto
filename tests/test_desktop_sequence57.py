"""Verify exact task and action chains across rotated native logs. Offline only."""
import gzip
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
import test_desktop_joint_audit as f
import desktop_joint_audit as audit

VALID = ("direct", "confirmed")
INVALID = ("missing", "failed", "repeated", "denied", "late", "missing_end", "duplicate_end",
           "uncompleted", "misbound", "wrong_owner", "reused_task", "wrong_action",
           "premature", "foreign_click", "bad_id", "extra", "no_start", "repeat_start",
           "wrong_start", "wrong_reco", "wrong_node", "wrong_target", "off_prompt","slow_click")


def sample(tmp, device, name):
    s = f.Session(tmp, device+"-"+name, device=device, scan=False)
    f.AuditTests().with_ready_identity(s, "v0.5.7")
    s.status.update(tacticPicks=0, tacticHandoffs=0)
    proof = s.rows[4]["result"]["ready"]["readyProof"]
    proof.update(clickBudgetMs=3500, confirmedPrompt=name in ("confirmed", "failed", "missing", "repeated", "wrong_action"))
    if name == "off_prompt":
        proof["confirmedPrompt"] = True
    if name == "slow_click":
        s.rows[3]["readyTiming"]["elapsedMs"] = 6000
    native = [s.native[0]]
    owners = [0]
    for rnd, (at, key, action) in enumerate(s.native[1:], 1):
        fault = name if rnd == 1 else None
        batch = [(at-(3.8 if fault=="slow_click" else .1), "Battle.ReadyOnce", "DoNothing"), (at, key, action)]
        if fault in ("confirmed","failed","repeated","denied","wrong_action","off_prompt"):
            batch.append((at+.3, "Battle.ConfirmReady", "LongPressKey" if fault=="wrong_action" else "Click", fault!="failed"))
        if fault == "repeated":
            batch.append((at+.4, "Battle.ConfirmReady", "Click"))
        if fault != "missing_end":
            delay = 16.716 if fault=="late" else -.05 if fault=="premature" else .85 if rnd==1 else .15
            batch.append((at+delay,"Battle.ReadySubmitted","DoNothing"))
        if fault=="duplicate_end":
            batch.append((at+.91,"Battle.ReadySubmitted","DoNothing"))
        if fault=="extra":
            batch.append((at+8,"Battle.ConfirmReady","Click"))
        native.extend(batch)
        owners.extend([1 if rnd==2 and name=="reused_task" else rnd]*len(batch))
    s.native = native
    # Use the fixture's complete session logs, supplement its actions with
    # node completion records. Split a single task across gzip rotation.
    with patch.object(f,"audit_session"):
        s.run()
    path = s.base/"maa/maafw.log"
    out = []
    for k, line in enumerate(path.read_text("utf8").splitlines()):
        if k == 0:
            out.append(line)
            continue
        act=json.loads(line.split("[result=")[1][:-1])
        broken = k == 2
        owner=93 if broken and name=="wrong_owner" else owners[k]
        if act["name"]=="Battle.ClickReady":
            bad = broken and name=="wrong_target"
            act["detail"] = (dict(keycode=[66 if bad else 67], duration=100) if device=="pc"
                             else dict(point=[0,0] if bad else [1192,121]))
        if act["name"]=="Battle.ConfirmReady":
            act["detail"] = dict(point=[390,480] if name=="off_prompt" else [960,483])
        line=line.split("[result=")[0]+"[result="+json.dumps(act,separators=(",",":"))+"]"
        start=dict(name=act["name"], action_id=act["action_id"], task_id=91 if broken and name=="wrong_start" else owners[k],
                   reco_id=k+(100 if broken and name=="wrong_reco" else 0),
                   parent=dict(kind="node",id=k+(100 if broken and name=="wrong_node" else 0)))
        prefix=line.split("[TaskBase::")[0]
        if broken and name=="slow_click":
            then=datetime.fromisoformat(line[1:24])-timedelta(seconds=3.5)
            prefix="["+then.isoformat(" ",timespec="milliseconds")+prefix[24:]
        if not (broken and name=="no_start"):
            for _ in range(2 if broken and name=="repeat_start" else 1):
                out.append(prefix+"[msg=Node.Action.Starting] [details="+json.dumps(start,separators=(",",":"))+"]")
        if broken and name == "bad_id":
            line=line.replace('"action_id":3','"action_id":false')
        if broken and name == "foreign_click":
            line=line.replace("Px42","Px43")
        out.append(line)
        done=dict(action_id=act["action_id"]+(999 if broken and name=="misbound" else 0),
                  completed=not(broken and name=="uncompleted"),name=act["name"],node_id=k,reco_id=k)
        out.append(line.split("[TaskBase::")[0]+"[PipelineTask::run_next] PipelineTask node done [result="+
                   json.dumps(done,separators=(",",":"))+f"] [task_id_={owner}]")
    with gzip.open(path.with_name("maafw.bak.1.log.gz"),"wb") as stream:
        stream.write(("\n".join(out[:4])+"\n").encode())
    path.write_text("\n".join(out[4:])+"\n","utf8")
    result=audit.audit_session(s.path)
    return dict(device=device, case=name, accepted=result["accepted"], receipts=result["readyReceipts"],
                passed=result["acceptedRounds"], flags=result["flags"], first=result["rounds"][0]["flags"])


def matrix():
    with TemporaryDirectory() as tmp:
        return [sample(tmp,d,n) for d in ("pc","adb") for n in VALID+INVALID]


def history():
    # Historical logs lack modern per-click proof fields. Test only the
    # native decoder, using a two-second window after each archived click.
    result = []
    for device, folder, pids in (
            ("pc",ROOT/".runtime/ark-full/ArkHarness/logs/live/alpha-ark/maa",(64132,60784,50316)),
            ("adb",ROOT/"runs/desktop/joint034-live-01-c/live/alpha-ark/maa",(74608,)),
            ("adb",ROOT/"runs/desktop/joint034-live-01-b/live/alpha-ark/maa",
             (json.loads((ROOT/"runs/desktop/joint034-live-01-b/status.json").read_bytes())["pid"],))):
        for pid in pids:
            nodes, errors = ([],{},{},device), set()
            clicks,_=audit.native_events(folder,pid,f.ZONE,device,errors,ready=nodes)
            assert not errors
            for t in clicks:
                task=audit._native_ready(*nodes,t-1.5,t+2,t,dict(confirmedPrompt=pid==60784,clickBudgetMs=3500))
                result.append(dict(device=device,pid=pid,task=task,click=t))
    assert len(result)==9 and sum(bool(r["task"]) for r in result)==8 and result[-1]["task"] is None
    return result


class SequenceTests(unittest.TestCase):
    def test_reject_inconsistent_reports(self):
        for r in matrix():
            self.assertEqual(r["accepted"],r["case"] in VALID,r)
            if r["accepted"]:
                self.assertEqual(r["receipts"],14)
                self.assertEqual(r["passed"],14)
            elif r["case"] not in ("foreign_click", "reused_task", "extra"):
                self.assertIn("readySequence", r["first"], r)


def record(prior):
    assert __debug__ and Path(audit.__file__).resolve().is_relative_to(APP)
    if prior:
        assert APP == ROOT/"dist/ArkAuto-Joint056-Alliance13-win-x64"
    rows=matrix()
    passed=sum(r["accepted"] and r["case"] in VALID for r in rows)
    false=sum(r["accepted"] and r["case"] in INVALID for r in rows)
    assert passed==4 and (false>0 if prior else false==0)
    old=[] if prior else history()
    doc=dict(offline=True,deviceInputs=0,verifiedLive=False,synthetic=rows,validAccepted=passed,
             falseAccepted=false,nativeOnly=old,module=sha256(Path(audit.__file__).read_bytes()).hexdigest())
    path=Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment057"))/"sequence"
    path.mkdir(parents=True,exist_ok=True)
    label="prior" if prior else "source" if APP==ROOT else "bundle"
    (path/(label+".json")).write_text(json.dumps(doc,indent=2)+"\n",encoding="utf8")
    print(label, passed, false, len(old))


if __name__=="__main__":
    if sys.argv[1:] in (["--record"],["--prior"]):
        record("--prior" in sys.argv)
    else:
        unittest.main()
