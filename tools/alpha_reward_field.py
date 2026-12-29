"""Controlled follow-up to the 082 free-offer experiment. Offline only."""
from hashlib import sha256
import argparse
import json
import subprocess

import alpha_kjerag_series as prior
from alpha_joint_series import read, require

ROOT = prior.reference.ROOT
OUT = ROOT/"runs/desktop/assessment083/formation"
FIRST = 1804800000
DEV = prior.DEV + prior.NEW
NEW = 64


def render():
    code = prior.render()
    edits = [
        ("assessment082/kjerag", "assessment083/formation"),
        ("const sources=[", "const sources=['tools/joint_reward_field.mjs',"),
        (f"length:{DEV}", f"length:{DEV+NEW}"),
        ("start:index<12?", f"start:index>={DEV}?{FIRST}+(index-{DEV})*500:index<12?"),
        ("replayed:12,unseen:32", f"replayed:{DEV},unseen:{NEW}"),
        ("[[0,12],[12,44]]", f"[[0,{DEV}],[{DEV},{DEV+NEW}]]"),
        ("const i=arm==='candidate'?alternate:normal;", """const field=rewardField(trace.at(-1),roster,cands,alternate,
        {pending,phase:panel.phase,round,left:+left.toFixed(3),reserve,veto:!!(cut||quote?.veto)});
      const i=arm==='candidate'?field:alternate;"""),
        ("trace.push({normal,alternate,", "trace.push({normal,alternate,field,"),
    ]
    for old,new in edits:
        require(code.count(old)==1, "Unexpected harness: "+old)
        code=code.replace(old,new)
    return "import {rewardField} from '../../../../tools/joint_reward_field.mjs';\n"+code


def receipts(game):
    """Verify the effect in the next observation, not just the selected action."""
    trace = game["trace"]
    events = []
    for index, step in enumerate(trace):
        if step["field"] == step["alternate"]:
            continue
        require(0 < index < len(trace)-1, "Missing award or follow-up")
        award, after = trace[index-1], trace[index+1]
        require(award["round"] == step["round"] == after["round"], "Cross-round placement")
        require(award["selected"]["kind"] == "offer" and award["normal"] != award["alternate"]
                and award["selectedIndex"] == award["alternate"], "Unrelated award")
        slot = award["pending"]["room"]
        offer = award["roster"]["offer"][award["selected"]["idx"]]
        pre, post = step["roster"], after["roster"]
        card = pre["hand"][slot]
        move = step["selected"]
        require(award["roster"]["hand"][slot] is None and card and card["id"] == offer["id"]
                and move["kind"] == "field" and move["uid"] == card["uid"]
                and step["selectedIndex"] == step["field"] and step["options"][step["field"]] == move,
                "Unmatched card or move")
        def locations(view):
            return [(area,p["id"]) for area in ("board","hand") for p in view[area]
                    if p and p["uid"] == card["uid"]]
        require(locations(pre) == [("hand",card["id"])] and locations(post) == [("board",card["id"])]
                and post["deploy"] == pre["deploy"]+1, "Missing deployment receipt")
        events.append(dict(game=game["index"], step=index, round=step["round"], uid=card["uid"],
                           name=card["name"], active="kjeragShip" in post["active"]))
    return events


def run(review_only=False):
    OUT.mkdir(exist_ok=True,parents=True)
    driver=OUT/'paired.mjs'
    code=render().encode()
    if not driver.exists():
        with driver.open('xb') as f:
            f.write(code)
    require(driver.read_bytes()==code,"Changed driver")
    commands = ('--report',) if review_only else ('--register','--baseline','--candidate','--report')
    for cmd in commands:
        subprocess.run(['node', str(driver), cmd],check=True,cwd=ROOT)
    require(read(OUT/'summary.json')['code']==sha256(code).hexdigest(),"Wrong source")
    for start, end in ((0,DEV),(DEV,DEV+NEW)):
        events = [event for i in range(start,end)
                  for event in receipts(read(OUT/'candidate'/f'{i:02}.json'))]
        print(json.dumps(dict(start=start, pairs=end-start, confirmed=len(events),
                              active=sum(e['active'] for e in events), events=events),ensure_ascii=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review',action='store_true',help='Check the sealed games without rerunning matches')
    run(parser.parse_args().review)
