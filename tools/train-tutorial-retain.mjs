// Offline N20: compare three purchase and retention schedules on the SAME openings.
// The frozen study in train-tutorial-alpha.mjs covers same-cost replacements only.
import {readFileSync,writeFileSync,existsSync,mkdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {constants,setPriority} from 'node:os';
import assert from 'node:assert/strict';
import {simulator} from '../lib/native-style-sim.mjs';
setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
const dir=new URL('../runs/desktop/assessment056/tutorial-training/n20/retain/',import.meta.url);
const raw=readFileSync(new URL('../training/skills/operations.json',import.meta.url));
const hash=createHash('sha256').update(readFileSync(new URL(import.meta.url))).update(raw).digest('hex');
const {skills}=JSON.parse(raw);
const keys=Object.fromEntries(skills.map(s=>[s.id,s.params]));
const core=['云迹','星源','淬羽赫默','可露希尔','锡人','诗怀雅'];
const I='investShip',M='miraShip';
const style={id:'retain',commander:'band_bonus',core,main:M};
const experiment={required:()=>['yanShip',M,I],create(_,variant,changes,rounds){
  const isChess=p=>p?.kind==='chess';
  const name=(ps,p)=>ps.gd.chess(p.id).name;
  const seats=(ps,id)=>new Set(ps.allChess().filter(p=>isChess(p)&&ps.gd.chess(p.id).bonds.includes(id)).map(p=>name(ps,p)));
  const layers=(ps,id)=>ps.bonds[id]?.active?ps.bonds[id].layers||0:0;
  let last=0,heldRound=0,peakM=0,peakI=0,maxI=0,combo=0,overlap=0,window=false;
  function read(ps){
    const m=layers(ps,M),i=layers(ps,I);
    peakM=Math.max(peakM,m);peakI=Math.max(peakI,i);
    maxI=Math.max(maxI,seats(ps,I).size);
    combo=Math.max(combo,Math.min(1,m/328,i/100));
    if(m>=328&&i>=100&&ps.shop.level>=5&&ps.funds>=3&&ps.hand.filter(p=>!p).length>=3&&ps.shop.freeRefreshes>0)window=true;
  }
  return {pick(m,ps,cands,logits,best){
    read(ps);
    const r=m.round,old=cands[best].act;
    if(variant==='base'||r<3||r>13||ps.lp<=9||ps.offers.length>1)return best;
    const invested=seats(ps,I),miracles=seats(ps,M),space=ps.hand.filter(p=>!p).length;
    const has=(p,id)=>ps.gd.chess(p.id).bonds.includes(id);
    const keep=p=>isChess(p)&&((has(p,I)&&invested.size<=3)||(has(p,M)&&miracles.size<=2));
    if(old.kind==='sell'&&variant!=='collect'&&heldRound!==r&&ps.deployCount>=ps.deployCap&&space>=2){
      const found=ps.find(old.uid);
      if(found?.area==='hand'&&keep(found.piece)){
        const i=cands.findIndex(x=>x.act.kind==='end');
        if(i>=0){heldRound=r;changes.push({r,kind:'keep',name:name(ps,found.piece)});return i;}
      }
    }
    if(last===r||space<3||!['buy','offer','refresh'].includes(old.kind))return best;
    const reward=old.kind==='offer';
    const shop=reward?ps.offers[0]?.slots:ps.shop.slots;
    const prev=shop?.[old.idx];
    if(prev&&(!isChess(prev)||keep(prev)||ps.completesChessMerge(prev.id)))return best;
    let qi=0,idx=best;
    for(let j=0;j<cands.length;j++){
      const a=cands[j].act;
      if(j===best||a.kind!==(reward?'offer':'buy'))continue;
      const p=shop?.[a.idx];
      if(!isChess(p)||p.sold||!reward&&ps.funds-ps.priceOf(p)<1)continue;
      const n=name(ps,p);
      const needI=has(p,I)&&invested.size<3&&!invested.has(n);
      const needM=has(p,M)&&miracles.size<2&&!miracles.has(n);
      if(!needI&&!needM)continue;
      const weight=needI?keys.invest.invest:keys.miracle.cloud;
      const finish=needI&&invested.size===2||needM&&miracles.size===1;
      const q=weight+(finish?1:0)+(core.includes(n) ? .5 : 0)+
        Math.max(-8,logits[j]-logits[best])*(variant==='gentle' ? .6 : .15);
      if(q>qi){idx=j;qi=q;}
    }
    if(idx!==best){last=r;changes.push({r,kind:'buy',from:old.kind,to:name(ps,shop[cands[idx].act.idx])});}
    return idx;
  },layout(m,ps){
    read(ps);
    if(ps.bonds[I]?.active&&ps.bonds[M]?.active)overlap++;
    rounds.push({r:m.round,lp:ps.lp,level:ps.shop.level,investors:seats(ps,I).size,miracle:seats(ps,M).size,mira:layers(ps,M),invest:layers(ps,I)});
  },metrics(){return {peakI,peakM,maxI,combo,overlap,window};}};
}};
const [phase,index,workers]=process.argv.slice(2);
const n={train:16,valid:24}[phase];
assert.ok(n&&+index>=0&&+index<+workers);
let names=['base','collect','gentle','retain'];
mkdirSync(dir,{recursive:true});
const read=(p,j)=>JSON.parse(readFileSync(new URL(p+'-'+j+'.json',dir)));
if(phase==='valid'){
  const train=Array.from({length:16},(_,j)=>read('train',j));
  assert.ok(train.every(t=>t.hash===hash));
  const score=v=>train.reduce((sum,{out})=>{const r=out[v];return sum+10*r.win+6*r.both+.25*r.passed+
     3*r.combo+Math.min(r.overlap,3)*.4+Math.min(1,r.peakI/100)+Math.min(1,r.peakM/328)+2*r.window-.02*r.changes.length;},0);
  names=['base',names.slice(1).sort((a,b)=>score(b)-score(a))[0]];
}
const lab=await simulator(experiment);
for(let j=+index;j<n;j+=+workers){
  const start=(phase==='train'?90230000:90250000)+j*200;
  let seed=start;
  while(!lab.eligible(style,seed)){seed++;assert.ok(seed<start+200);}
  const out=await lab.paired(style,seed,names);
  const row={hash,phase,j,seed,offline:true,deviceInputs:0,verifiedLive:false,mode:'mode_single_20',out};
  const file=new URL(phase+'-'+j+'.json',dir),bytes=JSON.stringify(row)+'\n';
  if(!existsSync(file))writeFileSync(file,bytes,{flag:'wx'});else assert.equal(readFileSync(file,'utf8'),bytes);
  console.log(phase,j,seed,names.map(k=>[k,out[k].passed,out[k].peakM,out[k].peakI,out[k].overlap].join('/')).join(' '));
}
