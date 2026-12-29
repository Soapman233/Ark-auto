"""Offline-only paired free reward experiment on four-seat ultimate Xiexu."""
from hashlib import sha256
import subprocess

import alpha_formation_trace as reference
from alpha_joint_series import read, require

OUT = reference.ROOT/"runs/desktop/assessment082/kjerag"
DEV = 12
NEW = 32
FIRST = 1803800000


def render():
    # Use the same legal projection, action prices, reward queues and crews.
    # Both arms run the same network. Only the post-price offer index may change.
    code = reference.render()
    edits = [
        ("assessment081/formation-train", "assessment082/kjerag"),
        ("first=1802700000", f"first={FIRST}"),
        ("const sources=[", "const sources=['tools/joint_kjerag.mjs',"),
        ("const variant=process.env.ARK_EXECUTABLE_VARIANT||'candidate';", "const variant='candidate';"),
        ("length:38", f"length:{DEV+NEW}"),
        ("style:index<26?ids[index%13]:'xiexu',start:first+index*500",
         f"style:'xiexu',start:index<{DEV}?{reference.FIRST}+(26+index)*500:first+(index-{DEV})*500"),
        ("balanced:26,special:12", f"replayed:{DEV},unseen:{NEW}"),
        ("[[0,26],[26,38]]", f"[[0,{DEV}],[{DEV},{DEV+NEW}]]"),
        ("else assert.notEqual(sha256,baseHash,'candidate is identical to 032');",
         "else assert.equal(sha256,baseHash);"),
        ("else assert.notEqual(run.identity.sha256,baseHash);",
         "else assert.equal(run.identity.sha256,baseHash);"),
        ("const {index:i,pending}=applyPending", "const {index:normal,pending}=applyPending"),
        ("const a=cands[i].act;", """const alternate=secondMember(s,roster,cands,logits,normal,
        {pending,phase:panel.phase,left:+left.toFixed(3),reserve});
      const i=arm==='candidate'?alternate:normal;
      const a=cands[i].act;"""),
        ("trace.push({roster,pending,", "trace.push({normal,alternate,roster,pending,"),
        ("else throw Error('Use --register or --baseline');",
         """else if(cmd==='--candidate'&&!arg)await execute('candidate',official);
    else if(cmd==='--report'&&!arg)report();
    else throw Error('Unknown command');"""),
    ]
    for old,new in edits:
        require(code.count(old)==1, "Unexpected harness: "+old)
        code=code.replace(old,new)
    return "import {secondMember} from '../../../../tools/joint_kjerag.mjs';\n"+code


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    driver=OUT/'paired.mjs'
    code=render().encode()
    if not driver.exists():
        with driver.open('xb') as f:
            f.write(code)
    require(driver.read_bytes()==code,"Changed driver")
    for cmd in ('--register','--baseline','--candidate','--report'):
        subprocess.run(['node', str(driver), cmd],check=True,cwd=reference.ROOT)
    require(read(OUT/'summary.json')['code']==sha256(code).hexdigest(),"Wrong source")


if __name__=='__main__':
    run()
