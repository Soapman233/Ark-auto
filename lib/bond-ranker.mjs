function vector(values, size, name) {
  if (!Array.isArray(values) || values.length !== size) throw Error(name + ' 维度不匹配');
  for (const value of values) {
    if (!Number.isFinite(value)) throw Error(name + ' 含无效数值');
  }
}

// Validate once on load. A positive score favours the alternative action.
export function rankScore(model, x) {
  vector(x, model.features.length, '输入特征');
  const z = x.map((v, j) => (v - model.mean[j]) / model.scale[j]);
  let score = model.b2;
  for (const [i, row] of model.w1.entries()) {
    let sum = model.b1[i];
    for (let j = 0; j < z.length; j++) sum += row[j] * z[j];
    if (!Number.isFinite(sum)) throw Error('运营模型隐藏层数值溢出');
    score += model.w2[i] * Math.tanh(sum);
  }
  if (!Number.isFinite(score)) throw Error('运营模型评分无效');
  return score;
}

export function validateRanker(model, features) {
  if (model?.format !== 'bond-ranker-v1') throw Error('运营模型格式不匹配');
  if (!Array.isArray(features) || !features.length || !Array.isArray(model.features) ||
      features.length !== model.features.length || new Set(features).size !== features.length) {
    throw Error('运营模型特征列表无效');
  }
  for (const [i, name] of features.entries()) {
    if (typeof name !== 'string' || !name.trim() || model.features[i] !== name) {
      throw Error('运营模型特征名或顺序不匹配');
    }
  }
  vector(model.mean, features.length, 'mean');
  vector(model.scale, features.length, 'scale');
  if (model.scale.some(v => v <= 0)) throw Error('scale 必须为正数');
  if (!Array.isArray(model.w1) || !model.w1.length) throw Error('w1 缺少隐藏层权重');
  for (const row of model.w1) vector(row, features.length, 'w1');
  vector(model.b1, model.w1.length, 'b1');
  vector(model.w2, model.w1.length, 'w2');
  if (!Number.isFinite(model.b2)) throw Error('b2 数值无效');
  const seeds = model.training?.seeds;
  if (!Array.isArray(seeds) || !seeds.length) throw Error('缺少训练种子');
  for (const seed of seeds) {
    if (!Number.isSafeInteger(seed)) throw Error('训练种子无效');
  }
  if (!Array.isArray(model.checks) || !model.checks.length) throw Error('缺少 Python 校验样本');
  for (const check of model.checks) {
    if (!Number.isFinite(check?.score) || Math.abs(rankScore(model, check.x) - check.score) >= 1e-8) {
      throw Error('运营模型与 Python 评分不一致');
    }
  }
  return model;
}

// Keep every source opening out of subsequent evaluation, including openings
// without any eligible decision. Scoring the same validation set twice is fine
// only if neither model already used it to tune a cutoff.
export function checkHoldout(model, seeds, rule, goal) {
  const {training,selection} = model;
  if (training.rule !== rule) throw Error('模型决策规则不匹配');
  if (Object.keys(goal).some(k => training.goal?.[k] !== goal[k])) throw Error('模型目标不匹配');
  if (!Array.isArray(training.sourceSeeds) || (selection && !Array.isArray(selection.seeds))) {
    throw Error('缺少完整的训练或选型种子');
  }
  const excluded = new Set([...training.seeds, ...training.sourceSeeds, ...(selection?.seeds ?? []),
    ...(selection?.exploratorySeeds ?? [])]);
  if (seeds.some(s => excluded.has(s))) throw Error('评估种子与训练集或选型集重叠');
}
