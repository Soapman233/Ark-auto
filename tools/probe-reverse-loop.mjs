// Active-loop audit only. This is a headless local simulator. No client or device.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {getVersionData,setData} from '../.runtime/engine/server/data.js';
import {rememberOfficialBounds} from '../.runtime/engine/shared/plugins/officialBounds.js';
const version='act3autochess@V3_1_1', data=getVersionData(version);
assert.equal(data.config.version.id,version);
setData(data);
rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
const {collectViolations}=await import('../.runtime/engine/server/match/invariants.js');
const out=new URL('../runs/desktop/assessment056/reverse-loop/',import.meta.url);
const sha=url=>createHash('sha256').update(readFileSync(url)).digest('hex');
const hash=p=>sha(new URL('../.runtime/engine/server/'+p,import.meta.url));
const target=['诗怀雅','黍','逻各斯'];
const seeds={诗怀雅:55130111,黍:55130007,逻各斯:55130012,banYan:55130188};
const op=name=>{
  const list=Object.values(data.chess).filter(c=>c.name===name&&!c.isGolden);
  assert.equal(list.length,1,name);
  return list[0].chessId;
};
const cash=new Map([['chess_item_1_03_e_a',1],['chess_item_1_03_e_b',2]]);
const roster=['山','可露希尔','锡人','渡桥','寒檀'].map(op);
const ids=target.map(op);
assert.deepEqual(ids,['chess_char_3_27_a','chess_char_5_05_a','chess_char_6_08_a']);
for(const item of cash.keys())assert.equal(data.items[item].name,'盟约之币');
const mode='mode_multi_abyss';
let checks=0,commands=0;
function start(seed,modeId=mode){
  const m=new Match({mode:'coop',roomCode:'OFFLINE',seed,modeId,data,difficulty:data.config.modes[modeId].difficulty,
    scheduler:new VirtualScheduler(),seats:Array.from({length:4},(_,seat)=>({seat,playerId:'local'+seat,
      name:'local '+seat,isBot:false,connected:true})),send:()=>true,broadcast:()=>{},onEnd:()=>{},
    log:{info(){},debug(){},warn(){},error(...args){throw Error(args.join(' '));}}});
  return m;
}
function verify(m){
  checks++;
  assert.deepEqual(collectViolations(m),[],String(m.seed));
}
function state(p){
  return {funds:p.funds,vision:p.layers.visiShip||0,invest:p.layers.investShip||0,yan:p.layers.yanShip||0,
    arcane:p.layers.arcaneShip||0,offers:p.offers.map(o=>o.source),
    rack:p.temp.map(t=>t?.id||null),hand:p.hand.map(t=>t?.id||null)};
}
function transact(p,action,list=null,error=null){
  const before=state(p);
  const receipt=p.m.handle(p.playerId,action);
  commands++;
  verify(p.m);
  const after=state(p);
  if(error){
    assert.equal(receipt.error,error);
    assert.deepEqual(after,before);
  }else assert.equal(receipt.ok,true,JSON.stringify({action,receipt}));
  list?.push({action,receipt,after,delta:after.funds-before.funds});
  return after.funds-before.funds;
}
function cashOut(p,holder,list){
  let total=0;
  for(let i=0;i<6;i++){
    const item=p.temp.find(t=>cash.has(t?.id));
    if(!item)break;
    assert.equal(holder.items.length,0);
    const gain=transact(p,{t:'g.equip',itemUid:item.uid,targetUid:holder.uid},list);
    assert.equal(gain,cash.get(item.id));
    assert.equal(holder.items.length,0);
    assert.ok(!p.find(item.uid));
    total+=gain;
  }
  assert.ok(!p.temp.some(t=>cash.has(t?.id)));
  return total;
}

