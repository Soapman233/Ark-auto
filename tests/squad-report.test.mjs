import assert from 'node:assert/strict';
import {test} from 'node:test';
import {existsSync,readFileSync} from 'node:fs';
import {buildReport} from '../tools/squad-report.mjs';

const file=p=>new URL('../'+p,import.meta.url);
const read=p=>JSON.parse(readFileSync(file(p),'utf8'));

test('专项打包只接受已有批次编号和独立评估阶段',()=>{
  for(const id of [0,100,-1,'01','099','../4','4/test'])assert.throws(()=>buildReport(id),/批次编号/);
  for(const phase of ['train','../test',''])assert.throws(()=>buildReport(4,phase));
});

const dir='runs/desktop-lab/squad-4/';
test('复核离线专项权重与评分并保留其他流派数据', {
  skip:!existsSync(file(dir+'valid-result.json'))||!existsSync(file('.runtime/ark-full/ArkHarness/runtime/python.exe'))
},()=>{
  const original=read('client/data/coverage.json');
  const result=read(dir+'valid-result.json');
  const {coverage,bytes,checks,replayed,pass}=buildReport(4,'valid');
  assert.equal(pass,false);
  assert.equal(pass,result.pass);
  assert.deepEqual(bytes,readFileSync(file(dir+'model.json')));
  assert.equal(JSON.parse(bytes).deployed,false);
  assert.deepEqual(checks,read(dir+'valid-checks.json'));
  assert.equal(replayed.checked,checks.length);
  assert.ok(replayed.maxError<1e-8);
  for(const [id,prev] of Object.entries(original.styles)){
    const s=coverage.styles[id];
    if(!['court','leithanien'].includes(id)){
      assert.deepEqual(s,prev);
      continue;
    }
    assert.equal(s.batch,'squad-4');
    assert.equal(s.phase,'valid');
    assert.equal(s.batchPass,result.pass);
    assert.equal(s.pass,result.stylePass[id]);
    assert.equal(s.changed,checks.filter(c=>c.style===id&&c.take).length);
    for(const k of ['n','both','formedBoth','max'])assert.equal(s[k],result.byStyle[id].learned[k]);
  }
  assert.deepEqual(read('client/data/coverage.json'),original);
});
