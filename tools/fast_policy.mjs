// Local recommendation only. No ADB, key presses, persisted sessions or training.
// One UTF-8 JSON object per line. Keep stdin open to reuse the loaded network.
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import {version} from '../lib/study.mjs';
import {predictSnapshot} from './court-action.mjs';

const ensure=(value,msg)=>{if(!value)throw Error(msg);return value;};
const bounded=(x,min,max)=>Number.isSafeInteger(x)&&x>=min&&x<=max;
const obj=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
const nameOf=x=>typeof x==='string'?x:x?.name;
const normal=x=>nameOf(x)?.replace(/^★/,'');
const warnBase='未确认本局禁用盟约，暂按基础经济策略评估';
const kinds=new Set(['buy','offer','level','refresh','sell','freeze','equip','field','bench','link','end']);
let ready;
async function catalog(){
  const {getVersionData}=await import('../.runtime/engine/server/data.js');
  const data=getVersionData(version);
  ensure(data.config.version.id===version,'游戏配置版本不一致');
  const names=new Map();
  for(const [kind,book] of [['chess',data.chess],['item',data.items]]){
    for(const [id,x] of Object.entries(book)){
      if(x.isDiy||x.isHidden)continue;
      const label=(x.isGolden?'★':'')+x.name;
      names.set(label,names.has(label)?null:{...x,kind,id});
    }
  }
  const {inspectCourt}=await import('../lib/court-layout.mjs');
  return {data,names,inspectCourt};
}
function lookup(book,value,key,short=x=>x){
  if(Object.hasOwn(book,value))return value;
  const ids=Object.keys(book).filter(k=>book[k].name===value||short(book[k].name)===value);
  ensure(ids.length===1,'未知'+key+' '+String(value));
  return ids[0];
}
function profile(s,data,warnings){
  const modeId=s.modeId??'mode_single_'+s.level;
  ensure(/^mode_(single_(1[5-9]|20)|multi_(funny|normal|hard|abyss))$/.test(modeId),
    '需要规程 level 15 至 20 或具体多人 modeId');
  ensure(s.level==null||bounded(s.level,15,20)&&modeId==='mode_single_'+s.level,'规程与模式不一致');
  const mode=data.config.modes[modeId];
  ensure(mode.rounds[s.round],'无此回合');
  if(mode.type==='MULTI')warnings.push('多人模式只评估本席阵容，未还原队友、共享库存及联防');
  const mapId=s.map==null?null:'act3autochess_m'+String(s.map).padStart(2,'0');
  const stageId=s.stageId??mapId;
  ensure(mode.stages.includes(stageId)&&(!mapId||mapId===stageId),'需要正确的 map 或 stageId');
  const bossId=s.bossId??Object.keys(mode.bossWeights)[0];
  ensure(Object.hasOwn(mode.bossWeights,bossId)&&mode.bossWeights[bossId]>0,'主首领无效');
  ensure(s.round!==15||s.hiddenBossId,'隐藏回合需要 hiddenBossId');
  if(s.hiddenBossId!=null)ensure(mode.hiddenBossWeights?.[s.hiddenBossId]>0,'隐藏首领无效');
  if(!s.bossId){
    ensure(s.round!==14,'首领回合需要 bossId');
    warnings.push('未提供主首领，临时使用 '+bossId+' 估算经济动作');
  }
  if(!s.factions)warnings.push('未提供敌人类型，按持续和频次估算');
  ensure(s.factions==null||Array.isArray(s.factions)&&s.factions.length===2,'需两类敌人');
  const factions=(s.factions??['DOT','TIMES']).map(x=>
    lookup(data.factions.types,x,'敌人类型',n=>n.replace(/^特训敌人·/,'')));
  ensure(new Set(factions).size===2,'两类敌人不能相同');
  const bandId=lookup(data.bands,s.bandId??s.band??'band_bonus','战术');
  if(!s.bandId&&!s.band)warnings.push('未指定战术，暂按复奏');
  ensure(s.disabledBonds==null||Array.isArray(s.disabledBonds),'禁用盟约应为列表');
  const disabledBonds=[...new Set((s.disabledBonds??[]).map(x=>lookup(data.bonds,x,'禁用盟约')))];
  if(!s.disabledBonds)warnings.push(warnBase);
  if(bandId!=='band_bonus')warnings.push('非复奏战术仅评估基础经济动作，主动技能需单独核对');
  if(disabledBonds.includes('skillfulShip'))warnings.push('灵巧被禁用，停止追四合院');
  if(!s.disabledBonds||bandId!=='band_bonus'||disabledBonds.includes('skillfulShip'))s.route='base';
  return {modeId,stageId,bossId,factions,bandId,disabledBonds};
}

