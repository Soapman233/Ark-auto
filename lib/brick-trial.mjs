import assert from 'node:assert/strict';
import {choices} from './brick-choices.mjs';
import {features,first,plan} from './brick-policy.mjs';
import {quartet,own,ops,name} from './silver-line.mjs';
import {outcome11} from './eleven-metrics.mjs';

function observe(step,r,ps,cands,logits,best,q,previous){
  const {i,...detail}=q;
  assert.ok(Number.isInteger(i)&&cands[i]&&i!==best&&q.target&&q.card);
  const from=cands[best].act.kind,to=cands[i].act.kind;
  // Keep the few scores used as learning features on the reference path.
  const scores=globalThis.arkExactScores?.()??logits;
  const held=own(ps),parts=quartet.filter(n=>held.some(p=>name(ps,p)===n)).length;
  const pa=held.filter(p=>name(ps,p)==='帕拉斯');
  const active=Object.values(ps.bonds).filter(b=>b.active).sort((a,b)=>b.layers-a.layers);
  const x=[r,ps.lp,ps.shop.level,ps.funds,ps.shop.upgradePrice??0,ps.hand.filter(p=>!p).length,
    ps.deployCap-ps.deployCount,active.length,active[0]?.layers??0,active[1]?.layers??0,
    q.layers,q.gain,q.opened.length,q.saved.length,q.score,Math.max(-15,Math.min(15,scores[best]-scores[i])),
    +(to==='buy'),+(to==='field'),+(from==='level'),+(from==='sell'),+(q.kind==='protect'),
    parts,pa.length,pa.filter(p=>ps.gd.isGolden(p.id)).length,
    ...['灵巧','萨尔贡','助力','奥术','精准'].map(n=>+(q.target===n)),
    +!['灵巧','精准','莱塔尼亚','奥术'].includes(q.target),
    +(previous?.kind==='protect'),previous?r-previous.r:0,
    +(!!previous&&previous.target!==q.target),+(!!previous&&previous.card!==q.card)];
  assert.ok(x.length===features.length&&x.every(Number.isFinite),'积木策略特征不完整');
  return {...detail,step,r,from,to,x};
}

// Observe the untouched parent or replay a prefix. The second proposal
// comes from the changed board, never from the parent's later trajectory.
export function controller({force,relay},points,propose=choices){
  const log=points.brick={events:{},moves:[],rounds:[]};
  let step=0;
  return {
    pick(r,m,ps,cands,logits,best,rec){
      step++;
      const previous=log.moves[0];
      if(previous&&(r<=previous.r||log.next)||!force&&log.events.bridge&&log.events.protect)return best;
      for(const q of propose(r,m,ps,cands,logits,best,rec)){
        if(previous){
          if(q.card===previous.card&&cands[q.i].act.kind==='buy'&&previous.to==='buy')continue;
          log.next=observe(step,r,ps,cands,logits,best,q,previous);
          if(!relay)return best;
          log.moves.push(log.next);
          return q.i;
        }
        if(log.events[q.kind])continue;
        const e=log.events[q.kind]=observe(step,r,ps,cands,logits,best,q);
        if(force===q.kind){log.moves.push(e);return q.i;}
      }
      return best;
    },
    layout(when,r,m,ps){
      if(when!=='after')return;
      const units=ops(ps),held=own(ps);
      const missing=pieces=>quartet.filter(n=>!pieces.some(p=>name(ps,p)===n));
      log.rounds.push({r,missing:missing(held),off:missing(units),
        sargon:units.filter(p=>ps.gd.chess(p.id).bonds.includes('sargonShip')).map(p=>name(ps,p)),
        pallas:held.filter(p=>name(ps,p)==='帕拉斯').map(p=>+ps.gd.isGolden(p.id)),level:ps.shop.level});
    }
  };
}

function metrics({g,log}){
  const timeline=log.rounds.map(d=>{
    const court=g.court.find(c=>c.round===d.r),round=g.rounds.find(t=>t.round===d.r);
    const full=!!court?.full&&court.behind==='凛御银灰';
    return {...d,full,rear:full?g.gains?.[d.r]?.rear?.灵巧??0:0,
      sargonLayers:round?.bonds.萨尔贡??0};
  });
  return {...outcome11(g),timeline};
}
export async function pairedTrial({seed,group},play,options,trial){
  const {parent,models}=options.brick;
  const audit=[];
  async function run(force=null,relay=false){
    const seven={model:options.seven.model,eight:{model:options.eight.model},
      eleven:{model:parent},brick:{force,relay}};
    const actions=[];
    const observed=options.brick.benchmark?(phase,policy,layout)=>play(phase,(m,ps,cands,logits,best)=>{
      const i=policy(m,ps,cands,logits,best);
      actions.push([m.round,i,cands[i].act.kind]);
      return i;
    },layout):play;
    const p=await trial(seed,observed,{...options,seven}),g=p.alternative;
    if(options.brick.benchmark)audit.push({actions,rounds:g.rounds,court:g.court,gains:g.gains});
    assert.equal(g.seed,seed);
    assert.equal(g.actual,'复奏');
    assert.equal(g.modelStats.modeId,'mode_single_20');
    assert.equal(g.modelStats.version,'0.3.1');
    assert.equal(g.modelStats.placement,'0.2.0');
    assert.equal(g.modelStats.actionFailures,0);
    assert.deepEqual(g.modelStats.placementFallbacks,[]);
    return {g,log:p.points.brick};
  }
  function matched(a,b,e){
    assert.deepEqual(b.log.moves.at(-1),e,'介入时局面与候选不一致');
    assert.deepEqual(a.g.bans,b.g.bans);
    for(const k of ['rounds','court'])assert.deepEqual(a.g[k].slice(0,e.r-1),b.g[k].slice(0,e.r-1));
  }
  const base=await run(),events=base.log.events;
  const row={seed,group,bans:base.g.bans,events,follow:{},out:{base:metrics(base)}};
  const selected=models?new Set(models.map(m=>first(events,m)).filter(Boolean)):Object.keys(events);
  // Count validation opportunities independently of the score cutoff. The
  // unselected probe is never scored as a policy action or used for fitting.
  if(options.brick.probe&&first(events))selected.add(first(events));
  for(const key of selected){
    const single=await run(key);
    matched(base,single,events[key]);
    row.out[key]=metrics(single);
    if(!single.log.next)continue;
    row.follow[key]=single.log.next;
    const extend=models?models.some(m=>plan(row,m)===key+'Relay'):first(events)===key;
    if(!extend)continue;
    const both=await run(key,true);
    assert.deepEqual(both.log.moves[0],events[key]);
    matched(single,both,single.log.next);
    row.out[key+'Relay']=metrics(both);
  }
  row.games=Object.keys(row.out).length;
  if(options.brick.benchmark)row.audit=audit;
  return row;
}
