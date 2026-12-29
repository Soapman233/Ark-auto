// Offline simulator only. Supply a *new* selector for each match. The input
// consists only of the currently displayed options and the first proposal.
const keys=['buy','kjerag','held','on','otherOn','angleOn','free','level','funds',
  'hp','round','clock','price','replaceSale','replaceRefresh'];
const order=['win','hidden','alive','formed'];
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&b.every((k,i)=>a[i]===k);
const vector=v=>Array.isArray(v)&&v.length===4&&v.every(Number.isFinite);

export function bondRouter(model){
  if(model?.offline!==true||model.verifiedLive!==false||model.canClick!==false||
     model.deployable!==false||!same(model.targets,order)||!same(model.features,keys)||
     !vector(model.bias)||!Array.isArray(model.coef)||model.coef.length!==keys.length||
     !model.coef.every(vector))throw Error('Invalid offline routing weights');
  let choice=null;
  return (p,view,original,clock)=>{
    if(choice!==null)return choice;
    if(!p)return null;
    const k=p.bond==='kjeragShip';
    if(view?.style!=='xiexu'||!['field','buy'].includes(p.kind)||(!k&&p.bond!=='siracusaShip')||
       !Array.isArray(view.board)||!['sell','refresh','buy','field'].includes(original?.kind))
      throw Error('Invalid routing observation');
    const x=[+(p.kind==='buy'),+k,p.held/3,p.on/2,
      view.counts?.[k?'siracusaShip':'kjeragShip']/3,+view.board.some(q=>q.name==='角峰'),
      (view.cap-view.deploy)/8,view.level/4,Math.min(12,view.funds)/12,view.lp/24,
      clock.round/10,(clock.left-clock.reserve)/75,p.price/5,+(original.kind==='sell'),+(original.kind==='refresh')];
    if(!x.every(Number.isFinite))throw Error('Non-finite input');
    const delta=model.bias.map((b,i)=>b+x.reduce((s,v,j)=>s+v*model.coef[j][i],0));
    if(!vector(delta))throw Error('Non-finite output');
    const [main,hidden,alive,formed]=delta;
    choice=main>0&&alive>=0&&main+.25*hidden+.5*alive+.25*formed>0;
    return choice;
  };
}
