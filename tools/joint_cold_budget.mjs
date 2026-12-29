// Offline four-seat estimates. Quotes include the ready reserve; they are not
// elapsed costs. No timer history, PC-specific surcharge or future offers.
import {readFileSync} from 'node:fs';

const awards = JSON.parse(readFileSync(new URL('../client/data/joint-reserves.json', import.meta.url)));
const costs = new Map(Object.entries({
  buy:12.1, 'buy+merge':27, sell:6.2, move:3.5, equip:5.8, refresh:4.5,
  level:5.2, end:6.8, ready:0, ...awards.costs,
}));
const validId = id => typeof id === 'string' && id.length > 0;
const floor = boss => boss ? 26 : 12;
const quote = (name,boss,evidence) => ({name, seconds:floor(boss)+(costs.get(name) ?? 5.9), evidence});

// The native ledger includes overflow in temp. Nothing is taken from other
// seats, the match's pool, reward queues or RNG.
function owned(ps){
  if(!(ps?.board instanceof Map) || !Array.isArray(ps.hand) || !Array.isArray(ps.temp)) return null;
  return [...ps.board.values(), ...ps.hand, ...ps.temp].filter(Boolean);
}

function award(ps,action,boss){
  const equip = action.kind === 'equip';
  const uid = equip ? action.item : action.uid;
  const found = Number.isSafeInteger(uid) ? owned(ps)?.filter(p=>p.uid===uid) : null;
  const p = found?.length === 1 ? found[0] : null;
  const id = validId(p?.id) && p.kind === (equip ? 'item' : 'chess') ? p.id : null;
  const evidence = {uid:Number.isSafeInteger(uid) ? uid : null, id};
  if(!id || (equip ? awards.rewardItems : awards.rewardSales).includes(id)){
    return quote(action.kind+'+award',boss,{...evidence, reason:id ? 'reward' : 'unknown'});
  }
  return quote(equip && awards.grantItems.includes(id) ? 'equip+grant' : action.kind,boss,evidence);
}

function pending(ps,pieces,main,tier){
  const found = new Set();
  for(const p of pieces){
    if(p.kind !== 'chess' || !validId(p.id)) continue;
    if(tier !== undefined && ps.gd.tierOf(p.id) !== tier) continue;
    const other = ps.gd.baseIdOf(p.id);
    if(other !== main && !found.has(other) && ps.completesChessMerge(p.id)) found.add(other);
  }
  return found.size;
}

function purchase(ps,index,boss){
  const bonus = ps?.bandId === awards.extraMergeBand;
  const slot = Number.isSafeInteger(index) && index >= 0 ? index : null;
  const card = slot !== null && Array.isArray(ps?.shop?.slots) ? ps.shop.slots[slot] : null;
  const id = validId(card?.id) ? card.id : null;
  const unknown = () => quote(bonus || !validId(ps?.bandId) ? 'buy+bonus' : 'buy+merge',
                             boss,{slot,id,reason:'unknown'});
  if(!id || card.sold !== false) return unknown();
  if(card.kind === 'item') return quote('buy',boss,{slot,id,reason:'item'});
  const gd = ps.gd;
  const pieces = owned(ps);
  if(card.kind !== 'chess' || !pieces || !validId(ps.bandId) || !gd?.chess?.(id) ||
     typeof gd.mergeCount !== 'function' || typeof gd.baseIdOf !== 'function' ||
     typeof ps.completesChessMerge !== 'function' || typeof ps.countCopies !== 'function') return unknown();
  // Match's methods use the same ordinary-copy grouping, golden form and
  // per-card merge requirements as the desktop ledger.
  const base = gd.baseIdOf(id);
  const need = gd.mergeCount(id);
  const copies = ps.countCopies(base);
  const merge = ps.completesChessMerge(id);
  if(typeof merge !== 'boolean' || !validId(base) || !Number.isInteger(need) || need < 0 ||
     !Number.isInteger(copies) || copies < 0) return unknown();
  const evidence = {slot,id,base,copies,need};
  if(!merge) return quote('buy',boss,evidence);
  const otherPairs = pending(ps,pieces,base);
  const pairsNeeded = bonus ? 1 : 2;
  return quote(otherPairs >= pairsNeeded ? 'buy+bonus' : 'buy+merge',boss,
               {...evidence,otherPairs,pairsNeeded});
}

/** Desktop PrepClock.reserve on the first command, using native c.act names. */
export function coldBudget(ps,action,boss){
  if(typeof boss !== 'boolean' || !validId(action?.kind)) throw new TypeError('Expected an action and a boss flag');
  const k = action.kind;
  if(k === 'buy') return purchase(ps,action.idx,boss);
  if(k === 'equip' || k === 'sell') return award(ps,action,boss);
  return quote(k === 'field' || k === 'bench' ? 'move' : k,boss,{});
}

/** Additional joint-mode quote from desktop_resolution.merge_window.
 * disabled must include both the disabled and mode-inactive bonds. */
export function jointBudget(ps,action,boss,disabled=[]){
  const budget = coldBudget(ps,action,boss);
  const {name,evidence} = budget;
  evidence.window = null;
  if(action.kind !== 'buy' || ps?.bandId !== awards.extraMergeBand ||
     (name !== 'buy+merge' && name !== 'buy+bonus') || evidence.reason === 'unknown') return budget;
  const level = ps.shop.level;
  if(!Number.isInteger(level) || level < 1) return budget;
  const {tierOffset=1,maxTier=6} = ps.gd.rewardOffer?.() ?? ps.gd.economy?.rewardOffer ?? {};
  const tier = Math.min(level+tierOffset,maxTier);
  const merge = name === 'buy+merge';
  if(merge ? tier !== 2 || disabled.includes('miraShip')
           : pending(ps,owned(ps),evidence.base,tier) < 2) return budget;
  const price = merge ? 32.9 : 44.7;
  evidence.window = {slot:evidence.slot, reason:merge ? 'twoCopies' : 'twoPairs',
                     tier,base:costs.get(name),price};
  return {name,seconds:floor(boss)+price,evidence};
}
