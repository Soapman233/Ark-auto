// One N15 / 复奏 decision. Snapshot adapter adapted from tools/alpha-action.mjs.
// Runs in its own process with no ADB, service, training or persistent-state writes.
import {readFileSync} from 'node:fs';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {createInterface} from 'node:readline';
import {alpha} from '../lib/models.mjs';
import {version} from '../lib/study.mjs';

import {tempoDecision,tempoFeatures,acceptTempo} from '../lib/bond-tempo.mjs';
import {validateRanker,rankScore} from '../lib/bond-ranker.mjs';
import {readLive} from './alpha-action.mjs';

const modeId='mode_single_15';
const configRoot=new URL('../runs/bond-training/',import.meta.url);
const liveDir=new URL('../.runtime/court-mumu-01/',import.meta.url);
const read=path=>readFileSync(path,'utf8').replace(/^\uFEFF/,'');
const int=(n,min,max,key)=>{
  if(!Number.isSafeInteger(n)||n<min||n>max) throw Error(key+' 缺失或超出范围');
  return n;
};
const dirs={U:'UP',D:'DOWN',L:'LEFT',R:'RIGHT',UP:'UP',DOWN:'DOWN',LEFT:'LEFT',RIGHT:'RIGHT'};
const asObject=v=>typeof v==='string'?{name:v}:v;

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
  const {SharedPool,bannedChessForBonds}=await import('../.runtime/engine/server/match/pool.js');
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
  const conditional=await import('../lib/silver-conditional.mjs');
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const {quartet}=await import('../lib/silver-line.mjs');
  const json=file=>JSON.parse(read(new URL(file,configRoot)));
  const tempo=validateRanker(json('tempo-01/confirm/candidate.json'),tempoFeatures);
  const rush=await import('../lib/court-rush.mjs');
  const three=validateRanker(json('court-02/selected.json'),rush.courtFeatures);
  const gate=validateRanker(json('court-03/retain/selected.json'),conditional.features);
  return {data,Match,VirtualScheduler,SharedPool,bannedChessForBonds,buildNormalWave,beginCommandPrep,
    conditional,reserveChoice,quartet,tempo,gate,rush,three,
    model,C,A,scoreLineup,net,tokenize,identify};
}

