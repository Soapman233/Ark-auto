// Training compares opening choices. All candidates face the same training seeds.
export const version = 'act3autochess@V3_1_1';
export const openers = {
  auto: '自动选策', band_bonus: '复奏', band_limit: '坚雷', band_bond: '贾维',
  band_ursus: '怒潮凛冬', band_gain: '铃兰', band_mech: '森蚺', band_jesica: '杰西卡',
  band_copy: '夕', band_takecare: '华法琳', band_siracusa: '裁度',
  pairs:'复奏 · 优先合成', alpha_econ:'复奏 · 经济模型', alpha_full:'复奏 · 经济与站位模型',
};
export const special = ['pairs','alpha_econ','alpha_full'];

export function validate(raw, targets) {
  const { level, seed, count, goal, target, choices, check } = raw ?? {};
  for (const [v, a, b] of [[level,1,20], [seed,1,2_000_000_000], [count,1,64],
                           [goal,1,9999], [check,0,32]]) {
    if (!Number.isInteger(v) || v < a || v > b) throw Error('请检查难度、局数、层数和种子范围');
  }
  if (!Array.isArray(choices) || choices.length < 1 || choices.length > 6 ||
      choices.some(k => typeof k !== 'string' || !Object.hasOwn(openers,k)) ||
      choices.length !== new Set(choices).size) throw Error('请选择 1 至 6 个不同的开局策略');
  if (typeof target !== 'string' || (target !== 'total' && !targets.includes(target))) throw Error('未知盟约');
  if (level!==20 && level!==15 && choices.some(id=>special.includes(id))) throw Error('进阶决策只适用于规程 20 和规程 15（实验）');
  return {level, seed, count, goal, target, choices, check};
}

export function describe(records, goal) {
  const wins = records.filter(r => r.win);
  const layers = wins.map(r => r.layers).sort((a,b) => a-b);
  const mid = layers.length / 2;
  return {
    games: records.length, wins: wins.length,
    hidden: records.filter(r => r.hiddenCleared).length,
    reached: records.filter(r => r.hiddenReached).length,
    hits: layers.filter(v => v >= goal).length,
    median: layers.length ? (layers[Math.floor(mid)] + layers[Math.ceil(mid)-1])/2 : null,
    best: layers.at(-1) ?? null,
    fallback: records.filter(r => r.fallback).length
  };
}

export function rank(config, records) {
  // Compare complete blocks only. Avoid favouring an opener with an extra easy seed.
  const block = records.filter(r => r.phase === 'fit');
  const n = Math.floor(block.length/config.choices.length);
  const even = block.slice(0,n*config.choices.length);
  return config.choices.map(id => ({
    id, ...describe(even.filter(r => r.id === id), config.goal)
  })).sort((a,b) => b.wins - a.wins || b.hits - a.hits ||
    (b.median ?? 0) - (a.median ?? 0) || b.hidden - a.hidden || a.fallback - b.fallback);
}

export function* schedule(config, records) {
  for (let k=0; k<config.count; k++) {
    for (const id of config.choices) yield {id, phase:'fit', seed:config.seed+k};
  }
  const first = rank(config,records)[0];
  // No successful samples means no evidence for an optimal opening.
  if (!first.wins && config.choices.length > 1) return;
  for (let k=0; k<config.check; k++) {
    yield {id:first.id, phase:'test', seed:config.seed+config.count+k};
  }
}
