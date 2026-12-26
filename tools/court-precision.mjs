// Discover on a single historical opening. Run a fixed policy on fresh seeds
// only in the separate --holdout mode.
import assert from 'node:assert/strict';
import {isMainThread} from 'node:worker_threads';
import {existsSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {runBatch,playBatch,config,goal} from '../lib/alpha-batch.mjs';
import {tempoDecision,acceptTempo} from '../lib/bond-tempo.mjs';
import {rankScore,checkHoldout} from '../lib/bond-ranker.mjs';
import {stackProfile} from '../web/bond-levels.js';

const root=fileURLToPath(new URL('../runs/bond-training/',import.meta.url));
const out=join(root,'precision-probe'),seed=61194;
const gate={round:9,floor:80};
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const file=id=>join(out,id+'.json');
const save=(id,v)=>writeFileSync(file(id),JSON.stringify(v,null,2)+'\n');
const plans=[
  {id:'control',note:'原策略复核'},
  {id:'aim',start:9,note:'帕拉斯朝精准，华法琳朝霍尔'},
  {id:'field',start:9,field:true,note:'补上第二、第三张霍尔，保留薇薇安娜抬上限，补华法琳'},
  {id:'extras',start:9,field:true,extra:true,note:'高阶商店再补霍尔和迷迭香'},
  {id:'sniper',start:9,field:true,extra:true,sniper:true,note:'额外保护鸿雪的开技加层'},
  {id:'late',start:12,field:true,extra:true,note:'等双精锐霍尔再补场，以保留原局早期晋升收益'},
  {id:'copy',start:9,field:true,extra:true,sniper:true,copy:true,note:'保留塞雷娅，复制精锐迷迭香的精准叠层'},
  {id:'copy-skill',start:9,field:true,extra:true,sniper:true,copy:true,skill:true,note:'塞雷娅复制优先，战斗席优先霍尔和鸿雪，后期替下淬羽赫默'},
  {id:'copy-save',start:9,field:true,sniper:true,copy:true,note:'塞雷娅复制，商店保留原买牌顺序'},
  {id:'late-skill',start:11,field:true,extra:true,skill:true,note:'双精锐成形即补叠层战斗席'},
  {id:'late-sniper',start:12,field:true,extra:true,skill:true,recruit:true,note:'精锐成形后补鸿雪和第二张薇薇安娜'},
  {id:'copy-bench',start:9,field:true,extra:true,sniper:true,copy:true,bench:true,
    note:'沿用塞雷娅复制，第15轮精锐淬羽赫默在场且手牌达到四名精准即停止刷牌，保留华法琳'},
];
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>ps.gd.chess(p.id)?.name;
const label=(ps,p)=>(ps.gd.isGolden(p.id)?'★':'')+name(ps,p);
const field=ps=>[...ps.board].filter(([,p])=>chess(p));
const counts=(ps,n)=>field(ps).filter(([,p])=>name(ps,p)===n).length;
const attackers=['霍尔海雅','迷迭香','鸿雪'];
const directions=[['RIGHT',0,1],['LEFT',0,-1],['UP',1,0],['DOWN',-1,0]];

function place(ps,p,row,col,dir,rec) {
  const out=ps.board.get(row+','+col);
  const before=ps.find(p.uid);
  if(out===p && (p.dir||'RIGHT')===dir)return;
  const from=before.area==='hand'?'hand':before.key;
  assert.ok(ps._legal(p,row,col));
  const result=ps.move(p.uid,{area:'board',row,col},dir);
  assert.ok(result.ok && ps.board.get(row+','+col)?.uid===p.uid);
  rec.changes.push({move:label(ps,p),from,row,col,dir,out:out&&out!==p?label(ps,out):null});
}

function strengthen(ps,plan,rec) {
  const keep=[...attackers,'薇薇安娜','帕拉斯','华法琳','淬羽赫默'];
  if(plan.copy)keep.push('塞雷娅');
  for(const n of [...(plan.copy?['塞雷娅']:[]),...attackers,...(plan.skill?['薇薇安娜']:[]),'华法琳']) {
    for(const p of ps.hand.filter(q=>chess(q)&&name(ps,q)===n)) {
      if(['华法琳','薇薇安娜','塞雷娅'].includes(n) && counts(ps,n))continue;
      const replace=q=>!keep.includes(name(ps,q)) || (plan.skill && name(ps,q)==='淬羽赫默') ||
        (n==='塞雷娅' && ['帕拉斯','华法琳','淬羽赫默'].includes(name(ps,q)));
      const pool=field(ps).filter(([k,q])=>replace(q) && !q.items.length &&
        ![...ps.board.values()].some(s=>s.ownerUid===q.uid) && ps._legal(p,...k.split(',').map(Number)));
      const cost=([,q])=>Number(keep.includes(name(ps,q)))*30+Number(name(ps,q)==='寒檀')*15+Number(name(ps,q)==='逻各斯')*10+
        Number(ps.gd.isGolden(q.id))*4+ps.gd.chess(q.id).tier;
      const pick=pool.sort((a,b)=>cost(a)-cost(b))[0];
      if(!pick)break;
      const [key,out]=pick;
      place(ps,p,...key.split(',').map(Number),out.dir||'RIGHT',rec);
    }
  }
}

// Place the copy trait directly behind the elite source. Prefer leaving the
// damage dealer on her original square. Never displace an unrelated operator.
function copyTrait(ps,rec) {
  const copy=field(ps).find(([,p])=>name(ps,p)==='塞雷娅');
  const target=field(ps).find(([,p])=>name(ps,p)==='迷迭香'&&ps.gd.isGolden(p.id));
  if(!copy||!target)return;
  const [from,p]=copy,[to,q]=target;
  const choices=[];
  for(const key of ps.deployMap().keys()) {
    const [r,c]=key.split(',').map(Number);
    if((ps.board.has(key)&&key!==to)||!ps._legal(q,r,c))continue;
    for(const [dir,dr,dc] of directions) {
      const row=r-dr,col=c-dc,at=row+','+col;
      if((ps.board.has(at)&&at!==from)||!ps._legal(p,row,col))continue;
      const score=Number(key===to)*4+Number(at===from)*2+Number(dir===p.dir);
      choices.push({r,c,row,col,dir,score});
    }
  }
  const t=choices.sort((a,b)=>b.score-a.score)[0];
  if(!t)return;
  place(ps,q,t.r,t.c,q.dir||'RIGHT',rec);
  place(ps,p,t.row,t.col,t.dir,rec);
  rec.copied=true;
}

function aim(ps,rec,pieceBonds) {
  for(const [key,p] of field(ps)) {
    const n=name(ps,p);
    if(!['帕拉斯','华法琳'].includes(n))continue;
    const choices=[];
    for(const [target,q] of field(ps)) {
      if(q===p || !pieceBonds(ps.gd,q,ps.m?.rules).includes('preciShip'))continue;
      if(n==='华法琳' && !['霍尔海雅','鸿雪'].includes(name(ps,q)))continue;
      const [r,c]=target.split(',').map(Number);
      for(const [dir,dr,dc] of directions) {
        const row=r-dr,col=c-dc,at=row+','+col;
        if((ps.board.has(at)&&at!==key)||!ps._legal(p,row,col))continue;
        const score=Number(at===key)*8+Number(dir===p.dir)+Number(name(ps,q)==='霍尔海雅')*2;
        choices.push({row,col,dir,score});
      }
    }
    const choice=choices.sort((a,b)=>b.score-a.score)[0];
    if(choice)place(ps,p,choice.row,choice.col,choice.dir,rec);
  }
}

function choose(ps,cands,logits,best,plan,rec,round) {
  const keep=['霍尔海雅','迷迭香','华法琳',...(plan.sniper?['鸿雪']:[])];
  if(plan.copy)keep.push('塞雷娅');
  const chosen=cands[best].act;
  if(plan.bench && round===15 && field(ps).some(([,p])=>name(ps,p)==='淬羽赫默'&&ps.gd.isGolden(p.id))) {
    const hand=ps.hand.filter(p=>chess(p)&&ps.gd.chess(p.id).bonds.includes('preciShip'));
    const stop=cands.findIndex(c=>c.act.kind==='end');
    if(hand.length>=4 && stop>=0) {
      rec.changes.push({endWith:hand.map(p=>label(ps,p)),instead:chosen.kind});
      return stop;
    }
  }
  if(plan.extra && round>=11 && !rec.bought) {
    const idx=cands.findIndex(({act:a})=>{
      if(a.kind!=='buy')return false;
      const p=ps.shop.slots[a.idx];
      return chess(p)&&['霍尔海雅','迷迭香',...(plan.recruit?['鸿雪','薇薇安娜']:[])].includes(name(ps,p));
    });
    if(idx>=0 && idx!==best) {
      rec.bought=true;
      rec.changes.push({buy:name(ps,ps.shop.slots[cands[idx].act.idx]),instead:chosen.kind});
      return idx;
    }
  }
  const sale=({act})=>act.kind==='sell' && chess(ps.find(act.uid)?.piece) &&
    keep.includes(name(ps,ps.find(act.uid).piece));
  if(sale(cands[best])) {
    const idx=cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]).find(i=>!sale(cands[i]));
    if(idx!==undefined) {
      rec.changes.push({protect:name(ps,ps.find(chosen.uid).piece),instead:cands[idx].act.kind});
      return idx;
    }
  }
  return best;
}