// The entire starting board and balances are constructed. PlayerState supplies
// real copies and activates traits. No stock, price, slots or effects are patched.
function restore(m,vision,{invest=100,active=true,full=false,pair=false,funds=20}={}){
  m.round=11;
  m.phase='PREP';
  const p=m.order[0];
  p.lp=20;
  p.bandId='band_bonus';
  p.shop.level=6;
  p.shop.upgradePrice=m.gd.upgradeBase(6)??0;
  p.recompute();
  for(const id of roster){
    if(!active&&id===roster[2])continue;
    assert.ok(m.pool.entries.has(id));
    assert.ok(p.acquireChess(id));
  }
  assert.equal(p.bonds.investShip?.active??false,active);
  assert.ok(p.bonds.visiShip.active);
  if(active)p.addLayers('investShip',invest-(p.layers.investShip||0));
  p.addLayers('visiShip',vision);
  assert.equal(p.layers.visiShip||0,vision);
  assert.equal(p.layers.investShip||0,active?invest:0);
  p.rollShop();
  if(pair)for(let i=0;i<2;i++){
    const card=p.acquireChess(ids[0]);
    assert.equal(cashOut(p,card),3);
  }
  if(full)for(const id of ['chess_char_1_03_a','chess_char_1_04_a','chess_char_1_08_a','chess_char_1_11_a','chess_char_1_15_a']){
    assert.ok(m.pool.entries.has(id));
    assert.ok(p.acquireChess(id));
  }
  p.funds=funds; // Exclude prior milestone payouts from the measured window.
  assert.ok(!p.temp.some(Boolean)&&!p.offers.length);
  verify(m);
  return p;
}
function single(name,vision,options={}){
  const seed=options.banYan?seeds.banYan:seeds[name];
  const m=start(seed);
  try{
    const p=restore(m,vision,options);
    const slot=p.shop.slots.findIndex(s=>s?.id===op(name));
    assert.ok(slot>=0);
    const stock=Object.fromEntries(target.map(n=>[n,m.pool.entries.has(op(n))]));
    assert.equal(m.disabledBonds.includes('yanShip'),!!options.banYan);
    assert.equal(stock.诗怀雅,!options.banYan);
    assert.equal(stock.黍,!options.banYan);
    const price=p.priceOf(p.shop.slots[slot]);
    assert.equal(price,name==='诗怀雅'?3:4-Number(vision>=80)-Number(vision>=150));
    const steps=[],before=state(p);
    const row={seed,name,options,before,stock,shop:p.shop.slots.map(s=>s?.id),slot,price,steps};
    transact(p,{t:'g.buy',slot},steps,options.refusal);
    if(options.refusal)return row;
    const purchased=p.hand.find(card=>card?.id===(options.pair?data.chess[ids[0]].goldenId:op(name)));
    assert.ok(purchased&&!purchased.items.length);
    const bought=steps[0].after;
    if(options.pair){
      assert.deepEqual(bought.offers,['merge','command']);
      for(let i=0;i<2;i++)assert.equal(transact(p,{t:'g.reward',idx:0},steps),0);
    }else assert.ok(!bought.offers.length);
    const coins=cashOut(p,purchased,steps);
    assert.equal(transact(p,{t:'g.sell',uid:purchased.uid},steps),1);
    assert.ok(!p.find(purchased.uid));
    const net=p.funds-before.funds;
    assert.equal(transact(p,{t:'g.refresh'},steps),-1);
    const multiplier=options.active===false?1:before.invest>=100?3:2;
    const expected=Math.min(999,vision+({诗怀雅:0,黍:4,逻各斯:5}[name])*multiplier);
    assert.equal(bought.vision,expected);
    const milestones=2*(Math.floor(expected/10)-Math.floor(vision/10));
    assert.equal(coins,name==='诗怀雅'?multiplier*(options.pair?2:1):0);
    assert.equal(net,1+coins+milestones-price);
    return {...row,coins,net,afterRefresh:p.funds-before.funds,milestones};
  }finally{m.dispose();}
}

const grid=[0,80,150,999].flatMap(v=>target.map(name=>single(name,v)));
const edges=[single('诗怀雅',150,{active:false}),single('诗怀雅',150,{invest:99}),
  single('诗怀雅',150,{pair:true}),single('诗怀雅',150,{full:true,refusal:'HAND_FULL'}),
  single('诗怀雅',150,{funds:2,refusal:'NO_FUNDS'}),single('逻各斯',150,{banYan:true}),
  ...[79,149,155,158,985,990,998].flatMap(v=>['黍','逻各斯'].map(name=>single(name,v)))];
const standard=start(seeds.诗怀雅,'mode_multi_funny');
assert.ok(!standard.bondPlayable('investShip'));
const standardInactive=standard.staticInactiveBonds;
standard.dispose();

const details={version,offline:true,deviceInputs:0,verifiedLive:false,constructed:true,
  setup:{mode,activeRoster:roster,band:'band_bonus',round:11,level:6,
    note:'Constructed hand and layers. Four local seats. Natural rolls, fixed seeds selected for coverage. No battle or account.'},
  grid,edges,standardInactive};
mkdirSync(out,{recursive:true});
const save=(file,value)=>writeFileSync(new URL(file,out),JSON.stringify(value,null,2)+'\n');
save('steps.json',details);
console.log(grid.map(x=>[x.before.vision,x.name,x.price,x.coins,x.milestones,x.net,x.afterRefresh]));
console.log('edges',edges.length,'checks',checks,'actions',commands);

