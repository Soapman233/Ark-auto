// Offline N15 / #05 / boss 13. Read a snapshot, never open a device connection.
import {readFileSync} from 'node:fs';
import {parseArgs} from 'node:util';
import {compareBoards} from './boss-layout.mjs';

const {values:args,positionals:[file]}=parseArgs({allowPositionals:true,options:{
  live:{type:'boolean'},json:{type:'boolean'},engine:{type:'boolean'},help:{type:'boolean'},
  candidates:{type:'string'},replace:{type:'string'},trials:{type:'string'},depth:{type:'string'},layers:{type:'string'}
}});
if(args.help){
  console.log(`node tools/team-pick.mjs --live [--candidates 异客,斯卡蒂] [--replace 镜匠,陨星] [--depth 2] [--trials 2] [--json]
node tools/team-pick.mjs snapshot.json
省略文件时从标准输入读 JSON，需提供 hp、units（或 board）、candidates，可选 bonds、shop、replace、depth、trials、seed、cap。
--live 只读本机已保存的 state.json 和最近一帧同回合的商店记录，采用已核对的 skills 及截图的 visibleBonds。--engine 仅用引擎站位。
用 --layers 萨尔贡=40,灵巧=25,奥术=45 覆盖指定层数。其余盟约沿用快照或输入文件的 bonds，未提供的按 0 计算。
默认逐人替换、每候选 1 次预演。depth 为 2 时同时比较双人替换。只试算首领战，手动替换后仍需按道中生存和可购情况复核。`);
  process.exit(0);
}
const read=path=>readFileSync(path,'utf8').replace(/^\uFEFF/,'');
const load=path=>JSON.parse(read(path));
const db=load(new URL('../.runtime/engine/data/versions/act3autochess-v3_1_1/chess.json',import.meta.url));
const preset=new Map(Object.values(db).filter(r=>!r.isGolden&&!r.isDiy&&!r.isHidden).map(r=>[r.name,r]));
const name=unit=>typeof unit==='string' ? unit : (unit.golden?'★':'')+unit.name;
const unstar=unit=>name(unit).replace(/^★/,'');
const labels=x=>x.split(/[,，]/).map(y=>y.trim()).filter(Boolean);
function localSnapshot(){
  const dir=new URL('../.runtime/live-steps/',import.meta.url);
  const state=load(new URL('state.json',dir));
  const recent=read(new URL('log.jsonl',dir)).trim().split('\n').reverse().map(line=>JSON.parse(line));
  if(recent.find(row=>row.observation?.round)?.observation.round!==state.round)throw Error('已记录的新回合和阵容不同步，请等阵容更新后再试');
  const matching=recent.find(row=>row.observation?.scene==='shop'&&row.observation.round===state.round);
  if(!matching) throw Error('当前回合没有已保存的商店截图记录');
  const obs=matching.observation;
  return {...state,frame:matching.frame,hp:obs.hp,gold:obs.gold,
    bonds:{...state.bonds,...obs.visibleBonds},
    candidates:[...(state.hand??[]).map(v=>typeof v==='string'?{name:v,cost:0}:{...v,cost:0}),...obs.cards]};
}
const spec=args.live?localSnapshot():load(file??0);
if(args.layers)spec.bonds={...spec.bonds,...Object.fromEntries(labels(args.layers).map(pair=>{
  const match=/^([\p{Script=Han}]+)=(\d+)$/u.exec(pair);
  if (!match) throw Error('请按“萨尔贡=40,灵巧=25”的格式录入');
  return [match[1],Number(match[2])];
}))};
const start=spec.units??Object.values(spec.board??{});
if(!start.length || !Number.isInteger(spec.hp))throw Error('需要当前场上干员和实际 hp');
const sources=args.candidates?labels(args.candidates):spec.candidates;
const replace=args.replace?labels(args.replace):spec.replace;
const depth=Number(args.depth??spec.depth??1);
if(![1,2].includes(depth))throw Error('depth 仅支持 1 或 2');
if(!Array.isArray(sources)) throw Error('请提供候选干员 candidates');
const excluding=[], pool=[];
for(const u of sources){
  if(!preset.has(unstar(u))){excluding.push(name(u)+' 不是可识别的预设干员');continue;}
  if(pool.some(v=>name(v)===name(u))) continue;
  if (spec.gold!=null && u.cost>spec.gold){excluding.push(name(u)+' 金币不足');continue;}
  const normal=[...start,...(spec.hand??[])].filter(v=>name(v)===name(u)).length;
  if(!name(u).startsWith('★') && u.cost!==0 && normal+1>=preset.get(unstar(u)).upgradeNum){
    excluding.push(name(u)+' 将自动晋升，请单独输入晋升后的新阵容');continue;
  }
  pool.push(u);
}
if(pool.length>24) throw Error('候选过多，请拆成最多 24 人一组');
const cap=spec.cap??8;
const choices=new Map();
function enumerate(units,from,used,ins,outs){
  const signature=units.map(v=>JSON.stringify([name(v),v.items,v.skill,v.module,v.potential,v.cultivate])).sort().join('|');
  if(!choices.has(signature))choices.set(signature,{units,ins,outs});
  if(ins.length>=depth || choices.size>128)return;
  for(let j=from;j<pool.length;j++){
    const u=pool[j];
    const cost=ins.reduce((s,v)=>s+(v.cost??0),0)+(u.cost??0);
    if(spec.gold!=null && cost>spec.gold) continue;
    if(units.length<cap) {
      enumerate([...units,u],j+1,used,[...ins,u],outs);
      continue;
    }
    for(let i=0;i<start.length;i++){
      const old=units[i];
      if(used.includes(i)||name(old)===name(u)||replace && !replace.includes(name(old))) continue;
      enumerate(units.with(i,u),j+1,[...used,i],[...ins,u],[...outs,old]);
    }
  }
}
enumerate(start,0,[],[],[]);
if(choices.size>128)throw Error('组合超过 128 组，请用 --replace 指定可换下的人或缩小候选范围');
const rosters=[...choices.values()];
const trials=Number(args.trials??spec.trials??1);
function withSkill(unit){
  const skill=unit.skill??spec.skills?.[unstar(unit)];
  if(skill==null)return unit;
  return typeof unit==='string'?{name:unit,skill}:{...unit,skill};
}
const scenarios=rosters.map(({units})=>({
  hp:spec.hp,shop:spec.shop,seed:spec.seed,cap:spec.cap,units:units.map(withSkill),bonds:spec.bonds??{},
  potential:spec.potential,cultivate:spec.cultivate,model:!args.engine,onlyNet:true,layouts:1,trials
}));
const sim=await compareBoards(scenarios);
const scores=sim.map((r,i)=>{
  const {ins,outs}=rosters[i],{wins,remaining,hp,time}=r.results[0];
  return {add:ins.map(name),remove:outs.map(name),active:r.active,inactive:r.inactive,wins,trials,
    damage:r.tests[0].bossHp-remaining,hp,time,units:rosters[i].units.map(name),board:r.board,tests:r.tests};
});
const baseline=scores[0];
scores.sort((a,b)=>b.wins-a.wins||b.damage-a.damage||b.hp-a.hp||a.time-b.time||a.add.length-b.add.length);
const note='仅用当前阵容预演规程 15 第 14 回合的鳍，首领生命 154 万。未提供的层数按 0 处理。未计未来购物、实际机变、手牌及未录入的装备。替换仅比较人选，仍需重排站位。小样本仅作选人比较。';
const result={frame:spec.frame,round:spec.round,hp:spec.hp,gold:spec.gold,bonds:spec.bonds??{},model:args.engine?'engine':'alpha',note,
  skipped:excluding,baseline,recommendation:scores[0],scores};
if(args.json)console.log(JSON.stringify(result));
else {
  console.log(note);
  if(spec.frame)console.log('商店记录',spec.frame,'回合',spec.round,'生命',spec.hp);
  console.log('模拟层数',Object.entries(result.bonds).map(([k,v])=>k+' '+v).join('、')||'全零');
  if(excluding.length)console.log('跳过',excluding.join('，'));
  console.log('原阵容平均首领伤害',baseline.damage,'胜场',baseline.wins+'/'+trials,'候选组合',scores.length-1);
  console.table(scores.slice(0,10).map(r=>({换上:r.add.join('、')||'当前阵容',换下:r.remove.join('、'),
    生效盟约:Object.keys(r.active).join('、'),胜场:r.wins+'/'+trials,平均首领伤害:r.damage,剩余生命:r.hp})));
}
