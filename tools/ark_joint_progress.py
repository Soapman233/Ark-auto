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
STYLE_CATALOG = ROOT/"client/data/styles.json"
sys.path.insert(0, str(ROOT/"tools"))
from desktop_joint_audit import DEVICE, MODES, audit_sessions, load, number

GOAL = 3
ID = re.compile(r"\d{8}-\d{6}-[a-f0-9]{6}")
TRAINING_REPORTS = {
    "assessment161/reoffer/model/report.json": "458c345cc85899519965f935bd9bd8a80aa62014f61b093f26b283cf28bed4a5",
    "assessment162/reoffer/verified.json": "86ae9d418150441f12ea7eaac28f1d213129b3a8322793aaf41bc13258a0d7d9",
}
BENCH_REPORTS = {
    "assessment163/bench/model/report.json": "23a25bca97bd0a71659ecd96aa7b07eb36766e6791039bff4974bfaf32557413",
    "assessment164/bench/model/report.json": "7ac8ec5c374a82ca5edfc4d1b2f6b9a14a55119594ba09ceaaaf92cc0cabfcf5",
}


def _offline_reports(root,pins):
    from hashlib import sha256
    for name,pin in pins.items():
        raw = (root/name).read_bytes()
        if sha256(raw).hexdigest()!=pin:
            raise ValueError("Unverified training report")
        r = json.loads(raw)
        if (r["offline"] is not True or r["independent"] is not False or r["verifiedLive"] is not False
                or r["deployed"] is not False or type(r["deviceInputs"]) is not int or r["deviceInputs"]!=0):
            raise ValueError("Not a non-deployed simulation")
        yield r


def withdrawal(root):
    """One model, two disjoint offline populations. Exclude both from release progress."""
    try:
        training,dev = _offline_reports(root,BENCH_REPORTS)
        if (training["trainingOnly"] is not True or dev["trainingOnly"] is not False
                or dev["development"] is not True or training["model"]!=dev["model"]):
            raise ValueError("Mixed withdrawal phases")
        def summary(r,n):
            d,score = r["results"],r["metrics"]["rapid"]
            if (r["openings"]!=n or r["primary"]!="pc" or r["eligible"]!=score["n"]
                    or not 0<r["eligible"]<=r["opportunities"]<=n
                    or not 0<=score["truePositive"]<=min(score["positive"],score["predicted"])
                    or max(score["positive"],score["predicted"])>score["n"]
                    or any(x["total"]!=n or x["compared"]!=r["eligible"] or not 0<=x["hcl"]<=n
                           or not 0<=x["change"]<=x["compared"] for x in d.values())):
                raise ValueError("Wrong withdrawal denominator")
            return dict(openings=n,eligible=r["eligible"],rapid=score,alpha=d["original"]["hcl"],
                        forced=d["bench"]["hcl"],guarded=d["pc"]["hcl"],changed=d["pc"]["change"])
        return dict(checked=True,deployed=False,holdout=summary(training,1200),development=summary(dev,500))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return dict(checked=False,deployed=False)


def specialized(root):
    """Read only the registered offline reports. They never count toward either release test."""
    def summary(report,n):
        totals = report["results"]
        def wins(key):
            row = totals[key]
            if (row["total"]!=n or type(row["hcl"]) is not int or not 0<=row["hcl"]<=n
                    or type(row["change"]) is not int or not 0<=row["change"]<=n):
                raise ValueError("Wrong training denominator")
            return row["hcl"]
        return dict(openings=n,alpha=wins("original"),guarded=wins("pc"),raw=wins("raw"),
                    changed=totals["pc"]["change"])
    try:
        training,dev = _offline_reports(root,TRAINING_REPORTS)
        if (training["trainingOnly"] is not True or training["openings"]!=1200
                or training["opportunities"]!=500 or dev["development"] is not True
                or dev["trainingOnly"] is not False or dev["promotion"] is not False):
            raise ValueError("Mixed phases")
        return dict(checked=True,deployed=False,opportunities=training["opportunities"],
                    samples=training["sizes"],holdout=summary(training,1200),development=summary(dev,500))
    except (OSError,ValueError,TypeError,KeyError):
        return dict(checked=False,deployed=False)


def _receipts(r):
    rounds = r.get("rounds")
    counts = [r.get(k) for k in ("firstRound", "lastRound", "acceptedRounds", "readyReceipts")]
    if (not isinstance(rounds, list) or not rounds or any(type(n) is not int for n in counts)
            or counts != [1, len(rounds), len(rounds), len(rounds)]):
        return False
    tasks = set()
    for row in rounds:
        if not isinstance(row, dict):
            return False
        task, margin = row.get("readyTask"), row.get("marginSec")
        if (type(task) is not int or task <= 0 or task in tasks or row.get("flags")
                or row.get("readyReceipt") is not True or not number(margin) or margin <= 0):
            return False
        tasks.add(task)
    return True