// Fixed windows, same independent seed under each policy. No filtering based on
// cards shown or the first decision. Other seats never touch stock in this probe.
function window(seed,startVision,useVision){
  const m=start(seed);
  try{
    const p=restore(m,startVision);
    const sequence=[];
    let bought=0,profits=0;
    for(let n=0;n<12;n++){
      const row={start:p.funds,offers:p.shop.slots.map(s=>s?.id??null),trades:[]};
      for(let i=0;i<p.shop.slots.length;i++){
        const slot=p.shop.slots[i];
        if(!slot||!ids.includes(slot.id))continue;
        const name=data.chess[slot.id].name;
        if(!useVision&&name!=='诗怀雅')continue;
        const vision=p.layers.visiShip||0;
        const price=p.priceOf(slot);
        const layers=Math.min(999,vision+({诗怀雅:0,黍:12,逻各斯:15}[name]));
        const forecast=1+(name==='诗怀雅'?3:0)+2*(Math.floor(layers/10)-Math.floor(vision/10))-price;
        if(forecast<=0||p.funds<price)continue;
        const before=p.funds;
        transact(p,{t:'g.buy',slot:i});
        assert.equal(p.offers.length,0);
        const card=p.hand.find(c=>c?.id===slot.id);
        assert.ok(card&&!card.items.length);
        const monetized=cashOut(p,card);
        transact(p,{t:'g.sell',uid:card.uid});
        const profit=p.funds-before;
        assert.equal(profit,forecast);
        assert.equal(p.layers.visiShip||0,layers);
        row.trades.push({name,price,monetized,profit});
        bought++;
        profits+=profit;
      }
      assert.equal(transact(p,{t:'g.refresh'}),-1);
      row.end=p.funds;
      sequence.push(row);
    }
    assert.equal(p.funds-20,profits-12);
    assert.equal(p.hand.filter(Boolean).length,5);
    assert.ok(!p.temp.some(Boolean));
    return {seed,startVision,useVision,bought,profits,end:p.funds,net:p.funds-20,sequence};
  }finally{m.dispose();}
}
const opening=55140000, counts={banYan:0,regular:0};
const rows=[];
let endSeed=opening;
while(Math.min(...Object.values(counts))<48&&endSeed<opening+5000){
  const seed=endSeed++, m=start(seed);
  const key=m.disabledBonds.includes('yanShip')?'banYan':'regular';
  const eligible=!m.disabledBonds.some(k=>['investShip','visiShip'].includes(k))
      &&roster.every(id=>m.pool.entries.has(id))&&m.pool.entries.has(ids[2])
      &&(key==='banYan'||ids.every(id=>m.pool.entries.has(id)));
  m.dispose();
  if(!eligible||counts[key]>=48)continue;
  counts[key]++;
  const results=[[150,false],[150,true],[999,true]].map(([v,on])=>window(seed,v,on));
  const shops=results.map(r=>r.sequence.map(s=>s.offers));
  assert.deepEqual(shops[0],shops[1]);
  assert.deepEqual(shops[0],shops[2]);
  assert.equal(results[0].net,results[2].net);
  for(const result of results)rows.push({key,...result});
}
assert.deepEqual(counts,{banYan:48,regular:48});
const windows=[];
for(const key of Object.keys(counts)){
  for(const [vision,enabled] of [[150,false],[150,true],[999,true]]){
    const list=rows.filter(r=>r.key===key&&r.startVision===vision&&r.useVision===enabled);
    const total=f=>list.reduce((n,r)=>n+f(r),0);
    const nets=list.map(r=>r.net);
    windows.push({key,vision,enabled,cases:list.length,refreshes:list.length*12,
      trades:total(r=>r.bought),gains:total(r=>r.profits),net:total(r=>r.net),
      meanNet:+(total(r=>r.net)/list.length).toFixed(3),positive:nets.filter(n=>n>0).length,
      flat:nets.filter(n=>n===0).length,low:Math.min(...nets),high:Math.max(...nets)});
  }
}
const report={version,offline:true,deviceInputs:0,verifiedLive:false,constructed:true,
  commandCount:commands,invariantChecks:checks,scriptHash:sha(new URL(import.meta.url)),
  source:Object.fromEntries(['match/Match.js','match/player/economy.js','match/player/acquire.js',
    'match/player/items.js','sim/content/bonds/addon/meta.js','match/invariants.js'].map(path=>[path,hash(path)])),
  detailsHash:sha(new URL('steps.json',out)),gridCases:grid.length,edgeCases:edges.length,
  firstSeed:opening,endSeedExclusive:endSeed,activeSamples:counts,totals:windows};
