// Single low priority offline Match. No game connection or hidden grants.
import {setPriority,constants} from 'node:os';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync,existsSync} from 'node:fs';
import {getVersionData,setData} from '../.runtime/engine/server/data.js';
import {rememberOfficialBounds} from '../.runtime/engine/shared/plugins/officialBounds.js';
import assert from 'node:assert/strict';
setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
const version='act3autochess@V3_1_1';
const data=getVersionData(version);
setData(data);
rememberOfficialBounds(data);
const {Match}=await import('../.runtime/engine/server/match/Match.js');
const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
const {makeOpening}=await import('../lib/reverse-opening.mjs');
const [start='64112800',count='12',band='band_prepfin',modeId='mode_single_5']=process.argv.slice(2);
const hash=createHash('sha256').update(readFileSync(new URL(import.meta.url))).update(readFileSync(new URL('../lib/reverse-opening.mjs',import.meta.url))).digest('hex');
const profile=process.argv[7]||'original';
const out=new URL('../runs/desktop/assessment056/reverse-opening/'+hash.slice(0,9)+'-'+band+'-'+modeId+'-'+profile+'/',import.meta.url);
mkdirSync(out,{recursive:true});
const rows=[];
const until=Number(process.argv[6]||2);
const batch=start.includes(',')?start.split(',').map(Number):Array.from({length:+count},(_,i)=>+start+i);
for(let seed of batch){
  let final;
  const errors=[];
  const book={offline:true,deviceInputs:0,verifiedLive:false,hash,version,modeId,band,seed,actions:[],rounds:[]};
  const mode=data.config.modes[modeId].type==='MULTI'?'coop':'solo';
  book.profile=profile;
  const strategy=makeOpening(book,{band,profile});
  const m=new Match({mode,modeId,difficulty:data.config.modes[modeId].difficulty,
    roomCode:'OFFLINE',seed,data,scheduler:new VirtualScheduler(),
    seats:Array.from({length:mode==='solo'?1:4},(_,seat)=>({seat,name:'Bot '+seat,playerId:'p'+seat,isBot:true,connected:true})),
    botStrategy:'legacy',botStrategySeats:{0:strategy},botRehearsal:0,send:()=>true,broadcast(){},onEnd:s=>{final=s;},
    log:{info(){},warn(){},debug(){},error(...args){errors.push(args.join(' '));}}});
  try{
    m.start();
    for(let i=0;i<1000&&!m.order.every(p=>p.bandId);i++)assert.ok(m.sched.runNext());
    const ps=m.order[0];
    book.stage=m.stageId;book.disabled=[...m.disabledBonds];
    const pool=new Set([...m.pool.entries.keys()].map(id=>m.gd.chess(id)?.name));
    const need=['云迹','星源','淬羽赫默','可露希尔','锡人','诗怀雅'];
    book.available=need.filter(n=>pool.has(n));
    if(book.available.length!==need.length){rows.push({seed,skip:true,why:'pool',available:book.available});continue;}
    if(ps.bandId!==band||!['miraShip','investShip','yanShip'].every(id=>m.bondPlayable(id))){
      rows.push({seed,skip:true});continue;
    }
    assert.ok(await runMatch(m,()=>!!final));
    assert.ok(!m.test);
    if(errors.length||m.errorCount){console.log('failed',seed,errors[0]);rows.push({seed,error:errors[0]});continue;}
    const valid=book.cycle?.trades.length>=3&&book.cycle.final.funds>book.cycle.initial.funds;
    book.result={win:final.victory,hidden:final.hiddenCleared,valid:!!valid,damage:final.players[0].stats.bossDamage};
    const file=new URL(seed+'.json',out),bytes=JSON.stringify(book)+'\n';
    if(existsSync(file))assert.equal(readFileSync(file,'utf8'),bytes);
    else writeFileSync(file,bytes);
    const info={seed,rounds:book.rounds.length,mira:ps.bonds.miraShip?.layers??0,invest:ps.bonds.investShip?.layers??0,level:ps.shop.level,errors:book.actions.filter(a=>!a.ok).length,valid:!!valid};
    rows.push(info);
    console.log(Object.values(info).join(' '),book.result.damage,Math.round(process.uptime()*10)/10);
    if(until&&rows.filter(r=>r.valid).length>=until)break;
  }finally{m.dispose();}
}
const label=start.includes(',')?createHash('sha256').update(start).digest('hex').slice(0,12):start;
writeFileSync(new URL('results-'+label+'-'+count+'.json',out),JSON.stringify(rows,null,2)+'\n');console.log(out.href);