function check(s,names){
  ensure(obj(s)&&(!s.scene||['shop','offer'].includes(s.scene))&&!s.confirm&&!s.popup&&
    !s.benchWarning&&!s.historical&&!s.shopMismatch,'不是可操作的当前商店或存在待确认窗口');
  ensure(bounded(s.round,1,15)&&bounded(s.shop,1,6)&&bounded(s.hp,1,100)&&bounded(s.gold,0,999),
    '回合、商店、生命或资金无效');
  ensure(obj(s.board)&&Array.isArray(s.hand),'需要 board 和 hand');
  ensure(s.allowedKinds==null||Array.isArray(s.allowedKinds)&&s.allowedKinds.every(k=>kinds.has(k)),
    '可选动作列表有误');
  const n=Object.keys(s.board).length,cap=s.cap??(s.slots==null?8:n+s.slots);
  ensure(bounded(cap,1,16)&&n<=cap&&(s.slots==null||s.slots===cap-n),'场上人数与空位不一致');
  for(const [k,v] of Object.entries(s.board)){
    ensure(/^\d{1,2}[\/,]\d{1,2}$/.test(k)&&names.get(nameOf(v))?.kind==='chess','需核实格位或干员 '+k);
  }
  for(const v of s.hand)if(v!=null)ensure(names.get(nameOf(v)),'需核实手中干员或装备');
  const picked=s.offer??s.offers;
  ensure(Array.isArray(s.cards)||picked,'缺少可见卡片');
  if(s.cards!=null)ensure(Array.isArray(s.cards)&&s.cards.length<=12,'商店格式错误');
  const cards=s.cards??[];
  const positions=new Set();
  if(!picked&&cards.some(c=>c?.cost===0&&!c.sold)){
    ensure(cards.length===3&&cards.every(c=>c?.cost===0&&!c.sold&&names.get(nameOf(c))),
      '免费奖励列表不完整，请重新识别');
  }
  for(const c of cards){
    if(!c||c.sold)continue;
    ensure(obj(c)&&bounded(c.cost??c.price,0,999),'商店卡片缺少实测价格，请重新识别');
    if(c.x!=null){
      ensure(bounded(c.x,1,1279)&&!positions.has(c.x),'卡片横坐标越界或重复');
      positions.add(c.x);
    }
  }
}

// Apply constraints before scoring, so the returned first choice still goes
// through the engine's normal simulated apply. An alternative is only ranked.
function filterFor(s,inspectCourt){
  return (player,warnings)=>{
    const court=inspectCourt(player);
    const protect=court.full&&s.protectCourt!==false?
      new Set(['佩佩','阿米娅','Mon3tr',court.behind]):null;
    if(protect)warnings.push('已保护四合院，屏蔽核心下场、出售和重新连接');
    return (action,pieces)=>{
      if(s.allowedKinds&&!s.allowedKinds.includes(action.kind))return false;
      if(protect&&['sell','bench','link'].includes(action.kind)){
        const source=pieces.get(action.uid??action.source);
        if(source?.area==='board'&&protect.has(source.baseName))return false;
      }
      return true;
    };
  };
}

// When no trained weights are available, only rank visible units. No selling,
// moving, activating or rerolling. A full hand or uncertain offer needs review.
function fallback(s,scenario,names,warnings){
  const offers=s.offer??s.offers;
  const offered=Array.isArray(offers)?offers[0]?.slots??offers:offers?.slots;
  const implicit=offers==null&&s.cards?.length===3&&s.cards.every(c=>c?.cost===0);
  const reward=!!offered?.length||implicit;
  const rows=reward&&!implicit?offered:s.cards;
  const roster=[...Object.values(s.board),...s.hand].filter(Boolean);
  const core=['佩佩','阿米娅','Mon3tr','凛御银灰','仇白','华法琳'];
  const units=s.hand.filter(x=>names.get(nameOf(x))?.kind==='chess').length;
  const rank=[];
  const kind=reward?'offer':'buy';
  if(units<8&&Array.isArray(rows)&&(!s.allowedKinds||s.allowedKinds.includes(kind)))rows.forEach((c,i)=>{
    const name=nameOf(c),rec=names.get(name);
    const cost=c?.cost??c?.price??(reward?0:null);
    if(c?.sold||rec?.kind!=='chess'||!bounded(cost,0,s.gold)||reward&&cost!==0)return;
    const copies=roster.filter(u=>nameOf(u)===name).length;
    const merge=copies===2&&rec.upgradeNum===3;
    const useful=s.route!=='base'&&core.includes(name)&&!roster.some(u=>normal(u)===name);
    const opens=s.round<=3&&Object.keys(s.board).length+units<4;
    if(!reward&&!merge&&!useful&&!opens)return;
    const score=(merge?100:0)+(useful?30-core.indexOf(name):0)+rec.tier;
    rank.push({score,kind,name,cost,source:{kind:'chess',name,x:c.x,y:c.y,inputIndex:i},
      description:(reward?'奖励候选 ':merge?'可合成 ':'可补位 ')+name});
  });
  const [action,...alternatives]=rank.sort((a,b)=>b.score-a.score).map(({score,...a})=>a);
  return {...(action?{ok:true,action,alternatives:alternatives.slice(0,3)}:paused('无可核实的补位动作')),
    model:'fallback',engineAccepted:false,needsReview:true,
    state:scenario,court:{reason:'仅按已识别的卡片、费用和库存排序'},warnings};
}

