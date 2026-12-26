import {candidates,signal,decide10} from './ten-choice.mjs';
import {tempoPick} from './ten-tempo.mjs';
import {itemPick} from './ten-item.mjs';
import {formationLayout} from './ten-formation.mjs';
import {protectPick} from './ten-protect.mjs';

export function controller10({force,model,extended,sargon},points){
  const seen=points.ten={};
  let chosen=null;
  // Evaluate each branch on its first feasible state. After a switch, the
  // trajectory must be reproducible by the corresponding single-arm replay.
  function offer(p,state){
    const plan=(model?decide10(model,p,state):force===p)?p:null;
    seen[p]={state,plan};
    if(plan)chosen=plan;
    return plan;
  }
  return {
    pick(r,m,ps,cands,logits,best,rec){
      if((r===15||sargon&&r>=13)&&(!chosen||chosen==='protect')){
        const risk=protectPick(r,ps,cands,logits,best,sargon);
        if(risk&&(chosen||(!seen.protect&&offer('protect',risk.state)))){
          (rec.tenProtect??=[]).push(risk.state);
          return risk.alternative;
        }
      }
      if(chosen||r<7||r>14||ps.lp<10)return best;
      const kind=cands[best].act.kind;
      const p=r>=8&&kind==='equip'?'item':(r<=9||extended&&r<=12)&&ps.lp>=12?
        (kind==='level'?(r<=9?'buy':'delay'):['refresh','end'].includes(kind)?(r<=9?'level':'rush'):null):null;
      if(!p||seen[p])return best;
      for(const target of candidates(m,ps)){
        const delta={},pick=p==='item'?itemPick:tempoPick;
        const i=pick({target},p,r,ps,cands,logits,best,delta);
        if(i===best)continue;
        const gap=Math.min(10,Math.max(-10,logits[best]-logits[i]));
        if(offer(p,signal(r,m,ps,target,{merge:delta.tenTempo?.merge,gap}))){
          Object.assign(rec,delta);
          return i;
        }
        break;
      }
      return best;
    },
    layout(when,r,m,ps,rec){
      if(!chosen&&!seen.field&&when==='before'&&r>=9&&r<=11&&ps.lp>=10){
        const target=candidates(m,ps,true)[0];
        if(target){
          const state=signal(r,m,ps,target);
          if(!offer('field',state))offer('focus',state);
        }
      }
      if(chosen==='field'||chosen==='focus')formationLayout(seen[chosen].state,chosen,when,r,ps,rec);
    }
  };
}