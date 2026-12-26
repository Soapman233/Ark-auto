import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {installedModels} from '../lib/models.mjs';
import {courtAction} from '../tools/court-action.mjs';
import {advise} from '../tools/fast_policy.mjs';

const present=file=>existsSync(new URL('../'+file,import.meta.url));
const engine=present('.runtime/engine/server/data.js');
const model=engine&&installedModels().includes('alpha_econ')&&[
  'tempo-01/confirm/candidate.json','court-02/selected.json','court-03/retain/selected.json'
].every(p=>present('runs/bond-training/'+p));
const withModel={skip:!model&&'需要本地模型和已选出的策略权重'};
const opening=()=>({id:7,frame:'opening',scene:'shop',level:16,map:11,bandId:'band_bonus',
  bossId:'boss_12',factions:['持续','频次'],disabledBonds:['谢拉格'],round:1,hp:18,gold:4,
  shop:1,upgrade:{cost:5},slots:8,board:{},hand:[],cards:[
    {name:'随身身份牌',cost:1,x:527},{name:'镜匠',cost:2,x:689},
    {name:'折桠',cost:2,x:851},{name:'杰克',cost:2,x:1013}]});

test('reserve time never causes a hurried action',async()=>{
  const d=await advise({...opening(),remainingMs:700,reserveMs:700});
  assert.equal(d.ok,false);
  assert.equal(d.action.kind,'pause');
  assert.equal(d.id,7);
  assert.equal(d.frame,'opening');
});

test('uncertain snapshots and incomplete rewards have no alternatives',{skip:!engine},async()=>{
  for(const delta of [{scene:'battle'},{confirm:{x:851}},{slots:7,cap:8},
    {level:21},{map:7},{disabledBonds:['未知']},{level:16,modeId:'mode_single_17'},
    {factions:['持续','DOT']},{cards:[{name:'杰克'}]},{round:15},
    {cards:[{name:'佩佩',cost:0},{name:'仇白',cost:0}]}]){
    const r=await advise({...opening(),...delta,policy:'fallback'});
    assert.equal(r.ok,false,JSON.stringify(delta));
    assert.equal(r.action.kind,'pause');
    assert.deepEqual(r.alternatives,[]);
  }
});

test('fallback only ranks affordable, identified units',{skip:!engine},async()=>{
  const input={...opening(),policy:'fallback',cards:[{name:'杰克',cost:2},{name:'未知',cost:1},
    {name:'佩佩',cost:5},{name:'卡达',cost:1,sold:true}]};
  const out=await advise(input);
  assert.equal(out.model,'fallback');
  assert.equal(out.engineAccepted,false);
  assert.equal(out.needsReview,true);
  assert.equal(out.action.name,'杰克');
  assert.deepEqual(out.alternatives,[]);
  assert.equal((await advise({...input,allowedKinds:['level']})).action.kind,'pause');
});

test('restored modes use their own rules while reusing the loaded net',withModel,async()=>{
  const input=opening(),copy=structuredClone(input);
  assert.equal((await advise({op:'warm'})).ok,true);
  for(const [i,map] of [11,2,3,6,12].entries()){
    const r=await advise({...input,map,level:i+16});
    assert.equal(r.ok,true,r.error);
    assert.equal(r.model,'alpha_econ');
    assert.equal(r.state.modeId,'mode_single_'+(i+16));
    assert.equal(r.state.stageId,'act3autochess_m'+String(map).padStart(2,'0'));
    assert.deepEqual(r.state.factions,['DOT','TIMES']);
    assert.deepEqual(r.state.disabledBonds,['kjeragShip']);
    assert.equal(r.court.route,'substitute');
    assert.equal(r.action.kind,'buy');
    assert.equal(r.action.source.x,input.cards[r.action.source.inputIndex].x);
    assert(r.alternatives.length>0);
    assert(Number.isFinite(r.elapsedMs));
  }
  const multi=await advise({...input,level:undefined,modeId:'mode_multi_abyss'});
  assert.equal(multi.state.modeId,'mode_multi_abyss');
  assert(multi.needsReview&&multi.warnings.some(w=>w.includes('多人模式')));
  assert.deepEqual(input,copy);
  await assert.rejects(courtAction(input),/仅适用/);
  assert.equal((await courtAction({...input,level:15,factions:['DOT','TIMES']})).state.modeId,'mode_single_15');
});

