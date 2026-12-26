import { botIntent, botUseCommand } from '../.runtime/engine/server/match/bot.js';
import { validPlan } from '../.runtime/engine/server/match/aiPlan.js';

// Use the base bot's defensive layout search, but favour one-copy-away merges in the first ten rounds.
export function preferMerges(base) {
  return function* prepBegin(game,player,options){
    player.autoPickCommands();
    botUseCommand(game,player,false);
    const {focus}=botIntent(game,player,'prep');
    const plan={bonds:focus?[{id:focus,priority:5}]:[]};
    if(game.round<=10){
      const counts=new Map();
      for(const piece of player.allChess()){
        if(game.gd.isGolden(piece.id)) continue;
        const id=game.gd.baseIdOf(piece.id);
        counts.set(id,(counts.get(id)??0)+1);
      }
      const ids=[...counts].filter(([id,n])=>n+1>=game.gd.mergeCount(id)).map(([id])=>id);
      plan.buy=ids;
      plan.keep=ids;
    }
    if(!validPlan(plan)) throw Error('合成策略计划无效');
    player._botSelf={round:game.round,plan};
    return yield* base.prepBegin(game,player,options);
  };
}
