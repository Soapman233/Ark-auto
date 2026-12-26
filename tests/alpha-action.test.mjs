import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL,fileURLToPath} from 'node:url';
import {installedModels} from '../lib/models.mjs';
import {alphaAction,readLive} from '../tools/alpha-action.mjs';

const model={skip:!installedModels().includes('alpha_econ')&&'需要本地 AlphaArk 经济模型'};
const opening=()=>({round:1,hp:24,gold:4,shop:1,upgrade:{cost:5},board:{},hand:[],cards:[
  {name:'随身身份牌',cost:1,x:527},{name:'杰克',cost:2,x:689},{name:'慕斯',cost:2,x:851},
  {name:'艾丝黛尔',cost:2,x:1013}]});

test('saved observation marks a non-shop tail as historical',t=>{
  const root=mkdtempSync(join(tmpdir(),'ark-alpha-action-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  writeFileSync(join(root,'state.json'),JSON.stringify({round:1,shop:1,board:{},hand:[]}));
  writeFileSync(join(root,'log.jsonl'),[
    {frame:'a',observation:{...opening(),scene:'shop'}},
    {frame:'b',observation:{scene:'battle',round:1}}
  ].map(row=>JSON.stringify(row)+'\n').join(''));
  const snapshot=readLive(pathToFileURL(root+'/'));
  assert.equal(snapshot.frame,'a');
  assert(snapshot.historical);
});

test('the recorded opening runs actual alpha_econ and translates the purchase to its visual slot',model,async()=>{
  const data=opening(),copy=structuredClone(data);
  const result=await alphaAction(data);
  assert.deepEqual(data,copy);
  assert.equal(result.model,'alpha_econ');
  assert.equal(result.phase,'econ');
  assert.equal(result.state.modeId,'mode_single_15');
  assert.equal(result.action.kind,'buy');
  assert.equal(result.action.name,'艾丝黛尔');
  assert.equal(result.action.source.idx,2);
  assert.equal(result.action.source.inputIndex,3);
  assert.equal(result.action.source.x,1013);
  assert.equal(result.action.cost,2);
  assert(result.engineAccepted);
  assert.deepEqual(result,await alphaAction(data));
});
test('offer, promoted chess, attached and unequipped gear retain identity on an independent Match',model,async()=>{
  const data={...opening(),round:7,shop:4,hp:20,skillRound:7,cards:[],
    board:{'11/5':{name:'★杰克',items:['坚守盾牌']}},faces:{'11/5':'D'},
    hand:['★慕斯','随身身份牌'],items:['★坚守盾牌'],
    offer:{source:'merge',slots:['异客','赫德雷','星源']}};
  const result=await alphaAction(data);
  assert.equal(result.phase,'offer');
  assert(result.state.skillUsed);
  assert.equal(result.action.kind,'offer');
  assert.equal(result.action.name,data.offer.slots[result.action.source.idx]);
  assert(result.engineAccepted);
  assert.equal(result.mapping.board[0].dir,'DOWN');
  assert(result.mapping.board[0].golden);
  assert.equal(result.mapping.board[0].items[0].name,'坚守盾牌');
  assert(result.mapping.hand[0].golden);
  assert.deepEqual(result.mapping.items.map(i=>i.name),['随身身份牌','★坚守盾牌']);
  assert.equal(result.mapping.offers.length,3);
  assert.equal((await alphaAction(opening())).phase,'econ');
});
test('no purchase from missing, sold, unaffordable or unmapped slots',model,async()=>{
  const data={...opening(),gold:0,cards:[{name:'缺失观测'},{name:'杰克',sold:true},{name:'慕斯',cost:2,x:851}]};
  const result=await alphaAction(data);
  assert.equal(result.mapping.omitted.length,1);
  assert.equal(result.mapping.cards[0].idx,1);
  assert.equal(result.needsReview,true);
  assert(![result.action,...result.alternatives].some(a=>a.kind==='buy'));
  await assert.rejects(alphaAction({...data,board:{'11/5':'未知干员'}}),/映射/);
  await assert.rejects(alphaAction({...data,scene:'battle'}),/商店/);
  await assert.rejects(alphaAction({...data,offer:[{name:'杰克',cost:1}]}),/可支付/);
});
test('JSONL process isolates a bad request and reuses model for repeat queries',model,()=>{
  const tool=fileURLToPath(new URL('../tools/alpha-action.mjs',import.meta.url));
  const line=JSON.stringify(opening());
  const out=spawnSync(process.execPath,[tool,'--jsonl'],{encoding:'utf8',windowsHide:true,
    timeout:30000,input:[line,'{invalid}',line,''].join('\n')});
  assert.equal(out.status,0,out.stderr);
  const [a,b,c]=out.stdout.trim().split('\n').map(v=>JSON.parse(v));
  assert(a.ok&&!b.ok&&c.ok);
  assert.deepEqual(a,c);
});
test('zero-cost visual choices are retained as an inferred offer and a stale triple is flagged',model,async()=>{
  const data={...opening(),round:10,hp:20,shop:4,gold:0,board:{'11/4':'异客'},hand:['异客','异客'],
    cards:['歌蕾蒂娅','铃兰','鸿雪'].map((name,i)=>({name,cost:0,x:689+i*162})),
    visibleBonds:{'萨尔贡':22,'聚合':12,'灵巧':10,'奥术':3}};
  const result=await alphaAction(data);
  assert(result.needsReview&&result.state.implicitOffer);
  assert.deepEqual(result.state.unmerged,['异客']);
  assert.equal(result.state.bonds.sargonShip,22);
  assert.equal(result.phase,'offer');
  assert.equal(result.action.kind,'offer');
  assert.equal(result.action.source.x,data.cards[result.action.source.idx].x);
  assert.equal(result.mapping.cards.length,0);
});
test('the price of 至简 is discounted exactly once',model,async()=>{
  const result=await alphaAction({...opening(),round:10,shop:4,cards:[{name:'至简',cost:1,x:365}]});
  assert.equal(result.mapping.cards[0].enginePrice,1);
  assert.equal(result.mapping.cards[0].cost,1);
  assert.equal(result.mapping.omitted.length,0);
});
