// One AlphaArk economic decision on an isolated Match reconstructed from a saved observation.
import {readFileSync} from 'node:fs';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {createInterface} from 'node:readline';
import {alpha} from '../lib/models.mjs';
import {version} from '../lib/study.mjs';

const modeId='mode_single_15', stageId='act3autochess_m05', bossId='boss_13';
const read=path=>readFileSync(path,'utf8').replace(/^\uFEFF/,'');
const int=(n,min,max,key)=>{
  if(!Number.isSafeInteger(n)||n<min||n>max) throw Error(key+' 缺失或超出范围');
  return n;
};
const dirs={U:'UP',D:'DOWN',L:'LEFT',R:'RIGHT',UP:'UP',DOWN:'DOWN',LEFT:'LEFT',RIGHT:'RIGHT'};
const asObject=v=>typeof v==='string'?{name:v}:v;

export function readLive(dir=new URL('../.runtime/live-steps/',import.meta.url)){
  const state=JSON.parse(read(new URL('state.json',dir)));
  const lines=read(new URL('log.jsonl',dir)).split('\n');
  lines.pop(); // only newline-terminated events are committed
  let row,historical=false;
  for(const text of lines.reverse()){
    if(!text.trim()) continue;
    const entry=JSON.parse(text);
    if(entry.observation?.scene==='shop'&&entry.observation.round===state.round&&
      !entry.observation.confirm&&Number.isInteger(entry.observation.gold)){
      row=entry;
      break;
    }
    if(entry.observation?.scene==='shop'&&entry.observation.round!==state.round)
      throw Error('最新商店和阵容记录回合不一致，请提供完整快照');
    historical=true;
  }
  if(!row) throw Error('没有同回合且无确认弹窗的商店记录');
  if(JSON.stringify(state)!==JSON.stringify(JSON.parse(read(new URL('state.json',dir)))))
    throw Error('读取期间阵容记录发生变化，请重新获取');
  const o=row.observation;
  return {...state,...o,frame:row.frame,at:row.at,historical,shop:o.shop??state.shop,
    shopFromState:o.shop==null,shopMismatch:o.shop!=null&&o.shop!==state.shop};
}

let ready;
async function loadModel(){
  const {getVersionData,setData}=await import('../.runtime/engine/server/data.js');
  const {rememberOfficialBounds}=await import('../.runtime/engine/shared/plugins/officialBounds.js');
  const data=getVersionData(version);
  if(data.config?.version?.id!==version) throw Error('引擎版本不匹配');
  setData(data);
  rememberOfficialBounds(data);
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {SharedPool}=await import('../.runtime/engine/server/match/pool.js');
  const {buildNormalWave}=await import('../.runtime/engine/server/match/waves.js');
  const {beginCommandPrep}=await import('../.runtime/engine/server/match/bandCommands.js');
  // alpha() configures feature switches, checks the model files and provides seat setup.
  // Its prepBegin runs many decisions in a loop. Use its verified net and upstream
  // candidate/tokenizer/forward modules here to stop at exactly the first decision.
  const model=await alpha('alpha_econ',data,null,modeId);
  const C=await import('../.runtime/alpha/training/econ/full/cands.mjs');
  const A=await import('../.runtime/alpha/training/econ/full/attn/attn.mjs');
  const {scoreLineup}=await import('../.runtime/alpha/training/econ/score7.mjs');
  const net=A.loadAttn(model.net);
  const REPO=fileURLToPath(new URL('../.runtime/engine',import.meta.url));
  const tokenize=await A.makeTokenizer({REPO,C,V:C.vocab(data)});
  const catalog=[];
  for(const [kind,book] of [['chess',data.chess],['item',data.items]]){
    for(const [id,r] of Object.entries(book)){
      if(r.isDiy||r.isHidden) continue;
      catalog.push({id,kind,baseName:r.name,golden:!!r.isGolden,name:(r.isGolden?'★':'')+r.name,
        tier:r.tier,price:r.price});
    }
  }
  function identify(raw,kind){
    const input=asObject(raw);
    if(!input||typeof input!=='object') throw Error('无法映射空卡片');
    const label=input?.name?.trim()??'';
    const name=label.replace(/^★/,'').trim();
    const star=input?.golden??label.startsWith('★');
    const matches=catalog.filter(c=>(!kind||kind===c.kind)&&(!input.kind||input.kind===c.kind)&&
      (input.id?c.id===input.id:c.baseName===name&&c.golden===star));
    if(matches.length!==1) throw Error('无法唯一映射干员或装备 '+(label||input?.id||'空名'));
    const item=matches[0];
    if(input.id&&((label&&name!==item.baseName)||((input.golden!=null||label)&&item.golden!==star)))
      throw Error('名称、精锐标记与 ID 冲突 '+label);
    return item;
  }
  return {data,Match,VirtualScheduler,SharedPool,buildNormalWave,beginCommandPrep,
    model,C,A,scoreLineup,net,tokenize,identify};
}

