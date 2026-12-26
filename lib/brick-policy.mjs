import assert from 'node:assert/strict';
import {rankScore,validateRanker,checkHoldout} from './bond-ranker.mjs';
import {summarize,empty} from './special-policy.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';

export const keys=['bridge','protect','relay'];
export const features=['round','life','level','funds','upgradeCost','space','freeTiles',
  'active','peak','second','layers','gain','opened','saved','score','gap','buy','field',
  'levelInstead','sell','protect','parts','pallas','elitePallas','skill','sargon','aid',
  'arcane','precise','other','firstProtect','elapsed','targetChanged','cardChanged'];
export const baseline={mode:'base',nets:{}};
export const rule=k=>'brick-v1-'+k;
export function verify(model,seeds){
  assert.ok(['base','single','relay'].includes(model.mode));
  for(const [k,net] of Object.entries(model.nets)){
    assert.ok(keys.includes(k));
    validateRanker(net,features);
    checkHoldout(net,seeds,rule(k),goal);
  }
  if(model.mode==='relay')assert.ok(model.nets.relay);
}

// Use the earliest admissible proposal. A later observation cannot change
// an earlier decision, even when its estimated advantage is larger.
export function first(events,model){
  if(model?.mode==='base')return null;
  const threshold=model?(model.threshold??0.25):-Infinity;
  let key=null,at=Infinity,limit=threshold;
  for(const [k,e] of Object.entries(events)){
    if(model&&!model.nets[k]||e.step>at)continue;
    const score=model?rankScore(model.nets[k],e.x):e.score;
    if(score>threshold&&(e.step<at||score>limit)){
      key=k;at=e.step;limit=score;
    }
  }
  return key;
}
export function plan(row,model){
  const k=first(row.events,model);
  if(!k)return 'base';
  const e=row.follow[k];
  return model.mode==='relay'&&e&&rankScore(model.nets.relay,e.x)>(model.threshold??0.25)?k+'Relay':k;
}

const hit=o=>o.hidden&&o.high.length>0;
const retired=o=>o.sargonAt12>=100&&!o.bonds.萨尔贡;
const capped=o=>o.hidden&&o.effective>0&&o.skill===999;
export function utility(o){
  if(!o.win)return -160;
  if(!o.hidden)return -80;
  return 12*Number(hit(o))+5*Math.min(3,o.high.length)+3*Math.min(2,o.otherHigh)
    +5*Number(o.peak===999)+24*Number(capped(o))+.5*Math.min(6,o.streak)
    +Number(!!o.pallas)+Number(o.bonds.萨尔贡>=200)-3*Number(retired(o))
    +(o.peak+.6*o.second)/999;
}
function delta(a,b,e){
  let d=utility(b)-utility(a);
  if(!a.hidden||!b.hidden)return d;
  if(hit(a)&&!hit(b))d-=10;
  const names=new Set([e.target,...e.saved,...e.opened]);
  for(const n of names){
    const value=o=>{const x=o.bonds[n]??0;return 2*Number(x>500)+Number(x>=200)+x/999;};
    d+=(value(b)-value(a))/names.size;
  }
  return d;
}

// The continuation label compares against the exact same first action.
// Keep just one prefix per opening for this network's bootstrap weights.
export function datasets(rows,minRows){
  const data={},seeds=rows.map(r=>r.seed);
  assert.equal(new Set(seeds).size,seeds.length);
  for(const k of keys){
    const examples=[];
    for(const row of rows){
      const relay=k==='relay',p=relay?first(row.events):k;
      const e=relay?row.follow[p]:row.events[p];
      if(!e)continue;
      const a=row.out[relay?p:'base'],b=row.out[relay?p+'Relay':p];
      assert.ok(a&&b&&e.x.length===features.length&&e.x.every(Number.isFinite));
      examples.push({seed:row.seed,x:e.x,delta:delta(a,b,e)});
    }
    if(examples.length>=minRows&&examples.filter(e=>Math.abs(e.delta)>1e-6).length>=4)
      data[k]={features,rule:rule(k),goal,rows:examples,seeds};
  }
  return data;
}

export function compare(rows,prior,next){
  let changed=0,losses=0,highLosses=0,sargonLosses=0,gain=0,secondMoves=0;
  const left=[],right=[];
  for(const row of rows){
    const u=plan(row,prior),v=plan(row,next),a=row.out[u],b=row.out[v];
    assert.ok(a&&b,'缺少已选策略的同开局对照');
    left.push({events:{},out:{base:a}});right.push({events:{},out:{base:b}});
    if(v.endsWith('Relay'))secondMoves++;
    if(u===v)continue;
    changed++;
    if(a.win&&!b.win||a.hidden&&!b.hidden||capped(a)&&!capped(b)||
        a.hidden&&a.high.some(n=>a.bonds[n]===999&&b.bonds[n]!==999))losses++;
    if(hit(a)&&!hit(b))highLosses++;
    if(a.hidden&&!retired(a)&&b.hidden&&retired(b))sargonLosses++;
    gain+=utility(b)-utility(a);
  }
  const a=summarize(left,empty()),b=summarize(right,empty());
  a.applied=rows.filter(r=>plan(r,prior)!=='base').length;
  b.applied=rows.filter(r=>plan(r,next)!=='base').length;
  const safe=!losses&&!highLosses&&!sargonLosses&&b.lost<=a.lost&&
    ['high','multi','cap','other','courtHigh','court999','pallas','sargonHigh','aidHigh']
      .every(k=>b[k]>=a[k]);
  const better=['hidden','high','multi','other','court999','courtHigh','sargonHigh','aidHigh'].some(k=>b[k]>a[k]);
  return {a,b,changed,secondMoves,losses,highLosses,sargonLosses,gain,safe,better,
    accept:safe&&better&&changed>=2&&gain>0};
}
