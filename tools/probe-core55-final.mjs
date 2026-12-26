// Offline-only retest of an observable R14→15 formation-preserving end proposal.
// No UIDs in the decision itself. Requires a fresh, complete seat-local view.
export const supported=['sargon','assist','vision','court'];
export function decide(s,x){
  if(!supported.includes(s.id)||!x.prior||x.prior.round!==14||x.prior.formed!==true||x.round!==15||
     x.formed!==true||x.lp<8||x.count!==x.cap||x.count<4||x.tempEmpty!==true||x.offers!==0||
     x.cutoff!==false||x.canEnd!==true||!Number.isFinite(x.left)||x.left<x.reserve+7||
     !['sell','bench'].includes(x.action)||!x.drop?.name||!Array.isArray(x.drop.bonds))return;
  const hand=s.id==='vision';
  if(x.drop.area!=='board'&&!(hand&&x.drop.area==='hand'))return;
  if(hand&&x.action==='bench')return;
  const group=hand?x.board.concat(x.hand):x.board;
  const n=x.drop.name;
  if(group.filter(k=>k===n).length!==1)return;
  const remaining=s.core.filter(k=>k!==n&&group.includes(k));
  if(s.id==='vision')return s.core.includes(n)&&remaining.length<2?'hand-and-board':undefined;
  if(s.id==='assist'&&n==='帕拉斯'||s.id==='court'&&s.core.includes(n))return 'required';
  if(s.id==='sargon'&&s.core.includes(n)&&(remaining.length<2||!remaining.some(t=>['佩佩','鸿雪'].includes(t))))return 'core';
  // A non-core support can be the last member needed to keep a bond active.
  const auxiliary={sargon:'swiftShip',assist:'skillfulShip'}[s.id];
  for(const id of [s.main,auxiliary].filter(Boolean)){
    const b=x.bonds[id];
    if(b?.active===true&&b.threshold>0&&b.count===b.threshold&&x.drop.bonds.includes(id))return 'threshold-'+id;
  }
}
