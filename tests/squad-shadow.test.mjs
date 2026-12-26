import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {blockers,checkFirst,context,placed,times,render} from '../tools/squad-shadow.mjs';
import {rankScore} from '../lib/bond-ranker.mjs';

const saved=dir=>new URL('../runs/desktop-lab/'+dir,import.meta.url);
const read=file=>JSON.parse(readFileSync(file,'utf8'));
function receipt(){
  return {decision:'prep',line:2,round:8,alphaArk:{action:{kind:'end'}},state:{
    config:{modeId:'mode_single_17'},match:{round:8,stageId:'map',bossId:'boss',disabledBonds:[]},
    self:{lp:12,funds:0,deployCount:1,deployCap:8,deployTiles:{},bandId:'band_bonus',
      board:[{kind:'chess',uid:2,row:10,col:4,dir:'UP'}],hand:[],temp:[],bonds:[],nextEnemies:[],
      shop:{level:4,slots:[]}}},result:{ready:{submitted:true},sidecar:{ops:[]},
      layout:{stageId:'map',round:8,board:[{uid:2,to:[11,3],dir:'RIGHT'}]}}};
}

test('离线回放按原始 AlphaArk 提议重建步数、奖励、冻结和上下场限制',()=>{
  const ctx=context();
  for(const [kind,uid] of [['buy'],['offer'],['refresh'],['sell'],['field',2],['bench',4],['freeze'],['end']]){
    ctx.record({decision:kind==='offer'?'recruitment reward':'prep',alphaArk:{action:{kind,uid}},command:{name:kind},result:{}});
  }
  assert.deepEqual(ctx.get(),{stats:{buys:1,sells:1,refreshes:1,steps:6},fielded:[2],benched:[4],frozen:true});
  assert.equal(context().get().stats.steps,0);
});

test('目标站位只投影当前回合完整同名单，不修改原始记录',()=>{
  const r=receipt(),before=structuredClone(r);
  const proj=placed(r.state,r.result);
  assert.deepEqual(proj.self.board,[{kind:'chess',uid:2,row:11,col:3,dir:'RIGHT'}]);
  assert.deepEqual(r,before);
  for(const mutate of [r=>r.ready.submitted=false,r=>r.layout.round++,r=>r.layout.board[0].uid++,
    r=>r.layout.board.push(r.layout.board[0]),r=>r.sidecar.ops.push({op:'move'}),r=>r.layout.board[0].dir=null]){
    const copy=structuredClone(r.result);
    mutate(copy);
    assert.equal(placed(r.state,copy),null);
  }
});

test('部署账本不一致、缺生命值或缺少上一回合时不输出分数和决策',()=>{
  const r=receipt();
  assert.deepEqual(blockers(r),[]);
  r.state.self.deployCount=2;
  assert.deepEqual(blockers(r),['deployment']);
  r.state.self.lp=null;
  assert.ok(blockers(r).includes('lp'));
  const q={kind:'aim',name:'空弦'};
  const first=checkFirst(q,r,'layout',[],{session:1,blockers:blockers(r)},null);
  assert.ok(first.blockers.includes('previousRound'));
  for(const key of ['x','score','take'])assert.ok(!(key in first));
});

test('无评分时不报告零耗时，有样本时逐项取热态分位数',()=>{
  assert.deepEqual(times([]),{n:0});
  assert.deepEqual(times([.1,2,14,7]),{n:4,p50:2,p95:14,max:14});
});

for(const id of ['squad-2','squad-3','squad-4']){
  const report=saved('squad-shadow/'+id+'.json'),file=saved(id+'/model.json');
  test(id+' 存档只保留工程指标，评分仅使用有效首个分歧',{skip:!existsSync(report)||!existsSync(file)},()=>{
    const r=read(report),net=read(file);
    assert.ok(r.mode==='mode_single_17'&&r.deployed===false);
    assert.equal(r.prep.exact,157);assert.equal(r.offers.exact,23);
    assert.equal(r.prep.deploymentMismatch,1);assert.equal(r.offers.deploymentMismatch,8);
    assert.equal(r.latencyMs.rebuildAndPredict.n,179);
    assert.equal(r.latencyMs.ranking.n,r.scored*100);
    assert.doesNotMatch(JSON.stringify(r),/commandId|playerId|address|[A-Z]:\\|sessionId|token/);
    const taken=r.sessions.filter(s=>s.first?.x);
    assert.equal(taken.length,r.scored);
    for(const {first:q} of taken){
      assert.deepEqual(q.blockers,[]);
      assert.equal(rankScore(net,q.x),q.score);
      assert.equal(q.take,q.score>net.threshold);
    }
    for(const s of r.sessions){
      assert.ok(s.missingCore.includes('佩佩'));
      if(s.first)assert.ok(r.events.filter(e=>e.session===s.session&&e.line>s.first.line).every(e=>!e.checked));
    }
    assert.equal(readFileSync(saved('squad-shadow/'+id+'.md'),'utf8'),render(r));
    if(id==='squad-2'){
      assert.equal(taken.length,1);
      assert.equal(taken[0].first.round,8);
      assert.equal(taken[0].first.kind,'aim');
      assert.deepEqual(r.sessions[1].first.blockers,['previousRound']);
    }
  });
}
