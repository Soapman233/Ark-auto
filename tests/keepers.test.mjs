import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {guardedPick,keepers} from '../lib/keepers.mjs';
import {quality} from '../lib/keepers-fit.mjs';
import {verifyBatch,replay,coverage} from '../tools/keepers-report.mjs';

const root=new URL('../',import.meta.url);
const read=f=>JSON.parse(readFileSync(new URL(f,root),'utf8'));
const court=read('client/data/styles.json').find(s=>s.id==='court');

test('每局只保护一次，拒绝付费刷新、提前收工、重复保护和无主盟约的保牌',()=>{
  const ps={lp:15,funds:4,deployCount:5,deployCap:5,shop:{freeRefreshes:0},
    bonds:{[court.main]:{active:true}}};
  const ctx={turn:8,total:0,steps:0,saves:0,once:true,protected:new Set()};
  const cands=['sell','end','refresh'].map(kind=>({act:{kind}}));
  const t={held:['佩佩','凛御银灰'],on:['佩佩','凛御银灰']};
  const pick=()=>guardedPick(court,{round:10},ps,cands,[10,9,3],0,ctx,t,'佩佩');
  assert.equal(pick(),undefined);
  ps.shop.freeRefreshes=1;
  assert.deepEqual(pick(),{i:2,n:'佩佩',kind:'protect'});
  ps.shop.frozen=true;
  assert.equal(pick(),undefined);
  ps.funds=1;
  assert.equal(pick().i,1);
  ctx.protected.add('银灰');
  assert.equal(pick(),undefined);
  ctx.protected.clear();
  ps.bonds[court.main].active=false;
  assert.equal(pick(),undefined);
  ps.bonds[court.main].active=true;
  ctx.total=5;
  assert.equal(pick(),undefined);
});

test('不同流派和不同干预版本不能误用同一模型',()=>{
  assert.throws(()=>keepers({id:'meter'},'base',[],[]));
  assert.throws(()=>keepers(court,'learned',[],[],{specialist:'keepers-v1',
    threshold:.25,supportedStyles:['court','leithanien'],guarded:true,once:false},true,true));
});

test('只满足成型无法抵消失去双通',()=>{
  const sample={passed:15,win:true,both:true,formedRounds:0,rounds:[{count:1,formed:false}],
    changes:[],counters:{layout:0},peakCore:1,target:110,peak:200};
  const lost={...sample,both:false,formedRounds:8,rounds:[{count:4,formed:true}],target:999};
  assert.ok(quality(sample)>quality(lost));
});

const available=existsSync(new URL('runs/desktop-lab/keepers-3/summary.json',root))&&
  existsSync(new URL('client/data/lab/checks.json',root));
test('三批独立开局逐条复算，旧版样本和桌面数据一致，内置 Python 复核全部候选评分',{skip:!available},()=>{
  const seen=new Set();
  const batches=[1,2,3].map(i=>verifyBatch('keepers-'+i,seen));
  assert.equal(seen.size,864);
  const last=batches.at(-1);
  assert.deepEqual(coverage(last),read('client/data/coverage.json'));
  assert.deepEqual(last.model,read('client/data/lab/model.json'));
  assert.deepEqual(last.checks,read('client/data/lab/checks.json'));
  assert.equal(coverage(last).styles.meter,undefined);
  assert.equal(coverage(last).styles.limit,undefined);
  assert.equal(coverage(last).styles.vision.samples,26);
  const runtime=fileURLToPath(new URL('.runtime/ark-full/ArkHarness/runtime/python.exe',root));
  if(existsSync(runtime))replay(fileURLToPath(root),fileURLToPath(new URL('client/data/lab/model.json',root)),last.checks);
});

const history='runs/desktop-lab/keepers-3/historical-1880601252.json';
test('历史回放区分首次部署、整备结束仍在场和跨回合保留',{skip:!existsSync(new URL(history,root))},()=>{
  const {out,summary,diagnosticOnly}=read(history);
  assert.equal(diagnosticOnly,true);
  assert.deepEqual(summary.base,summary.learned);
  assert.equal(summary.base.target,231);
  assert.deepEqual(summary.deploy.held,[]);
  assert.deepEqual(summary.retain.held,[12]);
  assert.deepEqual(summary.twoRounds.held,[12]);
  assert.ok(Object.values(summary).every(v=>v.both&&!v.formed));
  const [field,drop]=out.deploy.trace;
  assert.equal(field.uid,drop.uid);
  assert.equal(field.round,drop.round);
  assert.equal(field.to,'field');
  assert.equal(drop.to,'sell');
  assert.ok(summary.retain.target<summary.base.target&&summary.twoRounds.target<summary.base.target);
});
