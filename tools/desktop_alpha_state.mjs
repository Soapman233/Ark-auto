// Translate the desktop's own shadow seat to the upstream prepjson::game schema.
// The other players created by buildShadow are placeholders, including in multiplayer.
function uid(value) {
  if (!Number.isInteger(value) || value < 0 || value > 0xffffffff) {
    throw new Error('AlphaArk: invalid piece uid');
  }
  return value;
}

function serializePieces(ps) {
  const seen = new Set();
  let uidSeq = 0;
  function piece(p) {
    if (p == null) return null;
    const u = uid(p.uid);
    if (seen.has(u)) throw new Error('AlphaArk: duplicate piece uid');
    if (!['chess', 'item', 'token'].includes(p.kind) || !p.id) throw new Error('AlphaArk: invalid piece');
    seen.add(u);
    uidSeq = Math.max(uidSeq, u);
    return {
      u, k: p.kind, id: p.id, it: (p.items ?? []).map(piece),
      n: p.count, o: p.ownerUid == null ? undefined : uid(p.ownerUid), d: p.dir,
      pc: p.poolCopies ?? 0, br: p.boughtRound ?? 0, meta: p.meta,
      dm: p.deferMerge, pf: p.pendingFusion,
    };
  }
  const hand = ps.hand.map(piece);
  const temp = ps.temp.map(piece);
  const board = Array.from(ps.board, ([key, p]) => [key, piece(p)]);
  return { hand, temp, board, uidSeq };
}

function commandState(command) {
  if (!command) return null;
  const records = Array.isArray(command.records) ? command.records :
    Object.entries(command.records ?? {}).map(([effectId, record]) => ({ ...record, effectId }));
  return { ...command, records };
}

function tileOverrides(tiles) {
  if (!tiles) return [];
  // The client has already converted bossRight to board coordinates. Cover the
  // whole 4x9 region, so cells unavailable on the observed side stay blocked.
  const out = [];
  for (let row = 9; row <= 12; row++) {
    for (let col = 2; col <= 10; col++) {
      const key = row + ',' + col;
      const kind = tiles[key] ?? null;
      if (kind !== null && kind !== 'melee' && kind !== 'ranged') throw new Error('AlphaArk: invalid deploy tile');
      out.push([key, kind]);
    }
  }
  return out;
}

function diyState(ps, self) {
  const roster = Object.entries(self.diy ?? {});
  if (!roster.length) return {};
  const diy = roster.map(([base, p]) => {
    const tier = ps.gd.tierOf(base);
    if (!Number.isInteger(tier) || !p.charId || !Number.isInteger(p.skillIndex)) {
      throw new Error('AlphaArk: unresolved DIY operator');
    }
    return [tier, p.charId, p.skillIndex, p.uniEquipId ?? null, base];
  });
  return { diy, diyStock: self.diyStock };
}

function links(pairs) {
  return (pairs ?? []).map(pair => {
    if (!Array.isArray(pair) || pair.length !== 2) throw new Error('AlphaArk: invalid previous links');
    return [uid(pair[0]), uid(pair[1])];
  });
}

export function seat040(E, { m, ps }, req) {
  const { self, match } = req.state;
  const gd = ps.gd;
  const round = match.round;
  if (!Number.isInteger(round) || round <= 0 || round !== m.round || match.stageId !== m.stageId) {
    throw new Error('AlphaArk: mismatched seat and shadow');
  }
  const boss = round === gd.bossRound || round === gd.hiddenRound;
  const hidden = boss && round === gd.hiddenRound && round !== gd.bossRound;
  const wave = boss ? m.bossGroupOf(ps)?.wave : m.wave;
  const pair = boss && !gd.isSolo && (self.deployField === 'bossRight' ||
    Boolean(wave?.templateId && !wave.templateId.endsWith('_s')));
  const picks = [];
  if (wave?.pick && wave.pick.round === round) picks[round] = wave.pick;
  const bonds = Object.fromEntries((self.bonds ?? []).map(({ bondId, count, active, tier, layers }) =>
    [bondId, { count, active, tier, layers }]));
  // buildShadow subtracts this seat's holdings. Do not guess other seats' stock.
  const pool = Array.from(m.pool.entries, ([base, entry]) => [base, entry.left]);
  const shop = ps.shop;
  const rc = { ...ps.round, ...self.rc };
  for (const key of ['refreshes', 'buys', 'sells']) {
    if (Number.isInteger(req.stats?.[key])) rc[key] = req.stats[key];
  }
  const st = {
    seed: req.state.seed ?? match.seed ?? m.seed, round, band: ps.bandId, lp: ps.lp,
    funds: ps.funds, pendingFunds: self.pendingFunds ?? ps.pendingFunds,
    stage: match.stageId, factions: match.factions ?? [], bossId: match.bossId,
    hiddenBossId: match.hiddenBossId, typeSlots: match.typeSlots ?? [], picks, boss, hidden, pair,
    disabled: [...m.disabledBonds], staticOff: [...(m.staticInactiveBonds ?? [])],
    banned: [...m.bannedChess], pool,
    shop: {
      level: shop.level, upgradePrice: self.shop?.upgradePrice ?? shop.upgradePrice,
      freeRefreshes: shop.freeRefreshes, frozen: shop.frozen,
      slots: shop.slots.map(s => s && ({
        kind: s.kind, id: s.id, basePrice: s.basePrice, frozen: s.frozen, sold: s.sold,
      })),
    },
    ...serializePieces(ps), ...diyState(ps, self),
    layers: ps.layers, bondCountBonus: ps.bondCountBonus, effects: self.effects ?? ps.effects,
    bounties: ps.bounties, counters: self.counters ?? ps.counters, rc, stats: self.stats ?? ps.stats,
    capBonus: ps.deployCapBonus, capMin: ps.deployCapMin, cap: self.deployCap, bonds,
    command: commandState(ps.command), commandMarks: ps.commandMarks,
    prepsEnded: self.prepsEnded ?? round - 1, tempDue: self.tempDue ?? Array.from(ps._tempDue ?? []),
    econAcc: self.econAcc, econLinks: links(req.econLinks), econBounty: self.econBounty,
    tiles: tileOverrides(self.deployTiles),
  };
  return { st };
}
