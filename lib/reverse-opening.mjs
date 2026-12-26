// Stronghold V3_1_1 offline strategy. All actions use the engine's ordinary APIs.
import * as B from '../.runtime/engine/server/match/bot.js';
import {commandView} from '../.runtime/engine/server/match/bandCommands.js';
const I='investShip',M='miraShip',D='deputShip';
const is=p=>p?.kind==='chess';
const units=ps=>[...ps.board.values(),...ps.hand].filter(is);
const name=(ps,p)=>p?.kind==='item'?ps.gd.item(p.id)?.name:is(p)?ps.gd.chess(p.id)?.name:null;
const has=(ps,p,id)=>is(p)&&ps.gd.chess(p.id).bonds.includes(id);
const active=(ps,id)=>ps.bonds[id]?.active||false;
const layer=(ps,id)=>ps.bonds[id]?.layers||0;
const room=ps=>ps.hand.filter(x=>!x).length;
const flag=(ps,id)=>active(ps,id)?layer(ps,id):null;
const sorted=(list,fn)=>list.map(v=>[v,fn(v)]).sort((a,b)=>b[1]-a[1]).map(x=>x[0]);
const label=(ps,p)=>name(ps,p)+(ps.gd.isGolden(p.id)?'*':'');
export function state(ps){
  return {round:ps.m.round,lp:ps.lp,level:ps.shop.level,funds:ps.funds,free:ps.shop.freeRefreshes,
    space:room(ps),mira:flag(ps,M),invest:flag(ps,I),vision:flag(ps,'visiShip'),helper:flag(ps,D)};
}
export function canReverse(ps){
  const s=state(ps);
  return s.mira>=328&&s.invest>=100&&s.space>=3&&s.free>0&&s.level>=5&&s.funds>=3&&
    ps.m.bondPlayable('yanShip')&&!ps.ready&&ps.alive&&!ps.offers.length&&!ps.tempBlocksReady;
}
function addAction(log,ps,action,...args){
  const before=state(ps);
  const slot=action==='buy'?ps.shop.slots[args[0]]:action==='pickReward'?ps.offers[0]?.slots[args[0]]:
    ['move','sell','equip'].includes(action)?ps.find(args[0])?.piece:null;
  const n=name(ps,slot);
  const receipt=log.traceAction?.(ps,{action,args,name:n,before});
  const resp=ps[action](...args);
  const after=state(ps);
  receipt?.(ps,resp,after);
  log.push({action,args,name:n,before,after,ok:!!resp?.ok,msg:resp?.error});
  return !!resp?.ok;
}
function count(ps,id){return new Set(units(ps).filter(p=>has(ps,p,id)).map(p=>name(ps,p))).size;}
function buyValue(ps,p){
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
function fieldValue(ps,p){
  const n=name(ps,p);
  const v=ps.gd.chess(p.id);
  const tier=ps.gd.isGolden(p.id)?5:0;
  const fixed={'云迹':90,'淬羽赫默':95,'可露希尔':100,'安洁莉娜':50,'维娜·维多利亚':81,'遥':80,'帕拉斯':87,'星源':16,'夏栎':39,'渡桥':46,'老鲤':29,'山':35,'凛御银灰':49,'锡人':22};
  return (fixed[n]??(v.tier*8+19))+tier;
}
function sellValue(ps,p){
  const n=name(ps,p),c=units(ps).filter(x=>name(ps,x)===n).length;
  if(has(ps,p,I)&&count(ps,I)<=3&&c===1)return 1000;
  if(has(ps,p,M)&&count(ps,M)<=2&&c===1)return 1000;
  if(['可露希尔','淬羽赫默','云迹','星源'].includes(n))return 125;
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
  const catalog=ps.gd,goal=[M,I].find(id=>layer(ps,id)<(id===M?328:100)&&units(ps).some(x=>has(ps,x,id)));
  if(!goal)return false;
  const candidates=units(ps).filter(x=>has(ps,x,goal)&&(x.items?.length||0)<2);
  const t=sorted(candidates,x=>ps.find(x.uid).area==='board'?10:0)[0];
  if(!t||ps.find(t.uid)?.area!=='board')return false;
  if(!addAction(log,ps,'buy',p))return false;
  const it=[...ps.temp,...ps.hand].find(x=>name(ps,x)==='随身身份牌');
  if(it)addAction(log,ps,'equip',it.uid,t.uid);
  return true;
}
const offenseNames=['怒潮凛冬','维娜·维多利亚','乌尔比安','薇薇安娜','Mon3tr','迷迭香','溯光星源','阿米娅','可露希尔','史尔特尔','耀骑士临光','锏','逻各斯','蕾缪安','夕'];
const rushSquads=[
  ['锏','耀骑士临光','玛恩纳','薇薇安娜','逻各斯','夕','遥','迷迭香'],
  ['锏','耀骑士临光','玛恩纳','薇薇安娜','远牙','焰尾','遥','迷迭香'],
  ['锏','耀骑士临光','玛恩纳','薇薇安娜','逻各斯','夕','帕拉斯','迷迭香'],
  ['锏','耀骑士临光','玛恩纳','薇薇安娜','逻各斯','夕','溯光星源','荒芜拉普兰德'],
  ['逻各斯','夕','塔露拉','薇薇安娜','迷迭香','遥','锏','耀骑士临光'],
];
function sponsor(book,ps,limit=99){
  const b=book.sponsor??={initial:state(ps),refreshes:0,trades:0,batches:[]};
  for(let i=0;i<100&&ps.funds<limit;i++){
    const done=cycle(book.actions,ps,limit-ps.funds,true);
    if(!done||(!done.trades.length&&!done.refreshes))break;
    b.batches.push(done);
    b.refreshes+=done.refreshes;
    b.trades+=done.trades.length;
  }
  b.final=state(ps);
}
function allIn(book,ps,plan){
  const log=book.actions;
  if(book.sponsor)return;
  sponsor(book,ps);
  if(ps.funds<99||ps.shop.level!==5||!addAction(log,ps,'levelUp'))return;
  const wants=rushSquads[plan%rushSquads.length];
  const done=n=>units(ps).some(p=>name(ps,p)===n&&ps.gd.isGolden(p.id));
  const score=p=>!is(p)?-1:wants.includes(name(ps,p))&&!done(name(ps,p))?
    100-wants.indexOf(name(ps,p))+units(ps).filter(x=>name(ps,x)===name(ps,p)).length*10:0;
  const unload=()=>{
    const options=units(ps).filter(x=>!x.items?.length&&!wants.includes(name(ps,x))&&(!has(ps,x,M)||sellValue(ps,x)<1000));
    if(!options.length)return false;
    const u=sorted(options,p=>(ps.find(p.uid).area==='hand'?80:0)-fieldValue(ps,p))[0];
    return addAction(log,ps,'sell',u.uid);
  };
  for(let j=0;j<320&&ps.funds>=3&&wants.some(n=>!done(n));j++){
    const stock=ps.offers.length?ps.offers[0].slots:ps.shop.slots;
    if(stock==null)break;
    if(!room(ps)){
      if(!unload()||!room(ps))layout(log,ps,'stash',plan);
      if(!room(ps))continue;
    }
    const targets=stock.map((p,i)=>({i,p})).filter(({p})=>is(p)&&!p.sold);
    const pick=sorted(targets,x=>score(x.p))[0];
    if(ps.offers.length){
      if(!pick||!addAction(log,ps,'pickReward',pick.i))break;
      if(score(pick.p)===0&&!wants.includes(name(ps,pick.p)))unload();
      continue;
    }
    if(pick&&score(pick.p)>0){
      if(ps.funds<ps.priceOf(pick.p)||!addAction(log,ps,'buy',pick.i))break;
      if(ps.deployCount<ps.deployCap)layout(log,ps,'stash',plan);
    }else if(!ps.shop.freeRefreshes||!addAction(log,ps,'refresh'))break;
  }
}
function attackValue(ps,p,plan){
  const n=name(ps,p);
  if(!is(p))return -1;
  if(plan>=50){
    const desired=rushSquads[plan%rushSquads.length];
    if(desired.includes(n))return 250-desired.indexOf(n)+(ps.gd.isGolden(p.id)?25:0);
  }
  if(plan>0&&n===offenseNames[plan-1])return 250;
  return ({'怒潮凛冬':145,'维娜·维多利亚':106,'乌尔比安':94,'薇薇安娜':97,'史尔特尔':125,'耀骑士临光':115,'烛煌':99,'遥':105,'锏':110,'夕':99,'山':95,'逻各斯':120,'蕾缪安':119,'Mon3tr':90,'阿米娅':88,'可露希尔':68,'帕拉斯':85,'淬羽赫默':60,'云迹':46}[n]??35)+Number(ps.gd.isGolden(p.id))*34;
}
function spendBoss(log,ps,plan){
  for(let step=0;step<22&&ps.funds>=3;step++){
    if(ps.offers.length){if(!reward(log,ps))break;continue;}
    const targets=ps.shop.slots.map((p,i)=>({i,p})).filter(({p})=>is(p)&&!p.sold&&ps.priceOf(p)<=ps.funds);
    const pick=sorted(targets,x=>attackValue(ps,x.p,plan))[0];
    if(pick&&attackValue(ps,pick.p,plan)>=(plan===0?101:220)){
      if(!room(ps)&&!sellOne(log,ps,99,true))break;
      if(!addAction(log,ps,'buy',pick.i))break;
    }else if(!ps.shop.freeRefreshes||!addAction(log,ps,'refresh'))break;
  }
}
function layout(log,ps,profile='original',combat=null){
  const boss=ps.m.round>=ps.gd.bossRound;
  const score=p=>{
    if(combat!==null&&boss)return attackValue(ps,p,combat);
    const v=fieldValue(ps,p);
    const stash=/^stash(\d+)([a-z]*)$/.exec(profile);
    if(stash?.[2].includes('h')&&name(ps,p)==='烛煌')return 79;
    if(stash?.[2].includes('j')&&name(ps,p)==='镜匠'&&ps.m.round>=8)return 51;
    if(stash&&ps.m.round>=+stash[1]&&!boss&&has(ps,p,M)){
      const n=name(ps,p);
      if(!['云迹','遥'].includes(n)&&(!stash[2].includes('v')||n!=='维娜·维多利亚'))return 5;
    }
    if(!boss||!['arms','rush','pressure'].includes(profile))return v;
    const n=name(ps,p),tier=ps.gd.tierOf(p.id);
    const bonus=tier>=6?75:tier===5?24:0;
    if(n==='淬羽赫默'&&ps.gd.isGolden(p.id))return v+90;
    if(n==='可露希尔'&&layer(ps,I)<100)return v+63;
    if(n==='云迹'&&!ps.gd.isGolden(p.id))return v-55;
    return v+bonus+(ps.gd.isGolden(p.id)?45:0);
  };
  let picks=sorted(units(ps),score).slice(0,ps.deployCap);
  let targets=B.planLayout(ps.m,ps,picks);
  if(boss&&(['pressure','chain'].includes(profile)||combat!==null))targets=B.leaderChainPlan(ps.m,ps,picks,targets)||targets;
  const move=(p,key)=>{
    const [row,col]=key.split(',').map(Number);
    if(profile!=='original'){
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
  if(profile.startsWith('stash'))for(const p of picks){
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
function reward(log,ps,profile=''){
  if(!ps.offers.length)return false;
  const slots=ps.offers[0].slots;
  const choices=slots.map((p,i)=>({i,p})).filter(({p})=>p&&!p.sold&&(p.price||0)<=ps.funds);
  if(process.env.REVERSE_DIAG)console.log('reward',ps.m.round,choices.map(c=>name(ps,c.p)).join(' '));
  if(!choices.length)return false;
  if(!room(ps)&&!sellOne(log,ps,98,true))return false;
  const {i}=sorted(choices,x=>/^stash\d+[a-z]*h/.test(profile)&&name(ps,x.p)==='烛煌'?94:buyValue(ps,x.p))[0];
  return addAction(log,ps,'pickReward',i);
}
export function cycle(log,ps,n=3,desktop=false){
  if(!canReverse(ps))return null;
  const initial=state(ps),trades=[];
  let refreshes=0;
  for(;trades.length<n&&refreshes<(desktop?40:600)&&canReverse(ps);){
    if(desktop&&(ps.temp.filter(x=>!x).length<3||ps.temp.some(x=>name(ps,x)==='盟约之币')))break;
    const idx=ps.shop.slots.findIndex(p=>is(p)&&!p.sold&&name(ps,p)==='诗怀雅'&&ps.priceOf(p)<=ps.funds);
    if(idx<0){
      if(ps.shop.freeRefreshes<1||!addAction(log,ps,'refresh'))break;
      refreshes++;continue;
    }
    if(units(ps).some(u=>name(ps,u)==='诗怀雅'))break;
    const before=state(ps);
    if(!addAction(log,ps,'buy',idx))break;
    const u=ps.hand.find(p=>is(p)&&name(ps,p)==='诗怀雅');
    if(!u)break;
    if(desktop){
      const coins=sorted(ps.temp.filter(x=>name(ps,x)==='盟约之币'),p=>+ps.gd.isGolden(p.id));
      if(coins.reduce((v,p)=>v+(ps.gd.isGolden(p.id)?2:1),0)!==3)break;
      if(!coins.every(p=>addAction(log,ps,'equip',p.uid,u.uid)))break;
    }else if(!consume(log,ps,'盟约之币'))break;
    if(!addAction(log,ps,'sell',u.uid))break;
    trades.push({before,after:state(ps)});
  }
  return {initial,final:state(ps),trades,refreshes};
}
export function makeOpening(book,config){
  const log=book.actions;
  const [profile,offense]=(config.profile||'original').split('-fight');
  const combat=offense===undefined?null:Number(offense);
  const match=/^stack(\d+)(?:_(\d+))?$/.exec(profile)||(/^stash/.test(profile)&&['',14,300]);
  return {id:'reverse-opening',pickBand:()=>config.band,
    pickCard(m,ps,cards,available){
      const pick=available.find(i=>['老鲤的盟誓','耶拉的盟誓'].includes(cards[i]?.name));
      return pick??B.botPickCard(m,ps,cards,available);
    },
    *prepBegin(m,ps){
      m.autoPickPersonalChoice(ps,'bot');
      if(!m.bondPlayable(I)||!m.bondPlayable(M)||!m.bondPlayable('yanShip'))throw Error('Banned');
      const r=m.round;
      const start=state(ps);
      const line={start};
      book.rounds.push(line);
      const boost=match&&r>=+match[1],limit=Number(match?.[2]??260);
      for(let step=0;step<70;step++){
        if(book.sponsor&&combat>=55&&r>m.gd.bossRound)break;
        if(process.env.REVERSE_DIAG&&r>=10&&r<=13)console.log('shop',r,ps.funds,ps.shop.slots.map(x=>x&&!x.sold?name(ps,x):'-').join(' '));
        if(ps.offers.length){if(!reward(log,ps,profile))break;continue;}
        if(canReverse(ps)&&!book.cycle){
          log.traceAction=config.traceCycle;
          try{book.cycle=cycle(log,ps,config.trades??3,profile!=='original');}
          finally{delete log.traceAction;}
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
        if(r>=3&&ps.funds&&(!active(ps,M)||layer(ps,M)<13||layer(ps,M)>225||profile==='rush'&&r>=11)){
          const idx=ps.shop.slots.findIndex(x=>x?.kind==='item'&&!x.sold&&name(ps,x)==='随身身份牌'&&ps.priceOf(x)<=ps.funds);
          if(idx>=0&&feed(log,ps,idx))continue;
        }
        if(active(ps,I)&&layer(ps,I)>=100&&active(ps,M)&&layer(ps,M)>=328&&ps.shop.level>=5){
          if(room(ps)<3&&sellOne(log,ps,130,true))continue;
          if(ps.funds<4&&sellOne(log,ps,100))continue;
          if(!ps.shop.freeRefreshes&&ps.funds>=4&&addAction(log,ps,'refresh'))continue;
          break;
        }
        const level=ps.shop.level,up=ps.shop.upgradePrice;
        const shouldUp=(level===1&&r>=2||level===2&&r>=5||level===3&&r>=7||level===4&&r>=9);
        if(shouldUp&&ps.funds>=up){if(!addAction(log,ps,'levelUp'))break;continue;}
        if(ps.deployCount<ps.deployCap&&ps.hand.filter(is).length>=5&&!room(ps))layout(log,ps,profile);
        const deals=ps.shop.slots.map((p,i)=>({i,p})).filter(x=>is(x.p)&&!x.p.sold&&ps.priceOf(x.p)<=ps.funds);
        const weighted=p=>profile.startsWith('stash')&&profile.includes('q')&&r===13&&has(ps,p,M)&&name(ps,p)!=='云迹'?120:buyValue(ps,p);
        const best=sorted(deals,x=>weighted(x.p))[0];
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
      if(book.cycle&&combat>=50)allIn(book,ps,combat);
      else if(book.cycle&&combat!==null)spendBoss(log,ps,combat);
      if(!/^stash.*f$/.test(profile))while(room(ps)<1&&sellOne(log,ps,95,true)){}
      if(ps.shop.slots.some(p=>is(p)&&!p.sold&&buyValue(ps,p)>=105))addAction(log,ps,'freeze');
      layout(log,ps,profile,combat);
      consume(log,ps,'盟约之币');
      B.equipItems(m,ps);
      for(let k=0;k<10&&ps.offers.length;k++)if(!reward(log,ps,profile))break;
      B.resolveTemp(m,ps);
      if(config.band==='band_prepfin'){
        const view=commandView(ps);
        const priorities=active(ps,I)&&layer(ps,I)<100&&layer(ps,M)>=255?
          ['可露希尔','淬羽赫默','维娜·维多利亚','星源','夏栎']:['淬羽赫默','维娜·维多利亚','星源','夏栎','可露希尔'];
        if(profile.startsWith('stash')&&profile.includes('m'))priorities.push('镜匠');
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
      ps.autoPickCommands();
      m.autoPickPersonalChoice(ps,'bot');
      if(!addAction(log,ps,'setReady',true))throw Error('Cannot ready '+JSON.stringify(log.at(-1)));
    }
  };
}
