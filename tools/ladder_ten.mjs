// Read-only Strong adapter. Never synthesize an action or choose by list order.
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {version} from '../lib/study.mjs';
import {rankScore,validateRanker} from '../lib/bond-ranker.mjs';
import {layerSnapshot,shadow} from '../lib/ladder-shadow.mjs';
import {candidates,decide10,features,signal} from '../lib/ten-choice.mjs';
import {formationLayout} from '../lib/ten-formation.mjs';
import {threatened} from '../lib/ten-protect.mjs';

const load=url=>JSON.parse(readFileSync(url,'utf8').replace(/^\uFEFF/,''));
const policyBytes=readFileSync(new URL('../runs/bond-training/court-10/policy.json',import.meta.url));
const model=JSON.parse(policyBytes.toString('utf8').replace(/^\uFEFF/,''));
export const policySha256=createHash('sha256').update(policyBytes).digest('hex');
if(model.format!=='silver-ten-v1'||model.version!==version||model.protect!==true||
   model.policy.field?.rule!==null||model.policy.field.limit!==0.3||
   Object.keys(model.policy).some(p=>!['field','item'].includes(p)&&model.policy[p]))
  throw Error('court-10 实机策略与已确认版本不一致');
validateRanker(model.nets.field,features);
// The trained item branch uses the original AlphaArk action-logit gap.
// Strong exposes only its selected index here, so item decisions stay native.

const calib=new URL('../.runtime/ark-full/ArkHarness/calib/',import.meta.url);
function readGeometry(name,seen=new Set()){
  if(!/^board[\w.-]*\.json$/.test(name)||seen.has(name))throw Error('校准文件无效');
  seen.add(name);
  const doc=load(new URL(name,calib));
  const shared=doc.groundGeometry&&readGeometry(doc.groundGeometry,seen);
  const points=view=>doc.views[view]&&(doc.views[view].groundCenters??shared?.[view]);
  return {stageId:doc.stageId,field:doc.deployField??'normal',normal:points('normal'),drag:points('drag')};
}

// Intersect both camera calibrations, following Live.board_calibration.
function calibrated(stage){
  if(!/^act3autochess_m\d{2}$/.test(stage))return new Set();
  for(const file of ['board_'+stage+'.json','board.'+stage.slice(-3)+'.json','board.json']){
    let doc;
    try{doc=readGeometry(file);}catch(e){
      if(e.code==='ENOENT')continue;
      return new Set();
    }
    if(doc.stageId!==stage)continue;
    if(doc.field!=='normal'||!Array.isArray(doc.normal)||!Array.isArray(doc.drag))break;
    const keys=a=>new Set(a.filter(p=>Array.isArray(p)&&p.length===4&&p.every(Number.isFinite))
      .map(([r,c])=>r+','+c));
    const drag=keys(doc.drag);
    return new Set([...keys(doc.normal)].filter(k=>drag.has(k)));
  }
  return new Set();
}

function layoutIndex(field,m,ps,actions){
  const tiles=calibrated(m.stageId);
  const rec={moves:[]};
  const board=new Map([...ps.board].map(([key,p])=>[key,p.uid]));
  const hand=new Set(ps.hand.filter(Boolean).map(p=>p.uid));
  for(const phase of ['before','after']){
    formationLayout(field,'field',phase,m.round,ps,rec);
    if(!rec.moves.length)continue;
    // Only the first move was computed from the live board. Any further
    // suggestions depend on a hypothetical post-move frame.
    const [,from,to,dir]=rec.moves[0];
    if(!tiles.has(to)||from!=='hand'&&!tiles.has(from))return -1;
    const uid=from==='hand'?ps.board.get(to)?.uid:board.get(from);
    if(!Number.isInteger(uid)||from==='hand'&&!hand.has(uid))return -1;
    const [row,col]=to.split(',').map(Number);
    return actions.findIndex(a=>a.t==='g.move'&&a.uid===uid&&a.to?.area==='board'&&
      a.to.row===row&&a.to.col===col&&a.dir===dir);
  }
  return null;
}

function protection(st,actions,act,canAct){
  const bench=act.t==='g.move'&&act.to?.area==='hand';
  if(!bench&&act.t!=='g.sell')return null;
  if(bench&&(!Number.isInteger(act.to.idx)||st.self.hand[act.to.idx]!==null))return null;
  const {ps}=shadow(st);
  const [risk]=threatened(ps,{kind:bench?'bench':'sell',uid:act.uid});
  if(!risk||!decide10(model,'protect',risk))return null;
  const info={stage:'selected',plan:'protect',target:risk.target,layers:risk.layers};
  // The Python adapter re-ranks non-removal alternatives with Strong.
  if(canAct&&actions.some(a=>a.t!=='g.sell'&&!(a.t==='g.move'&&a.to?.area==='hand')))
    info.avoidRemoval=true;
  return info;
}

export function courtTen(){
  let prior,current,field,info,lastAttempt=0;
  return function step({state,actions,best,canAct=true}){
    const r=state.match.round;
    if(!Number.isInteger(r)||r<8||r>15)return {stage:'outside'};
    if(!state.config.modeId?.startsWith('mode_single_')||state.self.bandId!=='band_bonus')
      return {stage:'no_candidate'};
    if(current&&(r<current.round||current.stageId!==state.match.stageId||current.modeId!==state.config.modeId))
      return {stage:'incomplete'};
    if(current?.round!==r){
      const snapshot=layerSnapshot(state);
      if(!snapshot)return {stage:'incomplete'};
      prior=current;
      current=snapshot;
    }
    if(r===8)return {stage:'record',round:r};
    const act=Number.isInteger(best)&&actions?.[best];
    if(!act)return {stage:'incomplete'};
    // As in controller10, a selected formation precludes a later switch.
    // Only the confirmed R15 guard runs here. The Sargon experiment is off.
    if(r===15&&!field){
      const guard=protection(state,actions,act,canAct);
      if(guard)return guard;
    }
    if(r>13||act.t!=='g.ready'||lastAttempt===r||info&&!field)
      return info??{stage:'no_candidate'};
    if(!field&&(r>11||state.self.lp<10||prior?.round!==r-1))return {stage:'no_candidate'};
    const {m,ps}=shadow(state,prior);
    if(!field){
      const target=candidates(m,ps,true)[0];
      if(!target||!m.arkLastRound)return {stage:'no_candidate'};
      // Keep first-frame layer growth fixed across all shop operations.
      m.arkLastRound.bonds=current.bonds;
      const input=signal(r,m,ps,target);
      const scores={field:rankScore(model.nets.field,input.x)};
      if(decide10(model,'field',input))field=input;
      info={stage:field?'selected':'declined',target,plan:field?'field':null,scores};
    }
    if(!field||!canAct||state.self.canReady!==true||
       (state.self.deployField??'normal')!=='normal')return info;
    lastAttempt=r;
    const index=layoutIndex(field,m,ps,actions);
    if(index===null)return info;
    return index<0?{...info,layoutUnavailable:true}:{...info,index,reason:'layout'};
  };
}
