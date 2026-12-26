// Dependency: Stronghold-Protocol v0.4.2, developer build, one version per worker.
import '../.runtime/engine/tools/versions/runtime.mjs';
import { Match } from '../.runtime/engine/server/match/Match.js';
import { getData } from '../.runtime/engine/server/data.js';
import { VirtualScheduler } from '../.runtime/engine/server/match/scheduler.js';
import { getBotStrategy } from '../.runtime/engine/server/match/botStrategies.js';
import { runMatch } from '../.runtime/engine/tools/ai/run-match.mjs';
import { version } from './study.mjs';
import { preferMerges } from './pairs.mjs';
import { alpha } from './models.mjs';
import { workerData } from 'node:worker_threads';

const data = getData();
if (data.config.version.id !== version) throw Error('引擎版本不匹配');
const base = getBotStrategy('adaptive');
function active(player) {
  const values = Object.entries(player.bonds).filter(([,v]) => v.active)
    .map(([id,b]) => [data.bonds[id].name, b.layers ?? 0]).sort((a,b) => b[1]-a[1]);
  return Object.fromEntries(values);
}

function snapshot(game, player, target) {
  const bonds = active(player);
  return {
    hp:Math.max(0,player.lp), shop:player.shop.level, bonds,
    layers:target === 'total' ? player.activatedLayers() : bonds[target] ?? 0,
    units:[...player.board.values()].filter(x => x.kind === 'chess')
      .map(x => (game.gd.isGolden(x.id) ? '★' : '') + (data.chess[x.id]?.name ?? x.id))
  };
}

export async function simulate({level, target}, task, update = () => {}, chooseLayout) {
  const modeId = 'mode_single_' + level;
  const errors = [];
  let result;
  let fallback = false;
  const model = task.id.startsWith('alpha_') ? await alpha(task.id,data,workerData?.placementPort,modeId) : null;
  let strategy = model?.strategy ?? {
    id:'ark-auto', base,
    ...(task.id==='pairs' ? {prepBegin:preferMerges(base)} : {}),
    pickBand(game, seat) {
      const defaultId = base.pickBand(game,seat);
      if(task.id==='pairs') return 'band_bonus';
      if (task.id === 'auto') return defaultId;
      const possible = game.gd.bandAllowed(task.id) &&
        game.gd.bandBondIds(task.id).every(b => game.bondPlayable(b));
      fallback = !possible;
      return possible ? task.id : defaultId;
    }
  };
  // For the offline learner only. Both AlphaArk adapters use the same player state.
  // prepBegin has already run the economy net and built a legal engine layout.
  const layouts = [];
  if (chooseLayout) {
    if (task.id !== 'alpha_full') throw Error('布阵策略需要完整复奏模型');
    const engine = await alpha('alpha_econ',data,workerData?.placementPort,modeId);
    strategy = {...model.strategy, prepEnd(m,ps) {
      const action = chooseLayout({round:m.round, hp:ps.lp, layers:ps.activatedLayers()});
      if (!['net','engine'].includes(action)) throw Error('未知布阵动作');
      layouts.push({round:m.round,action});
      return (action==='net' ? model : engine).strategy.prepEnd(m,ps);
    }};
  }
  const game = new Match({
    roomCode:'STUDY', mode:'solo', modeId, difficulty:data.config.modes[modeId].difficulty,
    seed:task.seed, data, scheduler:new VirtualScheduler(),
    seats:[{seat:0,playerId:'local',name:'Ark-Auto',isBot:true,connected:true}],
    botStrategy:strategy, botStrategySeats:{}, botRehearsal:model ? 0 : 3,
    send:()=>true, broadcast:()=>{}, onEnd:s=>{result=s;},
    log:{info(){},debug(){},warn(){},error(...args){errors.push(args.join(' '));}}
  });
  const rounds = [];
  const starts = new Map();
  let previous;
  try {
    model?.setup(game,game.order[0]);
    game.start();
    await runMatch(game,()=>{
      // Final Assault jumps straight into the hidden round without a SETTLE phase.
      const bossFight = game.phase === 'FINAL_ASSAULT' || game.phase === 'HIDDEN_CORE';
      const bossDone = bossFight && game.fields.length > 0 && game.fields.every(field => !field.live);
      const key = game.round + '/' + game.phase + '/' + bossDone;
      if (previous !== key) {
        previous = key;
        const player = game.order[0];
        if (game.phase === 'PREP') update(game.round);
        // Elimination clears the board. Keep an independent copy from the first combat tick.
        if ((game.phase === 'COMBAT' || bossFight) && !starts.has(game.round)) {
          starts.set(game.round, snapshot(game,player,target));
        }
        if (game.phase === 'SETTLE' || game.phase === 'RESULT' || bossDone) {
          const row = {round:game.round, before:starts.get(game.round), ...snapshot(game,player,target)};
          if (rounds.at(-1)?.round === row.round) rounds.pop();
          rounds.push(row);
          if(workerData?.options?.seven)game.arkLastRound=row;
        }
      }
      return Boolean(result);
    });
    if (!result || errors.length || game.errorCount || !rounds.length) {
      throw Error(errors[0] || '模拟未正常结算，已停止该组实验');
    }
    if(model && (result.modeId!==modeId || game.gd.mode.modeId!==modeId || process.env.ECON_MODE!==modeId)) {
      throw Error('模型、对局规则和结算的规程不一致，停止对比');
    }
    const ai=model?.stateOf(game.order[0]);
    if(ai?.errs.length) throw Error('模型运行异常，停止对比。'+ai.errs[0]);
    const player = result.players[0];
    if(model && player.bandId!=='band_bonus') throw Error('复奏未启用，停止对比');
    const placements=ai?.rounds.filter(r=>r.pick)??[];
    const modelStats=model ? {modeId:result.modeId,version:'0.3.1',placement:task.id==='alpha_full'?'0.2.0':'engine',
      decisions:ai.rounds.reduce((n,r)=>n+(r.acts||0),0),
      actionFailures:ai.rounds.reduce((n,r)=>n+(r.fails||0),0),
      placementRequests:placements.length,
      placementFallbacks:placements.filter(r=>r.pick[5]).map(r=>({round:r.r,reason:r.pick[5]}))} : null;
    if (chooseLayout) {
      const calls = layouts.filter(x=>x.action==='net');
      if (layouts.length!==rounds.length || layouts.some((x,i)=>x.round!==rounds[i].round) ||
          calls.length!==placements.length || calls.some((x,i)=>x.round!==placements[i].r)) {
        throw Error('布阵动作与实际回合不一致');
      }
      modelStats.layouts = layouts;
    } else if(task.id==='alpha_full' && !placements.length) throw Error('未收到站位模型结果');
    const last = rounds.at(-1);
    if (rounds.some((r,i)=>r.round !== i+1 || !r.before)) throw Error('回合记录不完整');
    const total = player.stats.activatedLayers;
    if (total !== Object.values(last.bonds).reduce((s,v)=>s+v,0)) throw Error('结算层数与盟约明细不一致');
    return {...task, fallback, modelStats, actual:data.bands[player.bandId]?.name ?? player.bandId,
      win:result.victory, hiddenReached:result.hiddenReached, hiddenCleared:result.hiddenCleared,
      stage:data.stages[game.stageId]?.name ?? game.stageId, boss:data.bosses[game.bossId]?.name ?? game.bossId,
      bans:game.disabledBonds.map(id => data.bonds[id]?.name ?? id), passed:result.roundsPassed,
      lossRound:result.victory ? null : last.round, total, layers:last.layers, rounds};
  } finally {
    game.dispose();
  }
}
