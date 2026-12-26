// Replay in a fresh engine instance and export only the current player's visible screen and ordinary receipts.
import {setPriority,constants} from 'node:os';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {getVersionData,setData} from '../.runtime/engine/server/data.js';
import {rememberOfficialBounds} from '../.runtime/engine/shared/plugins/officialBounds.js';
import {fromEngine} from '../.runtime/ark-full/ArkHarness/bridge/screen.mjs';
import assert from 'node:assert/strict';
setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
const version='act3autochess@V3_1_1';
const data=getVersionData(version);
setData(data);
rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
const {runMatch,strategyMetrics}=await import('../.runtime/engine/tools/ai/run-match.mjs');
const {makeOpening}=await import('../lib/reverse-opening.mjs');
const [src='383d5511a-band_prepfin-mode_single_5/64113664.json']=process.argv.slice(2);
const dir=new URL('../runs/desktop/assessment056/reverse-opening/',import.meta.url);
const prior=JSON.parse(readFileSync(new URL(src,dir),'utf8'));
const {seed,modeId,band,profile='original'}=prior;
assert.equal(prior.version,version);
assert.ok(prior.result.valid);
const hash=createHash('sha256').update(readFileSync(new URL('probe-reverse-opening.mjs',import.meta.url))).update(readFileSync(new URL('../lib/reverse-opening.mjs',import.meta.url))).digest('hex');
const clean=x=>JSON.parse(JSON.stringify(x));
const steps=[];
const capture=ps=>{
  const m=ps.m;
  const s=fromEngine(m,ps);
  s.self.deployField={normal:'normal',bossL:'bossLeft',bossR:'bossRight'}[m.deployFieldOf(ps)];
  s.self.deployTiles=Object.fromEntries(m.deployMapFor(ps));
  return clean(s);
};
let final,post;
const book={actions:[],rounds:[]};
const errors=[];
const strategy=makeOpening(book,{band,profile,traceCycle(ps,action){
  const s=capture(ps);
  return (who,raw,after)=>{
    const step=clean({...action,state:s,receipt:raw,after});
    assert.equal(s.self.funds,action.before.funds);
    assert.equal(who.funds,after.funds);
    assert.equal(step.receipt.ok,true);
    assert.equal(step.before.round,step.after.round);
    assert.ok(step.before.mira>=328&&step.before.invest>=100&&step.before.free>=1&&step.before.level>=5);
    if(['buy','refresh'].includes(step.action))assert.ok(step.before.space>=3);
    if(steps.length)assert.deepEqual(post,s);
    post=capture(who);
    steps.push(step);
  };
}});
const m=new Match({mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
  roomCode:'OFFLINE',seed,data,scheduler:new VirtualScheduler(),
  seats:[{seat:0,name:'Bot 0',playerId:'p0',isBot:true,connected:true}],
  botStrategy:'legacy',botStrategySeats:{0:strategy},botRehearsal:0,send:()=>true,broadcast(){},onEnd:s=>{final=s;},
  log:{info(){},warn(){},debug(){},error(...args){errors.push(args.join(' '));}}});
