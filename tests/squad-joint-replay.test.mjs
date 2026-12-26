import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {openSession} from '../tools/squad-live.mjs';
import {diagnostic} from '../tools/squad-joint-replay.mjs';
import {fixture,jointChecks} from '../tools/squad-joint-checks.mjs';

const root=new URL('../',import.meta.url);
test('回放的联合模式不向单人实机接口开放',async()=>{
  for(const mode of ['funny','normal','hard','abyss']){
    await assert.rejects(openSession('court','mode_multi_'+mode),/unsupported mode/);
  }
});
test('回放将指挥不匹配、缺失上轮布阵和错误轮次分开记录',()=>{
  const style={commander:'a'},row={round:3,state:{
    self:{bandId:'b'},match:{round:3},config:{modeId:'mode_multi_funny'}}};
  assert.deepEqual(diagnostic(row,style,1),['commanderMismatch','missingPriorLayout']);
  row.state.self.bandId='a';
  assert.deepEqual(diagnostic(row,style,2),[]);
  row.state.config.modeId='mode_single_20';
  row.round=4;
  assert.deepEqual(diagnostic(row,style,2),['notJoint','roundMismatch']);
});
test('客户端样本仅含离线四席首次分歧，分数可从原始对照记录复算',{
  skip:!existsSync(new URL('runs/desktop-lab/squad-10-coop-probe/mode_multi_funny-leithanien-286140000/summary-24.json',root))
},()=>{
  const data=JSON.parse(readFileSync(new URL(fixture,root)));
  assert.deepEqual(jointChecks(),data);
  assert.equal(data.pairs,96);
  assert.equal(data.cases.length,16);
  assert.equal(data.cases.filter(q=>q.take).length,8);
  for(const [style,total,taken] of [['court',9,7],['leithanien',7,1]]){
    const rows=data.cases.filter(q=>q.style===style);
    assert.equal(rows.length,total);
    assert.equal(rows.filter(q=>q.take).length,taken);
  }
  for(const q of data.cases){
    assert.equal(q.x.length,50);
    assert.equal(q.style==='court',q.mode==='mode_multi_normal');
  }
});
