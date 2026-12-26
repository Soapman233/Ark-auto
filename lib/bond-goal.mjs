// The final snapshot includes active bonds with no stacks, such as 绝技.
export function kindCount(row, floor = 50) {
  const bonds = row.rounds.at(-1)?.bonds ?? {};
  return Object.values(bonds).filter(layers => layers > 0 && layers >= floor).length;
}

export function goalStats(rows, {total = 1000, kinds = 5, floor = 50} = {}) {
  const totals = [];
  let hidden = 0, reached = 0, thousand = 0, joint = 0, sumKinds = 0;
  for (const row of rows) {
    if (row.hiddenReached) reached++;
    if (row.hiddenCleared) hidden++;
    if (!row.win) continue;
    // row.layers can track a single selected bond.
    totals.push(row.total);
    const count = kindCount(row, floor);
    sumKinds += count;
    if (row.total >= total) {
      thousand++;
      if (count >= kinds) joint++;
    }
  }
  totals.sort((a, b) => a - b);
  const wins = totals.length, mid = Math.floor(wins / 2);
  return {
    games: rows.length, wins, hidden, reached, thousand, joint,
    medianTotal: wins ? (totals[mid] + totals[Math.floor((wins - 1) / 2)]) / 2 : null,
    meanKinds: wins ? sumKinds / wins : null
  };
}
