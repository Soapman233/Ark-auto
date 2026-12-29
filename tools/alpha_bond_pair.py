"""Offline controlled comparison for purchases and deployment, Xiexu only."""
from hashlib import sha256
import subprocess

import alpha_reward_field as prior
from alpha_joint_series import read, require

ROOT = prior.ROOT
OUT = ROOT/"runs/desktop/assessment084/paired"
FIRST = 1805900000
DEV, NEW = 44, 64


def render():
    code = prior.render()
    edits = [
        ("assessment083/formation", "assessment084/paired"),
        ("const sources=[", "const sources=['tools/joint_bond_pair.mjs',"),
        ("1804800000+(index-44)", f"{FIRST}+(index-44)"),
        ("const i=arm==='candidate'?field:alternate;", """const disabled=[...m.disabledBonds,...(rules.inactiveBondIds??[])];
      const track=trace.filter(row=>row.round===round);
      const soldNames=track.flatMap(row=>row.selected.kind!=='sell'?[]:
        [...row.roster.hand,...row.roster.board].filter(p=>p?.uid===row.selected.uid).map(p=>p.name));
      const proposal=fillBond(s,roster,cands,logits,field,{
        phase:panel.phase,pending,left:+left.toFixed(3),reserve,round,history:track,
        disabled,sold:soldNames,veto:!!(cut||quote?.veto||pending.veto||field!==alternate)});
      let i=field,bondAction=null,actualQuote=quote,actualPending=pending;
      if(proposal&&arm==='candidate'){
        // Rerun both price and pending-offer checks for the new action.
        const test=applyQuote(ps,cands,proposal.index,!!cfg.isBoss,+left.toFixed(3),disabled);
        const checked=applyPending(capturePending(ps),cands,test.index,test.quote,
          +left.toFixed(3),reserve,ps.deployCount);
        if(test.index===proposal.index&&checked.index===proposal.index&&!checked.pending.veto&&
           (proposal.kind==='field'||(test.quote?.name==='buy'&&test.quote.evidence.id===proposal.id&&
             test.quote.evidence.copies===0&&test.quote.veto===false))){
          i=proposal.index;bondAction=proposal;actualQuote=test.quote;actualPending=checked.pending;
        }
      }"""),
        ("trace.push({normal,alternate,field,roster,pending,",
         "trace.push({normal,alternate,field,proposal,bondAction,roster,pending:actualPending,"),
        ("single,quote,cut:", "single,quote:actualQuote,cut:"),
    ]
    for old,new in edits:
        require(code.count(old)==1,"Unexpected reference harness: "+old)
        code=code.replace(old,new)
    return "import {fillBond} from '../../../../tools/joint_bond_pair.mjs';\n"+code


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    driver=OUT/'paired.mjs'
    code=render().encode()
    if not driver.exists():
        with driver.open('xb') as f:
            f.write(code)
    require(driver.read_bytes()==code,"Changed driver")
    for cmd in ('--register','--baseline','--candidate','--report'):
        subprocess.run(['node', str(driver), cmd],check=True,cwd=ROOT)
    require(read(OUT/'summary.json')['code']==sha256(code).hexdigest(),"Wrong source")


if __name__=='__main__':
    run()
