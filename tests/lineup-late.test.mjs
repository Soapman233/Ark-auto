import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {GameData} from '../.runtime/engine/server/match/gamedata.js';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {version} from '../lib/study.mjs';
import {lateProposal} from '../lib/lineup-late.mjs';

const data=getVersionData(version),gd=new GameData(data,'mode_single_20');
const ids=new Map(gd.visibleChess.map(id=>[gd.chess(id).name,id]));
const styles=JSON.parse(readFileSync(new URL('../client/data/styles.json',import.meta.url),'utf8'));
const buy={kind:'buy',idx:0},sell=uid=>({kind:'sell',uid}),bench=uid=>({kind:'bench',uid});
const field=p=>({kind:'field',uid:p.uid});

function setup(id,units){
  const style=styles.find(s=>s.id===id);
  let uid=0;
  function card(n){
    const id=ids.get(n.replace(/^★/,''));
    assert.ok(id,n);
    return {id:n.startsWith('★')?gd.goldenIdOf(id):id,kind:'chess',uid:++uid,items:[]};
  }
  const m={round:10,bondPlayable:()=>true,chessExcluded:()=>false};
  const ps={m,gd,lp:18,funds:8,layers:{},temp:[],hand:[null,null,null,null],
    board:new Map(units.map((n,i)=>['9,'+(i+2),card(n)])),
    shop:{slots:[],level:6,freeRefreshes:0},deployCap:8,
    get deployCount(){return this.board.size;},
    get bonds(){return computeBonds(gd,this);},
    _legal(){this.cache=true;return true;},
    priceOf:p=>gd.chess(p.id).price,
    completesChessMerge(id){
      return [...this.board.values(),...this.hand,...this.temp].filter(p=>p?.id===id).length+1>=gd.mergeCount(id);
    },
    find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {area:'board',key,piece};
      const piece=this.hand.find(q=>q?.uid===uid);
      if(piece)return {area:'hand',piece};
    }};
  const ctx={peakCore:0,formed:false,sold:new Set()};
  function check(stage,...actions){
    const cands=actions.map(a=>({act:typeof a==='string'?{kind:a}:a}));
    const logits=cands.map((_,i)=>-i);
    const snapshot=()=>structuredClone([ctx,ps.hand,ps.temp,ps.board,ps.shop,ps.cache,ps.funds,ps.layers,cands,logits]);
    const before=snapshot();
    const out=lateProposal(stage,style,m,ps,cands,logits,0,ctx);
    assert.deepEqual(snapshot(),before);
    if(out){
      assert.ok(Number.isInteger(out.i)&&out.i>0&&out.i<cands.length);
      assert.ok(out.reason);
    }
    return out;
  }
  return {ps,m,card,ctx,hold:(...a)=>check('hold',...a),stack:(...a)=>check('stack',...a)};
}

test('萨尔贡双盟约保阵，普通重复卡离场无损时不介入',()=>{
  const {ps,card,hold}=setup('sargon',['鸿雪','森蚺','卡涅利安','冻河']);
  assert.ok(ps.bonds.swiftShip.active&&ps.bonds.sargonShip.active);
  assert.match(hold(sell(1),'end').reason,/保阵/);
  assert.match(hold(bench(4),'end').reason,/保阵/);
  ps.board.set('9,7',card('★鸿雪'));
  assert.equal(hold(sell(1),'end'),null);
  ps.hand.fill(card('黍'));
  assert.equal(hold(bench(4),'end'),null);
});

test('保阵跳过客户端未启用的 link 和 skipOffer，优先可执行的结束整备或免费刷新',()=>{
  const {ps,hold}=setup('sargon',['鸿雪','森蚺','卡涅利安','冻河']);
  const actions=[sell(1),{kind:'link',source:2,target:3},'skipOffer','refresh'];
  assert.equal(hold(...actions),null);
  assert.equal(hold(...actions,'end').i,4);
  ps.shop.freeRefreshes=1;
  assert.equal(hold(...actions,'end').i,3);
  ps.shop.frozen=true;
  assert.equal(hold(...actions,'end').i,4);
});

test('四合院留住三件组合，保护已成对的精锐帕拉斯',()=>{
  const c=setup('court',['佩佩','阿米娅','Mon3tr']);
  assert.match(c.hold(sell(2),'end').reason,/四合院/);
  const p=setup('assist',['★帕拉斯','★帕拉斯','迷迭香','佩佩']);
  assert.match(p.hold(bench(1),'end').reason,/双精锐/);
  assert.equal(p.hold(bench(1),'refresh'),null);
});

test('远见按正式手牌计数，撤回手牌和卖出区别处理',()=>{
  const {ps,hold,card}=setup('vision',['空弦','凯瑟琳','折光']);
  assert.equal(hold(bench(2),'end'),null);
  assert.match(hold(sell(2),'end').reason,/保阵/);
  ps.board.delete('9,3');
  ps.board.set('9,6',card('卡达'));
  const p=ps.hand[0]=card('凯瑟琳');
  assert.match(hold(sell(p.uid),'end').reason,/保阵/);
  assert.equal(hold(sell(p.uid),'refresh'),null);
  ps.shop.freeRefreshes=1;
  assert.ok(hold(sell(p.uid),'refresh'));
});