const opening={level:16,map:11,bossId:'boss_12',factions:['DOT','TIMES'],disabledBonds:['谢拉格'],
  bandId:'band_bonus',round:1,shop:1,hp:18,gold:4,board:{},hand:[],upgrade:{cost:5},
  cards:[{name:'杰克',cost:2,x:689},{name:'慕斯',cost:2,x:851},{name:'艾丝黛尔',cost:2,x:1013}]};
const paused=error=>({ok:false,error,action:{kind:'pause',description:error},alternatives:[],needsReview:true});

async function decide(input){
  const s={...input},warnings=[];
  const {data,names,inspectCourt}=await (ready??=catalog());
  check(s,names);
  const scenario=profile(s,data,warnings);
  if(s.policy==='fallback')return fallback(s,scenario,names,warnings);
  try{
    const result=await predictSnapshot(s,{...scenario,filterFor:filterFor(s,inspectCourt)});
    delete result.mapping;
    if(warnings.length||scenario.modeId.startsWith('mode_multi_'))result.needsReview=true;
    result.warnings=[...warnings,...result.warnings];
    return result;
  }catch(error){
    // Bad OCR / invalid engine states must never become an alternative purchase.
    if(error.code!=='ENOENT'&&error.code!=='ERR_MODULE_NOT_FOUND'&&!/经济模型校验失败/.test(error.message))
      throw error;
    return fallback(s,scenario,names,[...warnings,'模型不可用 '+error.message]);
  }
}

export async function advise(input){
  const start=performance.now(),id=input?.id,frame=input?.frame;
  let result;
  try{
    ensure(obj(input),'输入须为单个 JSON 对象');
    if(input.op==='warm'){
      const a=await decide(opening);
      const ok=a.ok&&a.model==='alpha_econ';
      result={ok,op:'warm',model:a.model,warnings:ok?[]:a.warnings};
    }else{
      const remaining=input.remainingMs??Infinity,reserve=input.reserveMs??0;
      ensure((input.remainingMs==null||bounded(remaining,0,3600000))&&bounded(reserve,0,3600000),'剩余时间无效');
      ensure(remaining>reserve,'已进入预留操作时间');
      result=await decide(input);
      if(performance.now()-start>=remaining-reserve)result=paused('决策超出剩余时间，请重新核实画面');
    }
  }catch(error){result=paused(error.message);}
  return {...result,id,frame,elapsedMs:+(performance.now()-start).toFixed(2)};
}

async function main(){
  if(process.argv.includes('--help'))return console.log([
    'node tools/fast_policy.mjs 通过标准输入输出 JSONL，可先发 {"op":"warm"} 预热。',
    '每行提供 level 15…20 或 modeId（如 mode_multi_abyss）及 map、round、hp、gold、shop、board、hand、cards。',
    '可传 stageId、bossId、hiddenBossId、bandId、factions、disabledBonds、visibleBonds、upgrade.cost、slots、promotions。',
    '可用 allowedKinds 限制动作范围。默认保护已成型四合院，protectCourt=false 可放开调整。',
    'remainingMs 和 reserveMs 控制决策耗时，policy="fallback" 仅排序补位。id 与 frame 原样返回。',
    '采纳后才传回 memory，新对局清空。只提供建议，end 不代表可开战，备选动作未经试放。'
  ].join('\n'));
  const lines=createInterface({input:process.stdin,crlfDelay:Infinity});
  for await(const line of lines){
    if(!line.trim())continue;
    let response;
    try{response=await advise(JSON.parse(line.replace(/^\uFEFF/,'')));}
    catch{response=paused('JSON 解析失败');}
    console.log(JSON.stringify(response));
  }
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url)await main();
