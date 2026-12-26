// Offline paired-return calibration on top of a frozen single-player ranker.
// Only the pre-action score is available at prediction. The paired trajectory
// and outcomes are labels, and can never enter the feature vector.
import assert from 'node:assert/strict';
export const originalThreshold=.25;
const clip=(x,e)=>Math.max(-e,Math.min(e,x));
export const signal=score=>{
  assert.ok(Number.isFinite(score));
  return Math.tanh((score-originalThreshold)/3);
};

// A team loss or deadline regression takes priority over stacking. The
// offline objective is explicit and separate from the game's own reward.
export function utility(before,after){
  const risks=g=>g.logs.filter(r=>!r.ready||r.left<=0).length;
  const late=g=>g.logs.filter(r=>r.margin<0).length;
  if((before.win&&!after.win)||risks(after)>risks(before))return -4;
  if((before.alive&&!after.alive)||late(after)>late(before))return -3;
  if(before.hidden&&!after.hidden)return -2;
  if(after.win&&!before.win||risks(after)<risks(before))return 4;
  if(after.alive&&!before.alive||late(after)<late(before))return 3;
  if(after.hidden&&!before.hidden)return 2;
  return clip((after.target-before.target)/100,1);
}

// Ridge regression around (offset=0,slope=1) with four virtual observations
// per coefficient. Pool both styles. Never invert the frozen model ordering.
export function fitCalibration(rows,baseSha){
  assert.match(baseSha,/^[0-9a-f]{64}$/);
  const seeds=new Set(),training=[];
  let a=4,b=0,d=4,y=0,z=4;
  for(const {batch,seed,games:{specialist,planned,explore}} of rows){
    assert.ok(['replay','fresh'].includes(batch),'only development openings may be fitted');
    assert.ok(Number.isSafeInteger(seed)&&!seeds.has(seed));seeds.add(seed);
    assert.deepEqual(specialist.first,explore.first);
    if(!explore.first||!explore.changes.length)continue;
    const score=explore.first.score,x=signal(score),delta=utility(planned,explore);
    assert.ok(Number.isFinite(delta));
    a++;b+=x;d+=x*x;y+=delta;z+=x*delta;
    training.push({seed,score,delta});
  }
  assert.ok(training.length>0,'no eligible training decisions');
  const slope=Math.max(0,(a*z-b*y)/(a*d-b*b)),offset=(y-b*slope)/a;
  return {kind:'joint-score-ridge-v1',deployed:false,baseSha,threshold:originalThreshold,
    penalty:4,offset,slope,sourceSeeds:[...seeds],training};
}

export function evaluateScore(model,score){
  assert.ok(model.kind==='joint-score-ridge-v1'&&model.deployed===false&&model.threshold===originalThreshold);
  assert.ok(Number.isFinite(model.offset)&&Number.isFinite(model.slope)&&model.slope>=0);
  return model.offset+model.slope*signal(score);
}

export function chooseTrajectory(model,row){
  assert.ok(row.batch==='held'&&!model.sourceSeeds.includes(row.seed),'training and test must be disjoint');
  const {specialist,planned,explore}=row.games;
  assert.deepEqual(specialist.first,explore.first);
  if(!specialist.first)return planned;
  return evaluateScore(model,specialist.first.score)>0?explore:planned;
}
