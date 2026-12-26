import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {nineReport} from '../tools/nine-report.mjs';
import {outcome8} from '../lib/eight-choice.mjs';

function result(bonds,hidden=true,turns=0){
  const rounds=[{bonds,before:{units:turns?['★佩佩']:[]}}];
  const court=Array.from({length:turns},(_,i)=>({round:i+1,full:true,behind:'凛御银灰'}));
  const gains=Object.fromEntries(court.map(c=>[c.round,{rear:{灵巧:12}}]));
  return outcome8({win:true,hiddenCleared:hidden,rounds,court,gains});
}
function fixture(){
  const rows=[
    {seed:101,bans:['聚合','奥术'],unavailable:['奥术'],plan:'engine',target:'聚合',
      base:result({精准:550,聚合:499}),chosen:result({精准:550,聚合:501})},
    {seed:102,bans:['聚合'],unavailable:['聚合'],plan:'relay',target:'助力',
      base:result({灵巧:999,助力:503},true,1),chosen:result({灵巧:999,助力:499},true,3)},
    {seed:103,bans:['精准'],unavailable:['精准'],plan:'relay',target:'助力',
      base:result({聚合:200}),chosen:result({莱塔尼亚:501})},
    {seed:104,bans:[],unavailable:[],plan:null,target:null,
      base:result({聚合:100}),chosen:result({精准:650,奥术:550},false)},
    {seed:105,bans:['灵巧'],unavailable:['灵巧'],plan:'engine',target:'萨尔贡',
      base:result({聚合:130},false),chosen:result({萨尔贡:500,奥术:200,聚合:199,独行:0})}
  ].map(r=>({...r,split:'test'}));
  const extra=(seed,split,source=rows[0])=>[{...source,seed,split,unavailable:undefined}];
  return {groups:{consecutive:rows,eligible:extra(201,'test'),restricted:extra(301,'test'),
    train:extra(401,'train'),valid:extra(501,'valid')}};
}

// Exercise the script actually shipped in the offline file, using only the
// subset of DOM methods needed for options, checkboxes and event callbacks.
function mount(input=fixture()){
  const html=nineReport(input);
  assert.equal(html.match(/<script>/g).length,1);
  assert.equal(html.match(/<\/script>/g).length,1);
  class Element {
    constructor(text='',value=''){this.textContent=text;this.value=value;this.children=[];}
    replaceChildren(...children){this.children=children;this.value=children[0]?.value??'';}
    append(...items){this.children.push(...items);}
    setAttribute(){}
    get selectedIndex(){return this.children.findIndex(c=>c.value===this.value);}
  }
  const elements=Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(([,key])=>[key,new Element()]));
  const document={getElementById:id=>elements[id],createElement:()=>new Element(),
    createTextNode:text=>new Element(text),addEventListener(){}};
  runInNewContext(html.split('<script>')[1].split('</script>')[0],{document,Option:Element});
  const set=(id,value)=>{
    const el=elements[id];
    if(id==='find'){el.value=value;el.oninput();return;}
    assert.ok(el.children.some(c=>c.value===value),'missing option '+value);
    el.value=value;
    el.onchange();
  };
  const toggle=(id,label)=>{
    const box=elements[id].children.find(c=>c.children[1].textContent===label).children[0];
    box.checked=!box.checked;
    box.onchange();
  };
  const seeds=()=>elements.seed.children.map(o=>Number(o.value));
  return {e:elements,seeds,set,toggle};
}

test('the paired report separates other bonds, overlapping highs and failed clears',()=>{
  const {e,seeds,set}=mount();
  assert.match(e.changes.textContent,/其他高层双通新增 2 局、丢失 1 局/);
  assert.match(e.changes.textContent,/多项高层双通新增 1 局、丢失 1 局/);
  assert.match(e.sample.textContent,/3 局/);
  assert.match(e.targets.innerHTML,/助力<\/th><td>2<\/td><td>2<\/td><td>2 → 2<\/td><td>1 → 1<\/td><td>1 → 0/);
  assert.match(e.bonds.innerHTML,/聚合<\/th><td>0 → 1<\/td>.*?233\.0 → 167\.0/);
  assert.doesNotMatch(e.bonds.innerHTML,/独行/);
  set('outcome','其他高层双通');
  assert.deepEqual(seeds(),[101,103]);
  set('outcome','仅其他高层双通');
  assert.deepEqual(seeds(),[103]);
  set('outcome','新增多项高层双通');
  assert.deepEqual(seeds(),[101]);
  set('outcome','丢失多项高层双通');
  assert.deepEqual(seeds(),[102]);
  assert.match(e.court.innerHTML,/第九轮<\/th><td>1<\/td><td>3<\/td><td>36<\/td><td>3<\/td><td>1<\/td><td>1/);
  set('outcome','四合院灵巧满层双通');
  assert.deepEqual(seeds(),[102]);
  set('outcome','新增双通');
  assert.deepEqual(seeds(),[105]);
  assert.match(e.levels.innerHTML,/500 · 中层/);
  assert.match(e.levels.innerHTML,/200 · 中层/);
  assert.match(e.levels.innerHTML,/199 · 低层/);
  set('outcome','本轮未双通');
  assert.deepEqual(seeds(),[104]);
  assert.match(e.sample.textContent,/0 局/);
});

