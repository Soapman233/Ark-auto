"""Join synthetic candidate identity, visual landing and ready evidence in one R15 task.

This checks a supplied incremental proposal against retaining the layout. It
cannot attest to the completeness of an external proposal list, prove actual
device use, confirm an entire match or change any release status.
"""
from hashlib import sha256
import json
from pathlib import Path
from re import fullmatch

import ark_move_policy as policy
import ark_move_review as risk
import ark_shift_budget as budget
import ark_shift_identity as identity
import ark_shift_receipt as visual
from ark_route_cost import require
from desktop_ready import consistent_hud


def fingerprint(value):
    return sha256(json.dumps(value,ensure_ascii=True,sort_keys=True,allow_nan=False,
                             separators=(",",":")).encode("ascii")).hexdigest()


def rule_digest():
    # Include risk constants and the code that interprets them. The trial
    # identifier must separately pin the native generator and model baseline.
    here = Path(__file__).parent
    files = ("ark_move_policy.py","ark_move_review.py","ark_move_audit.py","ark_own_board.py",
             "ark_personal.py","ark_route_cost.py","ark_rescue_window.py","desktop_clock.py",
             "desktop_facing.py","desktop_ready.py","ark_shift_budget.py","ark_shift_identity.py",
             "ark_shift_receipt.py","ark_shift_review.py")
    return fingerprint({k:sha256((here/k).read_bytes()).hexdigest() for k in files})


def command(scope,base,target,before,links,window):
    old,new = policy.moved(base,target)
    return dict(scope=scope,op="move",uid=old[0],id=old[4],source=old[1],target=new[1],
                facing=new[2],observation=fingerprint(before),window=fingerprint(window),
                layout=fingerprint(base),links=fingerprint(links))


def proof_digest(command_sha,trace):
    """A separate receipt binding. No post-action field enters command selection."""
    return fingerprint(dict(command=command_sha,motion=trace["motion"],landing=trace["after"],
                            ready=trace["ready"],readyFrames=trace["readyFrames"]))


def _frames(trace):
    hashes = trace["readyFrames"]
    require(type(hashes) is list and len(hashes)==3,"Missing ready reads or receipt frame")
    shots = [trace["before"]["sha256"],trace["after"]["sha256"],*hashes]
    require(all(type(s) is str and fullmatch("[a-f0-9]{64}",s) and s!="0"*64 for s in shots),
            "Invalid frame identity")
    return shots


def decision(model,base,target,before,window,links):
    """Read only pre-gesture evidence. Charge the same gesture and readback floor as review."""
    scope = before["scope"]
    old,new = policy.moved(base,target)
    src,dst = before["cells"][old[1]],before["cells"][new[1]]
    scores = [window["score"],before["roundScore"],before["timerScore"],before["deployScore"]]
    for p in base:
        row = before["cells"][p[1]]
        scores.extend((row["confidence"],row["dir_confidence"],1-row["p_empty"]))
        if p[3]=="chess":
            scores.extend((row["tier_confidence"],row["itemScore"]))
    require(all(risk._score(v) for v in scores),"Invalid confidence")
    require(before["hudSec"]==window["hudSec"] and scope==window["scope"]
            and before["layout"]["confirmed"] is True and not window["issues"]
            and window["recovered"] is False,"Stale or interrupted turn")
    frame = policy.Frame(scope["stageId"],scope["deployField"],"pc" if scope["device"]=="pc" else "mumu",
                         window["own"],True,window["confirmed"],window["unresolvedSale"],
                         window["saleRequired"],False,dict.fromkeys(policy.SCORES,min(scores)),
                         window["initialMs"],window["elapsedMs"],window["hudSec"]*1000,window["ageMs"])
    quote = budget.budget(scope["device"])
    ev = risk.Evidence(old[0],old[1],new[1],new[2],window["legal"],dst.get("candidateIds") is None,
                       src["confidence"],dst["p_empty"],src["dir_confidence"],
                       quote["requiredMs"]-quote["clockReserveMs"])
    owners = [p["ownerUid"] for p in before["ledger"]["hand"] if p and p["kind"]=="token"]
    return risk.evaluate(model,[base,target],frame,links=links,owners=owners,evidence=[ev])


def _one(model,session,trace):
    require(set(trace)==set("base target links before after motion window ready readyFrames".split()),
            "Incomplete or extra trace")
    base,target = trace["base"],trace["target"]
    before,motion,after = trace["before"],trace["motion"],trace["after"]
    links,window,ready = trace["links"],trace["window"],trace["ready"]
    scope = before["scope"]
    require(len(session["actions"])==1,"Expected one incremental action")
    item = session["actions"][0]
    require(all(item[k]==scope[k] for k in ("session","modeId","seat","taskId","commandId","round"))
            and item["commandSha256"]==fingerprint(command(scope,base,target,before,links,window)),
            "Action belongs to a different frame or command")
    proposal = decision(model,base,target,before,window,links)
    require(proposal["index"]==1 and proposal["reason"]=="review","Unsafe or unsupported move")
    seen = visual.verify(base,target,before,motion,after)
    timing = budget.review(window,motion,seen,ready)
    require(timing["status"]=="bounded","Missing time or ready evidence")
    require(timing["readbackMs"]<=timing["readbackReserveMs"],"Late visual readback")
    for event in ready["events"][:2]:
        require(consistent_hud([before["hudSec"],event["hudSec"]],event["startMs"]-seen["beforeMs"]),
                "Inconsistent cumulative HUD")
    return dict(session=scope["session"],device=scope["device"],task=scope["taskId"],
                command=scope["commandId"],score=proposal["ranking"][0]["utility"],
                landedMs=seen["observedMs"],readyMarginMs=timing["marginMs"])


def review(candidate, model, sessions, traces, *, build):
    """Return diagnostic results only, even with three internally consistent examples."""
    flags = dict(offline=True,synthetic=True,deviceInputs=0,verifiedLive=False,samePolicyVerified=False,
                 reviewCandidate=False,releaseAllowed=False)
    try:
        require(candidate["weightsSha256"]==fingerprint(model)
                and candidate["policySha256"]==rule_digest(),"Different reviewed model or rules")
        require(type(sessions) is list and type(traces) is list and len(sessions)==len(traces),"Incomplete traces")
        normalized = []
        for session,trace in zip(sessions,traces,strict=True):
            require(type(session["receipts"]) is list and len(session["receipts"])==1,"Missing receipt")
            receipt = session["receipts"][0].copy()
            require(receipt.pop("proofSha256")==proof_digest(receipt["commandSha256"],trace),
                    "Unbound action result")
            normalized.append(dict(session,receipts=[receipt]))
        info = identity.review(candidate,normalized,build=build)
        checks = [_one(model,s,t) for s,t in zip(sessions,traces,strict=True)]
        require(len({sha for t in traces for sha in _frames(t)})==5*len(checks),"Reused screenshot")
        require(not {c["command"] for c in checks}.intersection(
                t["before"]["layout"]["commandId"] for t in traces),"Layout points to an incremental move")
        require(len({c["device"] for c in checks})==1 and
                len({c["command"] for c in checks})==len(checks),"Mixed devices or repeated command")
        return dict(status="consistent",identity=info["identitySha256"],checks=checks,**flags)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError,OSError):
        return dict(status="rejected",checks=[],**flags)