function restore(spec,m,p,env,warnings){
  const {data,model,identify,SharedPool,buildNormalWave,beginCommandPrep}=env;
  const round=int(spec.round,1,15,'round'),shop=int(spec.shop,1,6,'shop');
  const hp=int(spec.hp,1,100,'hp'),gold=int(spec.gold,0,999,'gold');
  if(!spec.board||Array.isArray(spec.board)||typeof spec.board!=='object'||!Array.isArray(spec.hand))
    throw Error('需要 board 对象和 hand 数组');
  if(spec.confirm||spec.scene&&!['shop','offer'].includes(spec.scene)) throw Error('当前不是可决策的商店或奖励画面');
  if(spec.historical) warnings.push('最新记录已离开商店或存在未确认操作，此结果仅供历史复盘');
  if(spec.shopFromState) warnings.push('画面缺少商店等级，使用状态文件');
  if(spec.shopMismatch) warnings.push('画面和状态文件的商店等级不一致');
  model.setup(m,p);
  Object.assign(m,{stageId,stage:m.gd.stage(stageId),bossId,round,phase:'PREP',
    factions:['TIMES','REFLECTION'],disabledBonds:[],bondChoice:null,bannedChess:[]});
  m.pool=new SharedPool(m.gd);
  Object.assign(p,{lp:hp,funds:gold,bandId:'band_mess'});
  p.invalidateDeployMap();
  if(round>=14){
    if(round===15&&!spec.hiddenBossId) throw Error('隐藏回合需要 hiddenBossId');
    if(spec.hiddenBossId) m.hiddenBossId=spec.hiddenBossId;
    m._planBossWaves();
  }else m.wave=buildNormalWave(m.gd,m.rngWaves,m.factions,round);
  const upgrade=spec.upgrade?.cost??spec.upgradeCost??(typeof spec.upgrade==='number'?spec.upgrade:null);
  if(upgrade==null&&shop<m.gd.maxShopLevel) warnings.push('未读到升级费用，屏蔽升级动作');
  const layout=p.gd.shopSlots(shop);
  Object.assign(p.shop,{level:shop,layout,frozen:!!spec.frozen,slots:Array(layout.chess+layout.item).fill(null),
    upgradePrice:shop===m.gd.maxShopLevel?0:upgrade==null?m.gd.upgradeBase(shop):int(upgrade,0,999,'upgrade'),
    freeRefreshes:int(spec.freeRefreshes??0,0,99,'freeRefreshes')});
  const mapping={board:[],hand:[],items:[],cards:[],offers:[],omitted:[]};
  const pieces=new Map();
  const ops=Object.entries(spec.board);
  const cap=spec.cap??(spec.slots!=null?ops.length+int(spec.slots,0,16,'slots'):null);
  if(cap!=null) p.deployCapBonus=int(cap,1,16,'cap')-p.gd.deployCap;
  function piece(raw,kind){
    const rec=identify(raw,kind);
    const items=(asObject(raw).items??[]).map(it=>identify(it,'item'));
    if(items.length>2||rec.kind==='item'&&items.length) throw Error('装备数量异常 '+rec.name);
    const u=p.newPiece(rec.kind,rec.id,rec.kind==='chess'?{items:items.map(it=>p.newPiece('item',it.id))}:{});
    const ref={...rec,uid:u.uid,items};
    pieces.set(u.uid,ref);
    return {u,ref};
  }
  let missingFaces=0;
  for(const [tile,raw] of ops){
    const key=tile.replace('/',',');
    if(!/^\d+,\d+$/.test(key)||p.board.has(key)) throw Error('格位格式或重复 '+tile);
    const {u,ref}=piece(raw,'chess');
    const face=asObject(raw).dir??spec.faces?.[tile];
    if(!face) missingFaces++;
    if(!Object.hasOwn(dirs,face??'R')) throw Error('未识别朝向 '+face);
    u.dir=dirs[face??'R'];
    if(!p._legal(u,...key.split(',').map(Number))) throw Error('引擎格位不合法 '+tile+' '+ref.name);
    p.board.set(key,u);
    mapping.board.push(Object.assign(ref,{area:'board',tile,dir:u.dir}));
  }
  if(missingFaces) warnings.push(missingFaces+' 个未记录朝向的格位按向右处理');
  for(const [kind,list] of [[null,spec.hand],['item',spec.items??spec.equipment??[]]]){
    for(const [index,raw] of list.entries()){
      if(raw==null) continue;
      const {u,ref}=piece(raw,kind);
      p.stow(u);
      const loc=p.find(u.uid);
      if(!loc) throw Error('无法还原手牌 '+ref.name);
      mapping[u.kind==='item'?'items':'hand'].push(Object.assign(ref,{area:loc.area,idx:loc.idx,
        input:kind?'items':'hand',inputIndex:index}));
    }
  }
  p.recompute();
  p.layers={};
  for(const [label,n] of Object.entries({...spec.visibleBonds,...spec.bonds})){
    const key=Object.keys(data.bonds).find(k=>k===label||data.bonds[k].name===label);
    if(!key){
      if(Object.hasOwn(spec.bonds??{},label)) throw Error('未识别盟约 '+label);
      warnings.push('跳过未识别的画面盟约 '+label);
      continue;
    }
    p.layers[key]=int(n,0,9999,'盟约层数');
  }
  p.recompute();
  if(p.board.size!==ops.length||p.deployCount>p.deployCap) throw Error('还原后场上人数或部署上限不符');
  beginCommandPrep(p);
  if(spec.skillRound===round&&p.command) p.command.records[p.command.currentEffectId].used=1;
  if(!spec.bonds) warnings.push(spec.visibleBonds?'仅使用已识别的可见盟约层数，其余按 0 处理':'未录入盟约层数，按 0 处理');
  warnings.push('敌人和库存由引擎补全，未还原机变、禁用池及未记录的装备。模型使用默认练度，未评估昆图斯的定向变换');

  // The visual logger also calls the three free reward choices a "shop".
  // Explicit offer:[] forces an ordinary shop even if each price happens to be 0.
  const implicitOffer=spec.offer==null&&spec.offers==null&&spec.cards?.length===3&&
    spec.cards.every(c=>c?.cost===0&&!c.sold);
  if(implicitOffer) warnings.push('三张可见卡均为 0 金，按三选一奖励处理，请核实奖励界面和精锐合并结果');
  const unmerged=new Set(p.allChess().filter(u=>!p.gd.isGolden(u.id)&&p.gd.mergeCount(u.id)>1&&
    p.countCopies(p.gd.baseIdOf(u.id))>=p.gd.mergeCount(u.id)).map(u=>p.gd.chess(u.id).name));
  if(unmerged.size) warnings.push('普通干员已达到合并数量，请先核对并更新精锐位置与手牌 '+[...unmerged].join('、'));
  const offerInput=spec.offer??spec.offers??(implicitOffer?spec.cards:[]);
  const offers=Array.isArray(offerInput)&&offerInput[0]?.slots?offerInput:
    Array.isArray(offerInput)?(offerInput.length?[{slots:offerInput}]:[]):[offerInput];
  if(!Array.isArray(spec.cards)&&!offers.length) throw Error('需要可见商店 cards 或待选 offer');
  if(spec.scene==='offer'&&!offers.length) throw Error('当前是奖励界面，需要 offer 候选');
  for(const [inputIndex,raw] of (implicitOffer?[]:spec.cards??[]).entries()){
    if(!raw||raw.sold) continue;
    const o=asObject(raw);
    let rec;
    try{rec=identify(o);}catch(error){
      mapping.omitted.push({inputIndex,name:o.name,error:error.message});
      warnings.push('商店卡片未识别，已忽略 '+(o.name??inputIndex));
      continue;
    }
    const item=rec.kind==='item',offset=item?layout.chess:0,count=item?layout.item:layout.chess;
    let slot=o.slot;
    // 1280x720 shop positions are right-aligned. Preserve holes left after purchases.
    if(slot==null&&Number.isFinite(o.x)){
      const n=Math.round((1013-o.x)/162);
      if(Math.abs(1013-162*n-o.x)<20) slot=item?0:layout.chess-1-n;
    }
    if(slot==null) slot=p.shop.slots.slice(offset,offset+count).findIndex(s=>!s);
    const idx=offset+int(slot,0,count-1,'商店槽位 '+rec.name);
    if(p.shop.slots[idx]) throw Error('商店卡片槽位冲突 '+rec.name);
    // Price hooks can apply a discount to the raw price. The observed number is
    // the final debit, so never charge a second discount on an already reduced card.
    const s={kind:rec.kind,id:rec.id,basePrice:rec.price,sold:false,frozen:p.shop.frozen};
    const enginePrice=p.priceOf(s);
    const cost=int(o.cost??o.price??enginePrice,0,999,'价格 '+rec.name);
    if(o.cost==null&&o.price==null) warnings.push(rec.name+' 缺少实测价格，使用引擎价格');
    if(enginePrice!==cost){
      s.basePrice=cost;
      if(p.priceOf(s)!==cost){
        mapping.omitted.push({inputIndex,name:rec.name,enginePrice,cost,error:'价格冲突'});
        warnings.push(rec.name+' 引擎价格与实测不一致，已屏蔽该卡片');
        continue;
      }
      warnings.push(rec.name+' 使用画面价格 '+cost+'，原引擎价格 '+enginePrice);
    }
    p.shop.slots[idx]=s;
    mapping.cards.push({...rec,inputIndex,idx,x:o.x,y:o.y,cost,enginePrice,observedPrice:o.cost!=null||o.price!=null});
  }
  for(const [queue,o] of offers.entries()){
    if(!Array.isArray(o.slots)||!o.slots.length||o.slots.length>12) throw Error('奖励候选数量不合法');
    const slots=o.slots.map((raw,idx)=>{
      const rec=identify(raw);
      const price=int(raw.cost??raw.price??0,0,999,'奖励价格');
      mapping.offers.push({...rec,queue,idx,x:raw.x,y:raw.y,cost:price,sold:!!raw.sold});
      return {kind:rec.kind,id:rec.id,price,sold:!!raw.sold};
    });
    if(slots.every(s=>s.sold)) throw Error('没有未领取的奖励候选');
    p.offers.push({slots,source:o.source??'merge',tier:o.tier??Math.min(6,shop+1),
      label:o.label??null,picks:int(o.picks??1,1,slots.length,'奖励可选数量'),due:p._tempDueNow()});
  }
  return {mapping,pieces,upgrade,round,hp,gold,shop,implicitOffer,unmerged:[...unmerged]};
}

