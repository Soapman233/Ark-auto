// Small-budget ablation after the verified N10 three-trade prefix. Purely offline.
import {setPriority,constants} from 'node:os';
import {readFileSync,writeFileSync} from 'node:fs';
import {getVersionData,setData} from '../.runtime/engine/server/data.js';
import {rememberOfficialBounds} from '../.runtime/engine/shared/plugins/officialBounds.js';
import assert from 'node:assert/strict';
setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
const version='act3autochess@V3_1_1', modeId='mode_single_10', seed=64113844;
const data=getVersionData(version);
setData(data);rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
const {runMatch,strategyMetrics}=await import('../.runtime/engine/tools/ai/run-match.mjs');
const {makeOpening,state}=await import('../lib/reverse-opening.mjs');
const B=await import('../.runtime/engine/server/match/bot.js');
const out=new URL('../runs/desktop/assessment056/reverse-opening/',import.meta.url);
const source='72b092cf6-band_prepfin-mode_single_10-stash10vhm/64113844.json';
const prior=JSON.parse(readFileSync(new URL(source,out)));
const reference=prior.actions.filter(a=>a.before.round===14).slice(0,40);
assert.equal(reference.at(-1).name,'诗怀雅');
assert.equal(reference.at(-1).action,'sell');
function finish(m,ps,book,pick,body,maxActions){
  const n=p=>p?.kind==='chess'?ps.gd.chess(p.id).name:null;
  const held=()=>[...ps.board.values(),...ps.hand].filter(p=>n(p));
  const row=book.rounds.at(-1);
  const act=(op,...args)=>{
    const before=state(ps);
    const name=n(op==='buy'?ps.shop.slots[args[0]]:ps.find(args[0])?.piece);
    const resp=ps[op](...args);
    book.actions.push({action:op,args,before,after:state(ps),name,ok:resp.ok});
    assert.equal(resp.ok,true);
  };
  for(let j=0;j<maxActions-50&&(ps.funds>=3||ps.offers.length)&&pick&&ps.hand.includes(null);j++){
    if(ps.offers.length){
      const options=ps.offers[0].slots;
      let i=options.findIndex(p=>['逻各斯','锏','耀骑士临光','史尔特尔','夕','蕾缪安','帕拉斯'].includes(n(p)));
      if(i<0)i=options.findIndex(p=>n(p));
      if(i<0)break;
      act('pickReward',i);
      continue;
    }
    const i=ps.shop.slots.findIndex(p=>n(p)===pick&&!p.sold&&ps.priceOf(p)<=ps.funds);
    if(i>=0)act('buy',i);
    else if(ps.shop.freeRefreshes>0)act('refresh');
    else break;
  }
  const score=p=>((n(p)===pick?190:null)??({'遥':116,'淬羽赫默':105,'云迹':56,'山':91,'可露希尔':64,'维娜·维多利亚':129,'烛煌':101,'逻各斯':138,'夕':134,'锏':121,'耀骑士临光':120}[n(p)]??ps.gd.tierOf(p.id)*13))+Number(ps.gd.isGolden(p.id))*24;
  const lineup=held().sort((a,b)=>score(b)-score(a)).slice(0,ps.deployCap);
  const map=B.planLayout(m,ps,lineup,{...B.LAYOUT_PARAMS,body});
  // Do not fill a free tile beyond the field cap. Swap with a surplus member instead.
  for(const p of lineup){
    const src=ps.find(p.uid);
    let key=map.get(p.uid);
    if(!src||!key)continue;
    if(src.area!=='board'&&ps.deployCount>=ps.deployCap&&!ps.board.has(key)){
      key=[...ps.board].find(([k,piece])=>!lineup.includes(piece)&&ps._legal(p,...k.split(',').map(Number)))?.[0];
      if(!key)continue;
    }
    const [row,col]=key.split(',').map(Number);
    const occ=ps.board.get(key),dir=map.dirs.get(p.uid)||'RIGHT';
    if(!ps._legal(p,row,col))continue;
    if(src.area==='board'&&occ&&!ps._legal(occ,...src.key.split(',').map(Number)))continue;
    if(src.key===key&&p.dir===dir)continue;
    act('move',p.uid,{area:'board',row,col},dir);
  }
  row.end=state(ps);row.board=[...ps.board.values()].filter(p=>n(p)).map(p=>n(p)+(ps.gd.isGolden(p.id)?'*':''));
}
async function trial(pick,body,maxActions){
  const errors=[],book={actions:[],rounds:[]};
  let final;
  const basic=makeOpening(book,{band:'band_prepfin',profile:'stash10vhm'});
  const strategy={...basic,*prepBegin(m,ps){
    const flow=basic.prepBegin(m,ps);
    const first=flow.next();
    if(m.round!==14){if(!first.done)yield first.value;return yield* flow;}
    const acts=book.actions.filter(a=>a.before.round===14);
    assert.deepEqual(JSON.parse(JSON.stringify(acts)),reference);
    assert.deepEqual(book.cycle,prior.cycle);
    finish(m,ps,book,pick,body,maxActions);
    return null;
  }};
  const m=new Match({mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
    roomCode:'OFFLINE',seed,data,scheduler:new VirtualScheduler(),
    seats:[{seat:0,name:'Bot 0',playerId:'p0',isBot:true,connected:true}],
    botStrategy:'legacy',botStrategySeats:{0:strategy},botRehearsal:0,send:()=>true,broadcast(){},onEnd:s=>{final=s;},
    log:{info(){},warn(){},debug(){},error(...args){errors.push(args.join(' '));}}});
  try{
    m.start();assert.ok(await runMatch(m,()=>!!final));
    assert.deepEqual(errors,[]);assert.ok(!m.test&&!m.errorCount);
    const r=book.actions.filter(a=>a.before.round===14);
    assert.ok(r.every(a=>a.ok));
    assert.equal(r.at(-1).action,'setReady');
    const free=r.filter(a=>a.action==='refresh'&&a.before.free>=1).length;
    assert.ok(r.length<=maxActions&&free<=40);
    return {pick,body,maxActions,actions:r.length,free,delta:r.slice(40),board:book.rounds[13].board,round:m.round,
      win:final.victory,hidden:final.hiddenCleared,player:strategyMetrics(m,final)[0]};
  }finally{m.dispose();}
}
const res=[],maxActions=Number(process.argv[2]||60);
assert.ok([60,69].includes(maxActions));
const picks=maxActions===60?[null,'迷迭香','维娜·维多利亚','溯光星源','乌尔比安','薇薇安娜','阿米娅']:['迷迭香','溯光星源','薇薇安娜','阿米娅'];
for(const pick of picks){
  for(const body of [0,0.005,0.05]){
    const row=await trial(pick,body,maxActions);res.push(row);
    console.log(pick,body,row.actions,row.free,row.player.leaderDamage,row.round,row.win);
  }
}
writeFileSync(new URL(maxActions===60?'bounded.json':'bounded-69.json',out),JSON.stringify({seed,modeId,source,version,offline:true,deviceInputs:0,rows:res},null,2)+'\n');
