// A single planned deployment, followed by at most two guarded decisions.
// Observe real round boundaries. No shop search, synthetic units or forced sales.
import assert from 'node:assert/strict';
import {sequence as original,openSlot,scoreInput,threshold} from './relay-sequence.mjs';
import {desktopPick} from './preset-policy.mjs';
import {lateProposal} from './lineup-late.mjs';
import {rankScore} from './bond-ranker.mjs';

export function sequence(s,variant,changes,rounds,model){
  const log=original(s,'base',[],rounds,null);
  const counters={clear:0,field:0,pairs:0,protect:0,stack:0,layout:0};
  const ctx={swaps:0};
  let first=null,enabled=variant!=='base',step=0,tracked=null,pending=null;

  function opportunity(m,ps,cands,logits,best){
    const a=cands[best].act;
    if(pending){
      const i=cands.findIndex(({act})=>act.kind==='field'&&act.uid===pending.uid);
      assert.ok(i>=0&&ps.deployCap>ps.deployCount&&ps.hand.some(p=>p?.uid===pending.uid),
        '换人后没有原定干员的合法上场动作');
      return {...pending,i,kind:'field',afterClear:true};
    }
    if(ps.lp<9||ps.offers?.length||m.round<7||m.round>15||changes.length>=4)return null;
    const board=[...ps.board.values()].filter(p=>p.kind==='chess');
    if(!tracked){
      if(m.round>13||!['end','refresh','sell','bench'].includes(a.kind))return null;
      const held=new Set([...board,...ps.hand].filter(p=>p?.kind==='chess').map(p=>ps.gd.chess(p.id).name));
      if(!ps.bonds[s.main]?.active&&s.core.filter(n=>held.has(n)).length<2)return null;
      const pick=openSlot(s,ps,cands,logits,ctx);
      if(!pick||pick.i===best)return null;
      if(['sell','bench'].includes(a.kind)&&a.uid!==pick.uid&&
        !(pick.kind==='clear'&&a.uid===cands[pick.i].act.uid))return null;
      return pick;
    }
    if(m.round>first.r+2||!board.some(p=>p.uid===tracked.uid))return null;
    if(['sell','bench'].includes(a.kind)&&a.uid===tracked.uid&&counters.protect<2){
      // Do not end prematurely on a rich turn or pay for extra rerolls.
      const options=cands.map(({act:b},i)=>({b,i})).filter(({b})=>
        b.kind==='equip'||b.kind==='refresh'&&ps.shop.freeRefreshes>0&&!ps.shop.frozen||
        b.kind==='end'&&ps.funds<4&&ps.deployCount>=Math.min(3,ps.deployCap));
      const opt=options.sort((x,y)=>logits[y.i]-logits[x.i])[0];
      if(opt)return {...tracked,i:opt.i,kind:'protect'};
    }
    if(counters.stack===0&&ps.bonds[s.main]?.active){
      const follow=lateProposal('stack',s,m,ps,cands,logits,best,ctx);
      if(follow&&follow.i!==best&&['equip','field'].includes(cands[follow.i].act.kind))
        return {...tracked,i:follow.i,kind:'stack',reason:follow.reason};
    }
    return null;
  }
  function pick(m,ps,cands,logits,best){
    step++;
    if(ctx.round!==m.round){
      assert.equal(pending,null);
      Object.assign(ctx,{round:m.round,sold:new Set(),benched:new Set(),biased:false});
    }
    const current=ctx.biased?best:desktopPick(s,ps,cands,best,ctx.sold);
    const q=enabled?opportunity(m,ps,cands,logits,current):null;
    let i=current;
    if(q){
      if(!first){
        first={step,r:m.round,x:scoreInput(s,m,ps,cands,logits,current,q),kind:q.kind,name:q.n};
        if(variant==='learned')enabled=rankScore(model,first.x)>threshold;
      }
      if(enabled){
        i=q.i;
        counters[q.kind]++;
        if(q.kind==='clear'){pending={uid:q.uid,n:q.n};ctx.swaps++;}
        if(q.kind==='field'){
          tracked={uid:q.uid,n:q.n};
          if(pending)counters.pairs++;
          pending=null;
        }
        changes.push({r:m.round,step,kind:q.kind,name:q.n,uid:q.uid,old:q.old,reason:q.reason,
          from:cands[current].act.kind,to:cands[i].act.kind,afterClear:!!q.afterClear});
      }
    }
    const a=cands[i].act;
    if(a.kind==='bench')ctx.benched.add(a.uid);
    if(a.kind==='sell'){
      const p=ps.find(a.uid)?.piece;
      if(p?.kind==='chess')ctx.sold.add(ps.gd.baseIdOf(p.id));
    }
    if(a.kind==='buy'&&i!==best)ctx.biased=true;
    return i;
  }
  function layout(m,ps){
    assert.equal(pending,null);
    log.layout(m,ps);
  }
  return {pick,layout,metrics:()=>({...log.metrics(),first,counters})};
}
