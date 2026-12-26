// N20 only. Learn whether to prioritize economic components in the existing
// AlphaArk economy adapter. Only replace one already legal purchase per round.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import {constants,setPriority} from 'node:os';
import {createHash} from 'node:crypto';
import {simulator} from '../lib/native-style-sim.mjs';
setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
const dir=new URL('../runs/desktop/assessment056/tutorial-training/n20/alpha/',import.meta.url);
const bookURL=new URL('../training/skills/operations.json',import.meta.url);
const book=JSON.parse(readFileSync(bookURL,'utf8'));
const sha=()=>createHash('sha256').update(readFileSync(bookURL)).update(readFileSync(new URL(import.meta.url))).digest('hex');
const hash=sha();
const skills=Object.fromEntries(book.skills.map(s=>[s.id,s.params]));
const variants={base:[],cloud:['miracle','helpers','stabilize'],value:['pairs','invest','stabilize']};
const style={id:'tutorial',core:['云迹','星源','淬羽赫默','可露希尔','锡人','诗怀雅'],main:'miraShip',commander:'band_bonus'};
const exp={required:()=>['yanShip','investShip','miraShip'],create(style,variant,changes,rounds){
  const params=Object.assign({},...variants[variant].map(k=>skills[k]));
  let last=0,window=false,peakM=0,peakI=0,progress=0;
  const layer=(ps,k)=>ps.bonds[k]?.active?ps.bonds[k].layers||0:0;
  function record(ps){
    const m=layer(ps,'miraShip'),i=layer(ps,'investShip');
    peakM=Math.max(peakM,m);peakI=Math.max(peakI,i);progress=Math.max(progress,Math.min(1,m/328,i/100));
    if(m>=328&&i>=100&&ps.shop.level>=5&&ps.funds>=3&&ps.hand.filter(x=>!x).length>=3&&ps.shop.freeRefreshes>0)window=true;
  }
  return {pick(m,ps,cands,logits,best){
    record(ps);
    if(variant==='base'||last===m.round||m.round>10||ps.lp<=10||ps.hand.filter(x=>!x).length<2)return best;
    const original=cands[best].act;
    if(!['buy','offer'].includes(original.kind))return best;
    const slots=original.kind==='buy'?ps.shop.slots:ps.offers[0]?.slots;
    const old=slots?.[original.idx];
    if(old?.kind!=='chess'||ps.completesChessMerge(old.id))return best;
    const name=p=>ps.gd.chess(p.id).name;
    const held=ps.allChess().filter(p=>p.kind==='chess').map(name);
    const price=p=>original.kind==='offer'?0:ps.priceOf(p);
    const score=p=>{
      const n=name(p);
      const pair=held.filter(s=>s===n).length===1&&m.round<=7&&params.earlyPair?1.9:0;
      const focus=({云迹:params.cloud,星源:params.star,淬羽赫默:params.silence,可露希尔:params.closure,锡人:params.tin,山:params.mountain})[n]??1;
      return pair+5*(focus-1);
    };
    let idx=best,delta=0;
    for(const [j,c] of cands.entries()){
      if(j===best||c.act.kind!==original.kind)continue;
      const p=slots[c.act.idx];
      if(!p||p.sold||p.kind!=='chess'||price(p)!==price(old))continue;
      const q=score(p)-score(old)+logits[j]-logits[best];
      if(q>delta){delta=q;idx=j;}
    }
    if(idx!==best){last=m.round;changes.push({round:last,from:name(old),to:name(slots[cands[idx].act.idx]),kind:original.kind,price:price(old)});}
    return idx;
  },layout(m,ps){record(ps);rounds.push({r:m.round,lp:ps.lp,level:ps.shop.level,mira:layer(ps,'miraShip'),invest:layer(ps,'investShip')});},
  metrics(){return {window,peakM,peakI,progress};}};
}};
const [phase='pilot',index='0',workers='1']=process.argv.slice(2);
const n={pilot:1,train:16,valid:24}[phase];
assert.ok(n&&Number.isInteger(+index)&&+index>=0&&+index<+workers);
const lab=await simulator(exp);
mkdirSync(dir,{recursive:true});
let names=Object.keys(variants);
if(phase==='valid'){
  const train=Array.from({length:16},(_,j)=>JSON.parse(readFileSync(new URL('train-'+j+'.json',dir))));
  assert.ok(train.every(t=>t.hash===hash));
  const score=v=>train.reduce((sum,{out})=>{const r=out[v];return sum+12*r.win+6*r.both+.4*r.passed+3*r.progress+2*r.window-.04*r.changes.length;},0);
  names=['base',score('cloud')>=score('value')?'cloud':'value'];
}
for(let j=+index;j<n;j+=+workers){
  const file=new URL(phase+'-'+j+'.json',dir);
  const start={pilot:90110000,train:90120000,valid:90140000}[phase]+j*200;
  let seed=start;
  while(!lab.eligible(style,seed)){seed++;assert.ok(seed<start+200);}
  const out=await lab.paired(style,seed,names);
  const row={hash,phase,j,seed,offline:true,deviceInputs:0,verifiedLive:false,engine:book.game,mode:'mode_single_20',variants,out};
  const bytes=JSON.stringify(row)+'\n';
  if(!existsSync(file))writeFileSync(file,bytes,{flag:'wx'});else assert.equal(readFileSync(file,'utf8'),bytes);
  console.log(phase,j,seed,names.map(k=>[k,out[k].passed,out[k].peakM,out[k].peakI,out[k].changes.length].join('/')).join(' '));
}
