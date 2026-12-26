import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {validateConfig,identity,stopReason,ranges,branches} from '../lib/webtrain-plan.mjs';
import {Replay,empty,gate,validateBatch} from '../lib/webtrain-learning.mjs';

const config=JSON.parse(readFileSync(new URL('../webtrain.config.json',import.meta.url)));
test('resource settings can change on resume, but development and evaluation never intersect',()=>{
  assert.deepEqual(identity(config),identity({...config,workers:4,services:1,device:'cpu'}));
  assert.notDeepEqual(identity(config),identity({...config,batchSize:32}));
  for(const bad of [{workers:0},{workers:1,services:2},{holdoutStart:config.startSeed+1},
      {name:'..'},{name:'CON'},{startSeed:105000},{device:'gpu'},{maxSeeds:2},{batch:512}])
    assert.throws(()=>validateConfig({...config,...bad}));
  assert.deepEqual(ranges(22,1027),[{first:22,size:512},{first:534,size:512},{first:1046,size:3}]);
});
test('budget exhaustion and a stable plateau are separate outcomes',()=>{
  const c={...config,patience:3,minValid:6};
  const r={selected:[],trained:branches,opportunities:{sargon:2,pallas:3,variety:10}};
  assert.equal(stopReason(c,[r,r,r],c.minSeeds-1),null);
  assert.equal(stopReason(c,[r,r,r],c.minSeeds),'stable');
  assert.equal(stopReason(c,[r,r,{...r,selected:['pallas']}],c.minSeeds),null);
  assert.equal(stopReason(c,[r,r,{...r,trained:['variety']}],c.minSeeds),null);
  assert.equal(stopReason(c,[r,r,{...r,opportunities:{...r.opportunities,sargon:0}}],c.minSeeds),null);
  assert.equal(stopReason(c,[r],c.maxSeeds),'budget');
});
test('the bounded replay keeps underrepresented targets, and never fabricates training examples',()=>{
  const replay=new Replay(4);
  for(let seed=1;seed<=12;seed++){
    const target=seed===1?'奇迹':'奥术';
    replay.add({examples:{variety:{seed}},events:{variety:{state:{target}}}});
  }
  const d=replay.dataset(2);
  assert.deepEqual(Object.keys(d),['variety']);
  assert.deepEqual(d.variety.seeds,[1,10,11,12]);
  assert.equal(replay.total.variety,12);
  assert.equal(replay.size.variety,4);
});
const game=n=>({hidden:true,win:true,peak:n,high:n>500?['助力']:[],bonds:{助力:n},
  otherHigh:Number(n>500),skill:0,streak:0,effective:0,rear:0,total:n});
const row={events:{pallas:{state:{target:'助力'}}}};
const compare=(a,b)=>gate([row],[{chosen:a}],[{chosen:b,plan:'pallas'}],'pallas');
test('promotion protects individual clears and caps, and respects 500 as the middle tier',()=>{
  assert.ok(compare(game(500),game(501)).accept);
  assert.ok(!compare(game(499),game(500)).accept);
  assert.ok(!compare(game(999),game(880)).accept);
  assert.ok(!compare(game(10),{...game(600),hidden:false}).accept);
});
test('an untrained arm cannot count as convergence or be selected',()=>{
  const {result}=validateBatch([{seed:1,events:{},out:{base:game(199)}}],empty(),empty(),1);
  assert.deepEqual(result.trained,[]);
  assert.equal(result.champion.hidden,1);
  assert.deepEqual(result.selected,[]);
});