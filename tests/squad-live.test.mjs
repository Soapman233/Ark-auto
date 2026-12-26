import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {matchesDesktop,matchesPrediction,openSession,stateErrors} from '../tools/squad-live.mjs';
import {rankScore} from '../lib/bond-ranker.mjs';

const mode='mode_single_18';
const url=name=>new URL('../runs/desktop-lab/squad-10/'+name+'.json',import.meta.url);
const rowFile='rows/valid-leithanien-16';
const read=name=>JSON.parse(readFileSync(url(name),'utf8'));
const integration={skip:![rowFile,'model','valid','valid-result','valid-package-commands',
  'valid-package-trace-commands'].every(name=>existsSync(url(name)))};

function blocked(reply,reason){
  assert.ok(reply.blocked.includes(reason),JSON.stringify(reply.blocked));
  assert.equal(reply.readOnly,true);
  assert.equal(reply.take,false);
  assert.equal(reply.action,null);
  assert.deepEqual(reply.commands,[]);
}

test('底模提议、桌面实际选择与最终买入槽位分别校验',()=>{
  const raw={action:{kind:'refresh'},count:3,probability:.8,value:5};
  const pick={kind:'buy',idx:1};
  const req={alphaArk:raw,desktopAction:pick,desktopCommand:{name:'buy',slot:1}};
  assert.equal(matchesPrediction(raw,raw),true);
  for(const patch of [{ok:false},{action:pick},{value:null},{count:4},{probability:.6}]){
    assert.equal(matchesPrediction(raw,{...raw,...patch}),false);
  }
  assert.equal(matchesDesktop(pick,req),true);
  assert.equal(matchesDesktop(raw.action,req),false);
  req.desktopCommand.slot=2;
  assert.equal(matchesDesktop(pick,req),false);
  assert.equal(matchesDesktop(pick,{alphaArk:raw}),false);
});

test('拒绝重复 UID、部署数量冲突以及整备末缺失朝向',()=>{
  const unit={id:'a',kind:'chess',uid:1,row:10,col:3,dir:'RIGHT'};
  const self={lp:12,funds:1,deployCap:2,deployCount:1,bandId:'b',board:[unit],bonds:[],
    temp:Array(5).fill(null),hand:Array(10).fill(null),deployTiles:{},nextEnemies:[],shop:{level:2,slots:[]}};
  const state={config:{modeId:mode},match:{round:3,stageId:'s',bossId:'b',disabledBonds:[]},self};
  assert.deepEqual(stateErrors(state,mode,'layout'),[]);
  assert.deepEqual(stateErrors(state,mode,'offer'),['offer']);
  unit.dir=null;
  assert.deepEqual(stateErrors(state,mode,'econ'),[]);
  assert.deepEqual(stateErrors(state,mode,'layout'),['board']);
  self.deployCount=2;
  self.hand[1]=unit;
  assert.deepEqual(stateErrors(state,mode,'econ'),['deployment','uid']);
});

// Synthetic N18 position using only a validation roster. Never used as a
// live receipt, a performance sample or a passage through the real client.
function fixture(){
  const v=read(rowFile).out.learned;
  const {x,command:{own}}=v.first;
  const byUid=uid=>uid===null?null:{...own.pieces.find(x=>x.uid===uid),items:[]};
  return {phase:'layout',state:{config:{modeId:mode},match:{round:x[0],stageId:v.opening.stage,
    bossId:v.opening.boss,disabledBonds:v.opening.disabled},self:{lp:x[1],deployCount:own.board.length,
    deployCap:x[5],funds:x[3],bandId:v.opening.band,deployTiles:own.tiles,
    board:own.board.map(b=>({...byUid(b.uid),...b})),hand:own.hand.map(byUid),temp:own.temp.map(byUid),
    bonds:[{bondId:'lethaniaShip',layers:x[9],count:x[22],active:!!x[8]},
      {bondId:'preciShip',layers:x[10],count:3,active:true}],nextEnemies:[],shop:{level:x[2],slots:[]}}}};
}
async function seeded(packet){
  const session=await openSession('leithanien',mode);
  const prev=structuredClone(packet);
  prev.state.match.round--;
  blocked(await session(prev),'previousRound');
  return session;
}

test('实跑第十批模型与 N18 引擎，核对换人提案和重复提交闭锁',integration,async()=>{
  const packet=fixture(),handle=await seeded(packet);
  const r=await handle(packet);
  assert.equal(r.ok,true,r.error);
  assert.equal(r.engineMode,mode);
  assert.equal(r.trainedMode,'mode_single_20');
  assert.equal(r.batch,'squad-10');
  assert.deepEqual(r.blocked,[]);
  assert.equal(r.scored,true);
  assert.equal(r.first.score,rankScore(read('model'),r.first.x));
  assert.ok(r.first.score>r.threshold);
  assert.equal(r.take,true);
  assert.deepEqual(r.action,r.commands[0].candidate);
  assert.deepEqual(r.action,read(rowFile).out.learned.first.command.candidate);
  blocked(await handle(packet),'gameOrSequenceChanged');
  blocked(await handle({phase:'ping'}),'gameOrSequenceChanged');
});

test('缺核心或缺前一回合时仅保留首个分歧的影子分数',integration,async()=>{
  for(const missingCore of [true,false]){
    const p=fixture();
    if(missingCore)p.state.match.disabledBonds.push('arcaneShip');
    const h=missingCore?await seeded(p):await openSession('leithanien',mode);
    const r=await h(p);
    blocked(r,missingCore?'coreMissing':'previousRound');
    if(missingCore)assert.ok(r.missingCore.includes('霍尔海雅'));
    assert.equal(r.scored,true);
    assert.ok(r.first.score>r.threshold);
    blocked(await h(p),'blockedTrajectory');
  }
});

test('实跑 AlphaArk，桌面指令或底模证据不一致即阻断',integration,async()=>{
  const p=fixture(),handle=await seeded(p);
  Object.assign(p,{phase:'econ',stats:{buys:0,sells:0,refreshes:0,steps:0},fielded:[],benched:[],frozen:false,
    alphaArk:{action:{kind:'refresh'},value:4.197686672210693,probability:.9830920577712505,count:26},
    desktopCommand:{name:'refresh'}});
  p.state.self.funds=5;
  Object.assign(p.state.self.shop,{refreshPrice:1,upgradePrice:5,
    slots:[{id:'chess_char_2_01_a',price:2,kind:'chess',frozen:false,sold:false}]});
  const result=await handle(p);
  assert.equal(result.ok,true,result.error);
  assert.equal(result.engineMode,mode);
  assert.equal(result.baseline.matched,true);
  assert.equal(result.baseline.desktopMatched,true);
  assert.deepEqual(result.blocked,[]);
  assert.equal(result.take,false);
  p.desktopCommand.name='end';
  blocked(await handle(p),'desktopMismatch');
  p.desktopCommand.name='refresh';
  p.alphaArk.count++;
  blocked(await handle(p),'baselineMismatch');
});

test('规程不匹配或调用方中止时不可复用会话',integration,async()=>{
  const h=await openSession('court',mode);
  const p=fixture();
  p.state.config.modeId='mode_single_20';
  blocked(await h(p),'mode');
  blocked(await h(fixture()),'unsafeHistory');
  const h2=await openSession('court',mode);
  blocked(await h2({phase:'abort'}),'abort');
  blocked(await h2(fixture()),'abort');
});
