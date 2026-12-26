import {rankScore} from './bond-ranker.mjs';
import {pallas,pallasFeatures} from './eleven-pallas.mjs';
import {sargon,sargonLayout,sargonFeatures} from './eleven-sargon.mjs';
import {variety,varietyLayout,varietyFeatures} from './eleven-variety.mjs';
export const features={pallas:pallasFeatures,sargon:sargonFeatures,variety:varietyFeatures};
const decisions={pallas,sargon,variety};
export function allow(model,arm,state){
  const cap=model.thresholds[arm];
  if(cap==null)return false;
  return rankScore(model.nets[arm],state.x)>cap;
}
export function choose(model,events){
  return Object.keys(events).find(p=>allow(model,p,events[p].state))??null;
}
export function controller11({force,model},points){
  const events=points.eleven={};
  let picked=null;
  return {
    pick(r,m,ps,cands,logits,best,rec){
      if(r<8||r>15||picked&&picked!=='sargon')return best;
      for(const [p,fn] of Object.entries(decisions)){
        if(picked?picked!==p:events[p])continue;
        const change=fn(r,m,ps,cands,logits,best);
        if(!change)continue;
        const {i,x,target,detail}=change;
        if(!Number.isInteger(i)||i===best||!cands[i]||x.length!==features[p].length||
            !x.every(Number.isFinite)||!target)throw Error('第十一阶段无效决策 '+p);
        const state={round:r,x,target,detail};
        if(!picked){
          const plan=(model?allow(model,p,state):force===p)?p:null;
          events[p]={state,plan};
          if(!plan)continue;
          picked=plan;
        }
        (rec.eleven??=[]).push({plan:p,target,detail,from:cands[best].act.kind,to:cands[i].act.kind});
        return i;
      }
      return best;
    },
    layout(when,r,m,ps,rec){
      if(picked==='sargon')sargonLayout(when,r,m,ps,rec);
      if(picked==='variety')varietyLayout(when,r,m,ps,rec,events.variety.state.target);
    }
  };
}