// Offline only. Never predict a future roll, edit inventory or mint funds.
export const routes = ['visiShip', 'investShip', 'miraShip'];
export const defaults = Object.freeze({
  reserve: 4, maxLoss: 3, maxOps: 6, maxGameOps: 15, opMs: 4140, allowanceMs: 25000,
  maxPaid: 0, maxSetup: 0, maxRounds: 4, first: 4, last: 12, minHp: 6,
});
export const profiles = [
  {id:'base',disabled:true},
  {id:'free',freeOnly:true,maxLoss:0,maxOps:2},
  {id:'cycle',maxLoss:3,maxOps:4,allowanceMs:16560},
  {id:'setup',maxSetup:2,maxPaid:1,maxLoss:4,maxOps:6},
].map(p=>Object.freeze({...defaults,...p}));

export function readFunds(ps) {
  const state={funds:ps.funds,free:ps.shop.freeRefreshes,level:ps.shop.level};
  for(const id of routes)state[id]=ps.bonds[id]?.active ? ps.bonds[id].layers??0 : null;
  return state;
}

// Install a recorder on this one simulated player. The original method performs
// all mutations. The wrappers below merely measure calls and are restored on exit.
export function observeShop(ps,now=()=>performance.now()){
  const ledger={events:[],rounds:[],origin:'adaptive', setups:0, extra:0};
  const start=now(),saved=new Map();
  for(const action of ['buy','sell','refresh','levelUp']){
    const original=ps[action];
    if(typeof original!=='function')throw Error('缺少交易接口 '+action);
    saved.set(action,Object.getOwnPropertyDescriptor(ps,action));
    ps[action]=function(...args){
      const x=args[0],slot=action==='buy'?this.shop.slots[x]:null;
      const piece=action==='sell'?this.find(x)?.piece:null;
      const label=slot??piece,kind=label?.kind;
      const name=kind==='chess'?this.gd.chess(label.id)?.name:kind==='item'?this.gd.item(label.id)?.name:null;
      const before=readFunds(this);
      const quote=slot?this.priceOf(slot):piece?this.sellPriceOf(piece):
        action==='refresh'?(before.free?0:this.gd.refreshPrice):action==='levelUp'?this.shop.upgradePrice:null;
      const t=now();
      const result=original.apply(this,args);
      const end=now(),after=readFunds(this);
      const delta=after.funds-before.funds;
      ledger.events.push({
        index:ledger.events.length+1,round:this.m.round,origin:ledger.origin,
        action,slot:slot?x:null,uid:piece?x:null,id:label?.id??null,name:name??null,
        ok:result?.ok===true,error:result?.error??null,
        quote,before,after,delta,otherFunds:result?.ok?delta-(action==='sell'?quote:-quote):null,
        elapsedMs:+(end-start).toFixed(3),actionMs:+(end-t).toFixed(4)
      });
      if(ledger.origin!=='adaptive')ledger.extra++;
      return result;
    };
  }
  ledger.close=()=>{
    for(const [key,d] of saved){ if(d)Object.defineProperty(ps,key,d);else delete ps[key]; }
  };
  return ledger;
}

function cards(ps){
  const own=ps.allChess();
  return ps.shop.slots.flatMap((slot,idx)=>{
    if(!slot||slot.sold||slot.frozen||slot.kind!=='chess')return [];
    const c=ps.gd.chess(slot.id);
    if(!c||c.isDiy||c.isGolden||ps.m.chessExcluded(c))return [];
    if(own.some(p=>ps.gd.baseIdOf(p.id)===ps.gd.baseIdOf(c.chessId)))return [];
    return [{idx,id:slot.id,price:ps.priceOf(slot),name:c.name,bonds:c.bonds??[]}];
  }).sort((a,b)=>a.price-b.price||a.idx-b.idx);
}
const targets=new Set(['黍','逻各斯','奥斯塔','锡人','灰喉','摆渡人','霜叶','拜松','拉普兰德','角峰','雪猎','仇白','忍冬','哈洛德']);
function worthCycling(ps,c){
  if(c.name==='奥斯塔')return true;
  if(!targets.has(c.name)||!c.bonds.some(id=>ps.bonds[id]?.active))return false;
  if(c.name==='黍'||c.name==='逻各斯')return !!ps.bonds.visiShip?.active;
  return c.price<=2 || !!ps.bonds.investShip?.active;
}

function completeBond(ps,c){
  // Only buy a distinct member that would complete a real active threshold.
  const existing=[...ps.hand,...ps.board.values()].filter(p=>p?.kind==='chess');
  return routes.some(id=>{
    if(!c.bonds.includes(id)||ps.bonds[id]?.active||!ps.m.bondPlayable(id))return false;
    const members=existing.filter(p=>ps.gd.chess(p.id)?.bonds?.includes(id));
    return new Set(members.map(p=>ps.gd.baseIdOf(p.id))).size+1===ps.gd.bond(id).activeCount;
  });
}
export function roomFor(rule,used,gameUsed,n) {
  if(used+n>rule.maxOps||gameUsed+n>rule.maxGameOps)return 'actionLimit';
  if((used+n)*rule.opMs>rule.allowanceMs)return 'timeLimit';
  return '';
}