async function probe(seed,play,{tempo,plans,mode}) {
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const {pieceBonds}=await import('../.runtime/engine/server/match/bondsMeta.js');
  const trials=[];
  for(const plan of plans) {
    let opening,enabled=mode==='--holdout' ? null : true;
    const records={},reserve=[];
    const prep=r=>records[r]??={shops:[],actions:[],changes:[]};
    const row=await play(plan.id,(m,ps,cands,logits,best)=>{
      const r=m.round,record=prep(r);
      if(enabled===null && r===gate.round) {
        const precision=ps.bonds.preciShip;
        enabled=!!precision?.active && precision.layers>=gate.floor;
      }
      const shop=cands.filter(c=>c.act.kind==='buy').map(c=>ps.shop.slots[c.act.idx])
        .filter(chess).map(p=>name(ps,p));
      if(shop.length && !record.shops.some(s=>s.join()===shop.join()))record.shops.push(shop);
      if(!opening && r<=8) {
        opening=tempoDecision(r,ps,cands,logits,best);
        if(opening && acceptTempo(opening,rankScore(tempo,opening.x),tempo.selection.threshold,true))
          best=opening.alternative;
      }
      if(r===15)best=reserveChoice(ps,cands,logits,best,goal.floor,reserve);
      if(enabled && plan.field && r>=plan.start)best=choose(ps,cands,logits,best,plan,record,r);
      const {kind,idx,uid}=cands[best].act;
      const p=kind==='buy'?ps.shop.slots[idx]:uid?ps.find(uid)?.piece:null;
      record.actions.push([ps.funds,kind,chess(p)?name(ps,p):null]);
      return best;
    },(when,m,ps)=>{
      const rec=prep(m.round);
      if(when==='before') {
        if(enabled && plan.field && m.round>=plan.start)strengthen(ps,plan,rec);
        return;
      }
      if(enabled && m.round>=plan.start) {
        if(plan.copy)copyTrait(ps,rec);
        aim(ps,rec,pieceBonds);
      }
      rec.funds=ps.funds;
      rec.hand=ps.hand.filter(chess).map(p=>label(ps,p));
      rec.shop=ps.shop.slots.filter(p=>chess(p)&&!p.sold).map(p=>name(ps,p));
      rec.field=field(ps).map(([key,p])=>[label(ps,p),key,p.dir||'RIGHT',
        pieceBonds(ps.gd,p,ps.m?.rules),p.items.map(it=>ps.gd.item(it.id)?.name)]);
    });
    if(plan.id==='control' && mode!=='--holdout')assert.deepEqual(row.rounds,read(join(root,'guard-01/train/61194.json')).baseline.rounds);
    const final=row.rounds.at(-1).bonds;
    const summary={id:plan.id,win:row.win,hidden:row.hiddenCleared,precision:final['精准']??0,
      peak:Math.max(0,...Object.values(final)),total:row.total,changes:Object.values(records).flatMap(r=>r.changes).length};
    if(mode==='--holdout'){
      trials.push({enabled:!!enabled,summary,row,records});
      if(!enabled) break;
    } else {
      const result={scope:'单局诊断',seed,plan,summary,records,row};
      if(mode==='--verify')assert.deepEqual(result,read(file(plan.id)));
      else save(plan.id,result);
      trials.push(summary);
    }
  }
  return {seed,trials};
}

