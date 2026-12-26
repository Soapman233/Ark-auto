import {test} from 'node:test';
import assert from 'node:assert/strict';
import {goalStats, kindCount} from '../lib/bond-goal.mjs';

function game(bonds, flags = {}) {
  const total = Object.values(bonds).reduce((sum, n) => sum + n, 0);
  return {win: true, total, layers: bonds.精准 ?? 0, rounds: [{bonds}], ...flags};
}

test('count only final active bonds with positive layers at or above the floor', () => {
  const row = game({精准: 50, 奥术: 49, 绝技: 0, 协防干员: 0});
  row.rounds.unshift({bonds: {远见: 120, 莱塔尼亚: 300, 灵巧: 60}});
  assert.equal(kindCount(row), 1);
  assert.equal(kindCount(row, 49), 2);
  assert.equal(kindCount(row, 0), 2);
});

test('joint goal requires a main win, total layers and enough qualifying kinds', () => {
  const five = {精准: 400, 奥术: 300, 灵巧: 150, 聚合: 100, 远见: 50};
  const rows = [
    game(five, {hiddenReached: true, hiddenCleared: true}),
    game({...five, 精准: 399}),
    game({...five, 精准: 500, 远见: 49}, {hiddenReached: true}),
    game({...five, 精准: 600, 奇迹: 100}, {win: false})
  ];
  assert.deepEqual(goalStats(rows), {
    games: 4, wins: 3, hidden: 1, reached: 2, thousand: 2, joint: 1,
    medianTotal: 1000, meanKinds: 14 / 3
  });
});

test('custom total, kinds and floor apply to cases below a thousand', () => {
  const rows = [game({精准: 200, 远见: 25}), game({精准: 202, 远见: 24})];
  assert.deepEqual(goalStats(rows, {total: 225, kinds: 2, floor: 25}), {
    games: 2, wins: 2, hidden: 0, reached: 0, thousand: 2, joint: 1,
    medianTotal: 225.5, meanKinds: 1.5
  });
});

test('win-only summaries are null with no wins', () => {
  for (const rows of [[], [game({精准: 300}, {win: false})]]) {
    assert.deepEqual(goalStats(rows), {
      games: rows.length, wins: 0, hidden: 0, reached: 0, thousand: 0, joint: 0,
      medianTotal: null, meanKinds: null
    });
  }
});
