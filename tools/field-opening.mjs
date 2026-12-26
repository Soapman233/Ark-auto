// Offline counterfactuals for the N15 screenshot. No account or device connection.
import assert from 'node:assert/strict';
import { getVersionData, setData } from '../.runtime/engine/server/data.js';
import { rememberOfficialBounds } from '../.runtime/engine/shared/plugins/officialBounds.js';
import { VirtualScheduler } from '../.runtime/engine/server/match/scheduler.js';
import { runMatch } from '../.runtime/engine/tools/ai/run-match.mjs';
import { version } from '../lib/study.mjs';

const data=getVersionData(version);
setData(data);
rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {getBotStrategy}=await import('../.runtime/engine/server/match/botStrategies.js');
assert.equal(data.config.version.id,version);
const modeId='mode_single_15', stageId='act3autochess_m05', bossId='boss_13';
const mode=data.config.modes[modeId];
const factions=['TIMES','REFLECTION'];
const band='band_mess';
const shop=['chess_item_1_04_e_a','chess_char_1_12_a','chess_char_1_05_a','chess_char_1_02_a'];
const pairs=[[3,1],[3,2],[1,2]];
const layouts=[
  {name:'蓝门前交叉',positions:[[9,5,'UP'],[9,4,'RIGHT']]},
  {name:'顺风向下',positions:[[11,5,'DOWN'],[10,5,'DOWN']]},
];
// Only N and NF are variable in this template. All eligible first-half entries
// for this briefing use WALK. Collapse repeated N keys, with no probability weighting.
const waves=new Map();
const template=data.waves[mode.rounds[1].template];
assert.deepEqual(template.spawns.map(s=>s.slot),[undefined,'N','NF']);
for(const e of Object.values(data.factions.entries)){
  if(!e.firstHalf || ![...factions,'SPECIAL'].includes(e.type) || e.weight<=0 || mode.inactiveEnemyKeys.includes(e.key)) continue;
  assert.equal(e.fly,false);
  for(const {key:normal} of e.N){
    assert.equal(data.enemies[normal].stats.motion,'WALK');
    waves.set(normal,{round:1,type:e.type,key:e.key,normal,elite:e.E[0]?.key,fly:false,firstHalf:true});
  }
}
assert.ok(waves.size);

