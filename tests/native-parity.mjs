// Run explicitly with the built native program. --rank-test only reads JSON fixtures.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {rank} from '../client/ui/recommend.mjs';

if (!process.argv[2]) throw Error('用法：node tests/native-parity.mjs <ArkAuto.exe 路径>');
const load = name => JSON.parse(readFileSync(new URL('../client/data/' + name + '.json', import.meta.url), 'utf8'));
const pool = load('pool'), styles = load('styles'), examples = load('examples');
assert.ok(styles.length && examples.length >= 2, '缺少流派或实机历史样本');

const scenarios = [
  ...examples.map(info => [info.label, info]),
  ['未检测', {}],
  ['完整且无禁用', {known:true, disabled:[]}],
  ['核心盟约局部识别', {scope:'core', disabled:['yanShip']}],
  ['附属禁用仍有可用成员', {known:true, disabled:['skillfulShip']}],
  ['手动借用', {source:'manual', borrowed:['sargonShip', 'preciShip']}],
  ['禁用优先于借用', {disabled:['sargonShip'], borrowed:['sargonShip']}],
  ['已有核心与重复持有', {owned:['佩佩', '凛御银灰', 'Mon3tr', '佩佩']}],
  ['指挥官匹配', {commander:'band_bonus'}],
  ['静态与动态禁用', {static:['kjeragShip', 'investShip'], disabled:['siracusaShip']}],
  ['核心全部禁用', {known:true, disabled:pool.core}],
  ...Object.keys(pool.modes).map(modeId => ['模式 ' + modeId, {modeId}]),
  ...styles.map(s => ['禁用主盟约 ' + s.id, {
    known:true, commander:s.commander, disabled:[s.main], owned:s.core.slice(0, 1), borrowed:s.support
  }])
];

const run = spawnSync(resolve(process.argv[2]), ['--rank-test'], {
  input: JSON.stringify(scenarios.map(([, info]) => info)),
  encoding: 'utf8', timeout: 30_000, maxBuffer: 16 * 1024 * 1024, windowsHide: true
});
if (run.error) throw run.error;
assert.equal(run.status, 0, run.stderr || '原生推荐器退出异常');
const actual = JSON.parse(run.stdout.replace(/^\uFEFF/, ''));
assert.ok(Array.isArray(actual), '原生推荐器应返回二维数组');
assert.equal(actual.length, scenarios.length, '场景数不匹配');

for (const [i, [label, info]] of scenarios.entries()) {
  const expected = rank(pool, styles, info);
  assert.ok(Array.isArray(actual[i]), label + ' 缺少推荐列表');
  const ids = rows => rows.map(row => row.style.id);
  assert.deepEqual(ids(actual[i]), ids(expected), label + ' 流派排序不匹配');
  for (const [j, row] of expected.entries()) {
    const native = actual[i][j];
    for (const key of ['index', 'blocked', 'reasons', 'notes', 'score', 'evidence', 'style']) {
      assert.deepEqual(native[key], row[key], label + ' / ' + row.style.id + ' / ' + key);
    }
  }
}
console.log(`原生推荐结果一致，共 ${scenarios.length} 个场景，${scenarios.length * styles.length} 条流派结果。`);
