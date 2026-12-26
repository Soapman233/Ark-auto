import assert from 'node:assert/strict';
import {quartet,own,ops,name} from './silver-line.mjs';
import {outcome11} from './eleven-metrics.mjs';
import {modes,keys,owner,decide,features,permit} from './special-policy.mjs';
import {courtPick,courtLayout} from './special-court.mjs';
import {pallasPick,sargonPick} from './special-operators.mjs';
import {entryPick} from './special-pallas-entry.mjs';
import {varietyPick} from './special-variety.mjs';

const picks={court:courtPick,pallas:pallasPick,sargon:sargonPick,variety:varietyPick};
const targets={court:'灵巧',pallas:'助力',sargon:'萨尔贡'};

function observe(r,m,ps,target,from,to,gap){
  const pieces=own(ps),field=ops(ps),is=(p,n)=>name(ps,p)===n;
  const count=(n,gold=false)=>pieces.filter(p=>is(p,n)&&(!gold||ps.gd.isGolden(p.id))).length;
  const id=ps.gd.bondIds.find(k=>ps.gd.bond(k).name===target);
  assert.ok(id,'专项未指定目标盟约');
  const layer=t=>ps.bonds[t]?.layers??0;
  const last=m.arkLastRound;
  const x=[r,ps.lp,ps.shop.level,ps.funds,ps.shop.upgradePrice??0,ps.hand.filter(p=>!p).length,
    layer(id),(last?.bonds[target]??0)-(last?.before.bonds[target]??0),
    Math.max(0,...Object.entries(ps.bonds).filter(([k,b])=>k!==id&&b.active&&!ps.gd.bond(k).noStack).map(([,b])=>b.layers)),
    ps.bonds[id]?.count??0,+m.disabledBonds.includes(id),
    quartet.filter(n=>count(n)).length,quartet.filter(n=>field.some(p=>is(p,n))).length,
    quartet.filter(n=>count(n,true)).length,count('帕拉斯'),count('帕拉斯',true),count('迷迭香'),
    count('鸿雪'),count('佩佩'),count('异客'),layer('skillfulShip'),layer('deputShip'),layer('sargonShip'),
    +['buy','offer'].includes(to),+(to==='level'),+['sell','bench'].includes(from),+(to==='layout'),
    Math.max(-15,Math.min(15,gap))];
  assert.ok(x.length===features.length&&x.every(Number.isFinite),'专项特征不完整');
  return x;
}

// The unchanged parent records the first proposal for each available option.
// An alternative replays its own prefix, then commits to just that option.
export function controller({arm,force,guarded},points){
  const plans=(force?[force]:arm==='random'?keys:modes[arm]).filter(k=>guarded||k!=='entry');
  const states=Object.fromEntries(plans.map(mode=>[mode,{mode}]));
  const events=points.special={};
  let step=0;
  function note(k,r,m,ps,from,to,gap){
    const target=targets[owner(k)]??states[k].target;
    events[k]={step,r,target,from,to,x:observe(r,m,ps,target,from,to,gap)};
  }
  return {
    pick(r,m,ps,cands,logits,best,rec){
      step++;
      for(const k of plans){
        if(!force&&events[k])continue;
        const fn=k==='entry'?entryPick:picks[owner(k)];
        const prior=guarded&&!events[k]?{...states[k]}:null;
        const i=fn(r,m,ps,cands,logits,best,rec,states[k]);
        if(i===best)continue;
        assert.ok(Number.isInteger(i)&&cands[i],'专项动作越界');
        if(!events[k]){
          note(k,r,m,ps,cands[best].act.kind,cands[i].act.kind,logits[best]-logits[i]);
          if(guarded&&!permit(k,events[k])){
            delete events[k];
            states[k]=prior;
            continue;
          }
        }
        if(force)return i;
      }
      return best;
    },
    layout(when,r,m,ps,rec){
      step++;
      for(const k of plans){
        if(owner(k)!=='court')continue;
        if(!events[k]&&when==='before'&&r>=8&&ps.lp>=10&&m.bondPlayable('skillfulShip')){
          const held=new Set(own(ps).map(p=>name(ps,p)));
          if(quartet.every(n=>held.has(n)))note(k,r,m,ps,'layout','layout',0);
        }
        if(force&&events[k])courtLayout(when,r,m,ps,rec,states[k]);
      }
    }
  };
}

export async function pairedTrial({seed,arm},play,options,trial){
  const {parent,models,guarded}=options.special;
  async function run(force){
    const seven={model:options.seven.model,eight:{model:options.eight.model},
      eleven:{model:parent},special:{arm,force,guarded}};
    const p=await trial(seed,play,{...options,seven});
    const g=p.alternative;
    assert.equal(g.seed,seed);
    assert.equal(g.actual,'复奏');
    assert.equal(g.modelStats.modeId,'mode_single_20');
    assert.equal(g.modelStats.version,'0.3.1');
    assert.equal(g.modelStats.placement,'0.2.0');
    assert.equal(g.modelStats.actionFailures,0);
    assert.deepEqual(g.modelStats.placementFallbacks,[]);
    return {g,events:p.points.special};
  }
  const {g,events}=await run(null);
  const out={base:outcome11(g)};
  const plans=models?new Set(models.map(m=>decide(events,m)).filter(Boolean)):Object.keys(events);
  for(const k of plans){
    const q=await run(k);
    assert.deepEqual(q.events[k],events[k],'专项首次介入时的特征不一致');
    assert.deepEqual(q.g.bans,g.bans);
    const n=events[k].r-1;
    assert.deepEqual(q.g.rounds.slice(0,n),g.rounds.slice(0,n),'专项介入前的回合不一致');
    out[k]=outcome11(q.g);
  }
  return {seed,arm,bans:g.bans,out,events,games:Object.keys(out).length};
}
