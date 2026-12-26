// Applies to a specialist proposal BEFORE the first input. The rank score
// is unchanged. No post-action observation or game outcome is available here.
const finite=Number.isFinite;
// Freeze is a verified AlphaArk action. The desktop clock and four-seat
// simulator both use 5.9 s for it when there are no measured samples.
const costs={sell:6.2,field:3.5,bench:3.5,equip:5.8,refresh:4.5,level:5.2,end:0,offer:5.9,freeze:5.9};

// Cold-start PrepClock.layout_reserve(), exclusive of its ready reserve.
export const layoutSeconds=steps=>steps===0?0:(40+31*(steps-1))/10;
export function mergeBuy(ps,act){
  if(act?.kind!=='buy')return false;
  const slot=ps.shop.slots[act.idx];
  return slot?.kind==='chess'?!!ps.completesChessMerge(slot.id):null;
}
export function positions(ps){
  return new Map([...ps.board].filter(([,p])=>p.kind==='chess')
    .map(([key,p])=>[p.uid,key+'|'+(p.dir??'RIGHT')]));
}
// A tile and a turn changed by a single drag count once. Extra steps to
// break cycles are not visible in the final placement, so this is a bound.
export function placementDelta(start,end){
  if(!start||start.size!==end.size)return null;
  let count=0;
  for(const [uid,tile] of end){
    if(!start.has(uid))return null;
    count+=Number(start.get(uid)!==tile);
  }
  return count;
}

export function assess(s,proposal){
  const {kind,left,reserve,action,merge,old,oldCount,name,damage,power,cost}=proposal;
  const reasons=[];
  let seconds=null;
  if(!['court','leithanien'].includes(s?.id)||!Array.isArray(s?.core)||!s.core.length||
    !['protect','buy','offer','clear','aim'].includes(kind)||!name)reasons.push('unknownProposal');
  const prior=proposal.priorMoves??0;
  if(!Number.isSafeInteger(prior)||prior<0)reasons.push('unknownPriorMoves');
  const extra=n=>Math.round((layoutSeconds(prior+n)-layoutSeconds(prior))*10)/10;
  if(kind==='clear'){
    seconds=extra(2);
    if(!old||old===name||!Number.isSafeInteger(oldCount)||oldCount<1||
        ![power,damage,cost].every(finite)||cost<0)reasons.push('unknownReplacement');
    else if(s?.core?.includes(old)){
      if(oldCount===1)reasons.push('lastCore');
      if(damage<0||power<0||cost>0)reasons.push('weakerCoreSwap');
    }
  }else if(kind==='aim')seconds=extra(1);
  else if(action==='buy'&&typeof merge==='boolean')seconds=merge?27:12.1;
  else if(Object.hasOwn(costs,action))seconds=costs[action];
  if(kind==='buy'&&action!=='buy'||kind==='offer'&&action!=='offer')reasons.push('actionMismatch');
  if(!finite(left)||![12,26].includes(reserve)||!finite(seconds))reasons.push('noBudget');
  else if(left<=reserve+seconds)reasons.push('readyReserve');
  return {...proposal,seconds,reasons,allow:reasons.length===0};
}

export function createGuard(style,remaining){
  const checks=[];
  let layoutRound=-1,moves=0;
  const time=m=>{
    if(layoutRound!==m.round){layoutRound=m.round;moves=0;}
    const {left,reserve}=remaining();
    return {left:Math.floor((left-layoutSeconds(moves))*1000+1e-7)/1000,reserve,priorMoves:moves};
  };
  function allow(m,ps,q,base,candidate){
    const action=candidate?.kind;
    let old,oldCount,merge;
    if(q.kind==='clear'){
      const field=[...ps.board.values()].filter(p=>p.kind==='chess');
      const name=p=>ps.gd.chess(p.id).name;
      const dropped=field.find(p=>p.uid===q.out);
      if(dropped&&name(dropped)===q.old){
        old=q.old;oldCount=field.filter(p=>name(p)===old).length;
      }
    }else if(action==='buy'){
      merge=mergeBuy(ps,candidate);
    }
    const result=assess(style,{round:m.round,kind:q.kind,name:q.n,old,oldCount,action,merge,
      damage:q.damage,power:q.power,cost:q.cost,...time(m)});
    checks.push(result);
    if(result.allow&&!candidate)moves+=q.kind==='clear'?2:1;
    return result.allow;
  }
  // finishCourt can rearrange up to five pieces. Never start that sequence
  // with only enough budget to execute its first move.
  function formation(m){
    const {left,reserve}=time(m);
    return finite(left)&&left>reserve+layoutSeconds(moves+5)-layoutSeconds(moves);
  }
  return {allow,formation,checks};
}