// All bounds apply to incremental actions, never to ordinary play by the base bot.
// Buy and sell require two available slots in the time and operation budgets.
// Budget includes the full buy quote, without assuming a later sale or payout.
export function runWindow(ps,book,rule){
  const r=ps.m.round,start=readFunds(ps),mark=book.events.length;
  const rows=book.rounds;
  const line={round:r,start,stop:null,ops:0,paid:0,trades:0,setup:0};
  function finish(reason) {
    const events=book.events.slice(mark);
    line.stop=reason;
    line.end=readFunds(ps);
    line.ops=events.length;
    line.net=ps.funds-start.funds;
    line.actionMs=+events.reduce((n,e)=>n+e.actionMs,0).toFixed(4);
    line.estimatedMs=line.ops*rule.opMs;
    if(line.estimatedMs>rule.allowanceMs||line.ops>rule.maxOps||book.extra>rule.maxGameOps||
       line.net!==events.reduce((n,e)=>n+e.delta,0)||
       events.some(e=>e.after.funds<rule.reserve||e.after.funds<start.funds-rule.maxLoss))
        throw Error('资金或耗时预算不一致');
    rows.push(line);
    return line;
  }
  if(rule.disabled)return finish('baseline');
  if(r<rule.first||r>rule.last)return finish('roundGate');
  if(ps.lp<rule.minHp)return finish('health');
  if(rows.filter(x=>x.ops>0).length>=rule.maxRounds)return finish('roundLimit');
  if(ps.shop.frozen||ps.shop.slots.some(s=>s?.frozen))return finish('frozen');
  if(start.funds<rule.reserve)return finish('reserve');
  const floor=Math.max(rule.reserve,start.funds-rule.maxLoss);
  const op=(origin,action,...args)=>{
    book.origin=origin;
    try{return ps[action](...args).ok===true;}finally{book.origin='adaptive';}
  };
  while(true){
    const used=book.events.length-mark;
    const can=n=>roomFor(rule,used,book.extra,n);
    if(can(1))return finish(can(1));
    if(!ps.alive||ps.ready||ps.m.phase!=='PREP'||ps.offers.length||ps.temp.some(p=>p?.kind==='chess'))return finish('state');
    if(ps.hand.filter(p=>!p).length<2||ps.handSlot('chess')<0)return finish('hand');
    const visible=cards(ps);
    const activate=book.setups<rule.maxSetup&&!line.setup ? visible.find(c=>completeBond(ps,c)) : null;
    if(activate&&ps.funds-activate.price>=floor){
      if(!op('setup','buy',activate.idx))return finish('rejected');
      line.setup++;book.setups++;
      continue;
    }
    const trade=rule.freeOnly?null:visible.find(c=>worthCycling(ps,c)&&ps.funds-c.price>=floor);
    if(trade){
      if(can(2))return finish(can(2));
      const uids=new Set(ps.allChess().map(p=>p.uid));
      if(!op('trade','buy',trade.idx))return finish('rejected');
      const added=ps.hand.filter(p=>p?.kind==='chess'&&p.id===trade.id&&!uids.has(p.uid));
      // If a merge, extra effect or reward changes the receipt, leave everything
      // in place. Never sell a substitute, an equipped operator or a deployed unit.
      if(added.length!==1||added[0].items?.length||ps.offers.length||
         ps.temp.some(p=>p?.kind==='chess')||!ps.alive||ps.ready||ps.m.phase!=='PREP')return finish('changed');
      const acquired=added[0];
      if(!op('trade','sell',acquired.uid))return finish('rejected');
      line.trades++;
      continue;
    }
    if(ps.shop.slots.some(s=>s&&!s.sold&&s.kind==='chess'&&
       ps.allChess().some(p=>ps.gd.baseIdOf(p.id)===ps.gd.baseIdOf(s.id))))return finish('keepCopies');
    const free=ps.shop.freeRefreshes>0;
    if(!free){
      if(ps.funds-ps.gd.refreshPrice<floor)return finish('lossLimit');
      if(line.paid>=rule.maxPaid||!routes.some(id=>ps.bonds[id]?.active))return finish('noCredit');
      line.paid++;
    }
    if(!op('search','refresh'))return finish('rejected');
  }
}

export function summarize(records){
  const sum=f=>records.reduce((n,r)=>n+Number(f(r)),0);
  return {games:records.length,wins:sum(r=>r.win),hidden:sum(r=>r.hidden),
    passed:sum(r=>r.passed),layers:sum(r=>r.layers),intervened:sum(r=>r.extra>0),
    net:sum(r=>r.net),extra:sum(r=>r.extra),trades:sum(r=>r.trades),
    free:sum(r=>r.free),paid:sum(r=>r.paid),setups:sum(r=>r.setups),
    active:Object.fromEntries(routes.map(id=>[id,sum(r=>r.active[id]>0)]))};
}

export function fit(records,policies=profiles) {
  const rows=records.filter(r=>r.split==='train');
  const ids=policies.map(p=>p.id);
  const seeds=[...new Set(rows.map(r=>r.seed))];
  if(!seeds.length||ids.length*seeds.length!==rows.length||
     seeds.some(seed=>ids.some(id=>rows.filter(r=>r.seed===seed&&r.profile===id).length!==1)))
    throw Error('训练种子没有完成配对');
  const scores=ids.map(id=>({id,...summarize(rows.filter(r=>r.profile===id))}));
  scores.sort((a,b)=>b.wins-a.wins||b.hidden-a.hidden||b.passed-a.passed||b.layers-a.layers||
     b.net-a.net||a.extra-b.extra);
  return {scores,winner:scores[0].id};
}
