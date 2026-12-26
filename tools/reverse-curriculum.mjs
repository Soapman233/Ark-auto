// Offline solo curriculum. No device, injected state, mid-game reset or sponsor loop.
// Uses the established opening's eligibility, transaction, band and draft choices.
// Only public PlayerState actions are issued. A new Match is made for each request.
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import {constants,setPriority} from 'node:os';
import {getVersionData,setData} from '../.runtime/engine/server/data.js';
import {rememberOfficialBounds} from '../.runtime/engine/shared/plugins/officialBounds.js';
const version='act3autochess@V3_1_1', band='band_prepfin';
const data=getVersionData(version);
setData(data);rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
const {state,canReverse,cycle,makeOpening}=await import('../lib/reverse-opening.mjs');
const B=await import('../.runtime/engine/server/match/bot.js');
const {commandView}=await import('../.runtime/engine/server/match/bandCommands.js');
export const DEFAULT_PARAMS=Object.freeze({
  levelRounds:Object.freeze([2,5,7,9]),cloud:1,silence:1,star:1,closure:1,invest:1,
  tin:1,mountain:1,combat:1,protect:1,bench:10,earlyPair:0,freeLimit:40,startReserve:3,adapt:0,
});
function validated(raw={}){
  for(const key of Object.keys(raw))if(!Object.hasOwn(DEFAULT_PARAMS,key))throw Error('Unknown parameter '+key);
  const p={...DEFAULT_PARAMS,...raw};
  if(!Array.isArray(p.levelRounds)||p.levelRounds.length!==4||!p.levelRounds.every((v,i)=>Number.isInteger(v)&&v>0&&v<=15&&(!i||v>=p.levelRounds[i-1])))throw Error('levelRounds must contain four non-decreasing rounds between 1 and 15');
  const ranges={bench:[1,15],earlyPair:[0,1],freeLimit:[0,40],startReserve:[3,20],adapt:[0,1]};
  for(const [key,v] of Object.entries(p)){
    if(key==='levelRounds')continue;
    const [lo,hi]=ranges[key]??[0,4];
    if(!Number.isFinite(v)||v<lo||v>hi||key in ranges&&!Number.isInteger(v))throw Error('Invalid '+key);
  }
  return p;
}
const gateNames=['云迹','星源','淬羽赫默','可露希尔','锡人','诗怀雅'];
// Never store a per-episode parameter on the engine or a player object.
function policy(book,params){
  const base=makeOpening(book,{band,profile:'stash10vhm'});

  const I='investShip',M='miraShip',D='deputShip';
  const is=p=>p?.kind==='chess';
  const units=ps=>[...ps.board.values(),...ps.hand].filter(is);
  const name=(ps,p)=>p?.kind==='item'?ps.gd.item(p.id)?.name:is(p)?ps.gd.chess(p.id)?.name:null;
  const has=(ps,p,id)=>is(p)&&ps.gd.chess(p.id).bonds.includes(id);
  const active=(ps,id)=>ps.bonds[id]?.active||false;
  const layer=(ps,id)=>ps.bonds[id]?.layers||0;
  const room=ps=>ps.hand.filter(x=>!x).length;
  const sorted=(list,fn)=>list.map(v=>[v,fn(v)]).sort((a,b)=>b[1]-a[1]).map(x=>x[0]);
  const label=(ps,p)=>name(ps,p)+(ps.gd.isGolden(p.id)?'*':'');
  function addAction(log,ps,action,...args){
    const before=state(ps);
    const slot=action==='buy'?ps.shop.slots[args[0]]:action==='pickReward'?ps.offers[0]?.slots[args[0]]:
      ['move','sell','equip'].includes(action)?ps.find(args[0])?.piece:null;
    const n=name(ps,slot);
    if(action==='refresh'&&before.free>0&&freeCount()>=params.freeLimit)return false;
    const resp=ps[action](...args);
    const after=state(ps);

    log.push({action,args,name:n,before,after,ok:!!resp?.ok,msg:resp?.error});
    return !!resp?.ok;
  }
  function count(ps,id){return new Set(units(ps).filter(p=>has(ps,p,id)).map(p=>name(ps,p))).size;}
  function simpleValue(ps,p){
    if(!is(p))return -1;
    const n=name(ps,p),held=units(ps),copies=held.filter(q=>name(ps,q)===n);
    const r=ps.m.round, nOwned=copies.length,merge=ps.completesChessMerge(p.id);
    const v=ps.gd.chess(p.id),level=ps.shop.level;
    if(n==='云迹'&&layer(ps,M)<330)return 115;
    if(n==='星源'&&layer(ps,M)<330)return 118;
    if(n==='淬羽赫默'&&layer(ps,M)<330)return 119;
    if(n==='可露希尔'&&layer(ps,I)<100)return 125;
    if(has(ps,p,I)&&!nOwned&&count(ps,I)<3)return 112;
    if(n==='锡人'&&layer(ps,I)<100)return 86;
    if(has(ps,p,M)&&!nOwned&&count(ps,M)<2)return 108;
    if(has(ps,p,M)&&layer(ps,M)<328&&held.filter(q=>has(ps,q,M)).length<10)return 92;
    if(n==='夏栎'&&r<9)return 80;
    if(n==='安哲拉'&&count(ps,D)<3&&!nOwned)return 71;
    if(n==='渡桥'&&!nOwned)return 69;
    if(['维娜·维多利亚','帕拉斯','遥','老鲤','安洁莉娜'].includes(n)&&!nOwned)return 88;
    if(n==='吉星'&&r<8)return 65;
    if(n==='镜匠'&&r<7)return 52;
    if(merge)return 48;
    if(held.length<Math.min(6,r-1)||level===1)return 22+v.tier*3+Math.min(nOwned,2)*6;
    return 4;
  }
  function buyValue(ps,p){
    if(!is(p))return -1;
    const n=name(ps,p),v=simpleValue(ps,p);
    const held=units(ps),seen=held.filter(x=>name(ps,x)===n).length;
    const role=({'云迹':params.cloud,'星源':params.star,'淬羽赫默':params.silence,'可露希尔':params.closure}[n]??1);
    const initial=ps.m.round<9?1:0.65;
    let weight=v+(role-1)*68*initial;
    if(has(ps,p,I)&&layer(ps,I)<100){
      const bias=(params.invest-1)+({'锡人':params.tin,'山':params.mountain}[n]??1)-1;
      weight+=bias*48;
    }
    if(params.earlyPair&&ps.m.round<=7&&seen===1)weight+=54;
    if(params.adapt){
      // Slow openings: spend on immediate strength, avoid buying the third
      // speculative component at low life. Keep a promising stack on course.
      const recover=ps.lp<=10&&layer(ps,M)<ps.m.round*17;
      if(recover&&ps.gd.tierOf(p.id)>=4)weight+=34;
      if(recover&&seen&&has(ps,p,M)&&!ps.completesChessMerge(p.id))weight-=38;
      if(layer(ps,M)>=100&&count(ps,I)<3&&has(ps,p,I)&&!seen)weight+=44;
    }
    if(ps.gd.tierOf(p.id)>=4&&ps.m.round>=7)weight+=(params.combat-1)*(ps.lp<=10?74:38);
    return weight;
  }
  function fieldValue(ps,p){
    const n=name(ps,p);
    const v=ps.gd.chess(p.id);
    const tier=ps.gd.isGolden(p.id)?5:0;
    const fixed={'云迹':90,'淬羽赫默':95,'可露希尔':100,'安洁莉娜':50,'维娜·维多利亚':81,'遥':80,'帕拉斯':87,'星源':16,'夏栎':39,'渡桥':46,'老鲤':29,'山':35,'凛御银灰':49,'锡人':22};
    const attack=v.tier>=4?32:0;
    const late=ps.lp<=10||ps.m.round>=14?1.5:1;
    const role=({'云迹':params.cloud,'淬羽赫默':params.silence,'可露希尔':params.closure}[n]??1);
    return (fixed[n]??(v.tier*8+19))+tier+(attack+tier*3)*(params.combat-1)*late+(role-1)*30;
  }
  function sellValue(ps,p){
    const n=name(ps,p),c=units(ps).filter(x=>name(ps,x)===n).length;
    if(has(ps,p,I)&&count(ps,I)<=3&&c===1)return 1000;
    if(has(ps,p,M)&&count(ps,M)<=2&&c===1)return 1000;
    if(['可露希尔','淬羽赫默','云迹','星源'].includes(n))return 125*params.protect;
    if((ps.gd.isGolden(p.id)||ps.gd.tierOf(p.id)>=5)&&params.protect>1)return 110*params.protect;
    if(has(ps,p,M)&&layer(ps,M)<328)return 89;
    if(has(ps,p,I)&&c>1&&n==='锡人')return 1;
    return fieldValue(ps,p)+(ps.find(p.uid).area==='board'?22:0);
  }
  function sellOne(log,ps,max=80,hand=false){
    const ls=(hand?ps.hand.filter(is):units(ps)).filter(p=>!p.items?.length&&sellValue(ps,p)<=max);
    if(!ls.length)return false;
    const p=sorted(ls,x=>-sellValue(ps,x))[0];
    return addAction(log,ps,'sell',p.uid);
  }
  function feed(log,ps,p){
    const goal=[M,I].find(id=>layer(ps,id)<(id===M?328:100)&&units(ps).some(x=>has(ps,x,id)));
    if(!goal)return false;
    const candidates=units(ps).filter(x=>has(ps,x,goal)&&(x.items?.length||0)<2);
    const t=sorted(candidates,x=>ps.find(x.uid).area==='board'?10:0)[0];
    if(!t||ps.find(t.uid)?.area!=='board')return false;
    if(!addAction(log,ps,'buy',p))return false;
    const it=[...ps.temp,...ps.hand].find(x=>name(ps,x)==='随身身份牌');
    if(it)addAction(log,ps,'equip',it.uid,t.uid);
    return true;
  }
  function layout(log,ps){
    const boss=ps.m.round>=ps.gd.bossRound;
    const score=p=>{
      const n=name(ps,p);
      if(n==='烛煌')return 79;
      if(ps.m.round>=params.bench&&!boss&&has(ps,p,M)&&!['云迹','遥','维娜·维多利亚'].includes(n))return 5;
      return fieldValue(ps,p);
    };
    const picks=sorted(units(ps),score).slice(0,ps.deployCap);
    const targets=B.planLayout(ps.m,ps,picks);
    const move=(p,key)=>{
      const [row,col]=key.split(',').map(Number);
      {
        const occ=ps.board.get(key),src=ps.find(p.uid);
        if(!ps._legal(p,row,col))return;
        if(occ&&src.area==='board'&&!ps._legal(occ,...src.key.split(',').map(Number)))return;
      }
      return addAction(log,ps,'move',p.uid,{area:'board',row,col},targets.dirs?.get(p.uid)||'RIGHT');
    };
    const reserve=[...ps.board.values()].filter(x=>is(x)&&!picks.includes(x));
    for(const u of reserve){
      if(room(ps))addAction(log,ps,'move',u.uid,{area:'hand',idx:ps.hand.indexOf(null)});
    }
    for(const p of picks){
      const key=targets.get(p.uid);
      if(!key||!ps.find(p.uid))continue;
      if(ps.find(p.uid).area!=='board'&&ps.deployCount>=ps.deployCap&&!ps.board.has(key))continue;
      move(p,key);
    }
    for(const p of picks){
      const key=targets.get(p.uid);
      if(!key||ps.find(p.uid)?.area==='board'||ps.deployCount>=ps.deployCap)continue;
      move(p,key);
    }
  }
  function consume(log,ps,n){
    const items=()=>[...ps.hand,...ps.temp].filter(x=>x?.kind==='item'&&name(ps,x)===n);
    const target=units(ps).find(x=>(x.items||[]).length<2&&ps.find(x.uid).area==='board');
    if(!target)return false;
    for(const it of items()){
      if(!ps.find(it.uid))continue;
      if(!addAction(log,ps,'equip',it.uid,target.uid))return false;
    }
    return true;
  }
  function reward(log,ps){
    if(!ps.offers.length)return false;
    const slots=ps.offers[0].slots;
    const choices=slots.map((p,i)=>({i,p})).filter(({p})=>p&&!p.sold&&(p.price||0)<=ps.funds);
    if(!choices.length)return false;
    if(!room(ps)&&!sellOne(log,ps,98,true))return false;
    const {i}=sorted(choices,x=>name(ps,x.p)==='烛煌'?94:buyValue(ps,x.p))[0];
    // On-sale effects or pending bench overflow can immediately reclaim a
    // released slot. Recheck the current offer too, before spending it.
    if(ps.offers[0]?.slots!==slots||ps.handSlot(slots[i].kind)<0)return false;
    return addAction(log,ps,'pickReward',i);
  }
  const log=book.actions;
  let offset=0;
  const freeCount=()=>log.slice(offset).filter(x=>x.ok&&x.before.free>0&&x.action==='refresh').length;
  function opportunity(ps){
    return canReverse(ps)&&ps.funds>=params.startReserve&&ps.temp.filter(x=>!x).length>=3&&
      !ps.temp.some(x=>name(ps,x)==='盟约之币')&&!units(ps).some(x=>name(ps,x)==='诗怀雅');
  }
  function attempt(ps,line){
    // The original cycle already protects the 3-step liquidation. Abort only
    // *before* another refresh or purchase and never in the middle of a trade.
    const end=new Error('budget');
    const first=log.length;
    log.traceAction=(_seat,{action})=>{
      if((action==='refresh'&&freeCount()>=params.freeLimit)||
        (['refresh','buy'].includes(action)&&log.length-offset>=50))throw end;
    };
    try{cycle(log,ps,3,true);}
    catch(e){if(e!==end)throw e;}
    finally{delete log.traceAction;}
    const ops=log.slice(first);
    const sold=ops.filter(x=>x.action==='sell'&&x.ok).length;
    line.trades=sold;
    line.tradeFree=ops.filter(x=>x.action==='refresh'&&x.ok).length;
    line.profit=ps.funds-line.opportunity.funds;
    line.started=sold>0;
    if(sold!==line.profit||ops.some(x=>!x.ok))book.issues.push('unresolved trade');
  }
  function clearRack(ps){
    // Resolve only actual pending pieces, with all commands counted. No built-in
    // gear hunt or implicit extra refreshes on the last round.
    for(const it of ps.temp.filter(p=>p?.kind==='item')){
      if(!ps.find(it.uid)||ps.find(it.uid).area!=='temp')continue;
      if(ps.gd.item(it.id)?.itemType!=='EQUIP')continue;
      // A projection can only promote an ordinary operator. Never submit a
      // promotion to an elite or retry it once per later round.
      const promote=name(ps,it)==='博士投影';
      const t=units(ps).find(p=>ps.find(p.uid).area==='board'&&p.items?.length<2&&
        (!promote||!ps.gd.isGolden(p.id)));
      if(t)addAction(log,ps,'equip',it.uid,t.uid);
    }
    for(const p of ps.tempPieces()){
      if(!ps.find(p.uid)||ps.find(p.uid).area!=='temp')continue;
      const idx=ps.handSlot(p.kind);
      if(idx>=0)addAction(log,ps,'move',p.uid,{area:p.kind==='item'?'temp':'hand',idx});
      else if(is(p))addAction(log,ps,'sell',p.uid);
      else if(p.kind==='item')addAction(log,ps,'destroy',p.uid);
    }
  }

  return {
    id:'reverse-curriculum',
    pickBand(...args){book.drafts++;return base.pickBand(...args);},
    pickCard(...args){book.drafts++;return base.pickCard(...args);},
    *prepBegin(m,ps){
      m.autoPickPersonalChoice(ps,'bot');
      offset=log.length;
      const r=m.round;
      const start=state(ps);
      const line={start,trades:0,profit:0,opportunity:null,started:false,tradeFree:0};
      book.rounds.push(line);
      const boost=r>=14,limit=300;
      for(let step=0;step<70&&log.length-offset<50;step++){
        if(ps.offers.length){if(!reward(log,ps))break;continue;}
        if(opportunity(ps)){
          line.opportunity=state(ps);
          if(!book.attempted){book.attempted=true;attempt(ps,line);}
          break;
        }
        if(boost&&layer(ps,M)>=limit&&active(ps,I)&&(layer(ps,M)<328||layer(ps,I)<100)){
          const tin=ps.shop.slots.findIndex(x=>is(x)&&!x.sold&&name(ps,x)==='锡人');
          const tag=ps.shop.slots.findIndex(x=>x?.kind==='item'&&!x.sold&&name(ps,x)==='随身身份牌');
          const roomNeeded=r>=14?3:1;
          if(!ps.funds||!room(ps)&&tin>=0&&layer(ps,I)<100){
            if(sellOne(log,ps,r>=14?95:65,true))continue;
            break;
          }
          if(tin>=0&&layer(ps,I)<100){
            if(ps.funds<ps.priceOf(ps.shop.slots[tin])){
              if(sellOne(log,ps,90,true))continue;
            }else if(addAction(log,ps,'buy',tin))continue;
          }
          if(tag>=0&&(layer(ps,M)<328||layer(ps,I)<100)&&feed(log,ps,tag))continue;
          if(ps.shop.freeRefreshes||ps.funds>1){
            if(!addAction(log,ps,'refresh'))break;
            continue;
          }
          if(room(ps)<roomNeeded&&sellOne(log,ps,r>=14?95:65,true))continue;
          break;
        }
        if(r>=3&&ps.funds&&(!active(ps,M)||layer(ps,M)<13||layer(ps,M)>225)){
          const idx=ps.shop.slots.findIndex(x=>x?.kind==='item'&&!x.sold&&name(ps,x)==='随身身份牌'&&ps.priceOf(x)<=ps.funds);
          if(idx>=0&&feed(log,ps,idx))continue;
        }
        if(active(ps,I)&&layer(ps,I)>=100&&active(ps,M)&&layer(ps,M)>=328&&ps.shop.level>=5){
          if(room(ps)<3&&sellOne(log,ps,130,true))continue;
          if(ps.funds<params.startReserve+1&&sellOne(log,ps,100))continue;
          if(!ps.shop.freeRefreshes&&ps.funds>=params.startReserve+1&&addAction(log,ps,'refresh'))continue;
          break;
        }
        const level=ps.shop.level,up=ps.shop.upgradePrice;
        const fifth=params.adapt&&level===4;
        const shouldUp=fifth ? (r>=11||r>=7&&layer(ps,M)>=100) : level<=4&&r>=params.levelRounds[level-1];
        if(shouldUp&&ps.funds>=up){if(!addAction(log,ps,'levelUp'))break;continue;}
        if(ps.deployCount<ps.deployCap&&ps.hand.filter(is).length>=5&&!room(ps))layout(log,ps);
        const deals=ps.shop.slots.map((p,i)=>({i,p})).filter(x=>is(x.p)&&!x.p.sold&&ps.priceOf(x.p)<=ps.funds);
        const best=sorted(deals,x=>buyValue(ps,x.p))[0];
        if(best&&buyValue(ps,best.p)>=20){
          if(!room(ps)){
            if(!sellOne(log,ps,buyValue(ps,best.p)-5,true))break;
            continue;
          }
          if(!addAction(log,ps,'buy',best.i))break;
          continue;
        }
        if(ps.funds>=1&&ps.shop.slots.some(p=>is(p)&&!p.sold&&buyValue(ps,p)>=108)){
          if(sellOne(log,ps,57))continue;
          break;
        }
        if(ps.funds>0||ps.shop.freeRefreshes>0){
          if(!addAction(log,ps,'refresh'))break;
          continue;
        }
        break;
      }
      yield;
      while(room(ps)<1&&sellOne(log,ps,95,true)){}
      if(ps.shop.slots.some(p=>is(p)&&!p.sold&&buyValue(ps,p)>=105))addAction(log,ps,'freeze');
      layout(log,ps);
      consume(log,ps,'盟约之币');

      for(let k=0;k<10&&ps.offers.length;k++)if(!reward(log,ps))break;
      clearRack(ps);
      if(ps.bandId===band){
        const view=commandView(ps);
        const priorities=active(ps,I)&&layer(ps,I)<100&&layer(ps,M)>=255?
          ['可露希尔','淬羽赫默','维娜·维多利亚','星源','夏栎']:['淬羽赫默','维娜·维多利亚','星源','夏栎','可露希尔'];
        priorities.push('镜匠');
        if(view?.usable)for(const n of priorities){
          const p=sorted(units(ps).filter(x=>name(ps,x)===n&&view.targets.some(t=>t.uid===x.uid)&&
            (['星源','夏栎'].includes(n)||ps.find(x.uid).area==='board')),x=>+ps.gd.isGolden(x.id))[0];
          if(p){addAction(log,ps,'useCommand',view.effectId,{uid:p.uid});break;}
        }
      }
      line.end=state(ps);line.board=[...ps.board.values()].filter(is).map(x=>label(ps,x));
      line.hand=ps.hand.filter(is).map(x=>label(ps,x));
      return null;
    },
    *prepEnd(m,ps){
      book.commandDrafts+=ps.commandDrafts?.length||0;
      ps.autoPickCommands();
      m.autoPickPersonalChoice(ps,'bot');
      addAction(log,ps,'setReady',true);
      const line=book.rounds.at(-1),ops=log.slice(offset);
      line.free=freeCount();
      line.actions=ops.length;
      line.ready=ops.at(-1).ok;
      line.errors=ops.filter(x=>!x.ok).length;
      line.mira=Math.max(...ops.map(x=>x.after.mira||0),line.start.mira||0);
      line.invest=Math.max(...ops.map(x=>x.after.invest||0),line.start.invest||0);
      if(line.free>params.freeLimit)book.issues.push('free limit');
    }
  };
}



