// AlphaArk cands.TYPES, restricted to the nine economic actions in ark_policy.KINDS.
const kinds = ['end', 'buy', 'sell', 'refresh', 'level', 'freeze', 'field', 'bench', 'equip'];
const sensitive = new Set(['end', 'sell', 'bench', 'equip']);
const uid = x => Number.isSafeInteger(x) && x > 0;
const position = x => Number.isSafeInteger(x) && x >= 0;
// Both SHOP and HAND have ten slots in harness/core/actions.py.
const slot = x => position(x) && x < 10;

function shape(value, keys) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k));
}

// Snapshot only the action fields consumed by the bridge. Reject extra action
// arguments rather than silently turning a new variant into an ordinary order.
function snapshot({t, act}) {
  const kind = kinds[t];
  if (!Number.isSafeInteger(t) || !kind || act?.kind !== kind) return null;
  switch (kind) {
    case 'buy': {
      if (!shape(act, ['kind', 'idx'])) return null;
      const {idx} = act;
      return slot(idx) ? {kind, idx} : null;
    }
    case 'sell': {
      if (!shape(act, ['kind', 'uid'])) return null;
      const id = act.uid;
      return uid(id) ? {kind, uid: id} : null;
    }
    case 'equip': {
      if (!shape(act, ['kind', 'item', 'target'])) return null;
      const {item, target} = act;
      return uid(item) && uid(target) && item !== target ? {kind, item, target} : null;
    }
    case 'field':
    case 'bench': {
      if (!shape(act, ['kind', 'uid', 'to'])) return null;
      const {uid: id, to} = act;
      if (!uid(id)) return null;
      if (kind === 'field') {
        if (!shape(to, ['area', 'row', 'col']) || to.area !== 'board') return null;
        const {row, col} = to;
        return position(row) && position(col) ? {kind, uid: id, to: {area: 'board', row, col}} : null;
      }
      if (!shape(to, ['area', 'idx']) || to.area !== 'hand') return null;
      const {idx} = to;
      return slot(idx) ? {kind, uid: id, to: {area: 'hand', idx}} : null;
    }
    default:
      return shape(act, ['kind']) ? {kind} : null;
  }
}

// Observational only. The caller supplies the unmodified argmax from this
// inference, before desktop guards. Never rank a filtered subset on bad input.
export function desktopPairEvidence(candidates, logits, top) {
  try {
    if (!Array.isArray(candidates) || !position(top) || top >= candidates.length
        || !(Array.isArray(logits) || logits instanceof Float32Array || logits instanceof Float64Array)
        || logits.length !== candidates.length) return null;
    const best = logits[top];
    const action = snapshot(candidates[top]);
    if (!action || !Number.isFinite(best)) return null;
    const first = {index: top, logit: best, action};
    let second = null, rival = null;
    for (let index = 0; index < candidates.length; index++) {
      if (index === top) continue;
      const logit = logits[index];
      if (!Number.isFinite(logit) || !Number.isFinite(best - logit) || logit > best
          || (logit === best && index < top)) return null;
      const other = snapshot(candidates[index]);
      if (!other) return null;
      const next = !second || logit > second.logit;
      const different = other.kind !== action.kind && (!rival || logit > rival.logit);
      if (next || different) {
        const item = {index, logit, action: other};
        if (next) second = item;
        if (different) rival = item;
      }
    }
    // Match ark_action_pairs.proposal: test the strongest different kind once.
    // Never skip a non-sensitive pair to select a lower-scoring sensitive rival.
    if (rival && !sensitive.has(action.kind) && !sensitive.has(rival.action.kind)) rival = null;
    return {version: 1, count: candidates.length, first, second, rival};
  } catch {
    return null;
  }
}
