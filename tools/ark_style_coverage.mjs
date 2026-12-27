// Offline upper bound before any per-match draws. No play, input or model inference.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {version} from '../lib/study.mjs';
import {ids, playable, required} from './desktop_alliance.mjs';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {GameData} from '../.runtime/engine/server/match/gamedata.js';
import {SharedPool, bannedChessForBonds} from '../.runtime/engine/server/match/pool.js';
import {MatchInfra} from '../.runtime/engine/server/match/match/infra.js';

const data = getVersionData(version);
assert.equal(data.config.version.id, version);
const profiles = JSON.parse(readFileSync(new URL('../client/data/styles.json', import.meta.url), 'utf8'));
const styles = profiles.filter(s => ids.includes(s.id));
assert.deepEqual(styles.map(s => s.id).sort(), [...ids].sort());

function profile(mode) {
  const gd = new GameData(data, mode);
  const staticOff = [...gd.modeInactiveBonds];
  const banned = bannedChessForBonds(gd, [], staticOff);
  const pool = new SharedPool(gd, {banned});
  const names = new Set([...pool.entries.keys()].map(id => gd.chess(id).name));
  // Use the engine's pool and bond predicates, without constructing or starting a match.
  const match = Object.assign(Object.create(MatchInfra.prototype), {gd, pool, disabledBonds: []});
  const rows = styles.map(s => {
    const bondsAvailable = playable(s, match);
    const blocked = required(s).filter(id => !match.bondPlayable(id));
    const missing = s.core.filter(n => !names.has(n));
    return {id:s.id, name:s.name, bondsAvailable, blocked, missing,
      eligible:bondsAvailable && missing.length === 0};
  });
  return {mode, name:gd.mode.name, hiddenRound:gd.mode.hiddenRound ?? null,
    candidates:rows.filter(r => r.eligible).length, total:rows.length, rows};
}

const modes = ['mode_multi_funny', 'mode_multi_abyss'].map(profile);
console.log(JSON.stringify({version, scope:'static-pool-before-draw', modes}, null, 2));
