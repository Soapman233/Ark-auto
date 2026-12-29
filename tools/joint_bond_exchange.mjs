// Offline two-step curriculum. Bench and field each require a new, legal action.
// Nothing is queued for execution by a desktop worker.
const groups=['kjeragShip','siracusaShip'];
const id=n=>Number.isSafeInteger(n)&&n>0;
const card=p=>p&&id(p.uid)&&typeof p.name==='string'&&!!p.name&&typeof p.id==='string'&&!!p.id&&
    Array.isArray(p.bonds)&&typeof p.golden==='boolean';
const count=(pieces,k)=>new Set(pieces.filter(p=>p.bonds.includes(k)).map(p=>p.name)).size;
const known=(pieces,k,core)=>Math.min(count(pieces,k),pieces.some(p=>p.bonds.includes(k)&&
    (k===groups[0]?p.name==='角峰':core.includes(p.name)&&p.name!=='角峰'))?3:2);
const match=(a,b)=>a&&b&&a.uid===b.uid&&a.id===b.id&&a.name===b.name;
export function exchange(style,roster,cands,scores,index,ctx){
  const q=ctx?.pending, base=cands?.[index]?.act;
  if(style?.id!=='xiexu'||!Array.isArray(style.core)||roster?.style!==style.id||
    ctx?.phase!=='econ'||ctx.veto!==false||!id(ctx.round)||ctx.round>10||
    !Array.isArray(ctx.history)||!Array.isArray(ctx.disabled)||groups.some(k=>ctx.disabled.includes(k))||
    !Array.isArray(cands)||!base||scores?.length!==cands.length||!scores.every(Number.isFinite)||
    !Number.isFinite(ctx.left)||!Number.isFinite(ctx.reserve)||ctx.reserve<=0||ctx.left<=ctx.reserve+7||
    q?.observed!==true||q.waiting!==false||q.queued!==0||q.chess!==0||q.items!==0||
    q.legalEnd!==true||q.veto!==false||!id(roster.cap)||!id(roster.deploy)||
    !Array.isArray(roster.board)||!Array.isArray(roster.hand)||roster.board.length!==roster.deploy)return null;
  const {board,hand}=roster, pieces=[...board,...hand.filter(p=>p!==null)];
  if(!pieces.every(card)||new Set(pieces.map(p=>p.uid)).size!==pieces.length||
      groups.some(k=>roster.counts?.[k]!==count(board,k)))return null;
  const progress=arr=>groups.reduce((a,k)=>a+known(arr,k,style.core),0);
  const prior=ctx.history.at(-1);
  const plan=prior?.exchange;
  if(plan?.kind==='bench'){
    if(prior.round!==ctx.round||prior.selected?.kind!=='bench'||prior.selected.uid!==plan.out.uid||
       !match(hand[plan.slot],plan.out)||roster.deploy+1!==roster.cap||roster.cap!==prior.roster.cap||
       !hand.some(p=>match(p,plan.incoming))||!board.every(p=>prior.roster.board.some(t=>match(t,p)))||
       progress(board)!==plan.before||progress([...board,plan.incoming])<=plan.before)return null;
    const options=cands.flatMap(({act},i)=>act.kind==='field'&&act.uid===plan.incoming.uid?[i]:[]);
    const to=cands[options[0]]?.act.to;
    if(options.length!==1||to?.area!=='board'||![to.row,to.col].every(n=>Number.isInteger(n)&&n>=0))return null;
    return {...plan,kind:'field',index:options[0]};
  }
  if(ctx.history.some(r=>r.exchange)||ctx.left<=ctx.reserve+10.5||roster.deploy!==roster.cap||
     !['sell','refresh','bench'].includes(base.kind)||progress(pieces)<4||!id(roster.level)||roster.level>4)return null;
  const moved=new Set(ctx.history.filter(r=>['bench','field'].includes(r.selected.kind)).map(r=>r.selected.uid));
  const before=progress(board);
  const incoming=hand.filter(p=>p&&!moved.has(p.uid)&&progress([...board,p])>before)
      .sort((a,b)=>Number(style.core.includes(b.name))-Number(style.core.includes(a.name))||
                   Number(b.golden)-Number(a.golden)||b.tier-a.tier||a.uid-b.uid)[0];
  if(!incoming)return null;
  const options=[];
  for(const [i,{act}] of cands.entries()){
    if(act.kind!=='bench'||act.to?.area!=='hand'||!Number.isSafeInteger(act.to.idx)||
       act.to.idx<0||hand[act.to.idx]!==null||moved.has(act.uid))continue;
    const out=board.find(p=>p.uid===act.uid);
    if(!out||out.golden||style.core.includes(out.name)||out.bonds.some(k=>groups.includes(k)))continue;
    options.push({kind:'bench',index:i,out,incoming,slot:act.to.idx,before});
  }
  return options.sort((a,b)=>scores[b.index]-scores[a.index]||a.index-b.index)[0]??null;
}