try{
  m.start();
  assert.ok(await runMatch(m,()=>!!final));
  assert.deepEqual(errors,[]);
  assert.ok(!m.test&&!m.errorCount);
  assert.deepEqual(clean(book.rounds),prior.rounds);
  assert.deepEqual(clean(book.actions),prior.actions);
  assert.deepEqual(clean(book.cycle),prior.cycle);
  assert.equal(final.victory,prior.result.win);
  assert.equal(final.hiddenCleared,prior.result.hidden);
  assert.equal(m.round,prior.rounds.length);
  assert.equal(m.phase,'RESULT');
  const ready=book.actions.filter(x=>x.action==='setReady'&&x.ok).length;
  assert.equal(ready,m.round);
  assert.ok(!book.actions.some(x=>!x.ok));
  let trades=0,refreshes=0,uid=null,base;
  const all=s=>[...s.self.hand,...s.self.temp,...s.self.board].filter(Boolean);
  for(let i=0;i<steps.length;i++){
    const {state:s,action,args,before,after}=steps[i],next=steps[i+1]?.state??post;
    assert.equal(next.self.funds,after.funds);
    if(action==='refresh'){
      assert.equal(before.funds,after.funds);
      assert.ok(after.free>=1);
      refreshes++;
    }else if(action==='buy'){
      assert.equal(uid,null);
      const piece=next.self.hand.find(p=>p?.kind==='chess'&&!all(s).some(x=>x.uid===p.uid));
      assert.ok(piece);
      assert.equal(m.gd.chess(piece.id).name,'诗怀雅');
      uid=piece.uid;
      base=before.funds;
      assert.equal(before.funds-after.funds,3);
    }else if(action==='equip'){
      const coin=all(s).find(p=>p.uid===args[0]);
      assert.ok(coin);
      assert.equal(m.gd.item(coin.id).name,'盟约之币');
      assert.equal(after.funds-before.funds,m.gd.isGolden(coin.id)?2:1);
    }else{
      assert.equal(action,'sell');
      assert.equal(args[0],uid);
      assert.ok(!all(next).some(p=>p.uid===uid));
      assert.equal(after.funds-base,1);
      uid=null;trades++;
    }
  }
  assert.equal(trades,3);
  assert.equal(refreshes,book.cycle.refreshes);
  const ending={round:m.round,phase:m.phase,victory:final.victory,hiddenCleared:final.hiddenCleared,ready,players:strategyMetrics(m,final)};
  const info={version,modeId,seed,band,profile,source:src,hash,offline:true,deviceInputs:0,realTime:false,matchedPrior:true,errors,trades,refreshes,cycle:book.cycle,ending};
  const file=new URL('trace-'+(profile==='original'?'':profile+'-')+modeId+'-'+seed+'.json',dir);
  if(process.argv.includes('--demo')){
    // Read-only demo. The user can re-run it without changing the release fixtures.
    const previous=JSON.parse(readFileSync(file,'utf8'));
    assert.deepEqual(steps,previous.steps);
    assert.deepEqual(post,previous.post);
    assert.deepEqual(clean(book.sponsor??null),prior.sponsor??null);
    const start=book.cycle.initial;
    console.log('\n离线独立模拟 N'+modeId.split('_').at(-1)+'  ·  '+data.bands[band].name+'  ·  开局 '+seed);
    for(const {end:s} of book.rounds.filter(x=>x.end.round<start.round)){
      console.log('第 '+String(s.round).padStart(2)+' 回合    '+s.level+' 本    奇迹 '+String(s.mira??'—').padStart(3)+
        '    投资人 '+String(s.invest??'—').padStart(3)+'    生命 '+s.lp);
    }
    console.log('第 '+start.round+' 回合    '+start.level+' 本    奇迹 '+start.mira+'    投资人 '+start.invest+
      '    '+start.funds+' 金    '+start.space+' 格手牌空位');
    console.log('诗怀雅买卖 '+trades+' 笔，免费刷新 '+refreshes+' 次，资金 '+
      [start.funds,...book.cycle.trades.map(x=>x.after.funds)].join(' → ')+' 金');
    if(book.sponsor){
      console.log('离线扩展实验另刷 '+book.sponsor.refreshes+' 次，追加 '+book.sponsor.trades+' 笔。已超出客户端每回合 40 次免费刷新的限制。');
      console.log('最终阵容  '+book.rounds.at(-1).board.join('  '));
    }
    console.log('就绪 '+ready+' 次，主线'+(final.victory?'通关':'失败')+'，隐藏战'+(final.hiddenCleared?'通关':final.victory?'失败':'未进入')+'。逐步复核一致。');
  }else{
    writeFileSync(file,JSON.stringify({...info,steps,post})+'\n');
    console.log(file.href,JSON.stringify(info));
  }
}finally{m.dispose();}
