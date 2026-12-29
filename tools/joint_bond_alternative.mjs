// Compare the top non-removal choice with ending preparation immediately.
// This never overwrites scores, retries a removal or bypasses the existing quotes.
export function alternative(candidates, scores, stop, left, reserve, costs, check){
  if(candidates?.[stop]?.act?.kind!=='end'||!Array.isArray(candidates)||
     scores?.length!==candidates.length||typeof check!=='function')throw Error('Invalid choice');
  if(!Number.isFinite(left)||!Number.isFinite(reserve)||reserve<=0||!scores.every(Number.isFinite))
    throw Error('Invalid comparison');
  const ordered=Array.from(scores,(_,i)=>i).sort((a,b)=>scores[b]-scores[a]||a-b);
  for(const index of ordered){
    const kind=candidates[index]?.act?.kind;
    if(index===stop)break;
    if(!['buy','refresh','field','level','equip'].includes(kind))continue;
    const cost=costs[kind];
    if(!Number.isFinite(cost)||cost<=0||left<=reserve+Math.max(7,cost))continue;
    const accepted=check(index);
    if(accepted?.index===index&&accepted.pending?.veto===false&&
       (!['buy','equip'].includes(kind)||accepted.quote?.veto===false))return accepted;
  }
  return check(stop);
}