/** One deterministic solo episode. poolOnly ends after public band and pool selection. */
export async function runEpisode({seed,modeId='mode_single_10',params:raw={},poolOnly=false,detail=false}={}){
  const began=performance.now();
  if(!Number.isSafeInteger(seed)||seed<0||seed>4294967295)throw Error('Invalid seed');
  if(!/^mode_single_([5-9]|1[0-9]|20)$/.test(modeId)||data.config.modes[modeId]?.type!=='SINGLE')throw Error('Only solo N5–N20');
  const params=validated(raw);
  const book={issues:[],actions:[],rounds:[],drafts:0,commandDrafts:0};
  const strategy=policy(book,params);
  let final;
  const m=new Match({mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
    roomCode:'OFFLINE',seed,data,scheduler:new VirtualScheduler(),
    seats:[{seat:0,name:'Bot 0',playerId:'p0',isBot:true,connected:true}],
    botStrategy:'legacy',botStrategySeats:{0:strategy},botRehearsal:0,send:()=>true,broadcast(){},onEnd:s=>{final=s;},
    log:{info(){},warn(){},debug(){},error(...args){book.issues.push(args.join(' ').slice(0,200));}}});
  try{
    m.start();
    for(let i=0;i<1000&&!m.order.every(p=>p.bandId);i++)if(!m.sched.runNext())throw Error('No commander');
    const ps=m.order[0];
    const pool=new Set([...m.pool.entries.keys()].map(id=>m.gd.chess(id)?.name));
    const available=gateNames.filter(n=>pool.has(n));
    const eligible=available.length===gateNames.length&&ps.bandId===band&&
      ['investShip','miraShip','yanShip'].every(id=>m.bondPlayable(id));
    const base={seed,modeId,stage:m.stageId,band:ps.bandId,available,disabled:[...m.disabledBonds],eligible};
    if(poolOnly)return {...base,poolOnly:true,ms:Math.round(performance.now()-began)};
    if(!await runMatch(m,()=>!!final)||m.test||m.phase!=='RESULT')throw Error('Episode did not settle');
    const history=book.rounds.map(r=>({
      round:r.start.round,lp:r.start.lp,level:r.end?.level??r.start.level,mira:r.mira??0,invest:r.invest??0,
      opportunity:!!r.opportunity,started:r.started,profit:r.profit,trades:r.trades,tradeFree:r.tradeFree,
      ready:!!r.ready,actions:r.actions??0,free:r.free??0,errors:r.errors??0,
      ...(detail?{start:r.start,end:r.end,board:r.board,hand:r.hand}:{}),
    }));
    const sum=k=>history.reduce((s,r)=>s+r[k],0);
    const max=k=>Math.max(0,...history.map(r=>r[k]));
    const fault=book.actions.filter(a=>!a.ok);
    const player=final.players[0];
    const issues=[...book.issues,...fault.map(a=>a.action+' '+a.msg)];
    const ready=history.filter(r=>r.ready).length;
    if(ready!==m.round)issues.push('ready count mismatch');
    const report={...base,version,offline:true,deviceInputs:0,params,
      win:final.victory,hidden:final.hiddenCleared,rounds:m.round,passed:player.roundsPassed,lp:player.lp,
      damage:player.stats.bossDamage,ready,settled:true,
      mira:max('mira'),invest:max('invest'),opportunity:history.some(r=>r.opportunity),started:history.some(r=>r.started),
      firstOpportunity:book.rounds.find(r=>r.opportunity)?.opportunity??null,
      trades:sum('trades'),tradeFree:sum('tradeFree'),profit:sum('profit'),free:sum('free'),maxFree:max('free'),
      actions:book.actions.length+book.drafts+book.commandDrafts,drafts:book.drafts+book.commandDrafts,
      maxActions:max('actions'),errors:issues.length,issues,history,ms:Math.round(performance.now()-began)};
    if(detail)report.log=book.actions;
    return report;
  }finally{m.dispose();}
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url){
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const lines=createInterface({input:process.stdin,crlfDelay:Infinity});
  for await(const line of lines){
    if(!line.trim())continue;
    let req;
    try{
      req=JSON.parse(line);
      console.log(JSON.stringify(await runEpisode(req)));
    }catch(e){console.log(JSON.stringify({seed:req?.seed,error:e.message}));}
  }
}
