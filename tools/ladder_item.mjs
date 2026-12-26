// Offline only. This takes the Alpha seat *at the pre-action callback*, before
// prepBegin increments steps. An ArkHarness ScreenState alone lacks purchase
// rounds, prep counters, links, lastScore and the preceding combat snapshot.
import {existsSync} from 'node:fs';
import {alpha} from '../lib/models.mjs';
import {version} from '../lib/study.mjs';
import {features} from '../lib/ten-choice.mjs';
import {controller10} from '../lib/ten-control.mjs';
import {rankScore,validateRanker} from '../lib/bond-ranker.mjs';

const mode='mode_single_20';
let loading;
async function loadScorer(){
  // Run in a dedicated offline process. alpha() pins the original feature
  // switches and verifies both weight files before importing the tokenizer.
  const econ=new URL('../.runtime/alpha/training/econ/',import.meta.url);
  if(!existsSync(new URL('versions/v3_1_1/full/vocab.json',econ)))
    throw Error('Missing pinned Alpha vocabulary');
  const {getVersionData}=await import('../.runtime/engine/server/data.js');
  const data=getVersionData(version);
  const adapter=await alpha('alpha_econ',data,null,mode);
  const C=await import(new URL('full/cands.mjs',econ));
  const A=await import(new URL('full/attn/attn.mjs',econ));
  const {VERSION}=await import(new URL('version.mjs',econ));
  if(VERSION!==version||!C.MORPH||!adapter.net.endsWith('/econ-v0.3.1'))
    throw Error('Incompatible Alpha scorer');
  const net=A.loadAttn(adapter.net);
  const tokenize=await A.makeTokenizer({REPO:process.env.SP_REPO,C,V:C.vocab(data)});
  return {A,C,net,tokenize};
}

function matches(state,m,ps){
  const me=state?.self, match=state?.match;
  const v=state?.config?.version;
  if(!me?.shop||!match||!ps?.shop||!ps.bonds||!(ps.board instanceof Map)||
     (v?.id??v)!==version||state.config.modeId!==mode||m?.modeId!==mode||ps.m!==m||
     ps.gd?.config?.version?.id!==version||ps.gd.modeId!==mode||m.phase!=='PREP'||
     m.round!==match.round||m.stageId!==match.stageId||m.bossId!==match.bossId||
     !Array.isArray(match.disabledBonds)||!Array.isArray(m.disabledBonds)||
     match.disabledBonds.length!==m.disabledBonds.length||!m.disabledBonds.every(id=>match.disabledBonds.includes(id))||
     me.playerId!==ps.playerId||me.deployCap!==ps.deployCap||me.deployCount!==ps.deployCount||
     ps.bandId!=='band_bonus'||ps.bandId!==me.bandId||ps.lp!==me.lp||ps.funds!==me.funds||
     !Number.isFinite(ps.lp)||!Number.isFinite(ps.funds)||!Number.isInteger(m.round)||
     me.shop.rewardOffer||me.personalChoice||me.ready||me.alive!==true||
     !['level','upgradePrice','freeRefreshes','frozen'].every(k=>ps.shop[k]===me.shop[k])||
     !Array.isArray(me.shop.slots)||me.shop.slots.length!==ps.shop.slots?.length||
     !me.shop.slots.every((slot,i)=>{
       const q=ps.shop.slots[i];
       if(!slot||!q)return slot===q;
       return slot.kind===q.kind&&slot.id===q.id&&slot.price===ps.priceOf(q)&&
         slot.sold===!!q.sold&&slot.frozen===!!q.frozen;
     })||
     !Array.isArray(me.bonds)||
     !Array.isArray(me.board)||me.board.length!==ps.board.size)return false;
  const bonds=new Map(me.bonds.filter(b=>b&&!b.off).map(b=>[b.bondId,b]));
  for(const [id,b] of Object.entries(ps.bonds)){
    if(!b.count&&!b.active&&!b.layers&&!bonds.has(id))continue;
    if(!['active','layers','count','tier'].every(k=>bonds.get(id)?.[k]===b[k]))return false;
    bonds.delete(id);
  }
  if(bonds.size)return false;
  const seen=new Set();
  function same(p,q,equipped=false){
    if(!p||!q)return p===q;
    const kind=equipped?p.kind??'item':p.kind;
    if(!Number.isSafeInteger(p.uid)||seen.has(p.uid)||p.uid!==q.uid||kind!==q.kind||p.id!==q.id)return false;
    seen.add(p.uid);
    if(kind!=='chess')return true;
    return Number.isInteger(q.boughtRound)&&q.boughtRound>=0&&q.boughtRound<=m.round&&
      Array.isArray(p.items)&&p.items.length===q.items?.length&&p.items.every((x,i)=>same(x,q.items[i],true));
  }
  return ['hand','temp'].every(k=>Array.isArray(me[k])&&me[k].length===ps[k]?.length&&
    me[k].every((p,i)=>same(p,ps[k][i])))&&me.board.every(p=>{
      if(!Number.isInteger(p?.row)||!Number.isInteger(p.col))return false;
      const q=ps.board.get(p.row+','+p.col);
      return q&&same(p,q)&&p.dir===q.dir;
    });
}

