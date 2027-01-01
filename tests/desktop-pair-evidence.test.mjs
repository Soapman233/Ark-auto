import test from 'node:test';
import assert from 'node:assert/strict';
import {desktopPairEvidence} from '../tools/desktop_pair_evidence.mjs';

// Same action shapes as cands.enumerate after alpha_ark.mjs assigns destinations.
const actions = [
  {kind: 'end'}, {kind: 'buy', idx: 0}, {kind: 'sell', uid: 14},
  {kind: 'refresh'}, {kind: 'level'}, {kind: 'freeze'},
  {kind: 'field', uid: 8, to: {area: 'board', row: 10, col: 4}},
  {kind: 'bench', uid: 3, to: {area: 'hand', idx: 9}},
  {kind: 'equip', item: 16, target: 3},
];
const candidate = (t, act = structuredClone(actions[t])) =>
  ({t, act, A: 1, B: 0, I: 0, Y: 0, dyn: new Float32Array(48)});

test('retains the raw second and the first different kind even when the desktop must override', () => {
  const cands = [candidate(0), candidate(8), candidate(2), candidate(8, {kind:'equip', item:16, target:8})];
  const scores = [0.12, 1.25, 0.5, 1.75];
  const before = structuredClone([cands, scores]);
  const got = desktopPairEvidence(cands, scores, 3);
  assert.deepEqual(got, {
    version: 1, count: 4,
    first: {index: 3, logit: 1.75, action: before[0][3].act},
    second: {index: 1, logit: 1.25, action: before[0][1].act},
    rival: {index: 2, logit: 0.5, action: before[0][2].act},
  });
  assert.deepEqual([cands, scores], before);
  assert.deepEqual(JSON.parse(JSON.stringify(got)), got);
});

test('all nine kinds match stable score order and the training proposal rule', () => {
  const sensitive = [0, 2, 7, 8];
  for (let t = 0; t < actions.length; t++) {
    for (let u = 0; u < actions.length; u++) {
      if (t === u) continue;
      const result = desktopPairEvidence([candidate(u), candidate(t)], [-3, -2], 1);
      assert.deepEqual(result.first, {index: 1, logit: -2, action: actions[t]});
      assert.deepEqual(result.second, {index: 0, logit: -3, action: actions[u]});
      assert.equal(result.rival, sensitive.includes(t) || sensitive.includes(u) ? result.second : null);
    }
  }
  const nonSensitive = desktopPairEvidence([candidate(1), candidate(3), candidate(2)], [3, 2, 1], 0);
  assert.equal(nonSensitive.second.index, 1);
  assert.equal(nonSensitive.rival, null);
});

test('equal logits preserve source order, even for the best different-kind rival', () => {
  const cands = [candidate(2), candidate(2, {kind:'sell', uid:12}), candidate(7), candidate(0)];
  const logits = Float32Array.of(-4, -4, -4, -4);
  const got = desktopPairEvidence(cands, logits, 0);
  assert.deepEqual([got.first.index, got.second.index, got.rival.index], [0, 1, 2]);
  assert.equal(desktopPairEvidence(cands, logits, 1), null);
  const shifted = desktopPairEvidence(cands, Float64Array.of(0, 0, 0, 1), 3);
  assert.equal(shifted.second.index, 0);
  assert.equal(shifted.rival, shifted.second);
});

test('a sole candidate and an all-same-kind set never invent an alternative', () => {
  const only = desktopPairEvidence([candidate(0)], [0], 0);
  assert.deepEqual(only, {version: 1, count: 1, first: {index: 0, logit: 0, action: actions[0]},
    second: null, rival: null});
  const same = desktopPairEvidence([candidate(1), candidate(1, {kind:'buy', idx:9})], [0, 1], 1);
  assert.equal(same.second.index, 0);
  assert.equal(same.rival, null);
});

test('snapshots detach nested destinations and never serialize features, names or request data', () => {
  const cands = [candidate(6), candidate(7), candidate(0)];
  cands[0].device = 'private';
  cands[0].features = cands;
  Object.defineProperty(cands[1], 'name', {get() { throw Error('should not read metadata'); }});
  const result = desktopPairEvidence(cands, [2000, -2000, -2001], 0);
  cands[0].act.to.row = 2;
  cands[1].act.to.idx = 0;
  assert.deepEqual(result.first.action, actions[6]);
  assert.deepEqual(result.second.action, actions[7]);
  assert.equal(result.rival, result.second);
  assert.deepEqual(Object.keys(result.first), ['index', 'logit', 'action']);
  assert.doesNotMatch(JSON.stringify(result), /private|device|features|name|dyn|logits|-2001/);
});

test('bad argmax, sparse vectors and invalid numbers suppress the whole observation', () => {
  const cands = [candidate(2), candidate(0)];
  for (const top of [1, -1, null, true, 0.1, '0', NaN, 2, Infinity]) {
    assert.equal(desktopPairEvidence(cands, [2, 1], top), null);
  }
  for (const logits of [null, [], [1], [2,1,0], [Infinity,1], [1,NaN], [1,-Infinity], [1, ,],
    [Number.MAX_VALUE, -Number.MAX_VALUE], [1,'0'], [1,null], [1,false], {0:1,1:0,length:2}]) {
    assert.equal(desktopPairEvidence(cands, logits, 0), null);
  }
  assert.equal(desktopPairEvidence([], [], 0), null);
  assert.equal(desktopPairEvidence(null, [1], 0), null);
  assert.equal(desktopPairEvidence([candidate(0), ,], [1, 0], 0), null);
});

test('malformed or unsupported action, even outside the shortlist, cannot yield partial evidence', () => {
  const invalid = [
    null, [], {}, {act: actions[2]}, {t:'2',act:actions[2]}, candidate(1, actions[2]),
    candidate(9, {kind:'offer', idx:1}), candidate(11, {kind:'link', source:1, target:2}),
    candidate(0, {kind:'end', note:'private'}), candidate(2, {kind:'destroy', uid:5}),
    candidate(2, {kind:'sell', uid:true}), candidate(2, {kind:'sell', uid:Number.MAX_SAFE_INTEGER + 1}),
    candidate(1, {kind:'buy', idx:10}), candidate(1, {kind:'buy', idx:-1}),
    candidate(8, {kind:'equip', item:1, target:1}), candidate(8, {...actions[8], replace:1}),
    candidate(8, {kind:'equip', item:1, target:0}), candidate(6, {kind:'field', uid:8}),
    candidate(6, {...actions[6], to:{area:'board', row:1.2, col:0}}),
    candidate(6, {...actions[6], to:{area:'board', row:1, col:-1}}),
    candidate(6, {...actions[6], to:{...actions[6].to, text:'private'}}),
    candidate(7, {...actions[7], to:{area:'hand', idx:10}}), candidate(7, {...actions[7], to:actions[6].to}),
    {t:1, get act() { throw Error('interrupted'); }},
  ];
  for (const bad of invalid) {
    assert.equal(desktopPairEvidence([candidate(0), candidate(1), bad], [9, 8, 7], 0), null);
    assert.equal(desktopPairEvidence([bad, candidate(1)], [9, 8], 0), null);
  }
});
