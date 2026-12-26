"""Local release evidence. Never invoke the client, connect a device or start a match."""
from datetime import datetime
from hashlib import file_digest
import argparse
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tools"))
from desktop_joint_audit import audit_sessions

GOAL = 3
ID = re.compile(r"\d{8}-\d{6}-[a-f0-9]{6}")


def series(reports):
    """Every consecutive attempt counts. A new build or device starts at zero."""
    current, longest, wins = [], 0, 0
    seen = set()
    until = None
    prior = None
    for r in reports:
        identity = tuple(r.get(k) for k in ("version","build","device","modeId"))
        session = r.get("session")
        start, end = r.get("startedAt"), r.get("endedAt")
        if prior != identity:
            current.clear()
        prior = identity
        ok = (r.get("source")=="desktop" and r.get("controlled") and r.get("accepted")
              and r.get("continuous") and not r.get("duplicate") and not r.get("operatorAssisted")
              and not r.get("midMatch") and r.get("settlement") in ("completed","defeat")
              and all(identity) and session and session not in seen and start and end and start < end
              and (until is None or start > until)
              and r.get("firstRound")==1 and r.get("lastRound")==r.get("acceptedRounds")==r.get("readyReceipts")
              and r.get("readyReceipts")==len(r.get("rounds",())) and r.get("readyReceipts")
              and all(t.get("readyTask") and not t.get("flags") and t.get("readyReceipt")
                      and t.get("marginSec") is not None and t["marginSec"]>0 for t in r["rounds"]))
        seen.add(session)
        if end:
            until=max(until or end,end)
        if not ok:
            current.clear()
            continue
        current.append(session)
        longest=max(longest,len(current))
        wins+=int(r["settlement"]=="completed")
    return dict(attempts=len(reports), current=len(current), lastSessions=current[-GOAL:], longest=longest,
                verifiedWins=wins, target=GOAL, reviewCandidate=len(current)>=GOAL)


def assess(folder, version, build=None):
    runs, invalid = [], []
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if not path.is_dir() or not ID.fullmatch(path.name):
                continue
            try:
                req = json.loads((path/"request.json").read_bytes())
                if req.get("mode") in ("solo","training"):
                    continue
                if req.get("mode")!="joint" or req.get("clientVersion")!=version or (
                        build and req.get("buildId")!=build):
                    raise ValueError("Cannot identify request")
                runs.append(path)
            except (OSError, ValueError, AttributeError):
                invalid.append(path.name)
    data = audit_sessions(runs)["sessions"]
    status = series(data)
    if invalid:
        status.update(current=0,lastSessions=[],reviewCandidate=False)
    return dict(version=version, build=build, unreadable=invalid, **status,
                failures=[dict(session=r["session"],flags=r["flags"],
                               rounds=[t["round"] for t in r["rounds"] if t["flags"]])
                          for r in data if not r.get("accepted")])


def collect():
    command = (ROOT/"启动卫戍助手.cmd").read_bytes()
    release = re.search(rb"ArkAuto-Joint([0-9]+)-Alliance13-win-x64\.exe",command)
    if not release:
        raise ValueError("Missing default release")
    evidence = ROOT/"runs/desktop"/("assessment"+release[1].decode("ascii"))/"bundle"
    summary = json.loads((evidence/"summary.json").read_bytes())
    smoke = json.loads((evidence/"check.json").read_bytes())
    if (not summary["passed"] or not summary["offline"] or summary["verifiedLive"]
            or summary["exe"]!=release[0].decode("ascii")):
        raise ValueError("Unverified build")
    with (ROOT/"dist"/summary["exe"]).open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest().upper()!=summary["sha256"]:
            raise ValueError("Executable was changed after validation")
    build = Path(smoke["exe"]).parent.name
    if not re.fullmatch(r"[0-9A-F]{16}",build):
        raise ValueError("Unknown pack ID")
    version = "v"+summary["version"]
    locations = {"extracted": assess(ROOT/"dist"/Path(summary["exe"]).stem/"runs/desktop",version)}
    if os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])/"ArkAuto/packs"
        locations["singleFile"] = assess(base/build/"runs/desktop",version,build)
    return dict(asOf=datetime.now().astimezone().isoformat(timespec="seconds"), release=version, offlinePassed=True,
                verifiedLive=False, markers=[k for k in ("STOP-PC","STOP-MUMU") if (ROOT/".runtime"/k).exists()],
                locations=locations)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true")
    args=parser.parse_args()
    data=collect()
    if args.json:
        print(json.dumps(data,indent=2,ensure_ascii=False))
    else:
        print("卫戍助手",data["release"]," 离线包已通过，实机证据须单独复核。")
        for key,r in data["locations"].items():
            print("单文件版" if key=="singleFile" else "解压版",
                  f'记录 {r["attempts"]} 局，连续符合 {r["current"]}/{GOAL}，主线胜 {r["verifiedWins"]} 局。')
            if r["unreadable"]:
                print("存在未核实请求，暂停累计。",*r["unreadable"])
            if r["reviewCandidate"]:
                print("等待人工复核原始记录。", *r["lastSessions"])
        print("项目内停止标记", *data["markers"])
        print("仅检查本机记录。无设备操作，公开匹配仍暂停。")
