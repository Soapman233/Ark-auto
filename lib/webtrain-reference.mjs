// Passive observation only. Identical protocol to the independent round-11 reference.
export async function originalGame(play){
  const {startCourtTrace}=await import('../lib/court-trace.mjs');
  const {inspectCourt}=await import('../lib/court-layout.mjs');
  const trace=await startCourtTrace(),court=[];
  let g,gains;
  try{
    g=await play('alpha',(m,ps,c,l,best)=>best,(when,m,ps)=>{
      trace.setRound(m.round);
      if(when==='after')court.push({...inspectCourt(ps),round:m.round});
    });
  }finally{gains=trace.stop();}
  return {...g,court,gains};
}
