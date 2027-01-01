// Narrow extension for the joint controller's dedicated Node process only.
// Remove unexecutable full-hand purchases before tokenizing the remaining moves.
// The bridge on disk and the solo backend are unchanged.
import {registerHooks} from 'node:module';
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {propose} from './desktop_squad.mjs';
export {desktopPairEvidence} from './desktop_pair_evidence.mjs';

const dice='chess_item_5_06_e_a';
const openingModes=new Set(['mode_multi_funny','mode_multi_normal','mode_multi_hard','mode_multi_abyss']);
const kit=new URL('../.runtime/ark-full/ArkHarness/',import.meta.url);
const adapter=new URL('bridge/alpha_ark.mjs',kit);
const entry=new URL('bridge/sidecar.mjs',kit);
const expected='a6750a6c713d4201b69691caeaee679bc59a996a0332da6c51fc192fc40aefdf';

// The JS enumerator admits a third copy even with no free slot. The engine
// checks handSlot before merging, so that purchase would fail with HAND_FULL.
export function hasPurchaseSpace(req,ps,slot,index){
  if(req.phase!=='econ'||!req.state.config?.modeId?.startsWith('mode_multi_'))return true;
  if(req.jointCandidateGuard===true && req.jointSpentSlots?.includes(index))return false;
  if(slot?.kind!=='chess')return true;
  const room=ps.handSlot('chess');
  return Number.isInteger(room)&&room>=0;
}

// A beacon sends away the operator. Filter before tokenization so the same
// inference can still pick another operator or a different economic action.
export function canUseEquipment(req,act){
  if(req.jointCandidateGuard!==true||req.phase!=='econ'||!req.state.config?.modeId?.startsWith('mode_multi_'))return true;
  const rack=req.state.self.temp.slice(0,5);
  const id=rack.find(p=>p?.uid===act.item)?.id;
  if(id==='chess_item_4_15_e_a'||id==='chess_item_4_15_e_b'){
    const own=req.state.self;
    const recipient=[...own.hand,...own.board].find(p=>p?.uid===act.target);
    return own.temp.length===5&&recipient?.kind==='chess'&&Array.isArray(recipient.items)
      &&recipient.items.length<2&&act.replace==null
      &&(id.endsWith('_a')||(Number.isInteger(own.shop.level)&&own.shop.level>=4&&rack.includes(null)));
  }
  if(!rack.some(p=>p?.uid===act.item&&p.id==='chess_item_5_02_e_a'))return true;
  return Array.isArray(req.jointBeaconTargets)&&req.jointBeaconTargets.includes(act.target);
}

// The same function is used by the four-seat comparison. The caller has
// already checked that scores are finite and in original candidate order.
export function selectExecutable(candidates,logits,best,lookup){
  const original=candidates[best]?.act;
  const unsupported=a=>a?.kind==='equip'&&lookup(a.item)===dice;
  if(!unsupported(original))return null;
  let chosen=-1,blocked=0;
  for(let i=0;i<candidates.length;i++){
    if(unsupported(candidates[i].act)){blocked++;continue;}
    if(chosen<0||logits[i]>logits[chosen])chosen=i;
  }
  if(chosen<0)throw Error('No executable candidate for this command draft');
  const max=logits[best];
  let denominator=0;
  for(const x of logits)denominator+=Math.exp(x-max);
  return {index:chosen,action:candidates[chosen].act,probability:Math.exp(logits[chosen]-max)/denominator,
    candidateGuard:{reason:'commandChoice',itemId:dice,itemUid:original.item,original,blocked,
      originalIndex:best,selectedIndex:chosen,originalProbability:1/denominator}};
}

