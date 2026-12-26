import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {linkSync,mkdirSync,mkdtempSync,readFileSync,readdirSync,realpathSync,rmSync,symlinkSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {dirname,join} from 'node:path';
import {createFieldStore} from '../lib/field-store.mjs';
import {fieldReport} from '../tools/field-report.mjs';

const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=','base64');
const sha256=createHash('sha256').update(png).digest('hex');
const a='a'.repeat(32), b='b'.repeat(32);
const frame=(id,sec)=>({id,file:id+'.png',width:1,height:1,sha256,scene:'prep',
  capturedAt:'2026-12-20T02:12:'+sec+'Z',observation:{hp:17,shop:3,details:['ok']}});

function fixture(t) {
  const base=realpathSync(tmpdir()),root=mkdtempSync(join(base,'ark-auto-store-'));
  const dir=join(root,'field'), store=createFieldStore(root);
  t.after(()=>{
    assert.equal(dirname(realpathSync(root)),base);
    rmSync(root,{recursive:true});
  });
  function save(...rows) {
    mkdirSync(dir,{recursive:true});
    writeFileSync(join(dir,'frames.jsonl'),rows.map(row=>JSON.stringify(row)).join('\n')+'\n');
  }
  return {root,dir,store,save};
}

test('empty store never creates files, metadata sorted newest first, labels survive restart',t=>{
  const {root,dir,store,save}=fixture(t);
  assert.deepEqual(store.list(),{frames:[],labeled:0,agreed:0});
  assert.deepEqual(readdirSync(root),[]);
  save({...frame(b,12),privateNote:'omit'},frame(a,11));
  for (const id of [a,b]) writeFileSync(join(dir,id+'.png'),png);
  const rows=store.list().frames;
  assert.deepEqual(rows.map(r=>r.id),[b,a]);
  assert.deepEqual(rows[0],{id:b,width:1,height:1,scene:'prep',
    capturedAt:'2026-12-20T02:12:12Z',observation:frame(b,12).observation});
  assert.deepEqual(store.png(a),png);
  assert.equal(store.label({id:b,scene:'prep',hp:17,round:9}).agreed,1);
  assert.equal(store.label({id:a,scene:'unknown'}).labeled,2);
  const corrected={id:a,scene:'prep',bonds:{精准:7},shop:2,outcome:'main',matchId:'real-1'};
  const result=store.label(corrected);
  assert.equal(result.labeled,2);
  assert.equal(result.agreed,2);
  assert.equal(result.frames[0].label.hp,17);
  assert.deepEqual(result.frames[1].label,corrected);
  assert.deepEqual(createFieldStore(root).list(),result);
  assert.equal(fieldReport(dir).sceneAgreement,1);
  assert.ok(!readdirSync(dir).some(name=>name.endsWith('.tmp')));
});

test('invalid labels, unknown ids and corrupt screenshots preserve existing annotations',t=>{
  const {store,dir,save}=fixture(t);
  save(frame(a,11));
  writeFileSync(join(dir,a+'.png'),png);
  const label={id:a,scene:'prep'};
  store.label(label);
  const raw=()=>readFileSync(join(dir,'labels.jsonl'),'utf8');
  const first=raw();
  for (const invalid of [{id:b},{id:'../file'},{id:a.toUpperCase()},{scene:' '},{round:16},{outcome:'ok'},
    {shop:null},{hp:1.1},{bonds:{精准:-1}},{observation:{}},{__extra:true},{file:b+'.png'}]) {
    assert.throws(()=>store.label({...label,...invalid}));
  }
  writeFileSync(join(dir,a+'.png'),'wrong');
  assert.throws(()=>store.png(a),/SHA-256/);
  assert.throws(()=>store.label({...label,round:9}),/SHA-256/);
  assert.equal(raw(),first);
});

test('store rejects untracked paths, wrong metadata, duplicate ids, and hard links',t=>{
  const {store,dir,save,root}=fixture(t);
  save(frame(a,11));
  for (const id of ['../'+a,a.toUpperCase(),a+'.png',b]) assert.throws(()=>store.png(id));
  for (const invalid of [{id:'abc'},{file:'../'+a+'.png'},{file:b+'.png'},{observation:[]},{width:0}]) {
    save({...frame(a,11),...invalid});
    assert.throws(()=>store.list());
  }
  save(frame(a,11),frame(a,11));
  assert.throws(()=>store.list(),/重复 id/);
  save(frame(a,11));
  writeFileSync(join(root,'other.png'),png);
  linkSync(join(root,'other.png'),join(dir,a+'.png'));
  assert.throws(()=>store.png(a),/链接/);
  writeFileSync(join(root,'other.jsonl'),'');
  linkSync(join(root,'other.jsonl'),join(dir,'labels.jsonl'));
  assert.throws(()=>store.list(),/链接/);
});

test('store rejects redirected field directory',t=>{
  const {root,dir,store}=fixture(t);
  const other=join(root,'other');
  mkdirSync(other);
  symlinkSync(other,dir,process.platform==='win32'?'junction':'dir');
  assert.throws(()=>store.list(),/采集目录无效/);
});
