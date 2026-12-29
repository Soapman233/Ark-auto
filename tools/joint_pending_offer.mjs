// Offline four-seat clock. Only use the current player's visible offer and
// inventory. A projected reward is a reserve, never an extra action debit.
const OFFER_MS = 5900;
const positive = n => Number.isSafeInteger(n) && n > 0;
const validId = s => typeof s === 'string' && s.length > 0;

function room(ps,kind){
  if(typeof ps?.handSlot !== 'function') return null;
  const index = ps.handSlot(kind);
  return Number.isSafeInteger(index) && index >= -1 ? index : null;
}

function inventory(row){
  // Copy identities only, not references to engine pieces or their effects.
  if(!Array.isArray(row) || !row.length) return null;
  return Array.from(row,p=>p && positive(p.uid) ?
    {uid:p.uid,id:validId(p.id) ? p.id : null,kind:validId(p.kind) ? p.kind : null} : null);
}

/** Snapshot immediately before applyPending. Null means unavailable, not full.
 * queued counts the offers behind the current one, not the visible offer. */
export function capturePending(ps){
  const own = typeof ps?.privateView === 'function' ? ps.privateView() : null;
  const offer = own?.shop?.rewardOffer;
  const snapshot = {
    observed:false,waiting:null,room:room(ps,'chess'),itemRoom:room(ps,'item'),
    queued:null,chess:null,items:null,hand:null,temp:null,
  };
  if(offer === null){
    return {...snapshot, observed:true, waiting:false, queued:0, chess:0, items:0};
  }
  if(!Array.isArray(offer?.slots)) return snapshot;
  let chess = 0, items = 0;
  for(const slot of offer.slots){
    if(typeof slot?.sold !== 'boolean') return snapshot;
    if(slot.sold) continue;
    if(slot.kind === 'chess') chess++;
    else if(slot.kind === 'item') items++;
    else return snapshot;
  }
  snapshot.chess = chess;
  snapshot.items = items;
  if(Number.isSafeInteger(offer.queued) && offer.queued >= 0) snapshot.queued = offer.queued;
  if((chess && snapshot.room === null) || (items && snapshot.itemRoom === null)) return snapshot;
  snapshot.observed = true;
  snapshot.waiting = (chess + items > 0) && (!chess || snapshot.room === -1)
                     && (!items || snapshot.itemRoom === -1);
  if(snapshot.waiting){
    snapshot.hand = inventory(own.hand);
    // In split-inventory modes privateView exposes only the equipment row.
    // A shared hand or an unobserved equipment layout cannot prove a temp release.
    if(ps.equipHand === true) snapshot.temp = inventory(own.temp);
  }
  return snapshot;
}

/** Check an action already selected by applyQuote. Keep its decision intact if
 * the candidate, quote or visible holder is ambiguous. This never picks an offer. */
export function applyPending(snapshot,cands,index,quote,left,reserve,deployCount){
  if(!Array.isArray(cands) || !Number.isInteger(index) || index < 0 || !cands[index]?.act){
    throw new TypeError('Invalid selected candidate');
  }
  const action = cands[index].act;
  const end = cands.findIndex(c=>c?.act?.kind === 'end');
  const legalEnd = end >= 0 && positive(deployCount);
  const {observed=false, waiting=null, room=null, itemRoom=null, queued=null,
         chess=null, items=null} = snapshot ?? {};
  const pending = {observed,waiting,room,itemRoom,queued,chess,items,proposed:index,
                   legalEnd,base:null,extra:0,limit:null,veto:false};
  const keep = reason => ({index,pending:{...pending,reason}});
  if(observed !== true || typeof waiting !== 'boolean') return keep('unknown');
  if(!waiting) return keep('notBlocked');
  if(!legalEnd) return keep('noEnd');
  if(action.kind !== 'sell' && action.kind !== 'equip') return keep('notTrade');
  const sale = action.kind === 'sell';
  const uid = sale ? action.uid : action.item;
  const kind = sale ? 'chess' : 'item';
  const area = sale ? 'hand' : 'temp';
  if(sale ? room !== -1 || !positive(chess) : itemRoom !== -1 || !positive(items)){
    return keep('differentRow');
  }
  const row = snapshot[area];
  if(!Array.isArray(row) || !row.length || !positive(uid)
      || row.some(p=>!p || !positive(p.uid)) || new Set(row.map(p=>p.uid)).size !== row.length){
    return keep('unknown');
  }
  const slot = row.findIndex(p=>p.uid === uid);
  if(slot < 0 || row[slot].kind !== kind) return keep('notInRow');
  const other = snapshot[sale ? 'temp' : 'hand'];
  if(Array.isArray(other) && other.some(p=>p?.uid === uid)) return keep('unknown');
  if(!validId(row[slot].id) || quote?.evidence?.uid !== uid || quote.evidence.id !== row[slot].id
      || quote.proposed !== index || quote.legalEnd !== true || quote.veto !== false
      || !(sale ? ['sell','sell+award'] : ['equip','equip+grant','equip+award']).includes(quote.name)
      || ![12,26].includes(reserve) || !Number.isFinite(quote.seconds)
      || quote.seconds < reserve + (sale ? 6.2 : 5.8)
      || !Number.isFinite(left) || left <= quote.seconds){
    return keep('unverifiedQuote');
  }
  // One currently blocked pick, even with several choices or further queued
  // batches. The sale/consumption can open one slot. Later effects may refill it.
  const limit = (Math.round(quote.seconds*1000)+OFFER_MS)/1000;
  const veto = left <= limit;
  return {index:veto ? end : index, pending:{...pending,reason:sale ? 'handSale' : 'itemEquip',
          area,slot,uid,id:row[slot].id,base:quote.seconds,extra:OFFER_MS/1000,limit,veto}};
}