function exactContext(m,ps){
  const row=m.arkLastRound, s=ps._up;
  return row?.round===m.round-1&&!row.source&&row.bonds&&row.before?.bonds&&
    typeof m.pool?.has==='function'&&typeof m.bondPlayable==='function'&&m.bannedChess&&m.staticInactiveBonds&&
    ps._econLinks instanceof Map&&ps.offers?.length===0&&
    ['refreshes','steps','buys','sells'].every(k=>Number.isInteger(s?.st?.[k])&&s.st[k]>=0)&&
    ['total','dmg','surv','pen'].every(k=>Number.isFinite(s?.lastScore?.[k]));
}

// Naming an operator is insufficient: two identical cards have different
// UIDs. Refuse ambiguous matches and replacement dialogs for consumables too.
function legalIndex(actions,item,target){
  const ids=[];
  for(const [i,a] of actions.entries())
    if(a?.t==='g.equip'&&a.itemUid===item&&a.targetUid===target&&a.replaceUid==null)ids.push(i);
  return ids.length===1?ids[0]:-1;
}

/**
 * replay.prior is the actual post-court-08 Alpha candidate's act.
 * replay.active/chosen/itemSeen describe the policy BEFORE this decision.
 * Only an exact, legal Strong index can leave this function as a proposal.
 */
export async function itemAdvice({state,actions,best,canAct,replay}, model){
  const old=Number.isInteger(best)&&Array.isArray(actions)&&actions[best];
  if(canAct!==true||old?.t!=='g.equip'||old.replaceUid!=null||state?.match?.round<8||
     state?.match?.round>14||state?.self?.lp<10)return {stage:'outside'};
  const {m,ps,prior,chosen,itemSeen,active}=replay??{};
  if(!m||!ps||!prior||active===undefined||chosen===undefined||itemSeen===undefined)
    return {stage:'incomplete'};
  if(active!==false||chosen!==null||itemSeen!==false)return {stage:'outside'};
  const {itemUid:item,targetUid:target}=old;
  if(prior.kind!=='equip'||prior.item!==item||prior.target!==target||
      legalIndex(actions,item,target)!==best)return {stage:'mismatch'};
  if(!matches(state,m,ps)||!exactContext(m,ps))return {stage:'incomplete'};
  if(model?.version!==version||model.format!=='silver-ten-v1'||model.policy.item?.limit!==.15||
     model.policy.item.rule!==null)throw Error('Expected locked court-10 item policy');
  validateRanker(model.nets.item,features);
  const {A,C,net,tokenize}=await (loading??=loadScorer());
  if(process.env.ECON_MODE!==mode||process.env.SH_MAP_FEAT!=='1'||process.env.SH_ITEM_ROW!=='1'||
     process.env.ECON_OFFER_FEAT!=='1'||process.env.ECON_MERGE_FEAT!=='1'||process.env.SH_POOL_FEAT==='1')
    return {stage:'incomplete'};
  const ctx=C.context(m,ps);
  // Attention uses only state tokens as keys/values. Candidate logits are
  // independent, so retain all targets of this item, in original order.
  const rows=C.enumerate(m,ps,ctx,'econ').filter(c=>c.act.kind==='equip'&&c.act.item===item);
  const i=rows.findIndex(c=>c.act.target===target);
  if(i===-1||rows.length<2)return {stage:'no_candidate'};
  const tk=tokenize(m,ps,ctx,ps._up.st,'econ',ps._up.lastScore,rows);
  if(!tk.tf.every(Number.isFinite)||tk.ptr.some(p=>p.some(k=>k<0)))return {stage:'incomplete'};
  const {logits}=A.forward(net,tk.ti,tk.tf,tk.ptr,rows,tk.tp);
  if(logits.length!==rows.length||!logits.every(Number.isFinite))return {stage:'incomplete'};
  const points={};
  const j=controller10({model},points).pick(m.round,m,ps,rows,logits,i,{});
  const event=points.ten.item;
  if(!event)return {stage:'no_candidate'};
  const info={gap:event.state.x[18],target:event.state.target,scores:{item:rankScore(model.nets.item,event.state.x)}};
  if(!event.plan||j===i)return {stage:'declined',...info};
  const alt=rows[j].act.target;
  const index=legalIndex(actions,item,alt);
  const recipient=ps.find(alt)?.piece;
  if(index<0||!recipient||recipient.items.length>=ps.gd.equipSlots(recipient.id))
    return {stage:'unavailable',...info};
  return {stage:'selected',plan:'item',reason:'item',index,...info};
}
