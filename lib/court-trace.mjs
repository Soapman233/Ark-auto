// One offline match at a time per worker. Keep the engine's return value,
// including any bonus and the final 999 cap, rather than the requested gain.
let running=false;
const add=(group,key,n)=>{group[key]=(group[key]??0)+n;};

export async function startCourtTrace() {
  const {Battle}=await import('../.runtime/engine/server/sim/Battle.js');
  const {layersUsed}=await import('../.runtime/engine/server/sim/content/support/index.js');
  if(running) throw Error('同一线程内已有战斗叠层记录');
  const original=Battle.prototype.addLayers;
  const rounds={};
  let round, pending, stopped=false;

  // gainLayers updates the per-garrison cap ledger *after* addLayers returns.
  // Compare that ledger on the next receipt, round change or stop. This
  // distinguishes self and rear even when both have the same active bond.
  function flush(){
    if(!pending) return;
    const {row,name,n,used,rear,self}=pending;
    pending=null;
    const behind=used(237)>rear, own=used(49)>self;
    add(behind===own?row.other:behind?row.rear:row.self,name,n);
  }

  Battle.prototype.addLayers=function(...args){
    flush();
    const n=original.apply(this,args);
    if(!(n>0) || !round || this.round!==round || this.opts?.quiet ||
       !/^(?:n:.+|b\d+)$/.test(this.fieldId)) return n;
    const [,bond,,reason,opts]=args;
    const name=this.data?.rawBond?.(bond)?.name??bond;
    const row=rounds[round];
    add(row.all,name,n);
    const source=opts?.source;
    if(source?.kind==='op' && (source.name??source.def?.name)==='佩佩'){
      add(row.pepe,name,n);
      if(reason==='garrison'){
        flush();
        const variant=source.def?.golden?'b':'a';
        const used=id=>layersUsed(this,`gar:garrison_${id}_${variant}:${source.id}`,bond);
        pending={row,name,n,used,rear:used(237),self:used(49)};
      }else add(row.other,name,n);
    }
    return n;
  };
  running=true;
  return {
    setRound(r){
      if(stopped || !Number.isInteger(r) || r<1) throw Error('无效战斗回合');
      flush();
      round=r;
      rounds[r]??={all:{},pepe:{},rear:{},self:{},other:{}};
    },
    stop(){
      if(!stopped){
        Battle.prototype.addLayers=original;
        running=false;
        stopped=true;
        flush();
      }
      return rounds;
    }
  };
}
