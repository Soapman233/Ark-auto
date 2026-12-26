// Run inside the joint AlphaArk bridge, while the original legal candidates,
// simulator shadow, and logits still exist. No device operations here.
import {econ,input,desktopPick} from './desktop_squad_rules.mjs';
import {suggest} from './desktop_alliance.mjs';

export function propose(req,m,ps,candidates,logits,best) {
  const plan=req.squad10;
  if(!plan||!['econ','offer'].includes(req.phase))return;
  const {style:s,previousLp}=plan;
  const preview=plan.plan==='alliance-13';
  if (m.gd.modeId!==req.state.config.modeId||m.round!==req.state.match.round||
      (preview?(m.gd.modeId!=='mode_multi_abyss'||ps.bandId!=='band_bonus'):
        (!Number.isSafeInteger(previousLp)||previousLp<1||ps.bandId!==s.commander))||
      !m.bondPlayable(s.main))return {skip:'context'};
  const names=new Set([...m.pool.entries.keys()].map(id=>m.gd.chess(id).name));
  if(!s.core.every(n=>names.has(n)))return {skip:'pool'};
  const ctx={steps:plan.steps,total:plan.total,purchases:plan.purchases,
    sold:new Set(plan.sold),turn:req.stats.steps+1};
  const original=plan.biased?best:desktopPick(s,ps,candidates,best,ctx.sold);
  // Respect the desktop's same-cost guard, which has its own screen checks.
  if(original!==best)return {skip:'preference'};
  if(preview){
    const q=suggest(s,m,ps,candidates,logits,best,ctx.sold);
    if(!q)return {skip:'noProposal'};
    const seconds={buy:12.1,field:5,offer:27,end:6.8}[q.action.kind];
    if(!Number.isFinite(seconds)||!(plan.available>=seconds))return {skip:'clock'};
    return {...q,originalIndex:best,selectedIndex:q.index,round:m.round,style:s.id,phase:req.phase};
  }
  const q=econ(s,m,ps,candidates,logits,best,ctx);
  if(!q)return {skip:'noProposal'};
  if(q.i===best||!candidates[q.i])return {skip:'noAlternative'};
  const action=candidates[q.i].act;
  q.gap=Math.min(20,logits[best]-logits[q.i]);
  const x=input(s,m,ps,q,[{lp:previousLp}]);
  const probability=Math.exp(logits[q.i]-logits[best])/
    Array.from(logits).reduce((t,v)=>t+Math.exp(v-logits[best]),0);
  return {kind:q.kind,name:q.n,action,x,probability,originalIndex:best,selectedIndex:q.i,
          round:m.round,style:s.id,phase:req.phase};
}
