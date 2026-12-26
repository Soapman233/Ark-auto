import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {existsSync} from 'node:fs';
import {outcome11} from '../lib/eleven-metrics.mjs';

const opts={skip:!existsSync(new URL('../runs/bond-training/court-04/selected.json',import.meta.url))};
function fixture(){
  const data={benchmark:{rows:[]}};
  function add(seed,bans,missing,unavailable,original,previous,final,plan,target,action){
    function game({hidden=true,bonds,pallas=false,sargon=0,court=false}){
      const units=pallas?['★帕拉斯','★帕拉斯']:['普通干员'];
      const rounds=Array.from({length:15},(_,j)=>({round:j+1,before:{units},hp:13,shop:j<11?5:6,
        bonds:j===11?{萨尔贡:sargon}:bonds}));
      return {seed,win:true,hiddenCleared:hidden,total:Object.values(bonds).reduce((a,b)=>a+b,0),rounds,bans,
        gains:court?{15:{rear:{灵巧:20}}}:{},court:rounds.map(({round})=>({round,full:court,behind:'凛御银灰'}))};
    }
    const a=game(original),b=game(previous),c=game(final);
    data['alpha/'+seed]=a;
    const eleven=plan?{[plan]:{state:{round:12,target},plan}}:{};
    const actions=plan?{12:{eleven:[{plan,target,...action}]}}:{};
    const model={alternative:c,points:{eleven},actions};
    const file=plan?'challenger':undefined;
    data['duel/'+seed]={results:{model:plan?{alternative:b}:model}};
    if(plan)data['challenger/'+seed]={results:{model}};
    if(seed===102)data['duel/'+seed]={results:{base:{alternative:b},model:{alternative:a}}};
    data.benchmark.rows.push({seed,bans,missing,unavailable,base:outcome11(a),trunk:outcome11(b),chosen:outcome11(c),plan,file});
  }
  add(101,['奥术'],[],[],{bonds:{助力:500}},{bonds:{助力:499}},{bonds:{助力:581,精准:579},pallas:true},
    'pallas','助力',{from:'refresh',to:'level',detail:{level:5,cost:10,pallas:2,goldenPallas:1}});
  add(102,['精准','莱塔尼亚'],['佩佩'],['莱塔尼亚'],{bonds:{精准:509},sargon:120},{bonds:{精准:499},sargon:120},
    {bonds:{萨尔贡:389},sargon:120},'sargon','萨尔贡',
    {from:'bench',to:'end',detail:{card:'鸿雪',layers:228}});
  const court={bonds:{灵巧:999},court:true};
  add(103,['精准'],[],[],{bonds:{精准:612},hidden:false},court,court,null);
  add(104,[],['阿米娅'],[],{bonds:{聚合:501}},{bonds:{聚合:501}},{bonds:{聚合:602},hidden:false},'variety','聚合',
    {from:'equip',to:'equip',detail:{item:'随身身份牌',from:'</script>',to:'遥'}});
  return data;
}
async function mount(){
  const {elevenReport}=await import('../tools/eleven-report.mjs');
  const data=fixture();
  const html=elevenReport(k=>data[k]);
  assert.match(html,/候选未晋级，留用第八轮策略/);
  assert.equal(html.match(/<\/script>/g).length,1);
  class Element {
    constructor(text='',value=''){this.textContent=text;this.value=value;this.children=[];}
    replaceChildren(...items){this.children=items;this.selectedIndex=0;}
    set selectedIndex(i){this.value=this.children[i]?.value??'';}
    get selectedIndex(){return this.children.findIndex(c=>c.value===this.value);}
  }
  const e=Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(([,id])=>[id,new Element()]));
  const document={getElementById:id=>e[id]};
  runInNewContext(html.split('<script>')[1].split('</script>')[0],{document,Option:Element});
  function set(id,v){
    assert.ok(e[id].children.some(o=>o.value===v),id+' '+v);
    e[id].value=v;
    e[id].onchange();
  }
  return {e,set,seeds:()=>e.content.hidden?[]:e.seed.children.map(o=>Number(o.value))};
}

test('paired counters and frame details use outcomes from each reference',opts,async()=>{
  const {e,set,seeds}=await mount();
  assert.deepEqual(seeds(),[101,102,103,104]);
  assert.match(e.scores.innerHTML,/第十一阶段候选/);
  assert.match(e.kept.textContent,/留用/);
  assert.match(e.headline.textContent,/双通 3 → 3，高层双通 2 → 2，四合院 999 双通 0 → 1/);
  assert.match(e.rounds.innerHTML,/5 本升 6 本/);
  assert.match(e.chart.innerHTML,/polyline/);
  set('filter','出现退步');
  assert.deepEqual(seeds(),[102,104]);
  set('reference','trunk');
  assert.deepEqual(seeds(),[104]);
  assert.match(e.rounds.innerHTML,/&lt;\/script&gt; → 遥/);
  set('filter','新增高层双通');
  assert.deepEqual(seeds(),[101]);
  set('reference','base');
  assert.deepEqual(seeds(),[101,103]);
  set('filter','失去双通');
  assert.deepEqual(seeds(),[104]);
  set('filter','新增双通');
  assert.deepEqual(seeds(),[103]);
  set('filter','失去高层双通');
  assert.deepEqual(seeds(),[102,104]);
});

test('availability, lineup, policy and seed filters compose and reset',opts,async()=>{
  const {e,set,seeds}=await mount();
  set('ban','精准');
  assert.deepEqual(seeds(),[102,103]);
  set('group','four');
  assert.deepEqual(seeds(),[103]);
  set('off','莱塔尼亚');
  assert.deepEqual(seeds(),[]);
  set('group','missing');
  assert.deepEqual(seeds(),[102]);
  assert.match(e.rounds.innerHTML,/保留鸿雪/);
  e.reset.onclick();
  set('filter','新增双精锐帕拉斯双通');
  assert.deepEqual(seeds(),[101]);
  set('filter','萨尔贡由失效变为生效');
  assert.deepEqual(seeds(),[102]);
  set('filter','聚合失去高层双通');
  assert.deepEqual(seeds(),[104]);
  e.reset.onclick();
  set('plan','none');
  assert.deepEqual(seeds(),[103]);
  set('plan','any');
  assert.deepEqual(seeds(),[101,102,104]);
  e.search.value='104';
  e.search.oninput();
  assert.deepEqual(seeds(),[104]);
  e.reset.onclick();
  set('seed','101');
  set('bond','精准');
  assert.match(e.rounds.innerHTML,/579/);
  e.prev.onclick();
  assert.equal(e.seed.value,'104');
  e.next.onclick();
  assert.equal(e.seed.value,'101');
});

test('mismatched opening or altered statistics cannot be presented as a paired game',opts,async()=>{
  const {elevenReport}=await import('../tools/eleven-report.mjs');
  const data=fixture();
  data.benchmark.rows[0].chosen.total++;
  assert.throws(()=>elevenReport(k=>data[k]),/对局与汇总不一致/);
  data.benchmark.rows[0].chosen.total--;
  data.benchmark.rows.push(data.benchmark.rows[0]);
  assert.throws(()=>elevenReport(k=>data[k]),/重复/);
});
