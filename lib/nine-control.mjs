import {openFeatures,openState,openPick,openLayout} from './nine-open.mjs';
import {midFeatures,midState,midPick,midLayout} from './nine-mid.mjs';
import {corePick,coreLayout} from './nine-core.mjs';
import {rankScore} from './bond-ranker.mjs';

export const stages={open:['early','commit'],mid:['relay','engine']};
export const plans={...stages,open:[...stages.open,'core']};
export const features={open:openFeatures,mid:midFeatures};
export function decide(model,kind,state){
  const {allowed,threshold,rule}=model.policy[kind],scores={};
  let plan=null,best=threshold;
  for(const p of allowed){
    const score=rankScore(model.nets[p],state.x);
    scores[p]=score;
    if(score>best){plan=p;best=score;}
  }
  const x=state.x;
  if(kind==='open'){
    if(rule==='pair'&&x[5]<2||rule==='complete'&&x[5]+x[7]<3||rule==='source'&&!x[8]&&!x[9])plan=null;
  }else if(rule==='lead'&&x[6]<0||rule==='source'&&!x[8]||rule==='rare'&&['莱塔尼亚','奥术'].includes(state.target))plan=null;
  // The second, separately evaluated policy requires an established source
  // and a lead or a close secondary, with enough life to reposition.
  if(kind==='mid'&&rule==='ready'&&(x[0]<12||x[8]===0||x[6]<-15))plan=null;
  return {plan,scores};
}
// Diagnostic only. There is no late stage in the two locked policies.
export function lateCandidate(row){
  if(row?.round!==12||row.hp<8)return null;
  const list=Object.entries(row.bonds).filter(([n,v])=>
    ['莱塔尼亚','奥术','聚合','萨尔贡','助力'].includes(n)&&v>=260&&v<=470)
    .sort((a,b)=>b[1]-a[1]);
  if(!list.length)return null;
  const [target,layers]=list[0];
  const primary=Object.keys(row.bonds).filter(n=>n!==target).sort((a,b)=>row.bonds[b]-row.bonds[a])[0]??null;
  return {round:13,layers,target,primary};
}
export function controller9({force,model,only},points){
  const events=points.nine={},checked=new Set();
  let decision;
  return {
    observe(r,m,ps,active){
      if(only==='late'){
        if(r!==13||checked.has(only))return;
        checked.add(only);
        const state=active?null:lateCandidate(m.arkLastRound);
        if(state){
          const plan=['engine','keep'].includes(force)?force:null;
          events.late={state,plan};
          if(plan)decision={k:only,state,plan};
        }
        return;
      }
      const k=r===6?'open':r===10?'mid':null;
      if(!k||only&&k!==only||decision||checked.has(k))return;
      checked.add(k);
      if(active)return;
      const state=k==='open'?openState(m,ps):midState(m,ps);
      if(!state)return;
      const choice=model?decide(model,k,state):{plan:plans[k].includes(force)?force:null};
      events[k]={state,...choice};
      if(choice.plan)decision={k,state,plan:choice.plan};
    },
    pick(...args){
      if(!decision)return args[4];
      const {k,state,plan}=decision;
      return (plan==='core'?corePick:k==='open'?openPick:midPick)(state,plan,...args);
    },
    layout(...args){
      if(!decision)return;
      const {k,state,plan}=decision;
      if(plan==='keep')return;
      (plan==='core'?coreLayout:k==='open'?openLayout:midLayout)(state,plan,...args);
    }
  };
}