def _ready_summary(games):
    """Only the last eligible series, never cherry-pick fast rounds from past attempts."""
    if not games:
        return None
    samples = [(game["session"], index, row) for game in games
               for index, row in enumerate(game["rounds"], start=1)]
    def evidence(sample):
        session, index, row = sample
        return dict(session=session, round=index, task=row["readyTask"],
                    elapsedMs=row["elapsedMs"], marginSec=row["marginSec"])
    if not all(type(row.get("elapsedMs")) is int and row["elapsedMs"] > 0 for _, _, row in samples):
        return None
    ordered = sorted(samples, key=lambda item: item[2]["elapsedMs"])
    lowest = min(samples, key=lambda item: item[2]["marginSec"])
    measured = [(session, index, row["prepIntervals"]) for session, index, row in samples
                if row.get("prepIntervals")]
    slow_prep = None
    if measured:
        sid, rnd, gap = max(measured, key=lambda item: item[2]["longestMs"])
        slow_prep = dict(session=sid, round=rnd, **gap)
    return dict(games=len(games), rounds=len(samples),
                prepMeasuredRounds=len(measured), longestPrepInterval=slow_prep,
                p95Ms=ordered[(95*len(ordered)-1)//100][2]["elapsedMs"],
                slowest=evidence(ordered[-1]), leastMargin=evidence(lowest),
                supplyHandoffs=sum(r.get("supplyHandoffs", 0) for r in games),
                recoveries=sum(r.get("recoveries", 0) for r in games))


def series(reports):
    """Keep consecutive records for the same build, device, mode and base model."""
    current, longest, wins = [], 0, 0
    seen = set()
    hidden, hidden_wins = 0, 0
    until = None
    prior = None
    for r in reports:
        identity = tuple(r.get(k) for k in ("version","build","device","modeId"))
        if r.get("alphaModel") is not None:
            identity += (r["alphaModel"],)
        session = r.get("session")
        start, end = r.get("startedAt"), r.get("endedAt")
        if prior != identity:
            current.clear()
        prior = identity
        known = isinstance(session, str) and bool(session.strip())
        ok = (r.get("source")=="desktop" and r.get("controlled") is True and r.get("accepted") is True
              and r.get("continuous") is True and not r.get("duplicate") and not r.get("operatorAssisted")
              and not r.get("midMatch") and r.get("settlement") in ("completed","defeat")
              and all(isinstance(v,str) and v.strip() for v in identity)
              and identity[2] in DEVICE and identity[3] in MODES and not r.get("flags")
              and known and session not in seen and isinstance(start,str) and isinstance(end,str)
              and start and start < end and (until is None or start > until) and _receipts(r))
        if known:
            seen.add(session)
        if isinstance(end,str) and end:
            until=max(until or end,end)
        if not ok:
            current.clear()
            continue
        current.append(r)
        longest=max(longest,len(current))
        passed=r.get("passedRounds")
        wins+=int(passed>=14 if type(passed) is int else r["settlement"]=="completed")
        hidden+=int(r["lastRound"]==15)
        hidden_wins+=int(r["lastRound"]==15 and passed==15)
    return dict(attempts=len(reports), current=len(current), lastSessions=[r["session"] for r in current[-GOAL:]],
                readySummary=_ready_summary(current[-GOAL:]), longest=longest,
                verifiedWins=wins, hiddenAttempts=hidden, hiddenWins=hidden_wins,
                target=GOAL, reviewCandidate=len(current)>=GOAL)


def _briefing_styles():
    # Mirror the rules/core filter of Strategy.StandardChoices. Mode-specific
    # exclusions and the MuMu device binding stay in desktop_briefing.requested.
    styles = json.loads(STYLE_CATALOG.read_bytes())
    if not isinstance(styles, list):
        raise ValueError("Invalid style catalog")
    return {s["id"] for s in styles if isinstance(s, dict) and s.get("status") == "rules"
            and isinstance(s.get("id"), str) and s["id"].strip()
            and isinstance(s.get("core"), list) and s["core"]}


def assess(folder, version, build=None, *, check_entry=False):
    runs, invalid, order, requests = [], [], [], []
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if not path.is_dir() or not ID.fullmatch(path.name):
                continue
            try:
                # Reject ambiguous keys before filtering solo/training records.
                req = load(path/"request.json", set(), "request")
                if req.get("mode") in ("solo","training"):
                    continue
                if (req.get("session")!=path.name or not isinstance(req.get("device"),str)
                        or req["device"] not in DEVICE or req.get("mode")!="joint"
                        or req.get("clientVersion")!=version or (
                        build and req.get("buildId")!=build)):
                    raise ValueError("Cannot identify request")
                runs.append(path)
                requests.append(req)
                order.append(True)
            except (OSError, ValueError, AttributeError):
                invalid.append(path.name)
                order.append(False)
    data = audit_sessions(runs)["sessions"]
    if check_entry:
        # Cross-platform fixture tests exercise log format, but a real build
        # can only qualify through an opening it actually offers.
        from desktop_briefing import requested, STANDARD
        playable = _briefing_styles()
        bound_owner = tuple(map(int,version.lstrip("v").split("."))) >= (0,6,1)
        for request, report in zip(requests, data, strict=True):
            try:
                # Controller.BriefingRequest has no prior map, round or commander.
                # These switches are either omitted or JSON false in a real request.
                supported = (report["modeId"] == STANDARD and requested(request)
                             and (not bound_owner or all(type(request.get(key)) is int and request[key] > 0
                                  for key in ("ownerPid","ownerCreatedUtcFileTime")))
                             and request.get("style") in playable
                             and type(request.get("boardEvidence", False)) is bool
                             and all(request.get(k) is None for k in ("round","commander","modeId","stageId"))
                             and all(request.get(k, False) is False for k in
                                     ("squad10","alliance13","reverse","allowPivot","preferReward")))
            except (TypeError, ValueError, KeyError):
                supported = False
            if not supported:
                report.update(accepted=False, continuous=False)
                report["flags"].append("unsupportedOpening")
    # Preserve chronological gaps without splitting duplicate detection into batches.
    records = iter(data)
    status = series([next(records) if ok else {} for ok in order])
    if invalid:
        status.update(current=0,lastSessions=[],reviewCandidate=False,readySummary=None)
    return dict(version=version, build=build, unreadable=invalid, **status,
                failures=[dict(session=r["session"],flags=r["flags"],
                               rounds=[t["round"] for t in r["rounds"] if t["flags"]])
                          for r in data if not r.get("accepted")])


def _joint_number(version):
    # Development series use a two-digit minor followed by a single
    # patch digit. 0.9.9 -> 099, 0.10.0 -> 100. Do not alias 1.0.0.
    match = re.fullmatch(r"0\.(0|[1-9][0-9]*)\.([0-9])", version)
    if not match:
        raise ValueError("Unknown joint build series")
    return match[1].zfill(2) + match[2]


def _bundle_dir(number):
    # Old replay batches and joint release numbers no longer advance together.
    root = ROOT/"runs/desktop"
    folder = root/"builds"/("Joint"+number) if int(number)>=105 else root/("assessment"+number)
    return folder/"bundle"


def collect():
    command = (ROOT/"启动卫戍助手.cmd").read_bytes()
    release = re.search(rb"ArkAuto-Joint([0-9]+)-Alliance13-win-x64\.exe",command)
    if not release:
        raise ValueError("Missing default release")
    evidence = _bundle_dir(release[1].decode("ascii"))
    summary = json.loads((evidence/"summary.json").read_bytes())
    smoke = json.loads((evidence/"check.json").read_bytes())
    if (summary["passed"] is not True or summary["offline"] is not True or summary["verifiedLive"] is not False
            or type(summary["deviceInputs"]) is not int or summary["deviceInputs"] != 0
            or summary["exe"]!=release[0].decode("ascii")
            or _joint_number(summary["version"]) != release[1].decode("ascii")
            or any(smoke[k] is not True for k in ("passed","engine","native"))):
        raise ValueError("Unverified build")
    with (ROOT/"dist"/summary["exe"]).open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest().upper()!=summary["sha256"]:
            raise ValueError("Executable was changed after validation")
    build = Path(smoke["exe"]).parent.name
    # Launcher.cs selects the cache by the first 16 hex digits of the ZIP digest.
    if (not re.fullmatch(r"[0-9A-F]{64}", summary["zipSha256"])
            or build != summary["zipSha256"][:16] or Path(smoke["exe"]).name!="ArkAuto.exe"):
        raise ValueError("Unknown pack ID")
    version = "v"+summary["version"]
    locations = {"extracted": assess(ROOT/"dist"/Path(summary["exe"]).stem/"runs/desktop",version,
                                     check_entry=True)}
    if os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])/"ArkAuto/packs"
        locations["singleFile"] = assess(base/build/"runs/desktop",version,build,check_entry=True)
    return dict(asOf=datetime.now().astimezone().isoformat(timespec="seconds"), release=version, offlinePassed=True,
                verifiedLive=False, markers=[k for k in ("STOP-PC","STOP-MUMU") if (ROOT/".runtime"/k).exists()],
                locations=locations)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true")
    parser.add_argument("--with-decision",action="store_true",
                        help="Also check the sealed independent trial and require matching live policy evidence.")
    parser.add_argument("--require-review", action="store_true",
                        help="Exit 1 unless the verified single-file build qualifies for manual review.")
    args=parser.parse_args()
    try:
        data=collect()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"本地构建或验收记录不完整，无法复核（{type(exc).__name__}）。", file=sys.stderr)
        raise SystemExit(2)
    if args.with_decision:
        import ark_decision_progress as decision
        data["dualReview"]=decision.combined(ROOT/"runs/desktop/assessment135",data["locations"])
        data["reoffer"]=specialized(ROOT/"runs/desktop")
        data["withdrawal"]=withdrawal(ROOT/"runs/desktop")
    if args.json:
        print(json.dumps(data,indent=2,ensure_ascii=False))
    else:
        print("卫戍助手",data["release"]," 离线包已通过，实机证据须单独复核。")
        for key,r in data["locations"].items():
            print("单文件版" if key=="singleFile" else "解压版",
                  f'记录 {r["attempts"]} 局，连续符合 {r["current"]}/{GOAL}，主线胜 {r["verifiedWins"]} 局，'
                  f'隐藏战胜 {r["hiddenWins"]}/{r["hiddenAttempts"]}。')
            if r["unreadable"]:
                print("存在未核实请求，暂停累计。",*r["unreadable"])
            if r["failures"]:
                last = r["failures"][-1]
                print("最近一次未通过", last["session"], "、".join(last["flags"]))
            if r["readySummary"]:
                timing = r["readySummary"]
                slow, low = timing["slowest"], timing["leastMargin"]
                print(f'  最近连续 {timing["games"]} 局共 {timing["rounds"]} 回合，就绪 P95 为 {timing["p95Ms"]} 毫秒，'
                      f'机密商店到账 {timing["supplyHandoffs"]} 次，整备恢复 {timing["recoveries"]} 次。')
                print(f'  就绪最慢 {slow["elapsedMs"]} 毫秒（{slow["session"]} 第 {slow["round"]} 回合），'
                      f'最少剩余 {low["marginSec"]} 秒（{low["session"]} 第 {low["round"]} 回合）。')
                if gap := timing["longestPrepInterval"]:
                    print(f'  整备记录间隔最长 {gap["longestMs"]} 毫秒（{gap["session"]} 第 {gap["round"]} 回合），'
                          f'覆盖 {timing["prepMeasuredRounds"]}/{timing["rounds"]} 回合。')
            if r["reviewCandidate"]:
                print("等待人工复核原始记录。", *r["lastSessions"])
        if args.with_decision:
            if data["reoffer"]["checked"]:
                experiment = data["reoffer"]
                sizes,dev = experiment["samples"],experiment["development"]
                print(f'保卡专项离线训练已完成，{experiment["opportunities"]} 组候选，'
                      f'实际训练改卖 {sizes["swap"]} 组、提前结束整备 {sizes["end"]} 组。')
                print(f'开发复测 {dev["openings"]} 局，隐藏战原版 {dev["alpha"]} 胜，'
                      f'自训原始评分 {dev["raw"]} 胜，启用保护后改选 {dev["changed"]} 局、'
                      f'共 {dev["guarded"]} 胜。未部署，单独统计。')
            else:
                print("未核实第 161 和 162 批保卡专项离线报告。")
            if data["withdrawal"]["checked"]:
                train,dev = (data["withdrawal"][k] for k in ("holdout","development"))
                risk = dev["rapid"]
                print(f'撤回核心卡专项已完成，训练 {train["eligible"]} 对，开发 {dev["eligible"]} 对，'
                      f'开发集两步内转售识别 {risk["truePositive"]}/{risk["positive"]}，'
                      f'误报 {risk["predicted"]-risk["truePositive"]} 次。')
                print(f'同一批 {dev["openings"]} 局开发对照，隐藏战原版 {dev["alpha"]} 胜，'
                      f'全部撤回 {dev["forced"]} 胜，保护策略改选 {dev["changed"]} 局、'
                      f'共 {dev["guarded"]} 胜。未部署，不计入独立复赛。')
            else:
                print("未核实第 163 和 164 批撤回核心卡专项离线报告。")
            decision.display(data["dualReview"])
        print("项目内停止标记", *data["markers"])
        print("仅检查本机记录。无设备操作，公开匹配仍暂停。")
    if args.with_decision and not data["dualReview"]["independent"]["checked"]:
        raise SystemExit(2)
    if args.require_review and not data.get("dualReview",data["locations"].get("singleFile",{})).get("reviewCandidate"):
        raise SystemExit(1)