test('skills, substitutes, rewards and allowed actions are session-local',withModel,async()=>{
  const s=opening();
  assert.equal((await advise({...s,disabledBonds:[]})).court.model,'silver');
  assert.equal((await advise({...s,disabledBonds:undefined})).court.route,'base');
  assert.equal((await advise({...s,disabledBonds:['灵巧']})).court.route,'base');
  assert.equal((await advise({...s,bandId:'band_mess'})).court.route,'base');
  const r=await advise({...s,round:9,shop:5,allowedKinds:['offer'],cards:
    ['仇白','佩佩','塔露拉'].map((name,i)=>({name,cost:0,x:689+162*i}))});
  assert.equal(r.action.kind,'offer');
  assert.equal(r.action.name,'佩佩');
  assert.equal(r.action.source.x,851);
  assert(r.alternatives.every(a=>a.kind==='offer'));
  const blocked=await advise({...s,allowedKinds:['level']});
  assert.equal(blocked.action.kind,'pause');
});

test('a verified court stays together in a late fight',withModel,async()=>{
  const s={...opening(),round:14,hp:12,slots:0,shop:6,gold:7,upgrade:null,cards:[],
    board:{'11/8':'★塔露拉','10/7':'★佩佩','10/6':'仇白','9/7':'阿米娅','9/6':'Mon3tr',
      '10/8':'★艾雅法拉','11/7':'卡达','11/6':'★云迹'},faces:{'9/7':'U'},
    visibleBonds:{'灵巧':269,'奇迹':134,'奥术':9}};
  const r=await advise(s);
  assert.equal(r.ok,true,r.error);
  assert(r.warnings.some(w=>w.includes('已保护')));
  const dangerous=a=>['bench','sell','link'].includes(a.kind)&&
    ['佩佩','仇白','阿米娅','Mon3tr'].includes(a.source?.baseName);
  assert(![r.action,...r.alternatives].some(dangerous));
});

test('JSONL returns exactly one response per nonempty line and survives a malformed row',withModel,()=>{
  const tool=fileURLToPath(new URL('../tools/fast_policy.mjs',import.meta.url));
  const line=JSON.stringify(opening());
  const out=spawnSync(process.execPath,[tool],{encoding:'utf8',windowsHide:true,timeout:30000,
    input:['{"op":"warm"}',line,'','{',line,''].join('\n')});
  assert.equal(out.status,0,out.stderr);
  const rows=out.stdout.trim().split('\n').map(s=>JSON.parse(s));
  assert.deepEqual(rows.map(x=>x.ok),[true,true,false,true]);
  assert.deepEqual(rows[1].action,rows[3].action);
});

// Optional local timing run, no device or screenshot access. Reuse the saved
// shop, board and orientation only. The bench/inventory and simulated opponents
// are not exact replays, so these timings are not evidence of game outcomes.
test('replay decision latency across five regulations and one coop seat',{
  skip:!model||!present('runs/court-mumu-01/report.json')||!present('.runtime/court-mumu-01/log.jsonl')
},async t=>{
  const load=f=>readFileSync(new URL('../'+f,import.meta.url),'utf8');
  const scenes=new Map();
  for(const line of load('.runtime/court-mumu-01/log.jsonl').split('\n')){
    if(!line.trim())continue;
    const {frame,observation}=JSON.parse(line);
    if(observation?.scene==='shop')scenes.set(frame,observation);
  }
  const {rounds}=JSON.parse(load('runs/court-mumu-01/report.json'));
  assert.equal((await advise({op:'warm'})).ok,true);
  const timings=[];
  for(const level of [16,17,18,19,20,undefined]){
    for(const {round,board,shop} of rounds){
      const spec={level,modeId:level?undefined:'mode_multi_abyss',map:11,bandId:'band_bonus',
        disabledBonds:['谢拉格'],factions:['DOT','TIMES'],bossId:'boss_12',hiddenBossId:'boss_8',
        ...scenes.get(shop.frame),round,hand:[],board:Object.fromEntries(board.map(u=>[u.tile,u.name])),
        faces:Object.fromEntries(board.map(u=>[u.tile,u.face]))};
      const a=await advise(spec);
      assert.equal(a.ok,true,a.error);
      assert.equal(a.model,'alpha_econ');
      timings.push(a.elapsedMs);
    }
  }
  assert.equal(timings.length,90);
  timings.sort((x,y)=>x-y);
  const quantile=q=>timings[Math.ceil(timings.length*q)-1];
  t.diagnostic('本地推理 90 次，中位 '+quantile(.5)+' ms，P95 '+quantile(.95)+' ms，最大 '+quantile(1)+' ms');
});
