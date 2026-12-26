import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {existsSync,readFileSync} from 'node:fs';
import {aggregate,eligible,verifyModel} from '../tools/squad-coop-probe.mjs';
import {groups} from '../tools/squad-joint-checks.mjs';
import {features} from '../lib/squad-plan.mjs';
import {rankScore,checkHoldout} from '../lib/bond-ranker.mjs';
import {version} from '../lib/study.mjs';
import {getVersionData} from '../.runtime/engine/server/data.js';

const root=new URL('../',import.meta.url);
const read=p=>JSON.parse(readFileSync(new URL(p,root),'utf8'));
const hash=p=>createHash('sha256').update(readFileSync(new URL(p,root))).digest('hex');
const styles=read('client/data/styles.json');
const style=id=>styles.find(s=>s.id===id);
const {config:{modes},bonds}=getVersionData(version);
const src='runs/desktop-lab/squad-10/';
const output=src.slice(0,-1)+'-coop-probe/';
const hasModel=existsSync(new URL(src+'model.json',root));

test('四席探针拒绝单人模式及当前版本禁用的流派',()=>{
  assert.throws(()=>eligible(style('court'),modes.mode_single_20));
  assert.equal(eligible(style('court'),modes.mode_multi_funny),false);
  assert.equal(eligible(style('court'),modes.mode_multi_normal),true);
  assert.equal(eligible(style('leithanien'),modes.mode_multi_funny),true);
});

test('squad-10 保留原始模型、特征顺序及阈值',{skip:!hasModel},()=>{
  const model=verifyModel();
  assert.deepEqual(model.features,features);
  assert.equal(model.features.length,50);
  assert.equal(model.threshold,0.25);
  assert.throws(()=>rankScore(model,Array(49).fill(0)));
});

for(const [mode,id,start] of groups){
  const path=output+[mode,id,start].join('-')+'/';
  const summary=path+'summary-24.json';
  test(mode+' '+id+' '+start+' 同开局逐局复算分歧及采纳记录',{skip:!existsSync(new URL(summary,root))},()=>{
    const ref=read(summary),model=verifyModel();
    assert.equal(ref.modelSha256,hash(src+'model.json'));
    assert.equal(ref.probe,hash('tools/squad-coop-probe.mjs'));
    assert.equal(ref.mode,mode);
    assert.equal(ref.styleId,id);
    assert.equal(ref.version,version);
    assert.equal(ref.seats,4);
    assert.equal(ref.local,true);
    assert.equal(ref.live,false);
    assert.equal(ref.threshold,model.threshold);
    assert.equal(ref.seeds.length,24);
    assert.equal(new Set(ref.seeds).size,24);
    checkHoldout(model,ref.seeds,'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
    const rows=ref.seeds.map((seed,i)=>{
      const startSeed=start+i*500;
      const row=read(path+startSeed+'.json');
      const {learned:a,base:b}=row;
      assert.equal(row.seed,seed);
      assert.equal(row.skipped,seed-startSeed);
      assert.ok(row.skipped>=0&&row.skipped<500);
      assert.equal(row.probe,ref.probe);
      assert.equal(row.style,id);
      assert.equal(row.mode,mode);
      assert.deepEqual(a.opening,b.opening);
      assert.equal(a.opening.modeId,mode);
      assert.equal(a.opening.bands.length,4);
      assert.equal(a.opening.bands[0],style(id).commander);
      assert.deepEqual(a.opening.staticOff,modes[mode].inactiveBondIds);
      // Per Match.bondPlayable, drawn add-ons can survive via other core bonds.
      // Static mode bans always take precedence, including for add-ons.
      const main=style(id).main;
      assert.ok(!a.opening.staticOff.includes(main));
      if(bonds[main].isCore)assert.ok(!a.opening.disabled.includes(main));
      assert.equal(b.changes.length,0);
      assert.equal(b.scoreAt,null);
      for(const act of [a,b]){
        assert.ok(act.native.layouts>0&&act.decisions>0);
        for(const it of act.log){
          const cfg=modes[mode].rounds[it.r];
          assert.equal(it.budgetSec,cfg.prepTime);
          assert.equal(it.reserveSec,cfg.isBoss?26:12);
          const shortage=Math.max(0,it.reserveSec+it.extraLayoutSec-it.afterEconomySec);
          assert.ok(Math.abs(shortage-it.reserveShortfall)<0.0011);
        }
      }
      const q=a.scoreAt;
      if(q){
        assert.equal(q.x.length,features.length);
        assert.equal(q.x[features.indexOf('round')],q.round);
        assert.equal(q.x[features.indexOf('court')],Number(id==='court'));
        assert.equal(q.x[features.indexOf(q.kind)],1);
        assert.equal(q.x[features.indexOf(q.name)],1);
        assert.equal(rankScore(model,q.x),q.score);
        assert.equal(q.accept,q.score>model.threshold);
      }
      assert.equal(a.changes.length>0,Boolean(q?.accept));
      if(!a.changes.length){
        for(const key of ['win','hidden','target','life','rounds','log'])assert.deepEqual(a[key],b[key]);
      }else{
        assert.equal(a.changes[0].kind,q.kind);
        assert.equal(a.changes[0].name,q.name);
        assert.equal(a.changes[0].r,q.round);
      }
      return row;
    });
    const stats=aggregate(rows);
    for(const [key,value] of Object.entries(stats))assert.deepEqual(value,ref[key]);
    assert.ok(stats.scored>0);
    if(start===286110000){
      assert.ok(rows.some(r=>r.learned.scoreAt?.accept&&r.learned.scoreAt.phase==='economic'));
      assert.ok(rows.some(r=>r.learned.scoreAt?.accept&&r.learned.scoreAt.phase==='layout'));
    }
    if(start===286210000)assert.ok(rows.some(r=>r.learned.scoreAt?.accept&&r.learned.scoreAt.phase==='layout'));
    if(start===286240000)assert.ok(stats.improved>0&&stats.declined>0);
  });
}
