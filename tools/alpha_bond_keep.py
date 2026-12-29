"""Reproduce the failed development cases and test same-round retention on new openings."""
import subprocess
from hashlib import sha256
from alpha_bond_pair import OUT as PRIOR, render, read, require

OUT = PRIOR.parents[1]/"assessment085/keep"
# Deliberately selected for diagnosis. They never count as new evaluation games.
OLD = (2, 9, 20, 26, 27, 40, 43, 44, 49, 54, 57, 58, 73, 82, 83, 90, 93, 94, 97, 103, 104)
FIRST = 1807000000
NEW = 64


def driver():
    src = render()
    edits = [
        ("assessment084/paired", "assessment085/keep"),
        ("const sources=[", "const sources=['tools/joint_bond_keep.mjs',"),
        ("const jobs=Array.from({length:108}", "const old=Array.from({length:108}"),
        ("first+(index-12)*500}));", f"""first+(index-12)*500}}));
const replay={list(OLD)};
const jobs=Array.from({{length:replay.length+{NEW}}},(_,index)=>({{index,style:'xiexu',
  start:index<replay.length?old[replay[index]].start:{FIRST}+(index-replay.length)*500}}));"""),
        ("replayed:44,unseen:64", f"replay,replayed:replay.length,unseen:{NEW}"),
        ("if(proposal&&arm==='candidate'){", "if(proposal){"),
        ("const a=cands[i].act;", """const retention=keepBond(roster,cands,i,{phase:panel.phase,round,disabled,
          pending:actualPending,left:+left.toFixed(3),reserve,history:track});
      if(retention&&arm==='candidate'){
        assert.equal(bondAction,null);
        i=retention.index;
      }
      const a=cands[i].act;"""),
        ("trace.push({normal,alternate,field,", "trace.push({retention,normal,alternate,field,"),
        ("[[0,44],[44,108]]","[[0,replay.length],[replay.length,jobs.length]]"),
    ]
    for old,new in edits:
        require(src.count(old)==1, "Unexpected comparison script: "+old)
        src=src.replace(old,new)
    return "import {keepBond} from '../../../../tools/joint_bond_keep.mjs';\n"+src


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    script=OUT/'keep.mjs'
    code=driver().encode()
    if not script.exists():
        with script.open('xb') as f:
            f.write(code)
    require(script.read_bytes()==code,"Comparison script changed")
    for cmd in ('--register','--baseline','--candidate','--report'):
        subprocess.run(['node',str(script),cmd],check=True)
    require(read(OUT/'summary.json')['code']==sha256(code).hexdigest(),"Wrong comparison code")


if __name__=='__main__':
    run()
