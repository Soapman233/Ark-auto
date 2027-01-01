"""Verify named trade or field rollouts against their untreated opening."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from alpha040_lineups import digest, read, require
from ark_core_pairs import attach
import ark_followup_labels as labels
import ark_followup_validate as validity
import ark_hold_audit as hold
import ark_pair_audit as audit
import ark_trade_trial as trial


def edits(folder, target, state):
    log = [json.loads(x[10:]) for x in (folder/"engine.log").read_bytes().splitlines()
           if x.startswith(b"ARK_TRADE ")]
    buying = target["kind"]=="buy"
    require(len(log)==1+buying,"Wrong number of trade decisions")
    changes = []
    for i,e in enumerate(log):
        require(all(type(e[k]) is int and e[k]>=0 for k in
                    ("seed","step","round","original","applied"))
                and e["step"]==state["step"]+i and e["round"]==state["round"]
                and e["seed"]==state["seed"], "Detached intervention")
        if i==0:
            require(e["original"]==state["expected"],"Unexpected original choice")
        if not buying:
            action = dict(kind="field",uid=state["uid"])
            require(e["applied"]==target["index"],"Wrong deployment index")
        elif not i:
            action = dict(kind="sell",uid=state["uid"])
            require(e["applied"]==e["original"],"Changed sale before purchase")
        else:
            action = dict(kind="buy",idx=target["slot"])
        audit.match(json.loads(e["action"]),action,"Wrong target action")
        if e["original"]!=e["applied"]:
            changes.append((e["step"],e["original"],e["applied"]))
    require(len(changes)<=1,"Multiple changes")
    return log,tuple(changes)


def receipt(target, state, pairs, purchase, book):
    j,uid = state["step"],state["uid"]
    before,after = pairs[j]
    require(before["round"]==state["round"] and after["ok"] and
            labels.inventory(before,book).get(uid)==(state["code"],state["zone"]), "Wrong unit")
    if target["kind"]=="field":
        require(purchase is None and state["zone"]==2 and
                labels.inventory(after,book).get(uid)==(state["code"],1)
                and after["sold"]==before["sold"],"Deployment did not reach the board")
        return
    require(purchase and purchase["code"]==target["id"] and purchase["slot"]==target["slot"]+1
            and purchase["spent"]==target["price"] and purchase["step"]==j+1
            and purchase["round"]==state["round"],"Expected an immediate verified debit")
    prev,current = pairs[j+1]
    require(prev["gold"]>=target["price"] and after["gold"]==prev["gold"]
            and not prev["offers"] and not prev["overflow"] and current["ok"],
            "Affordability, shelf or timing changed")


def outcome(folder, events, book, target=None, state=None):
    run,line,first,_,pairs,finish = events
    seed = state["seed"]
    seats,score = branch.team(run.games,seed)
    game, = (g for g in seats if g["band"]=="band_bonus")
    require(list(finish)==list(range(1,len(game["real"]["lp"])+1)), "Missing end of prep")
    labels.verify_boards(folder,seed,finish)
    buys = labels.purchases(run,game,pairs,first)
    purchase = None
    if target is None or target["kind"]=="buy":
        purchase = labels.reference_purchase(first,pairs,buys,
                      lambda j:labels.shop(run,game["start"]+j),book)
    if target:
        receipt(target,state,pairs,purchase,book)
    summary = labels.labels(labels.ordered(first,pairs,finish),first,buys,book,purchase)
    return dict(outcome=score,layoutFallbacks=validity.layout_fallbacks(folder),
                purchase=purchase,targets=summary["targets"])


def compare(case, controls, root, plan, book, engine, np):
    seed = case["seed"]
    state = case["state"]
    origin = controls/str(seed)/"observe"
    old = read(controls/"frozen.json")
    base = hold.verify_events(origin,old,"observe",seed,np,allow_empty=True)
    run,trace,first,hits,steps,finish = base
    audit.match(state,trial.targets.extract(origin,first,book=book),"Wrong decision state")
    peers,baseline = branch.team(run.games,seed)
    if not first:
        require(state is None and not case["actions"],"Intervened without a decision")
        labels.verify_boards(origin,seed,finish)
        original = dict(outcome=baseline,layoutFallbacks=validity.layout_fallbacks(origin))
        return dict(seed=seed,cohort=case["cohort"],state=None,context=None,observe=original,arms={})
    own, = (g for g in peers if g["band"]=="band_bonus")
    start = first["step"]
    context = hold.context(run,own,first,steps[start][0],hits)
    original = outcome(origin,base,book,state=state)
    arms = {}
    for key,target in case["actions"].items():
        folder = root/str(seed)/key
        spec = trial.invocation(engine,controls,folder,plan,case,key)
        audit.match(read(folder/"plan.json"),spec,"Wrong intervention settings")
        log,changes = edits(folder,target,state)
        bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
        current,section = audit.trajectory(folder,[seed],bands,np,changes=changes)
        attach(current,folder,np)
        game,line = section[seed]
        seats,_ = branch.team(current.games,seed)
        audit.check_peers(run,current,peers,seats,first["rnd"])
        old_hits,pairs,final = hold.receipts(folder,seed)
        require(not old_hits,"Mixed interventions")
        j = log[-1]["step"]
        require(trace[:j]==line[:j] and line[j]==dict(trace[j],action=line[j]["action"]),
                "Pre-action inputs drifted")
        audit.match({k:v for k,v in steps[j][0].items() if k!="act"},
                    {k:v for k,v in pairs[j][0].items() if k!="act"},"Hand or funds changed")
        for e in log:
            i = e["step"]
            require(line[i]["action"]==e["applied"] and pairs[i][0]["act"]==e["action"]
                    and trace[i]["action"]==e["original"],"Unverified action")
        if not changes:
            audit.match(validity.game_states(run.games),validity.game_states(current.games),"Replay drift")
            require(trace==line and steps==pairs and finish==final, "Unexplained action drift")
        events = current,line,first,None,pairs,final
        record = outcome(folder,events,book,target,state)
        arms[key] = dict(record,choice=target,changed=bool(changes))
    return dict(seed=seed,cohort=case["cohort"],context=context,state=state,observe=original,arms=arms)


def verify(source, selection, controls, root, pin, output):
    import numpy as np
    require(not output.exists() and digest(root/"frozen.json")==pin,"Wrong root or existing output")
    engine,plan = trial.build(verify=True),read(root/"frozen.json")
    audit.match(plan,trial.freeze(source,selection,controls,plan["split"],engine),"Changed target plan")
    book = labels.catalog()
    rows = [compare(case,controls,root,plan,book,engine,np) for case in plan["cases"]]
    counts = Counter()
    for row in rows:
        counts["salePoints"] += bool(row["state"])
        counts["openings"] += bool(row["arms"])
        counts["fallbackControls"] += bool(row["observe"]["layoutFallbacks"])
        for record in row["arms"].values():
            counts[record["choice"]["kind"]] += 1
            counts["changed"] += record["changed"]
            counts["fallback"] += bool(record["layoutFallbacks"] or row["observe"]["layoutFallbacks"])
            counts["different"] += record["outcome"]!=row["observe"]["outcome"]
            if record["purchase"]:
                counts["immediate"] += record["purchase"]["immediateUpgrade"]
    branch.save(output,dict(offline=True,deviceInputs=0,onPolicy=False,deployed=False,verifiedLive=False,
                            plan=pin,split=plan["split"],trainingOnly=plan["trainingOnly"],
                            rows=rows,counts=dict(counts)))
    print(digest(output),len(rows),dict(counts))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for key in ("source","selection","controls","root","output"):
        cli.add_argument(key,type=Path)
    cli.add_argument("--pin",required=True)
    opt = cli.parse_args()
    verify(opt.source.resolve(),opt.selection.resolve(),opt.controls.resolve(),opt.root.resolve(),
           opt.pin,opt.output.resolve())