export function chooseForDesktop(req,candidates,logits,best){
  if(req.jointCandidateGuard!==true||req.phase!=='econ'||!req.state.config?.modeId?.startsWith('mode_multi_'))return null;
  // Do not regenerate actions with fictitious funds or run the model twice.
  // Rank the already legal placements before the adapter updates its counters.
  const leftMs=req.jointOpeningMs, original=candidates[best]?.act;
  const plan=req.jointOpeningBudget, floor=plan?.limits?.[original?.kind];
  const key=original?.kind==='buy'?'buy:'+original.idx:original?.kind;
  const timing=plan?.timings?.[key];
  const budgetMs=timing?timing.reserveMs+timing.moveMs:floor;
  if(Number.isInteger(leftMs)&&leftMs>5000&&Number.isInteger(floor)&&Number.isInteger(budgetMs)
      &&budgetMs>=floor&&leftMs<=budgetMs
      &&['buy','refresh','equip'].includes(original.kind)
      &&(original.kind!=='equip'||plan.itemUids.includes(original.item))
      &&openingModes.has(plan.modeId)&&plan.modeId===req.state.config.modeId
      &&['adb','pc'].includes(plan.device)&&req.state.self.deployCount===0
      &&[1,2,3].includes(req.state.match?.round)){
    let index=-1,fieldCount=0,denominator=0;
    for(let i=0;i<candidates.length;i++){
      denominator+=Math.exp(logits[i]-logits[best]);
      if(candidates[i].act?.kind!=='field')continue;
      fieldCount++;
      if(index<0||logits[i]>logits[index])index=i;
    }
    if(index<0)throw Error('No legal first deployment before the action cutoff');
    return {action:candidates[index].act, probability:Math.exp(logits[index]-logits[best])/denominator,
      openingGuard:{leftMs,budgetMs,modeId:plan.modeId,device:plan.device,fieldCount,original,...(timing?{timing}:{}),
        originalIndex:best,selectedIndex:index,originalProbability:1/denominator}};
  }
  return selectExecutable(candidates,logits,best,uid=>{
    const held=req.state.self.temp.slice(0,5).filter(p=>p?.uid===uid&&p.kind==='item');
    if(held.length!==1||!held[0].id)throw Error('Ambiguous equipment UID');
    return held[0].id;
  });
}

export function squadProposal(req,m,ps,candidates,logits,best){
  if(!req.squad10)return;
  try{return propose(req,m,ps,candidates,logits,best);}
  catch{return {skip:'unavailable'};}
}

// This is a fallback for one blocked offer, not a second inference. The
// native bridge has already assigned each executable field its legal tile.
export function shopField(req,candidates,logits,best){
  const own=req.state.self,original=candidates[best].act;
  const fill=req.jointFillBeforeRemoval===true;
  const previewBuy=fill&&req.squad10?.plan==='alliance-13'&&original.kind==='buy'&&
    req.state.config.modeId==='mode_multi_abyss'&&own.bandId==='band_bonus';
  if(req.jointCandidateGuard!==true||req.phase!=='econ'||(req.squad10&&!previewBuy)||
      !openingModes.has(req.state.config.modeId))return;
  if(fill){
    if(req.jointShopField||!(own.deployCount>0&&own.deployCount<own.deployCap))return;
    if(original.kind==='buy'){
      const slot=own.shop?.slots?.[original.idx];
      if(!Number.isInteger(original.idx)||slot?.sold!==false||slot.kind!=='chess'||
          !Number.isInteger(slot.price)||!(slot.price>0&&slot.price<=own.funds))return;
    }else if(!['bench','sell'].includes(original.kind)||
        !own.board.some(p=>p?.kind==='chess'&&p.uid===original.uid))return;
  }else if(!Array.isArray(req.jointShopField)||original.kind!=='buy'||
      !req.jointShopField.includes(original.idx)||own.deployCap!==8||own.deployCount!==7)return;
  let selected=-1,fields=0,sum=0,end=-1;
  const placements=[];
  for(let i=0;i<candidates.length;i++){
    sum+=Math.exp(logits[i]-logits[best]);
    if(candidates[i].act.kind==='end')end=i;
    if(candidates[i].act.kind!=='field')continue;
    fields++;
    if(fill)placements.push(i);
    if(selected<0||logits[i]>logits[selected])selected=i;
  }
  if(selected<0){
    if(fill)return;
    const held=own.hand.filter(Boolean);
    if(end<0||held.length!==1||held[0].kind!=='chess'||!req.benched.includes(held[0].uid))return;
    selected=end;
  }
  const index=fill?placements.map(i=>({i,act:candidates[i].act,p:Math.exp(logits[i]-logits[best])/sum})):undefined;
  return {originalIndex:best,selectedIndex:selected,fields,index,action:candidates[selected].act,
    probability:Math.exp(logits[selected]-logits[best])/sum};
}