async function holdout(tempo){
  const seeds=Array.from({length:64},(_,i)=>74101+i);
  checkHoldout(tempo,seeds,'N20-level4-v1',goal);
  const dir=join(root,'precision-test'),path=id=>join(dir,id+'.json');
  const branches=plans.filter(p=>['control','copy-bench'].includes(p.id));
  const spec={seeds,config,tempo,branches,...gate};
  mkdirSync(dir,{recursive:true});
  if(existsSync(path('config'))) assert.deepEqual(read(path('config')),spec);
  else writeFileSync(path('config'),JSON.stringify(spec));
  const pending=seeds.filter(s=>!existsSync(path(s)));
  if(pending.length) await runBatch(import.meta.url,pending,6,pair=>{
    writeFileSync(path(pair.seed),JSON.stringify(pair));
  },{court:true,plans:branches,tempo,mode:'--holdout'});
  const pairs=seeds.map(s=>{
    const {seed,trials:[a,b]}=read(path(s));
    assert.equal(seed,s);
    assert.equal(!!b,a.enabled);
    if(b){
      assert.ok(b.enabled);
      assert.deepEqual(a.row.rounds.slice(0,8),b.row.rounds.slice(0,8));
    }
    return {seed,a,b:b??a};
  });
  const eligible=pairs.filter(p=>p.a.enabled).length;
  const summary={openings:seeds.length,eligible,simulations:seeds.length+eligible};
  for(const k of ['a','b']){
    const wins=pairs.map(p=>p[k]).filter(t=>t.row.win);
    const levels=wins.map(t=>stackProfile(t.row.rounds.at(-1).bonds));
    summary[k==='a'?'baseline':'precision']={wins:wins.length,hidden:wins.filter(t=>t.row.hiddenCleared).length,
      high:levels.filter(l=>l.high>0).length,capped:levels.filter(l=>l.capped>0).length,
      hiddenHigh:wins.filter((t,i)=>t.row.hiddenCleared && levels[i].high>0).length,
      mid:levels.filter(l=>!l.high && l.mid).length,low:levels.filter(l=>!l.high && !l.mid && l.low).length,
      multiHigh:levels.filter(l=>l.high>=2).length,
      highPrecision:wins.filter(t=>t.summary.precision>500).length,
      bestPrecision:Math.max(0,...wins.map(t=>t.summary.precision)),bestPeak:Math.max(0,...levels.map(l=>l.peak))};
  }
  const fields=['主线通过','隐藏通过','余命','精准','最高层','总层','低层种数','中层种数','高层种数（含满层）','满层种数'];
  const result=({row,summary})=>{
    const last=row.rounds.at(-1),p=stackProfile(last.bonds);
    return [+row.win,+row.hiddenCleared,last.hp,summary.precision,p.peak,row.total,p.low,p.mid,p.high,p.capped];
  };
  const csv=[['种子','第9回合转精准',...['基线','精准路线'].flatMap(n=>fields.map(k=>n+k))],
    ...pairs.map(({seed,a,b})=>[seed,+a.enabled,...result(a),...result(b)])];
  writeFileSync(join(dir,'evaluation.csv'),'\uFEFF'+csv.map(r=>r.join(',')).join('\r\n')+'\r\n');
  writeFileSync(path('summary'),JSON.stringify(summary,null,2));
  console.log(summary);
}

if(isMainThread) {
  mkdirSync(out,{recursive:true});
  const tempo=read(join(root,'guard-01/train/config.json')).parent;
  const [mode,...extra]=process.argv.slice(2);
  assert.ok(!extra.length && [undefined,'--holdout','--verify'].includes(mode));
  if(mode==='--holdout') await holdout(tempo);
  else {
    const pending=plans.filter(p=>mode==='--verify'?['control','copy','copy-bench'].includes(p.id):!existsSync(file(p.id)));
    assert.ok(plans.length<=12);
    for(let i=0;i<pending.length;i+=6){
      const batch=pending.slice(i,i+6);
      await runBatch(import.meta.url,[seed],1,({trials})=>{
        assert.deepEqual(trials.map(t=>t.id),batch.map(p=>p.id));
        for(const summary of trials)console.log(JSON.stringify(summary));
      },{court:true,plans:batch,tempo,mode});
    }
    if(!mode)save('summary',{scope:'训练局单种子策略诊断，不计入正式评估',seed,config,
      results:plans.map(p=>read(file(p.id)).summary)});
  }
} else await playBatch(probe);
