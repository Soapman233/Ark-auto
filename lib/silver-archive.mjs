import {existsSync,readFileSync,writeFileSync,renameSync,mkdirSync} from 'node:fs';
import assert from 'node:assert/strict';
import {version} from './study.mjs';

export const home=new URL('../runs/bond-training/court-05/',import.meta.url);
export const file=k=>new URL(k+'.json',home);
export const read=k=>JSON.parse(readFileSync(file(k),'utf8'));
export const exists=k=>existsSync(file(k));
export function save(k,data){
  mkdirSync(new URL('.',file(k)),{recursive:true});
  writeFileSync(file(k+'.tmp'),JSON.stringify(data));
  renameSync(file(k+'.tmp'),file(k));
}
export function frozen(k,data){
  if(exists(k))assert.deepEqual(read(k),data,'存档配置不一致 '+k);
  else save(k,data);
}
export const prev=read('../court-04/selected');
export const tempo=read('../court-04/holdout/config').tempo;
export function history(){
  const data=new Map();
  for(const group of ['train','valid','paired','recovery','eligible','prior']){
    const src=group==='prior'?'../court-04/holdout/':'../court-03/retain/'+group+'/';
    const cfg=read(src+'config');
    assert.deepEqual(cfg.tempo,tempo);
    assert.equal(cfg.version,version);
    for(const seed of cfg.seeds){
      assert.ok(!data.has(seed));
      const p=read(src+seed);
      if(group!=='prior'&&exists('../court-04/stop/'+seed)){
        const q=read('../court-04/stop/'+seed);
        assert.deepEqual(q.decision,p.decision);
        p.review=q.review;
        p.stopped=q.alternative;
      }
      assert.equal(seed,p.seed);
      data.set(seed,{...p,group});
    }
  }
  return data;
}
export function redirect(p){
  if(!p.decision||p.decision.round>9)return;
  return [7,8,9].find(r=>{
    if(!p.actions[r]?.level?.redirected)return false;
    const held=p.actions[r-1].held;
    return !held.includes('佩佩')||held.length<2;
  });
}
export const finishing=p=>p.decision?.round<=9&&p.review?.eligible&&p.actions[14]&&
  p.alternative.court.slice(0,13).some(c=>c.full&&c.behind==='凛御银灰');