if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===entry.href){
  const original='  return { value, probability, action: candidates[logits.indexOf(max)].act, count: candidates.length };';
  // Bind the pre-guard shortlist to the same response even if a clock, dice or
  // deployment guard changes the command. This never authorizes an input.
  const extension=[
    "  const pairEvidence=req.jointCandidateGuard===true && req.phase==='econ' &&",
    "    req.state.config?.modeId?.startsWith('mode_multi_') && modern(req.path)",
    '    ? desktopPairEvidence(candidates,logits,logits.indexOf(max)) : null;',
    '  const selectAction=()=>{',
    '  const alternative=chooseForDesktop(req,candidates,logits,logits.indexOf(max));',
    '  if(alternative)return {value,count:candidates.length,probability:alternative.probability,',
    '    action:alternative.action,candidateGuard:alternative.candidateGuard,openingGuard:alternative.openingGuard};',
    '  if(req.squad10)return {value,probability,action:candidates[logits.indexOf(max)].act,count:candidates.length,',
    '    squadProposal:squadProposal(req,m,ps,candidates,logits,logits.indexOf(max)),',
    '    fieldBackup:req.jointFillBeforeRemoval?shopField(req,candidates,logits,logits.indexOf(max)):undefined};',
    '  if(req.jointFillBeforeRemoval)return {value,probability,action:candidates[logits.indexOf(max)].act,count:candidates.length,',
    '    fieldBackup:shopField(req,candidates,logits,logits.indexOf(max))};',
    '  if(req.jointShopField)return {value,probability,action:candidates[logits.indexOf(max)].act,count:candidates.length,',
    '    shopBackup:shopField(req,candidates,logits,logits.indexOf(max))};',
    original,
    '  };',
    '  const result=selectAction();',
    '  return pairEvidence ? {...result,pairEvidence} : result;'
  ].join('\n');
  registerHooks({load(url,ctx,next){
    const result=next(url,ctx);
    if(url!==adapter.href)return result;
    const source=Buffer.from(result.source);
    if(createHash('sha256').update(source).digest('hex')!==expected||source.toString().split(original).length!==2)
      throw Error('Joint candidate adapter and local AlphaArk bridge differ');
    const prelude='import {chooseForDesktop,squadProposal,shopField,hasPurchaseSpace,canUseEquipment,desktopPairEvidence} from '+JSON.stringify(import.meta.url)+';\n';
    const native = 'import {modern,run040,score040} from ' +
      JSON.stringify(new URL('./desktop_alpha040.mjs', import.meta.url).href) + ';\n';
    const code = source.toString().replace(original,extension)
      // Preserve the original destination order, legality and ownership checks.
      // Restrict only a new hand-to-board move. Never change the model's map.
      .replace('function destination(ps, uid, tiles) {','function destination(ps, uid, tiles, avoid) {')
      .replace('for (const key of Object.keys(tiles)) {', '$&\n    if (avoid?.includes(key)) continue;')
      .replace('destination(ps, act.uid, deployTiles);',
        'destination(ps, act.uid, deployTiles, req.jointCandidateGuard===true ? req.jointAvoidField : undefined);')
      .replace("case 'link': case 'skipOffer': return false;", "$&\n        case 'equip': return canUseEquipment(req,act);")
      .replace("case 'sell': {", "$&\n          if(req.jointCandidateGuard===true&&req.jointBeaconProtected?.includes(act.uid))return false;")
      .replace('return prices.has(ps.shop.slots[act.idx]);',
        'return prices.has(ps.shop.slots[act.idx]) && hasPurchaseSpace(req,ps,ps.shop.slots[act.idx],act.idx);')
      .replace('net: A.loadAttn(path)', 'net: modern(path) ? null : A.loadAttn(path)')
      .replace('export async function predict(', 'async function evaluate(')
      .replace('A.forward(net, ti, tf, ptr, candidates)',
        'net ? A.forward(net, ti, tf, ptr, candidates) : await score040({m,ps}, V, C, ti, tf, ptr, candidates)');
    return {...result,source:prelude+native+code+
      '\nexport function predict(E,sh,req){return modern(req.path) ? run040(E,sh,req,evaluate) : evaluate(E,sh,req);}\n'};
  }});
}