save('windows.json',{...report,rows});
console.table(windows);

// Model the special prerequisite in the upstream presets separately. A free
// *next* refresh cannot be assumed for the first tap even at 328 layers.
const mira=['星极','阿米娅'].map(op);
const {baseprob,prob}=data.bonds.miraShip.buffs.find(x=>x.key==='bond_refresh_shop_next_free').bb;
assert.ok(baseprob+prob*327<1&&baseprob+prob*328>=1);
function light(m,vision,level,funds,miracle=328){
  const p=restore(m,vision);
  for(const id of mira){
    assert.ok(m.pool.entries.has(id));
    assert.ok(p.acquireChess(id));
  }
  p.addLayers('miraShip',miracle);
  assert.equal(p.bonds.miraShip.active,true);
  assert.equal(p.bonds.miraShip.layers,miracle);
  assert.equal(p.hand.filter(x=>x==null).length,3);
  p.shop.level=level;
  p.shop.upgradePrice=m.gd.upgradeBase(level)??0;
  p.rollShop();
  p.funds=funds+1;
  assert.equal(p.shop.freeRefreshes,0);
  verify(m);
  assert.equal(transact(p,{t:'g.refresh'}),-1);
  assert.equal(p.funds,funds);
  if(miracle>=328)assert.equal(p.shop.freeRefreshes,1);
  return p;
}

