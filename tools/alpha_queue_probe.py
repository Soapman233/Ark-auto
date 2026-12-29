"""Replay a single known overrun. For diagnosis only, excluded from policy selection."""
import json
import subprocess

import alpha_clock_series as series

ROOT = series.OUT.parent
INDEX = 27
SEED = 1800313503
PREFIX = 144


def render(protect):
    """Expose own offer and available hand slot before each decision."""
    script = series.render("holdout")
    dest = "queue-guard" if protect else "queue"
    probe = """const {rewardOffer}=ps.privateView().shop;
      const open=(rewardOffer?.slots??[]).filter(o=>!o.sold);
      const waiting=open.length>0&&open.every(o=>ps.handSlot(o.kind)<0);
      const queueCheck={rewardOffer,waiting,room:ps.handSlot('chess'),wait:process.env.ECON_OFFER_WAIT, handIds:ps.hand.map(x=>x?.uid)};
      """
    changes = [
        ("assessment080/holdout'", f"assessment080/{dest}'"),
        ("const jobs=Array.from", "const originalJobs=Array.from"),
        ("assert.equal(new Set(ids).size,13);",
         f"const jobs=[{{...originalJobs[{INDEX}],seed:{SEED}}}];"),
        ("trace.push({round,phase:panel.phase", probe+"trace.push({queueCheck,round,phase:panel.phase")
    ]
    if protect:
        # Change only the choice between a proposed sale and an already legal
        # end. Do not alter the actual simulated action cost. Record both quotes.
        changes[-1] = ("trace.push({round,phase:panel.phase",
                       "trace.push({queueCheck,round,phase:panel.phase")
        changes.append(("const a=cands[i].act;", probe + """const action=cands[i].act;
      if(waiting&&action.kind==='sell'&&queueCheck.handIds.includes(action.uid)
          &&open.some(o=>o.kind==='chess')&&quote.legalEnd){
        queueCheck.limit=quote.seconds+policy.other;
        if(left<=queueCheck.limit){queueCheck.stop=true;i=endIndex;}
      }
      const a=cands[i].act;"""))
        changes.append(("const {index:i,quote}=applyQuote", "let {index:i,quote}=applyQuote"))
    for key, value in changes:
        series.require(script.count(key) == 1, "Unexpected replay source")
        script = script.replace(key, value)
    return ROOT/dest, script.encode()


def run(protect):
    directory, src = render(protect)
    directory.mkdir(exist_ok=True)
    runner = directory/"probe.mjs"
    if not runner.exists():
        with runner.open("xb") as file:
            file.write(src)
    series.require(runner.read_bytes() == src, "Changed probe")
    for command in ("--register","--baseline"):
        subprocess.run(["node", str(runner), command], check=True, cwd=series.prior.ROOT)
    path = directory/f"baseline/{INDEX}.json"
    original = ROOT/"holdout"/f"baseline/{INDEX}.json"
    saved, replay = map(series.read, (original,path))
    before = [row.pop("queueCheck") for row in replay["trace"]]
    for key in ("seed","style","opening","loaded"):
        series.require(saved[key] == replay[key], "Different opening or weights")
    series.require(replay["seed"] == SEED, "Wrong seed")
    actions = replay["trace"]
    if protect:
        series.require(saved["trace"][:PREFIX] == actions[:PREFIX], "Premature difference")
        series.require(actions[PREFIX]["selected"]["kind"] == "end" and before[PREFIX]["stop"] is True,
                       "Expected a legal end instead of the sale")
    else:
        series.require(saved["trace"] == actions and saved["rounds"] == replay["rounds"],
                       "Unmodified replay diverged")
    return dict(steps=len(actions), before=before[PREFIX], choice=actions[PREFIX]["selected"],
                remaining=actions[PREFIX]["left"], time=series.timing([path]),
                result={k: replay["result"][k] for k in ("win","hidden","formed")})


if __name__ == "__main__":
    old, new = run(False), run(True)
    visible = {k:v for k,v in new["before"].items() if k not in ("limit","stop")}
    series.require(old["before"] == visible and visible["waiting"] and visible["room"] == -1
                   and old["choice"]["uid"] in visible["handIds"], "Different observations")
    print(json.dumps(dict(original=old, counterfactual=new), indent=2))
