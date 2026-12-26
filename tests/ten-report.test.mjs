import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {existsSync} from 'node:fs';

function play(seed,t,plan=null){
  const state={target:'萨尔贡',round:15};
  const last={round:15,hp:12,shop:5,bonds:{萨尔贡:t},before:{units:['佩佩']}};
  return {alternative:{seed,win:true,hiddenCleared:true,bans:['精准'],rounds:[last]},
    points:{ten:{protect:{state,plan}}},actions:{15:{field:[['佩佩','1,1','UP']]}}};
}
function load(k){
  if(k==='groups')return {consecutive:[1],eligible:[2],restricted:[3]};
  if(k==='sargon/groups')return {test:[1],replay:[2]};
  if(k.endsWith('/summary'))return {rows:[]};
  if(k==='policy')return {policy:{},protect:true};
  if(k==='report-data')return {groups:{consecutive:[{seed:1,unavailable:['莱塔尼亚']}]}};
  const seed=Number(k.split('/').at(-1)),base=play(seed,500);
  const results={base};
  if(seed===1)results[k.startsWith('sargon/')?'protect':'model']=play(seed,501,'protect');
  return {results};
}
function mount(html){
  class Element {
    constructor(text='',value=''){this.textContent=text;this.value=value;this.children=[];}
    replaceChildren(...children){this.children=children;this.value=children[0]?.value??'';}
    append(...items){this.children.push(...items);}
    setAttribute(){}
    set selectedIndex(i){this.value=this.children[i].value;}
    get selectedIndex(){return this.children.findIndex(c=>c.value===this.value);}
  }
  const elements=Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(([,key])=>[key,new Element()]));
  const document={getElementById:id=>elements[id],createElement:()=>new Element(),
    createTextNode:text=>new Element(text),addEventListener(){}};
  runInNewContext(html.split('<script>')[1].split('</script>')[0],{document,Option:Element});

  return elements;
}
test('both reports support selections and keep historical cases separate',
  {skip:!existsSync(new URL('../runs/bond-training/court-04/selected.json',import.meta.url))},async()=>{
    const {tenReport}=await import('../tools/ten-report.mjs');
    for(const special of [false,true]){
      const e=mount(tenReport(load,special));
      assert.equal(e.seed.children.length,special?1:3);
      assert.ok(e.rounds.innerHTML.includes('501'));
      if(!special)assert.ok(e.route.textContent.includes('实际不可用 莱塔尼亚'));
      e.group.value=special?'replay':'eligible';
      e.group.onchange();
      assert.equal(e.seed.value,'2');
      e.branch.value='protect';
      e.branch.onchange();
      assert.ok(e.content.hidden);
      e.reset.onclick();
      assert.equal(e.content.hidden,false);
    }
  });
