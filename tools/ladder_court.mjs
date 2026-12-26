// Protocol over stdin/stdout. No controller, game input or network access.
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import {controller9} from '../lib/nine-control.mjs';
import {midFeatures} from '../lib/nine-mid.mjs';
import {validateRanker} from '../lib/bond-ranker.mjs';
import {version} from '../lib/study.mjs';
import {shadow,layerSnapshot} from '../lib/ladder-shadow.mjs';

const path=new URL('../runs/bond-training/court-09/confirm/policy.json',import.meta.url);
function loadNine(bytes=readFileSync(path)){
  const model=JSON.parse(bytes.toString('utf8'));
  if(model.format!=='silver-nine-confirm-v1'||model.version!==version||model.policy.open.allowed.length||
      model.policy.mid.rule!=='ready'||model.policy.mid.allowed.join(',')!=='relay,engine')
    throw Error('第九轮保守版版本不匹配');
  for(const n of model.policy.mid.allowed)validateRanker(model.nets[n],midFeatures);
  return model;
}

function convert(a){
  if(a.t==='g.buy')return {kind:'buy',idx:a.slot};
  if(a.t==='g.ready')return {kind:'end'};
  if(a.t==='g.move'&&a.to?.area==='hand')return {kind:'bench',uid:a.uid};
  return {kind:a.t.slice(2),uid:a.uid};
}

export function court(model=loadNine()){
  const points={},ctrl=controller9({model,only:'mid'},points);
  let previous, lastRound=0, rec={}, evaluated=false;
  return function step({state,actions,best,canAct=true}){
    const r=state.match.round;
    if(r===9){
      if(!previous)previous=layerSnapshot(state);
      return {stage:'record',round:r};
    }
    if(r<10||r>15)return {stage:'outside'};
    if(r!==lastRound){lastRound=r;rec={moves:[]};}
    const {m,ps}=shadow(state,previous);
    if(!evaluated){
      if(r!==10||!m.arkLastRound)return {stage:'incomplete'};
      ctrl.observe(r,m,ps,false);
      evaluated=true;
    }
    const hit=points.nine.mid;
    if(!hit)return {stage:'no_candidate'};
    const {plan,state:{target},scores}=hit;
    const info={stage:plan?'selected':'declined',target,plan,scores};
    if(!plan||!canAct)return info;
    const cands=actions.map(a=>({act:convert(a)}));
    const act=cands[best].act;
    // The purchase branch uses source priority. A retention request is
    // re-ranked by Strong over the allowed alternatives, never by array order.
    if(['end','sell','bench','refresh','buy'].includes(act.kind)){
      const picked=ctrl.pick(r,ps,cands,cands.map((_,i)=>+(i===best)),best,rec);
      if(picked!==best){
        if(rec.ninePick?.[0]==='keep')return {...info,avoidRemoval:true};
        if(actions[picked]?.t==='g.buy')return {...info,index:picked,reason:'add'};
      }
    }
    // Apply at most one legal layout edit, then re-read the actual board.
    // Boss geometry is handled by the native planner.
    if(act.kind==='end'&&r<=13&&!rec.planned){
      rec.planned=true;
      const board=new Map([...ps.board].map(([k,p])=>[k,p.uid]));
      const hand=new Set(ps.hand.filter(Boolean).map(p=>p.uid));
      for(const phase of ['before','after']){
        ctrl.layout(phase,r,ps,rec);
        if(!rec.moves.length)continue;
        const [,from,to,dir]=rec.moves[0];
        const uid=from==='hand'?ps.board.get(to)?.uid:board.get(from);
        const [row,col]=to.split(',').map(Number);
        const index=actions.findIndex(a=>a.t==='g.move'&&a.uid===uid&&
          a.to.area==='board'&&a.to.row===row&&a.to.col===col&&a.dir===dir);
        if(index>=0&&(from!=='hand'||hand.has(uid)))return {...info,index,reason:'layout'};
        return {...info,layoutUnavailable:true};
      }
    }
    return info;
  };
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const ten=process.argv.includes('--ten');
  const bytes=ten?null:readFileSync(path);
  const model=ten?await import('./ladder_ten.mjs'):loadNine(bytes);
  const sha256=ten?model.policySha256:createHash('sha256').update(bytes).digest('hex');
  const create=ten?model.courtTen:()=>court(model);
  let step=create();
  const send=x=>process.stdout.write(JSON.stringify(x)+'\n');
  send({ready:ten?'silver-ten-v1':model.format,version,sha256});
  for await(const line of createInterface({input:process.stdin})){
    try{
      const msg=JSON.parse(line);
      if(msg.reset){step=create();send({reset:true});}
      else send(step(msg));
    }catch(e){send({stage:'error',error:String(e.message).slice(0,156)});}
  }
}
