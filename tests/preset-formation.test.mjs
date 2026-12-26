import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {definitions,formation} from '../lib/preset-formation.mjs';

const catalog = JSON.parse(readFileSync(new URL('../client/data/styles.json',import.meta.url),'utf8'));
const styles = Object.fromEntries(catalog.map(style => [style.id,style]));
const court = {full:true,center:'佩佩',behind:'凛御银灰',amiya:true,mon:true};

// Only the relevant members are named. The engine supplies the effective
// count and activation independently of which members belong to the preset.
function snapshot(id,names,support=[],count=3) {
  const chess = id => ({kind:'chess',id});
  const board = new Map(names.map((name,i) => [i,chess(name)]));
  const bonds = Object.fromEntries(support.map(key => [key,{active:true,count:2}]));
  bonds[styles[id].main] = {active:true,count};
  return {board,bonds,hand:[],gd:{chess:name => ({name})}};
}

const examples = {
  court: [['佩佩','阿米娅','Mon3tr','凛御银灰']],
  xiexu: [['角峰','复奏'],['kjeragShip']],
  sargon: [['鸿雪','森蚺'],['swiftShip']],
  leithanien: [['折光','霍尔海雅'],['preciShip']],
  vision: [['空弦','凯瑟琳']],
  siracusa: [['拉普兰德','奥斯塔']],
  kjerag: [['雪猎','初雪']],
  ursus: [['奥尔佳','真理'],['kjeragShip']],
  precision: [['伺夜'],['siracusaShip']],
  assist: [['帕拉斯'],['skillfulShip']],
  victoria: [['涤火杰西卡'],['steadShip','skillfulShip','swiftShip'],6],
  iberia: [['棘刺'],['arcaneShip']],
  yan: [['仇白','黍']]
};

test('所有可选预设都有独立判据，跳过研究项，未知预设报错',()=>{
  const active = catalog.filter(s=>s.status==='rules').map(s=>s.id).sort();
  assert.equal(active.length,13);
  assert.deepEqual(Object.keys(definitions).sort(),active);
  assert.deepEqual(Object.keys(examples).sort(),active);
  for (const id of ['meter','limit']) {
    assert.equal(styles[id].status,'study');
    assert.equal(formation(styles[id],null),false);
  }
  assert.throws(()=>formation({id:'new-style'},null),/缺少流派成型判据/);
});

for (const [id,args] of Object.entries(examples)) {
  const style = styles[id];
  test(style.name+' 必须同时满足主盟约、特征成员和指定搭配',()=>{
    const check = ps => formation(style,ps,id==='court'?court:undefined);
    const make = () => snapshot(id,...args);
    assert.ok(definitions[id].length > 0);
    assert.equal(check(make()),true);
    for (const key of Object.keys(make().bonds)) {
      const ps = make();
      ps.bonds[key].active = false;
      assert.equal(check(ps),false,key);
      delete ps.bonds[key];
      assert.equal(check(ps),false,key);
    }
    const ps = make();
    const first = ps.board.get(0);
    ps.board.set(0,{...first,kind:'token'});
    if (id!=='vision') ps.hand.push(first);
    assert.equal(check(ps),false);
  });
}

test('四人同场仍要检查实际覆盖、中心和后位',()=>{
  const ps = snapshot('court',...examples.court);
  for (const layout of [undefined,{...court,full:false},{...court,center:'霍尔海雅'},{...court,behind:'仇白'}]) {
    assert.equal(formation(styles.court,ps,layout),false);
  }
});

test('远见计正式手牌，重复成员和临时槽不补人数',()=>{
  const ps = snapshot('vision',['空弦','空弦']);
  ps.hand = [null,{kind:'chess',id:'空弦'}];
  ps.temp = [{kind:'chess',id:'凯瑟琳'}];
  assert.equal(formation(styles.vision,ps),false);
  ps.hand.push(ps.temp.pop());
  assert.equal(formation(styles.vision,ps),true);
});

test('六莱与三莱外援均可成型，维多利亚须达 6222',()=>{
  const le = snapshot('leithanien',['折光','薇薇安娜'],[],5);
  assert.equal(formation(styles.leithanien,le),false);
  le.bonds.lethaniaShip.count = 6;
  assert.equal(formation(styles.leithanien,le),true);
  le.bonds.lethaniaShip.count = 3;
  le.bonds.skillfulShip = {active:true,count:2};
  assert.equal(formation(styles.leithanien,le),true);
  const vic = snapshot('victoria',['涤火杰西卡'],['steadShip','skillfulShip','arcaneShip'],6);
  assert.equal(formation(styles.victoria,vic),true);
  for (const b of Object.values(vic.bonds)) {
    b.count--;
    assert.equal(formation(styles.victoria,vic),false);
    b.count++;
  }
});

test('双核心不足以替代指定的低费成员或萨尔贡输出',()=>{
  for (const [id,names] of [
    ['xiexu',['复奏','奥斯塔']],['siracusa',['伺夜','复奏']],
    ['kjerag',['初雪','耶拉']],['sargon',['森蚺','卡涅利安']]
  ]) {
    assert.equal(formation(styles[id],snapshot(id,names,examples[id][1])),false,id);
  }
});
