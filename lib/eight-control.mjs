import {choose8,kindOf,escapeState} from './eight-choice.mjs';
import {sustainState} from './silver-sustain.mjs';

export async function controller8(settings,points){
  const {force,model,courtOnly}=settings;
  const elite=await import('./eight-elite.mjs');
  const side=courtOnly?null:await import('./eight-side.mjs');
  const events=points.eight={};
  const add=(kind,state)=>{
    if(!state||events[kind])return;
    const choice=model?choose8(model,kind,state):{plan:kindOf(force)===kind?force:null};
    events[kind]={state,...choice};
  };
  let left=false;
  return {
    observe(r,m,ps,active,actions){
      if(active&&r>=8&&r<=12&&!events.elite)add('elite',elite.eliteState(r,ps,actions));
      if(active&&r>=11&&r<=13&&!events.escape)
        add('escape',escapeState(sustainState(r,ps,actions),m.arkLastRound));
      if(!active&&!left&&r===11&&side&&!events.side)add('side',side.sideState(m,ps));
      if(active&&events.escape?.plan==='exit'&&(ps.lp<=10||r===13))left=true;
      return left;
    },
    courtPlan(old){
      return !left&&events.escape?.plan==='guard'?'guard':left?null:old;
    },
    elitePick(r,ps,cands,logits,best,picked,rec){
      const p=events.elite?.plan;
      // Let the protection plan keep its own choice of which unit to sell.
      if(events.escape?.plan)return picked;
      return p&&r<=12&&!left?elite.elitePick(p,r,ps,cands,logits,best,picked,rec):picked;
    },
    sidePick(r,ps,cands,logits,best,rec){
      const e=events.side;
      return e?.plan?side.sidePick(e.state,e.plan,r,ps,cands,logits,best,rec):best;
    },
    sideLayout(when,r,ps,rec){
      const e=events.side;
      if(e?.plan)side.sideLayout(e.state,e.plan,when,r,ps,rec);
    }
  };
}