test('bans and public pool eligibility are independent filters and intersect with plan and target',()=>{
  const {e,set,seeds,toggle}=mount();
  toggle('banOptions','聚合');
  assert.deepEqual(seeds(),[101,102]);
  toggle('lockOptions','奥术');
  assert.deepEqual(seeds(),[101]);
  toggle('banOptions','奥术');
  set('target','聚合');
  set('plan','engine');
  set('actual','聚合');
  assert.deepEqual(seeds(),[101]);
  set('plan','relay');
  assert.ok(e.result.hidden);
  assert.equal(e.none.hidden,false);
  e.reset.onclick();
  set('actual','莱塔尼亚');
  set('outcome','达标盟约与目标不同');
  assert.deepEqual(seeds(),[103]);
  e.reset.onclick();
  set('find','105');
  assert.deepEqual(seeds(),[105]);
  e.reset.onclick();
  set('plan','-');
  assert.deepEqual(seeds(),[104]);
  assert.equal(e.byTarget.hidden,true);
  for(const [i,tab] of [...e.tabs.children].entries()){
    tab.onclick();
    assert.equal(seeds().length,i?1:5);
    assert.equal(e.lockGroup.hidden,!!i);
    for(const o of e.outcome.children){
      set('outcome',o.value);
      if(seeds().length){e.next.onclick();e.prev.onclick();}
      else assert.ok(e.result.hidden);
    }
  }
});

test('early decisions keep the exact plan name next to the Chinese label',()=>{
  const input=fixture();
  input.groups.consecutive[0].plan='early';
  input.groups.consecutive[1].plan='commit';
  const {e,set,seeds}=mount(input);
  set('plan','early');
  assert.deepEqual(seeds(),[101]);
  assert.match(e.route.textContent,/补三人核心 · early/);
  set('plan','commit');
  assert.deepEqual(seeds(),[102]);
  assert.match(e.route.textContent,/保护叠层手 · commit/);
});

test('empty cohorts disappear, text cannot inject a script and seed overlap is rejected',()=>{
  const input=fixture();
  input.groups.train=[];
  input.groups.consecutive[0].plan='</script><script>invalid</script>';
  const {e}=mount(input);
  assert.equal(e.tabs.children.length,4);
  assert.match(e.route.textContent,/invalid/);
  input.groups.valid[0].seed=101;
  assert.throws(()=>nineReport(input),/重复/);
  input.groups.valid[0].seed=501;
  input.groups.valid[0].split='test';
  assert.throws(()=>nineReport(input),/用途/);
  input.groups.valid[0].split='valid';
  input.groups.consecutive[4].chosen.high=['萨尔贡'];
  assert.throws(()=>nineReport(input),/高层明细/);
});


test('round-by-round replay switches tracked bond and shows actual formation and intervention',()=>{
  const data=fixture();
  const row={bonds:{精准:510,聚合:216},field:[['迷迭香','8,4','RIGHT']],shop:4,hp:18,action:''};
  data.timelines={101:[[row],[{...row,bonds:{精准:510,聚合:240},action:'留 纯烬艾雅法拉'}]]};
  const {e,set}=mount(data);
  set('find','101');
  assert.equal(e.rounds.hidden,false);
  assert.match(e.pace.innerHTML,/216 · 中层/);
  assert.match(e.pace.innerHTML,/240 · 中层/);
  assert.match(e.pace.innerHTML,/留 纯烬艾雅法拉/);
  assert.match(e.pace.innerHTML,/迷迭香 8,4→/);
  set('track','精准');
  assert.match(e.pace.innerHTML,/510 · 高层/);
  set('find','102');
  assert.equal(e.rounds.hidden,true);
});
