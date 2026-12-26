// node tools/preset-coverage.mjs
// Count distinct post-choice N20 ban sets, without starting matches or a device.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {availability, rank} from '../client/ui/recommend.mjs';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {GameData} from '../.runtime/engine/server/match/gamedata.js';

const source = name => new URL('../client/' + name, import.meta.url);
const json = name => JSON.parse(readFileSync(source('data/' + name + '.json'), 'utf8'));
const pool = json('pool'), styles = json('styles'), modeId = 'mode_single_20';
const data = getVersionData(pool.version);
assert.equal(data.config.version.id, pool.version);
const gd = new GameData(data, modeId);
assert.ok(gd.isSolo && gd.regulationBondDraw);

// In solo regulation the unchosen half of the core bonds is greyed out.
// The add-on draw is independent. See engine/server/match/pool.js.
function combinations(ids, n, start = 0) {
  if (n === 0) return [[]];
  const result = [];
  for (let i = start; i <= ids.length - n; i++) {
    for (const rest of combinations(ids, n - 1, i + 1)) result.push([ids[i], ...rest]);
  }
  return result;
}
const eligible = gd.bondIds.filter(id => gd.bond(id).weight > 0 && !gd.modeInactiveBonds.has(id));
const core = eligible.filter(id => gd.bond(id).isCore);
const addon = eligible.filter(id => !gd.bond(id).isCore);
const coreOff = Math.floor(core.length / 2), addonOff = gd.bans(gd.difficulty).addon;
const coreSets = combinations(core, coreOff), addonSets = combinations(addon, addonOff);
const total = coreSets.length * addonSets.length;
const chess = gd.visibleChess.filter(id => gd.poolCopies(id) > 0).map(id => gd.chess(id));
assert.equal(new Set(chess.map(c => c.name)).size, chess.length, '需要按基础干员去重');
assert.deepEqual(new Set(pool.modes[modeId]), gd.modeInactiveBonds);

const rows = styles.map(s => {
  assert.ok(gd.bandAllowed(s.commander), s.id);
  for (const name of [...s.core, ...s.flex]) assert.ok(chess.some(c => c.name === name), name);
  const main = gd.bond(s.main);
  assert.ok(main.activeCount > 0 && !main.noStack, s.main);
  return {
    id: s.id, name: s.name, status: s.status, main: s.main, threshold: main.activeCount,
    blocked: 0, unblocked: 0, allCoreInPool: 0, unblockedAllCore: 0,
    unblockedMissingCore: 0, unblockedBelowThreshold: 0, selectable: 0,
    missingByName: Object.fromEntries(s.core.map(name => [name, 0])),
  };
});
assert.equal(new Set(rows.map(r => r.id)).size, rows.length);

let checked = 0;
for (const big of coreSets) for (const small of addonSets) {
  const disabled = [...big, ...small], info = {modeId, known: true, disabled};
  const {units, affiliations} = availability(pool, info);
  const off = new Set([...disabled, ...gd.modeInactiveBonds]);
  const carriers = new Map();
  let size = 0;
  for (const card of chess) {
    if (gd.bondsExclude(card, off)) continue;
    assert.ok(units.has(card.name), card.name);
    size++;
    for (const id of card.bonds) {
      // A grey add-on can still have carriers through a different core bond.
      if (gd.modeInactiveBonds.has(id) || (gd.bond(id).isCore && off.has(id))) continue;
      carriers.set(id, (carriers.get(id) ?? 0) + 1);
    }
  }
  assert.equal(units.size, size);
  assert.equal(affiliations.size, carriers.size);
  for (const id of carriers.keys()) assert.ok(affiliations.has(id), id);

  const ranked = rank(pool, styles, info);
  assert.equal(ranked.length, rows.length);
  for (const {style, index, blocked} of ranked) {
    const row = rows[index];
    assert.equal(row.id, style.id);
    const missing = style.core.filter(name => !units.has(name));
    if (!missing.length) row.allCoreInPool++;
    for (const name of missing) row.missingByName[name]++;
    if (blocked) {
      row.blocked++;
      continue;
    }
    row.unblocked++;
    if (style.status === 'rules') row.selectable++;
    if (missing.length) row.unblockedMissingCore++;
    else row.unblockedAllCore++;
    if ((carriers.get(style.main) ?? 0) < row.threshold) row.unblockedBelowThreshold++;
  }
  checked++;
}
assert.equal(checked, total);
for (const row of rows) {
  assert.equal(row.blocked + row.unblocked, total);
  assert.equal(row.unblockedAllCore + row.unblockedMissingCore, row.unblocked);
  assert.ok(row.unblockedAllCore <= row.allCoreInPool && row.allCoreInPool <= total);
  assert.ok(row.unblockedBelowThreshold <= row.unblocked);
}
const report = {
  version: pool.version, modeId, total, checked,
  sha256: Object.fromEntries(['data/pool.json', 'data/styles.json', 'ui/recommend.mjs'].map(file =>
    [file, createHash('sha256').update(readFileSync(source(file))).digest('hex')])),
  draw: {core, coreOff, coreCombinations: coreSets.length, addon, addonOff, addonCombinations: addonSets.length},
  scope: 'N20 选组后每种禁用组合等权计一次。已知禁用，无持牌、借用或指挥官加分。只核对自然牌池，不推断实战概率、抽取、成型或通关。',
  columns: {
    blocked: '推荐器因牌池条件阻止选择的组合数',
    unblocked: '推荐器未因牌池条件阻止选择的组合数，含研究流派',
    selectable: '牌池未阻止且流派状态为 rules，未检查设备、当前画面等接管条件',
    allCoreInPool: '预设 core 列出的干员全部在自然牌池中，不计 flex，未限定是否被阻止',
    unblockedAllCore: '未受阻且核心全员可入池',
    unblockedMissingCore: '未受阻但至少一位核心无法入池',
    threshold: '主目标盟约激活所需的基础人数',
    unblockedBelowThreshold: '未受阻但全池天然携带者少于基础人数，未计转职、人数加成或自选等。可与缺核心重叠',
    missingByName: '各核心无法入池的组合数，包含受阻组合，同一组合可缺多人',
  },
  rows,
};
const directory = new URL('../runs/desktop-lab/', import.meta.url);
mkdirSync(directory, {recursive: true});
const output = new URL('preset-coverage.json', directory);
writeFileSync(output, JSON.stringify(report, null, 2) + '\n');
assert.deepEqual(JSON.parse(readFileSync(output, 'utf8')), report);
console.log(modeId, checked, output.href);
console.table(rows, ['id', 'blocked', 'unblocked', 'allCoreInPool', 'unblockedMissingCore',
  'unblockedBelowThreshold', 'selectable']);