function predict(m,p,env,spec,restored,warnings){
  const {A,C,net,scoreLineup,tokenize}=env;
  const {mapping,pieces,upgrade}=restored;
  const open=p.offers[0]?.slots.filter(s=>!s.sold)??[];
  const wait=open.length>0&&open.every(s=>p.handSlot(s.kind)<0);
  if(wait) warnings.push('奖励目标的手牌栏已满，模型先评估经济动作');
  const phase=open.length&&!wait?'offer':'econ';
  const ctx=C.context(m,p);
  const cands=C.enumerate(m,p,ctx,phase).filter(({act:a})=>{
    if(a.kind==='sell'&&p.find(a.uid)?.piece.kind==='item') return false;
    if(a.kind==='level'&&upgrade==null) return false;
    if(a.kind==='offer'&&p.offers[0].slots[a.idx].price>p.funds) return false;
    return true;
  });
  if(!cands.length) throw Error('没有可支付或可放入手牌的候选动作');
  const counters={};
  for(const key of ['steps','buys','sells','refreshes']) counters[key]=int(spec.counters?.[key]??0,0,999,key);
  let logits=[0];
  if(cands.length>1){
    const enemies=(m.wave||m.bossGroupOf?.(p)?.wave)?.spawns?.reduce((sum,v)=>sum+(v.count||1),0)??0;
    const score=scoreLineup(p.gd,p,{round:m.round,enemies,bossId,breakdown:false});
    const tk=tokenize(m,p,ctx,counters,phase,score,cands);
    logits=Array.from(A.forward(net,tk.ti,tk.tf,tk.ptr,cands,tk.tp).logits);
    if(logits.length!==cands.length||!logits.every(Number.isFinite)) throw Error('经济模型输出异常');
  }
  const best=Math.max(...logits),total=logits.reduce((sum,v)=>sum+Math.exp(v-best),0);
  function describe(c,i){
    const a=c.act;
    const item=a.kind==='buy'?mapping.cards.find(x=>x.idx===a.idx):
      a.kind==='offer'?mapping.offers.find(x=>x.queue===0&&x.idx===a.idx):
      pieces.get(a.uid??a.item??a.source);
    const cost=a.kind==='level'?p.shop.upgradePrice:a.kind==='refresh'?p.shop.freeRefreshes?0:p.gd.refreshPrice:item?.cost;
    return {kind:a.kind,name:item?.name,cost,source:item,target:pieces.get(a.target),effectId:a.effectId,
      description:C.describe(m,p,c),weight:Math.exp(logits[i]-best)/total};
  }
  const rank=cands.map((c,i)=>({c,action:describe(c,i)})).sort((a,b)=>b.action.weight-a.action.weight);
  const {c,action}=rank[0];
  // This mutation is confined to the disposable Match. Never substitute the second candidate
  // after a failed apply, since the engine may already have modified its state.
  if(!C.apply(m,p,c)||m.errorCount) throw Error('模拟引擎拒绝首选动作 '+action.description);
  if(action.kind==='field') {
    action.exampleTile=p.find(c.act.uid)?.key;
    warnings.push('部署格仅为合法性试放，站位和方向需另行决策');
  }
  if(action.kind==='link') warnings.push('连接是模型的站位意图，不能直接转成游戏操作');
  if(action.kind==='end') warnings.push('仅表示结束经济决策，未检查是否可开始战斗');
  const intentOnly=['link','end','skipOffer'].includes(action.kind);
  const needsLayout=['field','bench','link','end'].includes(action.kind);
  const needsReview=!!(spec.historical||spec.shopMismatch||mapping.omitted.length||
    restored.implicitOffer||restored.unmerged.length||
    intentOnly||needsLayout||action.source?.observedPrice===false);
  return {phase,action,engineAccepted:!intentOnly,needsLayout,needsReview,possible:cands.length,
    alternatives:rank.slice(1,4).map(r=>r.action)};
}