function restore(spec,m,p,env,warnings,scenario){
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
  const {stageId,bossId,factions,disabledBonds,bandId='band_bonus'}=scenario??profile(spec,data,warnings);
  const banned=env.bannedChessForBonds(m.gd,disabledBonds,m.staticInactiveBonds);
  Object.assign(m,{stageId,stage:m.gd.stage(stageId),bossId,round,phase:'PREP',
    factions,disabledBonds,bondChoice:null,bannedChess:banned});
  m.pool=new SharedPool(m.gd,{banned});
  p.initDiyStock(new Set([...disabledBonds,...m.staticInactiveBonds]));
  Object.assign(p,{lp:hp,funds:gold,bandId});
  p.round['command:promote']=int(spec.promotions??0,0,20,'promotions');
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
    const unit=asObject(raw);
    const items=unit.items??spec.equipment?.[tile]??spec.equipment?.[unit.name?.replace(/^★/,'')];
    const {u,ref}=piece({...unit,items},'chess');
    const face=asObject(raw).dir??spec.faces?.[tile];
    if(!face) missingFaces++;
    if(!Object.hasOwn(dirs,face??'R')) throw Error('未识别朝向 '+face);
    u.dir=dirs[face??'R'];
    if(!p._legal(u,...key.split(',').map(Number))) throw Error('引擎格位不合法 '+tile+' '+ref.name);
    p.board.set(key,u);
    mapping.board.push(Object.assign(ref,{area:'board',tile,dir:u.dir}));
  }
  if(missingFaces) warnings.push(missingFaces+' 个未记录朝向的格位按向右处理');
  for(const [kind,list] of [[null,spec.hand],['item',spec.items??(Array.isArray(spec.equipment)?spec.equipment:[])]]){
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
  if(bandId==='band_bonus'&&spec.promotions==null&&round>1) warnings.push('未提供本回合已晋升次数，暂按复奏首次晋升奖励仍可用处理');
  if(!spec.bonds) warnings.push(spec.visibleBonds?'仅使用已识别的可见盟约层数，其余按 0 处理':'未录入盟约层数，按 0 处理');
  warnings.push('敌人和库存由引擎补全，练度使用训练默认值，未还原机变、自编干员和未记录的装备');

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

function predict(m,p,env,spec,restored,warnings,allow){
  const {A,C,net,scoreLineup,tokenize}=env;
  const {mapping,pieces,upgrade}=restored;
  const open=p.offers[0]?.slots.filter(s=>!s.sold)??[];
  const wait=open.length>0&&open.every(s=>p.handSlot(s.kind)<0);
  if(wait) warnings.push('奖励目标的手牌栏已满，模型先评估经济动作');
  const phase=open.length&&!wait?'offer':'econ';
  const ctx=C.context(m,p);
  const cands=C.enumerate(m,p,ctx,phase).filter(({act:a})=>{
    if(allow&&!allow(a,pieces))return false;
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
    const score=scoreLineup(p.gd,p,{round:m.round,enemies,bossId:m.bossId,breakdown:false});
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
  const base=logits.indexOf(best);
  const decision=pickCourt(spec,m,p,env,cands,logits,base,warnings);
  const c=cands[decision.idx],action=describe(c,decision.idx);
  const slot=c.act.kind==='buy'?p.shop.slots[c.act.idx]:c.act.kind==='offer'?p.offers[0].slots[c.act.idx]:null;
  const merge=slot?.kind==='chess'&&p.completesChessMerge(slot.id);
  const beforeOffers=p.offers.length,firstOffer=p.offers[0];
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
  const needsReview=!!(action.kind==='sell'||decision.estimated||spec.historical||spec.shopMismatch||mapping.omitted.length||
    restored.implicitOffer||restored.unmerged.length||
    intentOnly||needsLayout||action.source?.observedPrice===false);
  return {phase,action,engineAccepted:!intentOnly,needsLayout,needsReview,possible:cands.length,
    baseAction:rank[0].action,redirected:decision.idx!==base,court:decision.court,memory:decision.memory,
    promotion:merge?{unit:slot.id,first:!(spec.promotions>0),generatedOffers:p.offers.length-beforeOffers+
      Number(c.act.kind==='offer'&&!p.offers.includes(firstOffer))}:null,
    alternatives:rank.filter(r=>r.c!==c).slice(0,3).map(r=>r.action)};
}

export function courtAction(spec){
  return predictSnapshot(spec);
}

// Reuse the same checked weights and tokenizer across snapshots. The optional
// scenario comes from fast_policy after validation against the local game data.
// It selects actual match rules, independently of the adapter's training mode.
export async function predictSnapshot(spec,scenario){
  const env=await (ready??=loadModel());
  const {data,Match,VirtualScheduler}=env;
  const warnings=[],errors=[],rules=scenario?.modeId??modeId;
  const mode=data.config.modes[rules];
  const m=new Match({roomCode:'OFFLINE',mode:mode.type==='MULTI'?'coop':'solo',modeId:rules,difficulty:mode.difficulty,
    seed:int(spec.seed??24001,1,2000000000,'seed'),data,scheduler:new VirtualScheduler(),
    seats:[{seat:0,playerId:'offline',name:'bot',isBot:true,connected:true}],
    send:()=>true,broadcast:()=>{},onEnd:()=>{},log:{info(){},warn(){},debug(){},error(...args){errors.push(args.join(' '));}}});
  try{
    const p=m.order[0],r=restore(spec,m,p,env,warnings,scenario);
    const {mapping,round,hp,gold,shop,upgrade}=r;
    const state={modeId:rules,stageId:m.stageId,bossId:m.bossId,factions:[...m.factions],disabledBonds:m.disabledBonds,band:p.bandId,round,hp,gold,shop,upgrade,cap:p.deployCap,
      layers:p.activatedLayers(),command:p.command?.currentEffectId,promotions:p.round['command:promote'],
      bonds:structuredClone(p.layers),frozen:p.shop.frozen,
      implicitOffer:r.implicitOffer,unmerged:r.unmerged};
    const decision=predict(m,p,env,spec,r,warnings,scenario?.filterFor?.(p,warnings));
    if(errors.length) throw Error(errors[0]);
    return {ok:true,model:'alpha_econ',version,frame:spec.frame,at:spec.at,historical:!!spec.historical,
      state,...decision,mapping,warnings};
  }finally{m.dispose();}
}


const coreDisabled=['阿戈尔','卡西米尔','叙拉古','伊比利亚','谢拉格'];
const inferredAddons=['精准','迅捷','助力','聚合','奥术'];
function profile(spec,data,warnings){
  const mode=data.config.modes[modeId];
  if((spec.modeId&&spec.modeId!==modeId)||(spec.level!=null&&spec.level!==15)||
      (spec.bandId&&spec.bandId!=='band_bonus')) throw Error('此工具仅适用于单人规程 15 复奏');
  const stageId=spec.stageId??'act3autochess_m11',bossId=spec.bossId??'boss_12';
  const factions=spec.factions??['DOT','TIMES'];
  if(!mode.stages.includes(stageId)||!mode.bossWeights[bossId]||!Array.isArray(factions)||factions.length!==2||
    new Set(factions).size!==2||factions.some(k=>!Object.hasOwn(data.factions.types,k))) throw Error('地图、首领或敌人组合无效');
  const knownVisible=new Set([...Object.keys(spec.visibleBonds??{}),...Object.keys(spec.bonds??{})]
    .map(n=>data.bonds[n]?.name??n));
  const bans=spec.disabledBonds??[...coreDisabled,...inferredAddons.filter(n=>!knownVisible.has(n))];
  if(!Array.isArray(bans)) throw Error('disabledBonds 必须为列表');
  const disabledBonds=bans.map(n=>{
    const key=Object.keys(data.bonds).find(k=>k===n||data.bonds[k].name===n);
    if(!key) throw Error('未知禁用盟约 '+n);
    return key;
  });
  if(!spec.disabledBonds) warnings.push('沿用 court-mumu-01 确认页，附加盟约禁用项按可见列表推断，可能有偏差');
  warnings.push('运营与银灰转阵权重来自规程 20，在实机规程 15 上属于迁移试用');
  return {stageId,bossId,factions,disabledBonds};
}

function pickCourt(spec,m,p,env,cands,logits,base,warnings){
  const {conditional,rush,quartet,reserveChoice,gate,three,tempo}=env;
  const available=new Set([...m.pool.entries.keys()].map(id=>p.gd.chess(id).name));
  const own=new Set(p.allChess().map(u=>p.gd.chess(u.id).name));
  const eligible=quartet.filter(n=>available.has(n)),missing=quartet.filter(n=>!available.has(n));
  const held=quartet.filter(n=>own.has(n));
  const model=missing.length===0?'silver':quartet.slice(0,3).every(n=>available.has(n))?'trio':'base';
  const route=spec.route??(model==='trio'?'substitute':'auto');
  if(!['auto','force','base','substitute'].includes(route)) throw Error('route 应为 auto、force、base 或 substitute');
  if(route==='substitute'&&model!=='trio')throw Error('替补路线仅适用三人可入池且银灰不可入池的对局');
  if(missing.length) warnings.push('当前普通池缺少 '+missing.join('、')+'。'+(model==='trio'?'只评估三人四合院。':'仅评估基础策略。'));
  const r=m.round,prev=spec.memory??{};
  if(prev.round>r||prev.route&&prev.route!==route||prev.model&&prev.model!==model) throw Error('上一动作的 memory 与本局不匹配');
  const memory={model,route,round:r,tempoSeen:!!prev.tempoSeen,start:prev.start??null,
    mode:prev.round===r?prev.mode:null,buys:prev.round===r?(prev.buys??[]):[]};
  let idx=base,reason='经济模型',tempoScore=null;
  const estimated=(!spec.memory&&r>7)||spec.historical||!spec.disabledBonds;
  if(!spec.memory&&r>7) warnings.push('缺少早先的转阵决定，按当前可见动作判断');
  if(cands.length>1&&route!=='base'&&!memory.tempoSeen&&r<=8){
    const check=tempoDecision(r,p,cands,logits,base);
    if(check){
      memory.tempoSeen=true;
      tempoScore=rankScore(tempo,check.x);
      if(acceptTempo(check,tempoScore,tempo.selection.threshold,true)){
        idx=check.alternative;
        reason='四本前先晋升，争取复奏额外奖励';
      }
    }
  }
  if(r===15&&route!=='base') idx=reserveChoice(p,cands,logits,idx,50,[]);
  if(cands.length>1&&model!=='base'&&route!=='base'&&idx===base){
    if(!memory.start){
      const opened=model==='silver'?conditional.opportunity(r,p,cands):rush.courtStart(r,p,cands);
      if(opened){
        const classifier=model==='silver'?gate:three;
        const score=rankScore(classifier,opened.x),threshold=classifier.selection.threshold;
        memory.start={round:r,score,threshold,modelWouldSwitch:score>threshold,
          active:route==='force'||route==='substitute'||score>threshold};
      }
    }
    if(memory.start?.active){
      const rec={buys:[...memory.buys],picks:[],kept:0,mode:memory.mode};
      if(model==='silver'){
        idx=conditional.pickStep(r,p,cands,logits,base,rec);
        memory.mode=rec.mode;
      }else if(r<=13){
        idx=rush.courtPick(p,cands,logits,base,rec,r);
        memory.mode='trio';
      }
      memory.buys=rec.buys;
      if(idx!==base) reason=rec.kept?'保留组件':rec.level?'四合院优先升五本':'优先补齐四合院';
    }
  }

  const substitutes=['仇白','华法琳'].filter(n=>available.has(n));
  if(route==='substitute'){
    warnings.push('替补优先级为本局额外规则，尚未经独立对照验证');
    const core=quartet.slice(0,3),desired=[...core,...substitutes];
    const find=(n,kind)=>cands.findIndex(({act})=>{
      if(act.kind!==kind)return false;
      const slot=kind==='offer'?p.offers[0]?.slots[act.idx]:p.shop.slots[act.idx];
      return slot?.kind==='chess'&&p.gd.chess(slot.id).name===n;
    });
    const reward=desired.find(n=>!own.has(n)&&find(n,'offer')>=0);
    const firstRear=own.has('仇白')||own.has('华法琳');
    const want=desired.find(n=>!own.has(n)&&find(n,'buy')>=0);
    const level=cands.findIndex(c=>c.act.kind==='level');
    if(reward){
      idx=find(reward,'offer'); reason='复奏奖励优先补四合院或灵巧替补';
    }else if(p.shop.level===4&&r>=7&&r<=11&&level>=0&&p.lp>=10&&!p.offers.length){
      idx=level; reason='先开五级商店，解锁佩佩、阿米娅和 Mon3tr';
    }else if(want&&!p.offers.length&&r<=13&&(p.lp>=9||core.includes(want))&&
      (!firstRear||core.includes(want)||own.has('佩佩')||p.funds>=6)){
      idx=find(want,'buy'); reason=core.includes(want)?'补齐四合院三名核心':'保留仇白或华法琳作为佩佩身后的灵巧干员';
    }else if(!p.offers.length&&r<=13){
      const merge=desired.find(n=>{
        const i=find(n,'buy');
        return i>=0&&p.completesChessMerge(p.shop.slots[cands[i].act.idx].id);
      });
      if(merge&&cands[idx].act.kind!=='level'){
        idx=find(merge,'buy'); reason='合并四合院成员，争取复奏奖励';
      }
    }
    const reserved=({act})=>{
      if(act.kind!=='sell')return false;
      const piece=p.find(act.uid)?.piece;
      if(!piece||piece.kind!=='chess')return false;
      const n=p.gd.chess(piece.id).name;
      return desired.includes(n)&&(p.gd.isGolden(piece.id)||p.allChess().filter(t=>p.gd.chess(t.id).name===n).length===1);
    };
    if(reserved(cands[idx])){
      const alt=cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]).find(i=>!reserved(cands[i]));
      if(alt!=null){idx=alt;reason='保留最后一张核心、精锐或灵巧替补';}
    }
  }
  const rear=model==='silver'?['凛御银灰',...substitutes]:substitutes;
  if(r===15&&idx!==base&&reason==='经济模型')reason='留牌或末轮阵容';
  return {idx,estimated,memory,court:{model,eligible,missing,held,tempoScore,reason,
    rearCandidates:rear,rearHeld:rear.filter(n=>own.has(n)),
    route,active:memory.start?.active===true,stage:memory.mode??'base',trigger:memory.start}};
}

function snapshot(){
  try{return readLive(liveDir);}
  catch(e){
    if(e.code!=='ENOENT')throw e;
    const rows=read(new URL('log.jsonl',liveDir)).split('\n').slice(0,-1).filter(Boolean);
    const last=JSON.parse(rows.at(-1));
    const o=last.observation;
    if(o?.scene!=='shop'||o.round!==1||o.slots!==8||o.gold!==4||o.hp!==18||o.cards.length!==4)
      throw Error('当前没有阵容文件，仅初始空场可从记录推断，请提供快照');
    return {...o,board:{},hand:[],frame:last.frame,at:last.at,promotions:0};
  }
}
async function main(){
  const {values:v,positionals}=parseArgs({allowPositionals:true,options:{
    live:{type:'boolean'},jsonl:{type:'boolean'},help:{type:'boolean'},brief:{type:'boolean'},
    route:{type:'string'},stage:{type:'string'},boss:{type:'string'}
  }});
  if(v.help) return console.log([
    'node tools/court-action.mjs [snapshot.json | --live | --jsonl] [--route auto|force|base|substitute] [--stage 11] [--boss 12] [--brief]',
    '--live 只读取 .runtime/court-mumu-01 的商店和阵容，historical=true 仅供复盘。',
    '默认从标准输入读 JSON。必填 round、hp、gold、shop、board、hand、cards 或 offer。',
    '可填 faces、items、upgrade.cost、visibleBonds、promotions（本回合已晋升次数）和 disabledBonds。',
    '默认规程 15 复奏，战场 #11，假想敌·茧，持续和频次。训练权重来自规程 20。',
    '本局默认 substitute，优先仇白或华法琳补位。auto 使用模型阈值，force 强制尝试转阵，base 只看经济模型。',
    '--jsonl 每行一个输入，重复查询可传回上次已经采纳的 memory 以保留转阵判断。',
    'action 是本步建议，baseAction 是经济模型原选项，weight 只代表模型相对权重，不代表胜率。'
  ].join('\n'));
  if(positionals.length+Number(!!v.live)+Number(!!v.jsonl)>1) throw Error('只能选一种输入方式');
  async function run(input){
    const spec={...(input.live?snapshot():{}),...input};
    if(v.route)spec.route=v.route;
    if(v.stage)spec.stageId='act3autochess_m'+v.stage.padStart(2,'0');
    if(v.boss)spec.bossId='boss_'+v.boss;
    const out=await courtAction(spec);
    if(v.brief){delete out.mapping;delete out.alternatives;}
    console.log(JSON.stringify(out));
  }
  if(v.jsonl){
    const lines=createInterface({input:process.stdin,crlfDelay:Infinity});
    for await(const line of lines){
      if(!line.trim()) continue;
      try{await run(JSON.parse(line.replace(/^\uFEFF/,'')));}
      catch(e){console.log(JSON.stringify({ok:false,error:e.message}));}
    }
  }else await run(v.live?{live:true}:JSON.parse(read(positionals[0]??0)));
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url)
  main().catch(e=>{console.log(JSON.stringify({ok:false,error:e.message}));process.exitCode=1;});
