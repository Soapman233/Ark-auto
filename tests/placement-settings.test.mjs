import {test} from 'node:test';
import assert from 'node:assert/strict';
import {basename,dirname} from 'node:path';
import {placementSettings} from '../lib/models.mjs';

const environment=python=>basename(dirname(dirname(python)));

test('placement remains single-request CPU unless explicitly configured',()=>{
  const cpu=placementSettings({});
  assert.equal(cpu.device,'cpu');
  assert.equal(cpu.batch,1);
  assert.equal(environment(cpu.python),'placement-env');
  assert.deepEqual(placementSettings({ARK_PLACEMENT_DEVICE:'cpu',ARK_PLACEMENT_BATCH:'1'}),cpu);
  assert.equal(placementSettings({ARK_PLACEMENT_BATCH:'4'}).batch,4);
});

test('CUDA uses its own interpreter and has room for a slower cold start',()=>{
  const cuda=placementSettings({ARK_PLACEMENT_DEVICE:'cuda',ARK_PLACEMENT_BATCH:'32'});
  assert.equal(cuda.device,'cuda');
  assert.equal(cuda.batch,32);
  assert.equal(environment(cuda.python),'training-cuda');
  assert.ok(cuda.timeoutMs>placementSettings({}).timeoutMs);
});

test('invalid placement settings fail before Python starts',()=>{
  for(const device of ['','gpu','cuda:0','auto']){
    assert.throws(()=>placementSettings({ARK_PLACEMENT_DEVICE:device}),/ARK_PLACEMENT_DEVICE/);
  }
  for(const batch of ['','0','-1','33','1.5','4x','1e1','NaN']){
    assert.throws(()=>placementSettings({ARK_PLACEMENT_BATCH:batch}),/ARK_PLACEMENT_BATCH/);
  }
});
