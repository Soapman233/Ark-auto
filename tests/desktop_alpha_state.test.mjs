import test from 'node:test';
import assert from 'node:assert/strict';
import { seat040 } from '../tools/desktop_alpha_state.mjs';
import { inputs040 } from '../tools/desktop_alpha040.mjs';

test('0.4.0 encodes 999 layers, elite copies and remaining stock without invented teammates', () => {
  const m = {pool:{cap: () => 8}};
  const ps = {board:new Map([['10,2',{kind:'chess',id:'elite'}]]), temp:[],
    hand:[{kind:'chess',id:'base'}], bonds:{test:{layers:999}},
    gd:{baseIdOf: () => 'base',isGolden:id=>id==='elite'}};
  const ti = new Int16Array(6*12);
  const tf = new Float32Array(6*32);
  for (const [i,type] of [0,1,2,2,3,4].entries()) {
    ti[12*i] = type;
    ti[12*i+1] = 1;
  }
  tf[64] = tf[96] = tf[101] = 1;
  const r = inputs040({m,ps},{chess:['base']},{BONDS:['test']},ti,tf,[],[]);
  assert.deepEqual(r.tp, [0,0.5,0.5,0,0,0]);
  assert.equal(r.tf[131], Math.fround(9.99));
  assert.equal(Object.hasOwn(r,'tm'), false);
  tf[0] = NaN;
  assert.throws(() => inputs040({m,ps},{chess:['base']},{BONDS:['test']},ti,tf,[],[]), /Non-finite/);
});

function fixture() {
  const piece = {
    kind: 'chess', id: 'base', uid: 11, dir: 'LEFT', boughtRound: 2,
    items: [{ kind: 'item', uid: 90, id: 'equipment' }], meta: { sellPrice: 4 },
  };
  const m = {
    stageId: 'stage', round: 3, seed: 1, wave: { pick: { round: 3, key: 'wave' } },
    pool: { entries: new Map([['base', { left: 6 }]]) },
    disabledBonds: ['x'], staticInactiveBonds: ['y'], bannedChess: ['z'],
    players: new Map([['ai_1', { board: new Map() }]]),
  };
  const ps = {
    board: new Map([['10,2', piece]]),
    hand: [null, { uid: 7, kind: 'token', id: 'stack', count: 2, ownerUid: 11 }],
    temp: [{ uid: 8, kind: 'item', id: 'bag' }, null], _tempDue: new Map([[8, 3]]),
    gd: { bossRound: 14, hiddenRound: 15, isSolo: false, tierOf: () => 5 },
    shop: { level: 3, upgradePrice: 27, freeRefreshes: 1, frozen: false,
      slots: [null, { kind: 'chess', id: 'basic', basePrice: 2, sold: true }] },
    lp: 12, funds: 4, bandId: 'band', layers: { bond: 2 }, bondCountBonus: { bond: 1 },
    deployCapBonus: 0, deployCapMin: 0, stats: { gold: 2 }, round: { spent: 3, buys: 0 },
    command: { bandId: 'band', records: { cast: { currentCost: 7 } } },
  };
  const req = {
    state: {
      config: { modeId: 'mode_multi_abyss' },
      match: { stageId: 'stage', round: 3, bossId: 'leader', factions: ['x'] },
      self: {
        deployCap: 8, deployTiles: { '10,2': 'melee', '11,6': 'ranged' },
        bonds: [{ bondId: 'bond', count: 2, tier: 1, active: true, layers: 2 }],
        shop: { upgradePrice: 4 },
      },
    },
    stats: { buys: 1, steps: 2 }, econLinks: [[7, 11]],
  };
  return { m, ps, req };
}

