import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {panel} from '../lib/webtrain-panel.mjs';

// Run the shipped HTML script and simulate local file load/error callbacks.
function mount(){
  const html=panel();
  const ids=[...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(ids.length,new Set(ids).size);
  const els=Object.fromEntries(ids.map(id=>[id,{dataset:{},writes:0,
    set innerHTML(s){this.writes++;this.body=s;},get innerHTML(){return this.body;}
  }]));
  const window={},pending=new Set(),timer={};
  const document={
    getElementById:id=>els[id],
    createElement(tag){
      assert.equal(tag,'script');
      return {remove(){pending.delete(this);}};
    },
    head:{appendChild(s){pending.add(s);}}
  };
  const setInterval=(fn,delay)=>{timer.tick=fn;assert.equal(delay,4000);};
  runInNewContext(html.split('<script>')[1].split('</script>')[0],{document,window,setInterval});
  function load(data){
    assert.equal(pending.size,1);
    const s=[...pending][0];
    assert.match(s.src,/^\.\/progress\.js\?t=\d+-\d+$/);
    if(data===null)s.onerror();
    else{
      if(data!==undefined)window.arkStatus=data;
      s.onload();
    }
    assert.equal(pending.size,0);
    return s.src;
  }
  return {els,load,tick:timer.tick};
}

test('offline polling uses one request, retries, and keeps the last successful snapshot',()=>{
  const {els,load,tick}=mount();
  tick();
  const url=load(null);
  assert.match(els.warning.textContent,/等待同目录/);
  const data={name:'演示',state:'running',phase:'sample',workers:8,services:2,device:'cuda',
    cycle:3,seeds:75,games:100,speed:30.25,maxSeeds:200,batchDone:9,batchSize:25,
    train:{pallas:6,sargon:4,variety:5},coverage:{聚合:2,'<img>':1,莱塔尼亚:5}};
  tick();assert.notEqual(load(data),url);
  assert.equal(els.warning.textContent,'');
  assert.equal(els.phase.textContent,'第 3 轮 · 对局采样');
  assert.equal(els.pairs.textContent,'15');
  assert.equal(els.progress.value,9);
  assert.equal(els.progress.max,25);
  assert.match(els.arms.innerHTML,/width:40%/);
  assert.match(els.coverage.innerHTML,/莱塔尼亚.*聚合.*&lt;img&gt;/);
  const n=els.arms.writes;
  tick();load(undefined);
  assert.match(els.warning.textContent,/上次/);
  assert.equal(els.pairs.textContent,'15');
  tick();load({...data,batchDone:18});
  assert.equal(els.progress.value,18);
  assert.equal(els.arms.writes,n);
  tick();load({...data,updatedAt:'2000-01-01T00:00:00Z'});
  assert.match(els.warning.textContent,/5 分钟/);
});

test('sparse startup, pause, error and budget stop are distinct from stability',()=>{
  const {els,load,tick}=mount();
  load({state:'ready'});
  assert.equal(els.batch.hidden,true);
  assert.equal(els.comparison.hidden,true);
  assert.equal(els.pairs.textContent,'—');
  for(const [state,label] of [['paused','已暂停'],['failed','训练出错'],['budget','已达预算，未判稳'],['stable','达到停训条件']]){
    tick();load({state,phase:'done',message:'<断点>',batchDone:1,batchSize:1});
    assert.equal(els.state.textContent,label);
    assert.equal(els.batch.hidden,true);
    assert.equal(els.message.textContent,'<断点>');
  }
});

test('cycle comparisons retain all three counts and use all games as the high-clear denominator',()=>{
  const {els,load}=mount();
  const base={games:40,hidden:37,doubleHigh:4,multi:1,courtCap:0};
  const candidate={...base,doubleHigh:8},champion={...base,doubleHigh:6};
  const item={trainSeeds:200,validSeeds:40,selected:['sargon'],base,candidate,champion};
  load({state:'stable',phase:'done',stale:3,patience:3,
    history:[{cycle:1,...item},{cycle:2,...item,selected:[]}],comparison:{alpha:base,champion,candidate}});
  assert.match(els.history.innerHTML,/4 → 8 → 6/);
  assert.match(els.history.innerHTML,/无.*萨尔贡/);
  assert.equal(els.comparison.hidden,false);
  assert.match(els.final.innerHTML,/10\.0%.*20\.0%.*15\.0%/);
  assert.equal(els.stale.textContent,'3 / 3');
});
