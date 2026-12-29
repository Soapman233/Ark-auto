"""Pair exchange vs exchange plus same-round protection on four-seat ultimate."""
from hashlib import sha256
import subprocess
from alpha_bond_exchange import OUT as PAIRS, render as exchange, REPLAY, FIRST_NEW, require, read

OUT = PAIRS.parents[1]/"assessment088/hold"
GAMES = (0,1,2,4,5,6,9,10,11,13,14,15,16,18,19,20,30,41,42,47)
OLD = [1808100000+REPLAY[j]*500 if j<len(REPLAY) else FIRST_NEW+(j-len(REPLAY))*500 for j in GAMES]
FIRST, COUNT = 1810300000, 48


def render():
    src=exchange()
    edits=[
        ("assessment087/exchange","assessment088/hold"),
        ("const sources=[","const sources=['tools/joint_bond_hold.mjs',"),
        (f"const replay={list(REPLAY)};",f"const replay={OLD};"),
        ("replay.length+32", f"replay.length+{COUNT}"), ("unseen:32",f"unseen:{COUNT}"),
        ("1808100000+replay[index]*500:1809200000+",f"replay[index]:{FIRST}+"),
        ("if(arm==='candidate'){\n        const offer=exchange(", "{\n        const offer=exchange("),
        ("      const a=cands[i].act;", """      const signal=hold(s,roster,cands,Array.from(logits),i,{
        phase:panel.phase,round,disabled,history:track,pending:actualPending,left:+left.toFixed(3),
        reserve,veto:!!(cut||actualQuote?.veto||actualPending.veto||swap||bondAction)});
      let protectedMove=null;
      if(arm==='candidate'&&signal){
        for(const k of new Set([signal.index,signal.end])){
          const kind=cands[k].act.kind;
          if(kind!=='end'&&left<reserve+Math.max(policy.minimum,policy.costs[kind]??policy.other))continue;
          const test=applyQuote(ps,cands,k,!!cfg.isBoss,+left.toFixed(3),disabled);
          const checked=applyPending(capturePending(ps),cands,test.index,test.quote,+left.toFixed(3),reserve,ps.deployCount);
          if(test.index!==k||checked.index!==k||test.quote?.veto||checked.pending.veto)continue;
          i=k;actualQuote=test.quote;actualPending=checked.pending;
          protectedMove={...signal,index:k};break;
        }
      }
      const a=cands[i].act;"""),
        ("trace.push({exchange:swap,", "trace.push({protectedMove,signal,exchange:swap,"),
    ]
    for old,new in edits:
        require(src.count(old)==1, "Unrecognized source "+old)
        src=src.replace(old,new)
    return "import {hold} from '../../../../tools/joint_bond_hold.mjs';\n"+src


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    file=OUT/"hold.mjs"
    code=render().encode()
    if not file.exists():
        with file.open("xb") as f:
            f.write(code)
    require(file.read_bytes()==code, "Generated driver changed")
    for cmd in ("--register","--baseline","--candidate","--report"):
        subprocess.run(["node",str(file),cmd],check=True)
    require(read(OUT/"summary.json")["code"]==sha256(code).hexdigest(), "Wrong code")


if __name__=="__main__":
    run()