async function trial(seed,pick,pair,layout){
  const errors=[];
  const strategy={
    id:'opening',base:getBotStrategy('adaptive'),pickBand:()=>band,
    *prepBegin(m,p){
      assert.equal(p.bandId,band);
      assert.equal(p.command.currentEffectId,'aceffect_band_111');
      assert.equal(p.funds,4);
      assert.equal(p.lp,24);
      assert.equal(p.board.size,0);
      assert.equal(p.shop.level,1);
      p.shop.slots=shop.map((id,i)=>({kind:i?'chess':'item',id,frozen:false,basePrice:(i?data.chess:data.items)[id].price}));
      assert.deepEqual(p.shop.slots.map(s=>p.priceOf(s)),[1,2,2,2]);
      for(const [j,index] of pair.entries()){
        assert.ok(p.buy(index).ok);
        const unit=p.hand.find(u=>u?.id===shop[index]);
        const [row,col,dir]=layout.positions[j];
        assert.ok(p.move(unit.uid,{area:'board',row,col},dir).ok);
      }
      assert.equal(p.funds,0);
      assert.equal(p.board.size,2);
    },
    *prepEnd(m,p){assert.ok(p.setReady(true).ok);}
  };
  const game=new Match({
    roomCode:'OPEN',mode:'solo',modeId,difficulty:mode.difficulty,seed,data,scheduler:new VirtualScheduler(),
    seats:[{seat:0,playerId:'local',name:'test',isBot:true,connected:true}],
    botStrategy:strategy,botStrategySeats:{},botRehearsal:0,
    send:()=>true,broadcast:()=>{},onEnd:()=>{},
    log:{info(){},debug(){},warn(){},error(...a){errors.push(a.join(' '));}}
  });
  try{
    game.stageId=stageId;
    game.stage=game.gd.stage(stageId);
    game.bossId=bossId;
    game.factions=[...factions];
    Object.defineProperty(game.factions,'schedule',{value:{typeSlots:[pick.type],picks:[null,pick]}});
    const active=['egirShip','sargonShip','siracusaShip','victoriaShip','lethaniaShip'];
    const inactive=['yanShip','kazimierzShip','iberiaShip','kjeragShip','ursusShip'];
    game.bondChoice={groups:[active,inactive],picked:null};
    // All relevant bonds (突袭, 独行, 萨尔贡, 维多利亚) are visible. Keep the engine's ban
    // count and fill the unseen part of the list only with bonds absent from these units.
    game.disabledBonds=['preciShip','skillfulShip','visiShip','miraShip','arcaneShip','docShip']
      .slice(0,game.gd.bans(game.difficulty).addon);
    game.pickBotBondGroup=()=>game.applyBondGroup(0);
    game.start();
    let battle;
    await runMatch(game,()=>{
      if(game.phase==='COMBAT') battle??=game.fields[0]?.battle;
      return game.phase==='SETTLE'||game.round>1||game.errorCount;
    });
    assert.equal(game.errorCount+game.simErrors,0,JSON.stringify([errors,game.errors]));
    assert.equal(game.phase,'SETTLE');
    assert.equal(game.round,1);
    const p=game.order[0];
    assert.equal(battle.stageId,stageId);
    assert.equal(battle.modeId,modeId);
    assert.ok(battle.finished && !battle.result().synthetic);
    assert.equal(game.wave.pick.normal,pick.normal);
    assert.ok(game.wave.spawns.some(s=>s.enemyKey===pick.normal));
    assert.equal(game.wave.spawns.filter(s=>s.enemyKey==='enemy_1007_slime').reduce((s,e)=>s+e.count,0),2);
    assert.equal(p.stats.buys,2);
    assert.equal(p.stats.gold,4);
    assert.equal(!!p.bonds.soloShip?.active,pair.includes(3));
    const result=game.lastResults.get('local');
    assert.ok(result.killed+p.stats.leaks>0);
    return {seed,type:pick.type,enemyKey:pick.normal,enemy:data.enemies[pick.normal].name,
      team:pair.map(i=>data.chess[shop[i]].name).join('+'),layout:layout.name,
      kills:result.killed,leaks:p.stats.leaks,lp:p.lp,seconds:battle.time};
  }finally{game.dispose();}
}

const rows=[];
for(const pick of waves.values()) for(const seed of [41001,41002]){
  for(const layout of layouts) for(const pair of pairs) rows.push(await trial(seed,pick,pair,layout));
}
const summary=[];
for(const team of new Set(rows.map(r=>r.team))) for(const {name:layout} of layouts){
  const block=rows.filter(r=>r.team===team && r.layout===layout);
  summary.push({team,layout,trials:block.length,perfect:block.filter(r=>r.leaks===0).length,
    leaks:block.reduce((s,r)=>s+r.leaks,0),maxLeaks:Math.max(...block.map(r=>r.leaks)),
    meanSeconds:Number((block.reduce((s,r)=>s+r.seconds,0)/block.length).toFixed(2))});
}
if(process.argv.includes('--json')) console.log(JSON.stringify({version,modeId,stageId,bossId,factions,band,shop,layouts,summary,rows}));
else {
  console.log('离线首回合试算 · N15 战场 #05 · 昆图斯未解锁 · 4 金只买两名干员 · 默认养成和技能');
  console.log('首领假想敌·鳍，特训频次和折射，含特异填充。仅核对本回合相关盟约，未显示项按引擎禁用数量补齐。');
  console.log('按队名顺序放置，引擎 [行,列,朝向]',layouts.map(l=>[l.name,...l.positions]));
  console.log('每种随机地面敌人分别用两个战斗种子等权测试。结果只适用于所列阵容与站位，不能作为实机胜率。');
  console.table(summary);
}
