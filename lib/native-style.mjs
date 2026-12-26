// Offline study only. Keep style selection independent of the actual game client.
import assert from 'node:assert/strict';

export const designs = {
  xiexu: {choices:['hold4','hold6'], target:'siracusaShip', required:['siracusaShip','kjeragShip']},
  court: {choices:['build','sustain'], target:'skillfulShip', required:['skillfulShip']},
  sargon:{choices:['hold','grow'], target:'sargonShip', required:['sargonShip']}
};
export const trainingCount=5, validationCount=3;
export function seedWindow(id,phase) {
  const arm=Object.keys(designs).indexOf(id);
  assert.ok(arm>=0 && ['train','valid'].includes(phase));
  return 1821510000 + (2*arm + Number(phase==='valid'))*10000;
}

// Identify a legal, unowned core on display. Never submit a second forced
// purchase this round or replace a choice that would complete a merge.
export function earlyPick(style,variant,r,ps,cands,logits,best,state) {
  const low=style.id==='xiexu';
  if ((!low && style.id!=='sargon') || r>(low?6:10) || ps.lp<8) return best;
  const original=cands[best].act;
  const lock=low && ps.shop.level===2 && r<=(variant==='hold4'?4:6) && original.kind==='level';
  const slot=a=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0]?.slots[a.idx]:null;
  const old=slot(original);
  const fallback=()=>{
    if (!lock) return best;
    const candidates=cands.map((_,i)=>i).filter(i=>['buy','field','equip','end','refresh'].includes(cands[i].act.kind));
    return candidates.sort((i,j)=>logits[j]-logits[i])[0]??best;
  };
  if(state.earlyRound===r || !['buy','offer','refresh','end'].includes(original.kind) && !lock) return fallback();
  if(old?.kind==='chess' && (style.core.includes(ps.gd.chess(old.id).name)||ps.completesChessMerge(old.id)))return best;
  const held=new Set(ps.allChess().map(p=>ps.gd.chess(p.id).name));
  const viable=[];
  for(const [i,{act}] of cands.entries()){
    const p=slot(act);
    if(p?.kind!=='chess'||p.sold)continue;
    const name=ps.gd.chess(p.id).name;
    if(!style.core.includes(name)||held.has(name))continue;
    if(act.kind==='buy' && (!ps.hand.some(v=>!v) || ps.priceOf(p)>ps.funds ||
       !low && ps.funds-ps.priceOf(p)<(variant==='hold'?3:1)))continue;
    viable.push(i);
  }
  if(!viable.length)return fallback();
  state.earlyRound=r;
  return viable.sort((i,j)=>logits[j]-logits[i])[0];
}

export function summarize(rows) {
  assert.ok(rows.length);
  const sum=fn=>rows.reduce((t,r)=>t+Number(fn(r)),0);
  return {n:rows.length,main:sum(r=>r.win),both:sum(r=>r.both),
    highBoth:sum(r=>r.both&&r.peak>500),targetBoth:sum(r=>r.both&&r.target>500),
    formed:sum(r=>r.formedRounds>0),formedRounds:sum(r=>r.formedRounds),
    targetTotal:sum(r=>r.target),changed:sum(r=>r.changes.length>0),
    moves:sum(r=>r.changes.length)};
}

// Fit only the two experimental parameters. The unchanged baseline is
// always compared separately, even when neither variant matches it.
export function select(id,rows) {
  assert.equal(rows.length,trainingCount);
  assert.equal(new Set(rows.map(row=>row.seed)).size,rows.length);
  const first=seedWindow(id,'train');
  for(const row of rows)assert.ok(row.phase==='train' && row.id===id && row.seed>=first && row.seed<first+10000);
  const score=variant=>summarize(rows.map(row=>row.out[variant]));
  const metrics=Object.fromEntries(['base',...designs[id].choices].map(k=>[k,score(k)]));
  const compare=(a,b)=>{
    for(const k of ['main','both','highBoth','targetBoth','formedRounds','targetTotal']){
      if(a[k]!==b[k])return b[k]-a[k];
    }
    return a.moves-b.moves;
  };
  const ranked=[...designs[id].choices].sort((a,b)=>compare(metrics[a],metrics[b]));
  const [choice,runner]=ranked;
  return {choice,tied:compare(metrics[choice],metrics[runner])===0,
    beatsTrainingBase:compare(metrics[choice],metrics.base)<0,metrics};
}