// Only the named operator is bought. No upgrade or alternative funding.
// The optional triple arm chooses a neutral paid-free reward and immediately
// sells its own new copy. A missing neutral choice stops the simulation.
function freeWindow(seed,banYan,vision,funds,stack,limit){
  const level=banYan?6:5;
  const id=banYan?ids[2]:ids[0];
  const m=start(seed);
  try{
    const p=light(m,vision,level,funds);
    const startFunds=p.funds, startCount=commands;
    const log=[];
    let refreshes=0,buys=0,merges=0,rewards=0,reason='limit';
    outer: for(;refreshes<limit;){
      if(banYan&&p.bonds.visiShip.layers>=150){reason='vision150';break;}
      if(!banYan&&p.funds>=99){reason='funds99';break;}
      if(p.shop.freeRefreshes!==1){reason='freeMissing';break;}
      if(p.funds<p.priceOf({kind:'chess',id,basePrice:p.gd.chessPrice(id)})){reason='lowFunds';break;}
      const i=p.shop.slots.findIndex(s=>s?.id===id&&!s.sold);
      if(i>=0){
        const steps=[];
        const previous=new Set(p.hand.filter(Boolean).map(c=>c.uid));
        const price=p.priceOf(p.shop.slots[i]);
        const balance=p.funds;
        transact(p,{t:'g.buy',slot:i},steps);
        buys++;
        const incoming=p.hand.find(c=>c&&!previous.has(c.uid)&&[id,data.chess[id].goldenId].includes(c.id));
        assert.ok(incoming&&!incoming.items.length);
        const merged=incoming.id===data.chess[id].goldenId;
        if(merged)merges++;
        const picked=[];
        while(p.offers.length){
          assert.ok(merged&&picked.length<2);
          const ix=p.offers[0].slots.findIndex(c=>c.kind==='chess'&&c.price===0&&!c.sold
            &&!p.hand.some(x=>x?.id===c.id)&&!ids.includes(c.id)
            &&data.chess[c.id].garrisonIds.every(k=>!/(获得时|售出时|出售时)/.test(data.garrisons[k].desc)));
          if(ix<0){
            reason='noNeutralReward';
            log.push({afterRefresh:refreshes,price,merged,picked,interrupted:true,net:p.funds-balance,
              funds:p.funds,vision:p.bonds.visiShip.layers,operations:steps.map(r=>r.action.t),
              pending:state(p)});
            break outer;
          }
          const reward=p.offers[0].slots[ix].id;
          const fundsBefore=p.funds;
          transact(p,{t:'g.reward',idx:ix},steps);
          const c=p.hand.find(c=>c?.id===reward);
          assert.ok(c&&!c.items.length);
          transact(p,{t:'g.sell',uid:c.uid},steps);
          assert.equal(p.funds,fundsBefore+1);
          picked.push(reward);
          rewards++;
        }
        const cash=cashOut(p,incoming,steps);
        assert.equal(cash,banYan?0:merged?6:3);
        if(!stack||merged)transact(p,{t:'g.sell',uid:incoming.uid},steps);
        assert.ok(!p.temp.some(Boolean));
        log.push({afterRefresh:refreshes,price,merged,cash,picked,net:p.funds-balance,
                  funds:p.funds,vision:p.bonds.visiShip.layers,operations:steps.map(r=>r.action.t)});
        if(banYan&&p.bonds.visiShip.layers>=150){reason='vision150';break;}
        if(!banYan&&p.funds>=99){reason='funds99';break;}
        if(p.shop.slots.some(s=>s?.id===id&&!s.sold))continue;
      }
      assert.equal(transact(p,{t:'g.refresh'}),0);
      assert.equal(p.shop.freeRefreshes,1);
      assert.ok(p.shop.slots.some(s=>s?.kind==='chess'&&data.chess[s.id].tier===level));
      refreshes++;
    }
    return {seed,banYan,level,stack,startVision:vision,startFunds,firstPaidOutsideWindow:1,limit,
            reason,refreshes,buys,merges,rewards,actions:commands-startCount,
            funds:p.funds,held:p.hand.filter(c=>c?.id===id).length,vision:p.bonds.visiShip.layers,log};
  }finally{m.dispose();}
}
const free=[],selected=[0,0];
for(let seed=55150000;seed<55160000&&Math.min(...selected)<24;seed++){
  const m=start(seed);
  const ban=m.disabledBonds.includes('yanShip');
  const eligible=!m.disabledBonds.some(k=>['investShip','visiShip','miraShip'].includes(k))
    &&[...roster,...mira,ban?ids[2]:ids[0]].every(id=>m.pool.entries.has(id));
  m.dispose();
  if(!eligible||selected[+ban]>=24)continue;
  selected[+ban]++;
  for(const stack of [false,true])free.push(freeWindow(seed,ban,0,ban?6:3,stack,ban?240:120));
}
assert.deepEqual(selected,[24,24]);
const summary=[];
for(const ban of [false,true])for(const stack of [false,true]){
  const group=free.filter(r=>r.banYan===ban&&r.stack===stack);
  const median=values=>{
    const ordered=values.slice().sort((a,b)=>a-b);
    return (ordered[Math.floor((ordered.length-1)/2)]+ordered[Math.floor(ordered.length/2)])/2;
  };
  const mid=key=>median(group.map(r=>r[key]));
  for(const row of group){
    assert.equal(row.actions,row.refreshes+row.log.reduce((s,k)=>s+k.operations.length,0));
    assert.equal(row.funds,row.startFunds+row.log.reduce((s,k)=>s+k.net,0));
  }
  const reached=group.filter(r=>r.reason===(ban?'vision150':'funds99')).length;
  summary.push({ban,stack,n:group.length,reached,freeRefreshes:group.reduce((a,b)=>a+b.refreshes,0),
    medianRefreshes:mid('refreshes'),medianActions:mid('actions'),
    medianFunds:mid('funds'),medianVision:mid('vision'),
    first12Buys:group.reduce((s,r)=>s+r.log.filter(x=>x.afterRefresh<12).length,0),
    first12Empty:group.filter(r=>!r.log.some(x=>x.afterRefresh<12)).length,
    first12MedianFunds:median(group.map(r=>r.log.filter(x=>x.afterRefresh<12).at(-1)?.funds??r.startFunds)),
    outcomes:Object.fromEntries([...new Set(group.map(r=>r.reason))].map(k=>[k,group.filter(r=>r.reason===k).length]))});
}
const boundary=[];
const testSeed=free.find(x=>!x.banYan).seed;
for(const level of [327,328]){
  const m=start(testSeed);
  try{
    const p=light(m,0,5,3,level);
    let count=0;
    while(p.shop.freeRefreshes===1&&count<1200){
      assert.equal(transact(p,{t:'g.refresh'}),0);
      count++;
    }
    boundary.push({seed:testSeed,level,probability:Math.min(1,baseprob+prob*level),
      consecutiveFree:count,freeRemaining:p.shop.freeRefreshes});
    if(level===328)assert.equal(count,1200);
  }finally{m.dispose();}
}
save('free.json',{version,offline:true,deviceInputs:0,verifiedLive:false,constructed:true,
  firstRefreshPaid:1,explicitFree:true,miracle:{active:true,level:328,baseprob,prob,mira,boundary},summary,free});
save('summary.json',{...report,free:summary,commandCount:commands,invariantChecks:checks,
  windowsHash:sha(new URL('windows.json',out)),freeHash:sha(new URL('free.json',out))});
console.log(summary);
console.log('PASS',commands,'commands',checks,'invariant checks. No device inputs.');
