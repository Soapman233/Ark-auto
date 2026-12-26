import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {compare,counter,createAdvisor,parseSnapshot,replay,translated,validateSegments} from '../tools/pc_champion_replay.mjs';

test('only complete records in a live JSONL snapshot are consumed',()=>{
  assert.deepEqual(parseSnapshot('{"a":1}\r\n{"b":'),{rows:[{a:1}],incomplete:true});
  assert.deepEqual(parseSnapshot('{"a":1}\n'),{rows:[{a:1}],incomplete:false});
  assert.throws(()=>parseSnapshot('invalid\n'));
});
test('only local game directory identifiers are accepted',async()=>{
  await assert.rejects(replay('../game01'));
  await assert.rejects(replay());
});
function interrupted(){
  const mode='mode_multi_abyss',band='band_bonus',stage='act3autochess_m06';
  const attach=(round,t)=>({round,t,decision:'match attached',result:{mode,band,stage}});
  const pred=(round,t)=>({round,t,decision:'prep',screen:'prep',alphaArk:{id:1},state:{
    config:{modeId:mode},match:{stageId:stage,bossId:'boss_3',round,drawnDisabledBonds:['a','b']},
    self:{bandId:band,board:[{id:'operator',kind:'chess'}],hand:[]}}});
  return [
    {game:'game00',rows:[attach(9,0),pred(9,1),{t:2,decision:'stop'}]},
    {game:'game01',rows:[{t:3,round:9,decision:'shop observation warning',result:{modeId:mode}},
      {t:4,decision:'stop'}]},
    {game:'game02',rows:[attach(10,5),pred(10,6)]}
  ];
}
test('an unattached gap is never a source of replay states',()=>{
  const logs=interrupted();
  const {segments}=validateSegments(logs);
  assert.equal(segments[1].status,'unattached_stop_only');
  assert.equal(segments[1].predictions,0);
  assert.equal(segments[2].sharedOperators,1);
  assert.throws(()=>validateSegments(logs.slice(0,2)));
  assert.throws(()=>validateSegments(logs.slice(1)));
  assert.throws(()=>validateSegments([logs[1]]));
});
test('reject unclear identity, order, map, mode, interruption or missing continuity',()=>{
  for(const mutate of [
    a=>a[2].rows[0].result.mode='mode_multi_hard',
    a=>a[2].rows[1].state.match.stageId='act3autochess_m09',
    a=>a[2].rows[1].state.self.bandId='band_ioleta',
    a=>a[2].rows[1].state.match.bossId='boss_4',
    a=>a[2].rows[1].state.match.drawnDisabledBonds=['a'],
    a=>a[2].rows[1].state.self.board=[],
    a=>a[2].rows[0].round=8,
    a=>a[2].rows[0].t=1,
    a=>a[2].game='game01',
    a=>a[1].rows[0].result.modeId='mode_multi_hard',
    a=>a[0].rows.pop(),
    a=>a[0].incomplete=true,
    a=>a[2].rows.shift(),
    a=>a[2].rows[1].state.match.round=a[2].rows[1].round=11
  ]){
    const logs=interrupted();
    mutate(logs);
    assert.throws(()=>validateSegments(logs));
  }
});
test('economic commands preserve the original target, slot and direction',()=>{
  assert.deepEqual(translated({kind:'offer',idx:2}),{name:'reward',slot:2});
  assert.deepEqual(translated({kind:'equip',item:9,target:4}),{name:'equip',itemUid:9,targetUid:4});
  const to={area:'board',row:10,col:4};
  assert.deepEqual(translated({kind:'field',uid:3,to}),{name:'move',uid:3,to,dir:'RIGHT'});
  assert.throws(()=>translated({kind:'unrecognized'}));
});
test('all four logged fields must agree with raw candidate inference',()=>{
  const actual={candidates:[{act:{kind:'level'}},{act:{kind:'refresh'}}],
    logits:[-2,-3],action:{kind:'level'},value:0.6,probability:0.7310585786300049};
  const logged={...actual,count:2};
  assert.deepEqual(compare(actual,logged),{best:0,failures:[]});
  for(const [key,bad] of Object.entries({action:{kind:'refresh'},value:0.6000000000000001,
                                        probability:0.73,count:3})){
    assert.deepEqual(compare(actual,{...logged,[key]:bad}).failures,[key]);
  }
  assert.throws(()=>compare({...actual,logits:[-2,NaN]},logged));
  assert.deepEqual(compare({...actual,logits:[-3,-2]},logged).failures,['action']);
});
test('Alpha counts rewards separately from shopping and prep receipts',()=>{
  const c=counter();
  for(const kind of ['buy','offer','offer','level','field','bench','freeze','refresh','sell']){
    c.record({screen:kind==='offer'?'reward':'prep',alphaArk:{action:{kind,uid:42}}});
  }
  assert.deepEqual(c.request(),{stats:{buys:1,sells:1,refreshes:1,steps:7},
    fielded:[42],benched:[42],frozen:true});
  assert.equal(counter().request().stats.steps,0);
  const next=counter(c.request());
  assert.deepEqual(next.request('card'),{stats:{buys:0,sells:0,refreshes:0,steps:7},
    fielded:[],benched:[],frozen:true});
  assert.equal(next.request('econ').stats.steps,0);
});

const models=['../.runtime/engine/server/match/bondsMeta.js',
  '../runs/webtrain/main/cycles/20/champion.json'].every(p=>existsSync(new URL(p,import.meta.url)));
test('synthetic positive and negative decisions use the actual retained threshold',{skip:!models},async()=>{
  const chess=id=>({kind:'chess',id});
  const m={bondPlayable:id=>id==='lethaniaShip',disabledBonds:[],round:12};
  const prior={bonds:{莱塔尼亚:240},before:{bonds:{莱塔尼亚:200}}};
  const names=['地灵','纯烬艾雅法拉','黑键','薇薇安娜','折光'];
  const ps={m,board:new Map(names.map((n,i)=>[i,chess(n)])),
    hand:[null,null,chess('纯烬艾雅法拉')],lp:18,funds:14,offers:[],
    shop:{level:5,slots:[chess('纯烬艾雅法拉')],upgradePrice:8,refreshPrice:1},
    bonds:{lethaniaShip:{layers:240,count:5,active:true},preciShip:{layers:100,active:true}},
    gd:{isGolden:()=>false,chess:name=>({name,bonds:['lethaniaShip']}),
      bond:id=>({name:id==='lethaniaShip'?'莱塔尼亚':'精准'})},
    allChess(){return [...this.board.values(),...this.hand.filter(Boolean)];},
    priceOf:()=>5,completesChessMerge:()=>true};
  const candidates=[{act:{kind:'refresh'}},{act:{kind:'buy',idx:0}}];
  const result={action:candidates[0].act,candidates,logits:[10,9]};
  const advise=await createAdvisor();
  assert.equal(advise(m,ps,result,0,null).skipped,'missing_previous_round');
  const accepted=advise(m,ps,result,0,prior);
  assert.equal(accepted.scores[0].branch,'variety');
  assert.equal(accepted.scores[0].threshold,1);
  assert.ok(accepted.scores[0].score>1);
  assert.deepEqual(accepted.advice.to,candidates[1].act);
  assert.equal(advise(m,ps,result,0,prior).skipped,'plan_already_selected');
  const rejected=(await createAdvisor())(m,ps,{...result,logits:[10,0]},0,prior);
  assert.equal(rejected.skipped,'below_threshold');
  assert.ok(rejected.scores[0].score<1);
  assert.equal(rejected.advice,undefined);
});