test('上场能恢复萨尔贡，达到 501 层后不再为已达标盟约干预',()=>{
  const {ps,stack,card}=setup('sargon',['佩佩','森蚺','冻河']);
  const p=ps.hand[0]=card('鸿雪');
  ps.layers.sargonShip=501;
  assert.equal(ps.bonds.sargonShip.active,false);
  assert.match(stack('end',field(p)).reason,/升档/);
  ps.board.set('10,2',card('卡涅利安'));
  assert.equal(stack('end',field(p)),null);
  ps.layers.sargonShip=500;
  assert.match(stack('end',field(p)).reason,/续层/);
  ps.deployCap=ps.board.size;
  assert.equal(stack('end',field(p)),null);
  ps.deployCap++;
  ps._legal=()=>false;
  assert.equal(stack('end',field(p)),null);
});

test('续层阶段直接装备优先保留其他成熟盟约，四合院目标为 999',()=>{
  const {ps,stack}=setup('court',['阿米娅','佩佩','凛御银灰','黍','空弦']);
  const item=Object.values(data.items).find(q=>q.name==='随身身份牌'&&!q.isGolden);
  ps.hand[0]={kind:'item',id:item.id,uid:90};
  const give=target=>({kind:'equip',item:90,target});
  ps.layers.skillfulShip=998;
  ps.layers.visiShip=220;
  assert.equal(stack(give(2),give(3)),null);
  assert.ok(ps.bonds.visiShip.active);
  assert.equal(stack(give(4),give(2)),null);
  assert.match(stack(give(1),give(2)).reason,/供层装备/);
  ps.layers.skillfulShip=999;
  assert.equal(stack(give(1),give(2)),null);
});

test('双精锐有明确合成机会才抢购，保护装备并禁止同回合回购',()=>{
  const {ps,stack,card,ctx}=setup('assist',['★帕拉斯','迷迭香','帕拉斯']);
  const p=ps.shop.slots[0]=card('帕拉斯');
  ps.hand[0]=card('帕拉斯');
  assert.match(stack('refresh',buy).reason,/第二名精锐/);
  ctx.sold.add(gd.baseIdOf(p.id));
  assert.equal(stack('refresh',buy),null);
  ctx.sold.clear();
  ps.hand[0].items.push({id:'chess_item_1_04_e_a'});
  assert.equal(stack('refresh',buy),null);
  ps.hand[0]=card('★帕拉斯');
  assert.match(stack('end',field(ps.hand[0])).reason,/双精锐上场/);
});

test('补远见手牌前检查资金、卡池、售出、整备阶段和血量',()=>{
  for(const update of [
    ps=>ps.funds=2,ps=>ps.lp=7,ps=>ps.offers=[{}],ps=>ps.m.round=4,
    ps=>ps.m.round=14,ps=>ps.shop.slots[0].sold=true,ps=>ps.m.chessExcluded=()=>true,
    ps=>ps.m.bondPlayable=()=>false,ps=>ps.hand.fill(ps.shop.slots[0])
  ]){
    const {ps,card,stack}=setup('vision',['空弦','鸿雪']);
    ps.shop.slots[0]=card('凯瑟琳');
    assert.match(stack('refresh',buy).reason,/手牌激活/);
    update(ps);
    assert.equal(stack('refresh',buy),null);
  }
});

test('只对现有合法候选提出建议，不改主动购卡、研究项和无关核心',()=>{
  const {ps,stack,hold,card}=setup('xiexu',['拉普兰德','奥斯塔','佩佩','复奏']);
  ps.shop.slots[0]=card('空弦');
  assert.equal(hold(sell(3),'end'),null);
  assert.equal(stack('end',buy),null);
  assert.equal(stack(buy,'end'),null);
  assert.equal(setup('meter',['锡人']).hold(sell(1),'end'),null);
});

test('十三个可选流派的主盟约均可保档并在合法空位上重新激活',()=>{
  const playable=styles.filter(s=>s.status==='rules');
  assert.equal(playable.length,13);
  for(const s of playable){
    const carriers=[...ids].filter(([,id])=>gd.chess(id).bonds.includes(s.main))
      .slice(0,gd.bond(s.main).activeCount).map(([n])=>n);
    // Pad two-member bonds with a non-member so ending preparation is permitted.
    if(carriers.length===2)carriers.push('阿米娅');
    const {ps,stack,hold}=setup(s.id,carriers);
    ps.layers[s.main]=250;
    assert.ok(ps.bonds[s.main].active,s.id);
    assert.ok(hold(sell(1),'end'),s.id);
    const p=ps.board.get('9,2');
    ps.board.delete('9,2');
    assert.equal(ps.bonds[s.main].active,false,s.id);
    if(s.id==='vision'){
      // Vision counts the bench without needing a FIELD candidate.
      ps.hand[0]=p;
      assert.ok(ps.bonds[s.main].active);
    }else{
      ps.hand[0]=p;
      assert.ok(stack('end',field(p)),s.id);
    }
  }
});
