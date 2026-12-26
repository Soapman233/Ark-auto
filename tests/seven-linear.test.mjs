import {test} from 'node:test';
import {existsSync,readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {accelerateLinear} from '../lib/seven-linear.mjs';

const target=new URL('../.runtime/alpha/training/econ/full/attn/attn.mjs',import.meta.url);
const net=new URL('../.runtime/alpha/econ-v0.3.1',import.meta.url);
const installed=existsSync(target);
const load=src=>import('data:text/javascript;base64,'+Buffer.from(src+'\nexport {lin};').toString('base64'));
const bytes=x=>Buffer.from(x.buffer,x.byteOffset,x.byteLength);

function generator() {
  let seed=20261221;
  return length=>Float32Array.from({length},()=>{
    seed=(Math.imul(seed,1664525)+1013904223)>>>0;
    return (seed/2147483648-1)*(seed%5===0?1e-6:20);
  });
}

test('only the pinned attention model can use blocked linear projection',()=>{
  const dummy={format:'module',source:'export const foo=1;'};
  assert.equal(accelerateLinear(target.href+'?other',dummy),dummy);
  assert.throws(()=>accelerateLinear(target.href,dummy),/版本不匹配/);
});

test('blocked linear is bit-identical to the pinned implementation, including tails', {skip:!installed},async()=>{
  const source=readFileSync(target,'utf8');
  const result=accelerateLinear(target.href,{source:Buffer.from(source),format:'module'});
  assert.equal(result.format,'module');
  assert.ok(result.source.includes('function scalarLinear('));
  const base=await load(source),fast=await load(result.source);
  const rand=generator();
  for(const [i,o] of [[1,1],[7,3],[4,4],[92,128],[128,384],[128,256],[160,128],[257,128],[512,128]]){
    for(const b of [null,rand(o)]){
      const l={W:rand(i*o),i,o,b};
      for(const n of [0,1,2,3,4,5,7,8,11,27]){
        const x=rand(i*n);
        assert.deepEqual(bytes(fast.lin(l,x,n)),bytes(base.lin(l,x,n)));
      }
    }
  }
});

test('full economy network logits and value match using installed weights',
  {skip:!installed||!existsSync(net)||!existsSync(fileURLToPath(net)+'.json')},async()=>{
  const source=readFileSync(target,'utf8');
  const base=await load(source),fast=await load(accelerateLinear(target.href,{source}).source);
  const model=base.loadAttn(fileURLToPath(net)),rand=generator();
  for(const [tokens,candidates] of [[1,0],[3,5],[28,17],[31,20]]){
    const ti=new Int16Array(tokens*base.TI);
    for(let t=0;t<tokens;t++)ti[t*base.TI]=t%5;
    const ptr=Array.from({length:candidates},(_,j)=>[j%tokens,-1]);
    const cands=ptr.map(()=>({t:0,dyn:rand(model.dynW)}));
    const args=[model,ti,rand(tokens*base.TF),ptr,cands];
    const expected=base.forward(...args),actual=fast.forward(...args);
    assert.ok(Number.isFinite(actual.value)&&actual.logits.every(Number.isFinite));
    assert.equal(actual.value,expected.value);
    assert.deepEqual(bytes(actual.logits),bytes(expected.logits));
  }
});
