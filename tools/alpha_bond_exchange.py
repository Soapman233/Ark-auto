"""Offline full-board swap comparison with first decisions frozen before use."""
from hashlib import sha256
import subprocess
from alpha_bond_keep import OLD, FIRST, driver, require, read, OUT as KEEP

OUT=KEEP.parents[1]/"assessment087/exchange"
REPLAY=(4,8,10,12,16,17,22,23,26,32,33,34,36,38,39,40,44,49)
FIRST_NEW=1809200000
N=32


def render():
    src=driver()
    edits=[
        ('assessment085/keep','assessment087/exchange'),
        ('const sources=[',"const sources=['tools/joint_bond_exchange.mjs',"),
        (f"const replay={list(OLD)};",f"const replay={list(REPLAY)};"),
        ("replay.length+64",f"replay.length+{N}"),
        ("unseen:64",f"unseen:{N}"),
        (f"old[replay[index]].start:{FIRST}+",f"1808100000+replay[index]*500:{FIRST_NEW}+"),
        ("""if(retention&&arm==='candidate'){
        assert.equal(bondAction,null);
        i=retention.index;
      }""","""let swap=null;
      if(arm==='candidate'){
        const offer=exchange(s,roster,cands,logits,i,{phase:panel.phase,round,disabled,
          pending:actualPending,left:+left.toFixed(3),reserve,history:track,
          veto:!!(cut||actualQuote?.veto||actualPending.veto)});
        if(offer){
          const test=applyQuote(ps,cands,offer.index,!!cfg.isBoss,+left.toFixed(3),disabled);
          const checked=applyPending(capturePending(ps),cands,test.index,test.quote,+left.toFixed(3),reserve,ps.deployCount);
          if(test.index===offer.index&&checked.index===offer.index&&!test.quote?.veto&&!checked.pending.veto){
            i=offer.index;swap=offer;bondAction=null;actualQuote=test.quote;actualPending=checked.pending;
          }
        }
      }"""),
        ("trace.push({retention,", "trace.push({exchange:swap,retention,"),
    ]
    for a,b in edits:
        require(src.count(a)==1,"Unexpected base script: "+a)
        src=src.replace(a,b)
    return "import {exchange} from '../../../../tools/joint_bond_exchange.mjs';\n"+src


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    file=OUT/"exchange.mjs"
    code=render().encode()
    if not file.exists():
        with file.open("xb") as f:
            f.write(code)
    require(file.read_bytes()==code,"Changed exchange script")
    for command in ("--register","--baseline","--candidate","--report"):
        subprocess.run(["node",str(file),command],check=True)
    require(read(OUT/"summary.json")["code"]==sha256(code).hexdigest(),"Wrong code")


if __name__=="__main__":
    run()
