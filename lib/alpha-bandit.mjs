// An episode is one complete game. Only observations available before combat
// are used for the decision. Rewards arrive after the simulator settles.
export function newPolicy(level) {
  if (![15,20].includes(level)) throw Error('仅支持规程 15、20');
  return {format:'alpha-layout-1',level,episodes:0,contexts:{}};
}

export function checkPolicy(policy,level) {
  if (policy?.format!=='alpha-layout-1' || policy.level!==level ||
      !Number.isInteger(policy.episodes) || policy.episodes<1 || policy.episodes>128 ||
      !policy.contexts || typeof policy.contexts!=='object') throw Error('策略不匹配');
  let visits=0;
  for (const [state,arms] of Object.entries(policy.contexts)) {
    if (!['open','grow','stack','late','main','hidden','critical'].includes(state)) throw Error('未知训练状态');
    for (const arm of ['net','engine']) {
      const stats=arms?.[arm];
      if (!Number.isSafeInteger(stats?.n) || stats.n<0 || !Number.isFinite(stats.mean)) throw Error('策略参数无效');
      visits+=stats.n;
    }
  }
  if (visits<policy.episodes || visits>15*policy.episodes) throw Error('策略访问次数异常');
  return policy;
}

export function context({round,hp}) {
  if (round===15) return 'hidden';
  if (round===14) return 'main';
  if (hp<=6) return 'critical';
  return round<=4 ? 'open' : round<=8 ? 'grow' : round<=12 ? 'stack' : 'late';
}

// UCB1 exploration with a deterministic tie-break in favour of AlphaArk.
// Pending counts spread exploration across rounds within a single game.
export function controller(policy,training=false) {
  const decisions=[];
  const pending=new Map();
  function choose(state) {
    const key=context(state);
    const stats=policy.contexts[key];
    const active=pending.get(key) ?? {net:0,engine:0};
    const counts=arm=>(stats?.[arm].n??0)+active[arm];
    const bonus=Math.log(1+counts('net')+counts('engine'));
    function value(arm) {
      const avg=stats?.[arm].mean ?? 0;
      if (!training) return avg;
      return counts(arm) ? avg + 1.6*Math.sqrt(bonus/counts(arm)) : Infinity;
    }
    const enough=training || (stats?.net.n>=2 && stats.engine.n>=2);
    const action=enough && value('engine')>value('net') ? 'engine' : 'net';
    active[action]++;
    pending.set(key,active);
    decisions.push({...state,key,action});
    return action;
  }
  return {decisions,choose};
}

export function learn(policy,decisions,result) {
  if (decisions.length!==result.rounds.length || !decisions.length ||
      decisions.some((d,i)=>d.round!==result.rounds[i].round)) throw Error('训练回合记录不完整');
  let future=0;
  for (let i=decisions.length-1;i>=0;i--) {
    const d=decisions[i], after=result.rounds[i];
    const lost=Math.max(0,after.before.hp-after.hp);
    const gain=after.layers-after.before.layers;
    // Normalize combat-only layer gains across phases. Do not credit purchases.
    const reward=Math.max(-2,Math.min(3,gain/(20+6*d.round))) - 0.6*lost
      + (d.round===14 && result.win ? 5 : 0)
      + (d.round===15 ? result.hiddenCleared ? 3 : -3 : 0)
      + (i===decisions.length-1 ? !result.win ? -10 : result.total>=1000 ? 2 : 0 : 0);
    future=reward+0.78*future;
    Object.assign(d,{lost,gain,reward,return:future});
    const arms=policy.contexts[d.key] ??= {net:{n:0,mean:0},engine:{n:0,mean:0}};
    const stats=arms[d.action];
    stats.n++;
    stats.mean+=(future-stats.mean)/stats.n;
  }
  policy.episodes++;
}
