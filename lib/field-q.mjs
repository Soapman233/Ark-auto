// Q table for decisions between preparations, not a model of individual tap coordinates.
export const gamma=.97;
export const openings=['estelle-jack:down','estelle-mousse:down','jack-mousse:down',
  'estelle-jack:corner','estelle-mousse:corner','jack-mousse:corner'];
const slots={estelle:2,jack:0,mousse:1};
export function openingPlan(action){
  if(!openings.includes(action)) throw Error('未知开局动作');
  const [pair,layout]=action.split(':');
  const tiles=layout==='down'?[[11,5,'DOWN'],[10,5,'DOWN']]:[[9,5,'UP'],[9,4,'RIGHT']];
  return pair.split('-').map((unit,i)=>({slot:slots[unit],unit,tile:tiles[i]}));
}
export function greedy(q,key,actions){
  if(!actions.length) throw Error('缺少合法候选动作');
  const value=a=>q[key]?.[a]?.value??0;
  return actions.reduce((best,a)=>value(a)>value(best)?a:best);
}
// A round index keeps the primary and hidden boss values separate. Mask all
// actions requiring funds or units that are absent from the observed state.
export function stateKey({round,hp,shop}){
  return round===1?'opening':['r'+round,hp<10?'low':'ok',shop<4?'small':'large'].join('/');
}
export function supported(q,key,actions){
  const base=actions[0], table=q[key];
  if(!(table?.[base]?.visits>=3)) return base;
  const candidates=actions.filter(a=>table[a]?.visits>=3);
  const best=greedy(q,key,candidates);
  return table[best].value>=table[base].value+.5?best:base;
}
export function promote(before,after){
  return before.games===after.games && before.games>0 && after.wins>0 &&
    after.wins>=before.wins && after.hidden>=before.hidden && after.hits>=before.hits &&
    (after.wins>before.wins || after.hits>before.hits || after.median>before.median);
}
// Read-only policy API. Slot values in openingPlan use the engine ordering,
// so use operator names rather than indices for any external matching.
export function fieldAdvice(report,state,{candidate=false}={}){
  if(report?.format!=='field-q-v2'||report.status!=='done'||report.source!=='N15-001'
    ||report.modeId!=='mode_single_15'||report.stage!=='act3autochess_m05'||report.band!=='band_mess'
    ||report.boss!=='boss_13'||!['before','after'].includes(report.selected)) throw Error('需要已结算的 N15-001 第二版训练记录');
  const {round,hp,shop,canUpgrade,canBuyDuplicate,canTransform}=state;
  if(!Number.isInteger(round)||round<1||round>15||!Number.isInteger(hp)||hp<1||!Number.isInteger(shop)||shop<1||shop>6)
    throw Error('需要当前回合、生命、商店等级');
  if(round===1&&(hp!==24||shop!==1)) throw Error('初始生命或商店与 N15-001 不符');
  const key=stateKey(state);
  const actions=round===1?openings:['auto'];
  if(round>1){
    if(canUpgrade===true&&shop<4) actions.push('upgrade');
    if(canBuyDuplicate===true) actions.push('duplicate');
    if(round>=4&&canTransform===true) actions.push('transform');
    if(report.base==='rules') actions.push('rehearse');
  }
  const useQ=candidate||report.selected==='after';
  const action=useQ?supported(report.q,key,actions):actions[0];
  const meanings={
    auto:'按基础策略处理本回合。',upgrade:'先升级商店一次，再交给基础策略。',
    duplicate:'优先买一张已持有的同名干员，优先已有张数多的，同分取商店中靠前的。',
    transform:'昆图斯只先变换一名手中非精锐且低于六阶的合法备选干员。',
    rehearse:'让规则策略试算最多三种站位。'
  };
  const names={estelle:'艾丝黛尔',jack:'杰克',mousse:'慕斯'};
  const plan=round===1?openingPlan(action).map(({unit,tile})=>({name:names[unit],tile})):undefined;
  return {source:report.source,policy:useQ?'after':'before',base:report.base,key,action,plan,
    intent:plan?'仅适用已确认的昆图斯开局，4 金、空场、随身身份牌、杰克、慕斯、艾丝黛尔。格位为引擎行列和方向。':meanings[action],
    q:actions.map(id=>({id,...report.q[key]?.[id]}))};
}
export function choose(q,key,actions,rng,epsilon){
  if(epsilon>0){
    const untried=actions.filter(a=>!q[key]?.[a]?.visits);
    if(untried.length) return untried[Math.floor(rng()*untried.length)];
    if(rng()<epsilon) return actions[Math.floor(rng()*actions.length)];
  }
  return greedy(q,key,actions);
}
// Terminal reward is awarded once using Match's authoritative result. A hidden
// failure after the main boss still wins the main bonus. Layers are capped for shaping only.
export function scoreEpisode(game){
  for(const step of game.steps){
    const terminal=step===game.steps.at(-1);
    const passed=step.round<=game.passed;
    step.reward=(passed?1:0)-Math.max(0,step.hp-step.hpAfter)*.15
      +(Math.min(1500,step.layersAfter)-Math.min(1500,step.layersBefore))/100
      +(terminal?(game.win?50:-10)+(game.hiddenCleared?8:0)+(game.win&&game.layers>=1000?6:0):0);
  }
  game.reward=game.steps.reduce((s,r)=>s+r.reward,0);
}
// One reverse temporal difference sweep for each completed episode.
export function learn(q,steps){
  let change=0;
  for(let i=steps.length-1;i>=0;i--){
    const s=steps[i], next=steps[i+1];
    const future=next?q[next.key]?.[greedy(q,next.key,next.actions)]?.value??0:0;
    const cell=(q[s.key]??={})[s.action]??={value:0,visits:0};
    const rate=1/Math.sqrt(++cell.visits);
    const error=s.reward+gamma*future-cell.value;
    s.update={old:cell.value,delta:rate*error,rate,visits:cell.visits};
    cell.value+=s.update.delta;
    change+=Math.abs(s.update.delta);
  }
  return change;
}