test('prepjson preserves sparse slots, nested identities, counters, links and visible prices', () => {
  const { m, ps, req } = fixture();
  const copy = structuredClone(req);
  const { st, tm } = JSON.parse(JSON.stringify(seat040({}, { m, ps }, req)));
  assert.equal(tm, undefined);
  assert.deepEqual(req, copy);
  assert.equal(st.uidSeq, 90);
  assert.equal(st.board[0][1].it[0].u, 90);
  assert.equal(st.board[0][1].d, 'LEFT');
  assert.equal(st.board[0][1].br, 2);
  assert.deepEqual(st.hand[0], null);
  assert.equal(st.hand[1].n, 2);
  assert.equal(st.hand[1].o, 11);
  assert.equal(st.temp[0].k, 'item');
  assert.deepEqual(st.tempDue, [[8, 3]]);
  assert.equal(st.shop.upgradePrice, 4);
  assert.equal(st.shop.slots[0], null);
  assert.equal(st.shop.slots[1].basePrice, 2);
  assert.equal(st.shop.slots[1].sold, true);
  assert.equal(st.rc.buys, 1);
  assert.equal(st.rc.spent, 3);
  assert.equal(st.stats.gold, 2);
  assert.deepEqual(st.pool, [['base', 6]]);
  assert.deepEqual(st.command.records, [{ currentCost: 7, effectId: 'cast' }]);
  assert.deepEqual(st.bonds.bond, { count: 2, active: true, tier: 1, layers: 2 });
  assert.equal(st.picks[3].key, 'wave');
  assert.deepEqual(st.econLinks, [[7, 11]]);
  assert.equal(Object.hasOwn(st, 'diy'), false);
});

test('the right boss board uses client-local tiles and directions exactly once', () => {
  const { m, ps, req } = fixture();
  m.round = req.state.match.round = 14;
  m.bossGroupOf = () => ({ wave: { templateId: 'boss' } });
  req.state.self.deployField = 'bossRight';
  const { st } = seat040({}, { m, ps }, req);
  assert.equal(st.pair, true);
  assert.equal(st.boss, true);
  assert.equal(st.hidden, false);
  assert.deepEqual(st.picks, []);
  assert.equal(st.board[0][0], '10,2');
  assert.equal(st.board[0][1].d, 'LEFT');
  assert.equal(st.tiles.length, 36);
  const tiles = Object.fromEntries(st.tiles);
  assert.equal(tiles['10,2'], 'melee');
  assert.equal(tiles['10,10'], null);
  assert.equal(tiles['11,6'], 'ranged');
});

test('solo hidden boss, DIY table and no fabricated teammate observation', () => {
  const { m, ps, req } = fixture();
  m.round = req.state.match.round = 15;
  req.state.match.hiddenBossId = 'hidden';
  req.state.config.modeId = 'mode_single_20';
  m.bossGroupOf = () => ({ wave: { templateId: 'hidden_s' } });
  ps.gd.isSolo = true;
  req.state.self.diy = { slot: { charId: 'char', skillIndex: 2, uniEquipId: 'mod' } };
  req.tm = { u: [], f: [] };
  const out = seat040({}, { m, ps }, req);
  assert.equal(out.st.boss, true);
  assert.equal(out.st.hidden, true);
  assert.equal(out.st.pair, false);
  assert.equal(Object.hasOwn(out, 'tm'), false);
  assert.deepEqual(out.st.diy, [[5, 'char', 2, 'mod', 'slot']]);
});

test('invalid identities, links, deployment classes and mismatched snapshots fail closed', () => {
  for (const [alter, reason] of [
    [({ ps }) => { ps.temp[0].uid = 90; }, /duplicate/],
    [({ ps }) => { ps.hand[1].uid = -1; }, /uid/],
    [({ req }) => { req.econLinks = [[1]]; }, /links/],
    [({ req }) => { req.state.self.deployTiles['10,2'] = 'other'; }, /tile/],
    [({ m }) => { m.round++; }, /mismatched/],
    [({ m }) => { m.stageId = 'other'; }, /mismatched/],
  ]) {
    const f = fixture();
    alter(f);
    assert.throws(() => seat040({}, f, f.req), reason);
  }
});
