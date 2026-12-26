"""Prep.ShopNext -> Prep.Read against captured screens using the real Maa router."""
from hashlib import sha256
import json
import os
from pathlib import Path
from time import perf_counter, process_time
from types import SimpleNamespace as NS
from unittest.mock import patch


def compare(worker, ctrl, frame, session, files, root, app, baseline):
    from desktop_resolution import JointClock
    from harness.core.execution import PrepCutoff
    from desktop_text import joint_observations

    native, cases = frame.rows, {}
    def run(label, final="mid3", *, rnd=3, prior=52, command="buy", inject=None):
        live = worker()
        live.req.update(device="adb")
        live.state.round = live.state.prep_round = live.state.holdings_round = rnd
        live.state.band_id = "band_amiya"
        live.state.actions = 1
        live.facts.update(previous="Prep.ShopNext",command=command)
        live.clock = JointClock()
        live.report = NS(doc={})
        live.start_prep_timer(rnd,perf_counter(),prior)
        initial = live.state._deadline
        ctrl.task,ctrl.current,ctrl.final,ctrl.log = "entry",final,final,[]
        row=cases[label]=dict(requestedRound=rnd,command=command,initialSec=prior,image=final,
                              injected=inject,captures=ctrl.log,secondsReads=[])
        def rows(f,name,**kw):
            if name=="Screen.PrepSeconds":
                result=native(f,name,**kw)
                row["secondsReads"].append([r.text for r in result])
                if inject=="blank":
                    return []
                if type(inject) is int:
                    return [NS(text=str(inject),score=.999)]
            if name=="Screen.Mode" and inject=="foreign":
                return [NS(text="入门协议",score=.999)]
            return native(f,name,**kw)
        begin,cpu=perf_counter(),process_time()
        with joint_observations(), patch.object(frame,"rows",rows):
            try:
                live.step()
            except (RuntimeError, ValueError, PrepCutoff) as error:
                row.update(error=str(error),errorType=type(error).__name__)
        assert session.desktop_wait_owner is None and "read" not in vars(live.reader)
        assert not ctrl.inputs and len(ctrl.log)==1,ctrl.log
        now=perf_counter()
        row.update(round=live.state.round,clockRound=live.state.clock_round,
                   remaining=round(live.state._deadline-now,3),change=round(live.state._deadline-initial,3),
                   wallMs=round((now-begin)*1000,2),cpuMs=round((process_time()-cpu)*1e3,2),stats=live.report.doc)
        if getattr(live,"observed",None):
            own=live.observed["self"]
            row.update(funds=own.get("funds"),deployed=own.get("deployCount"),
                       stateHash=sha256(json.dumps(live.observed,sort_keys=True).encode()).hexdigest())
            # Probe the budget only. No policy action, click or receipt is manufactured.
            if final=="mid3" and not row.get("error"):
                slot=2
                card=own["shop"]["slots"][slot]
                assert card["sold"] is False and 0<card["price"]<=own["funds"]
                limit=live.clock.reserve(dict(name="buy",slot=slot),row["remaining"],
                            rnd=rnd,boss=False,view=live.observed,track=live.track)
                row.update(exampleBuyReserveSec=limit,insideReserve=row["remaining"]<=limit)
        print(label,row,flush=True)
        return row

    first=run("r1","bought",rnd=1,prior=34)
    for command in ("buy","level","refresh"):
        run(command,command=command)
    run("r9","9mid",rnd=9,prior=82)
    for key,img in (("jump","9mid"),("older","bought")):
        run(key,img)
    run("foreign",inject="foreign")
    run("shorterLocal",prior=10)
    run("shortened",inject=9)
    run("expired",inject=0)
    run("blank",inject="blank")
    run("invalid",inject=200)
    if baseline:
        assert cases["jump"]["round"]==9 and cases["older"]["round"]==1
        assert cases["foreign"]["round"]==3 and first["remaining"]>20
        assert not cases["buy"]["insideReserve"] and cases["expired"]["remaining"]>10
        assert not any(v.get("error") or v["secondsReads"] for v in cases.values())
    else:
        for name,seconds in (("r1",8),("r9",23),("buy",18),("refresh",18),("level",18),
                             ("shorterLocal",10),("shortened",9),("blank",52)):
            c=cases[name]
            assert not c.get("error") and c["remaining"]<=seconds and c["change"]<=0
            assert len(c["secondsReads"])==1
        assert cases["buy"]["insideReserve"] and cases["shorterLocal"]["change"]==0
        assert cases["expired"]["errorType"]=="PrepCutoff" and cases["expired"]["remaining"]<=0
        for name in ("jump","older","foreign","invalid"):
            c=cases[name]
            assert c.get("error") and c["round"]==c["clockRound"]==3 and "funds" not in c and c["change"]==0
    dest=Path(os.environ.get("ARK_REPLAY_OUTPUT",root/"runs/desktop/assessment055"))/"shop-clock"
    dest.mkdir(exist_ok=True,parents=True)
    report=dict(offline=True,deviceInputs=ctrl.inputs,gameSessions=0,baseline=baseline,cases=cases,
        note="Scripted Prep.ShopNext and local clock. Original PNGs, no actions, stop before ledger. "
             "Injection overrides only OCR for the named field. Buy reserve is an example, not a model prediction.",
        sources={n:sha256((root/".runtime/trial10"/(f+".png")).read_bytes()).hexdigest() for n,f in files.items()},
        modules={n:sha256((app/"tools"/n).read_bytes()).hexdigest()
                 for n in ("desktop_worker.py","desktop_prep_link.py","desktop_recovery.py")})
    name="prior" if baseline else "source" if root==app else "bundle"
    (dest/(name+".json")).write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