export async function alphaAction(spec){
  const env=await (ready??=loadModel());
  const {data,Match,VirtualScheduler}=env;
  const warnings=[],errors=[];
  const m=new Match({roomCode:'OFFLINE',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
    seed:int(spec.seed??24001,1,2000000000,'seed'),data,scheduler:new VirtualScheduler(),
    seats:[{seat:0,playerId:'offline',name:'bot',isBot:true,connected:true}],
    send:()=>true,broadcast:()=>{},onEnd:()=>{},log:{info(){},warn(){},debug(){},error(...args){errors.push(args.join(' '));}}});
  try{
    const p=m.order[0],r=restore(spec,m,p,env,warnings);
    const {mapping,round,hp,gold,shop,upgrade}=r;
    const state={modeId,stageId,bossId,band:p.bandId,round,hp,gold,shop,upgrade,cap:p.deployCap,
      layers:p.activatedLayers(),command:p.command?.currentEffectId,skillUsed:spec.skillRound===round,
      bonds:structuredClone(p.layers),frozen:p.shop.frozen,
      implicitOffer:r.implicitOffer,unmerged:r.unmerged};
    const decision=predict(m,p,env,spec,r,warnings);
    if(errors.length) throw Error(errors[0]);
    return {ok:true,model:'alpha_econ',version,frame:spec.frame,at:spec.at,historical:!!spec.historical,
      state,...decision,mapping,warnings};
  }finally{m.dispose();}
}

async function main(){
  const {values,positionals}=parseArgs({allowPositionals:true,options:{
    live:{type:'boolean'},jsonl:{type:'boolean'},help:{type:'boolean'}
  }});
  if(values.help) return console.log('node tools/alpha-action.mjs [snapshot.json | --live | --jsonl]，默认从 stdin 读取单个 JSON');
  if(positionals.length+Number(!!values.live)+Number(!!values.jsonl)>1) throw Error('只能选一种输入方式');
  if(values.jsonl){
    const lines=createInterface({input:process.stdin,crlfDelay:Infinity});
    for await(const line of lines){
      if(!line.trim()) continue;
      try{
        const spec=JSON.parse(line.replace(/^\uFEFF/,''));
        console.log(JSON.stringify(await alphaAction(spec.live===true?readLive():spec)));
      }catch(e){console.log(JSON.stringify({ok:false,error:e.message}));}
    }
  }else{
    const spec=values.live?readLive():JSON.parse(read(positionals[0]??0));
    console.log(JSON.stringify(await alphaAction(spec)));
  }
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url)
  main().catch(e=>{console.log(JSON.stringify({ok:false,error:e.message}));process.exitCode=1;});
