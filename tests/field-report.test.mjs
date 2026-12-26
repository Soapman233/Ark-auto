import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {mkdirSync,mkdtempSync,realpathSync,rmSync,symlinkSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {fieldReport} from '../tools/field-report.mjs';

const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=','base64');
const hash=data=>createHash('sha256').update(data).digest('hex');
const frame={id:'a',scene:'prep',capturedAt:'2026-12-20T02:13:38.000Z',file:'frame.png',width:1,height:1,sha256:hash(png)};
const label={id:'a',scene:'prep',round:9,hp:18,shop:4,bonds:{精准:10},matchId:'one'};
const cli=fileURLToPath(new URL('../tools/field-report.mjs',import.meta.url));

function fixture(t) {
  const base=realpathSync(tmpdir()), temp=mkdtempSync(join(base,'ark-auto-test-'));
  const dir=join(temp,'session');
  mkdirSync(dir);
  t.after(()=>{
    assert.equal(dirname(realpathSync(temp)),base);
    rmSync(temp,{recursive:true});
  });
  writeFileSync(join(dir,'frame.png'),png);
  const save=(name,...rows)=>writeFileSync(join(dir,name+'.jsonl'),'\uFEFF'+rows.map(r=>JSON.stringify(r)).join('\r\n')+'\r\n');
  save('frames',frame);
  return {dir,save,report:()=>fieldReport(dir)};
}

test('CLI reports screenshot coverage and agreement against human labels, not match outcomes',t=>{
  const {dir,save,report}=fixture(t);
  assert.equal(report().sceneAgreement,null);
  assert.equal(report().labelRate,0);
  save('frames',frame,{...frame,id:'b',scene:'unknown'},{...frame,id:'c'});
  save('labels',label,{...label,id:'b',outcome:'hidden'});
  const result=spawnSync(process.execPath,[cli,dir],{encoding:'utf8'});
  assert.equal(result.status,0,result.stderr);
  assert.deepEqual(JSON.parse(result.stdout),{source:'field-screenshots',frames:3,uniqueScreens:1,
    labeled:2,labelRate:2/3,agreed:1,sceneAgreement:0.5,byScene:{prep:{labeled:2,agreed:1,sceneAgreement:0.5}}});
});

test('invalid frames, altered files and damaged PNGs fail closed',t=>{
  const {dir,save,report}=fixture(t);
  for (const invalid of [{capturedAt:'today'},{width:2},{height:'1'},{sha256:'x'},{sha256:'a'.repeat(64)}]) {
    save('frames',{...frame,...invalid});
    assert.throws(report,/frames\.jsonl 第 1 行/);
  }
  const changed=Buffer.from(png);
  changed[42]^=1;
  writeFileSync(join(dir,'frame.png'),changed);
  save('frames',{...frame,sha256:hash(changed)});
  assert.throws(report,/PNG 数据损坏/);
  const result=spawnSync(process.execPath,[cli,dir],{encoding:'utf8'});
  assert.equal(result.status,1);
  assert.equal(result.stdout,'');
});

test('reject relative traversal, absolute and drive-relative paths, and junction escapes',t=>{
  const {dir,save,report}=fixture(t);
  const outside=join(dirname(dir),'other');
  mkdirSync(outside);
  writeFileSync(join(outside,'outside.png'),png);
  symlinkSync(outside,join(dir,'alias'),process.platform==='win32'?'junction':'dir');
  for (const file of ['../outside.png','..\\outside.png','C:outside.png',join(dir,'frame.png'),'alias/outside.png']) {
    save('frames',{...frame,file});
    assert.throws(report,/路径越界/);
  }
});

test('reject duplicate records, orphans and invalid manual annotations',t=>{
  const {save,report}=fixture(t);
  save('frames',frame,frame);
  assert.throws(report,/重复 id/);
  save('frames',frame);
  save('labels',label,label);
  assert.throws(report,/重复 id/);
  save('labels',{...label,id:'b'});
  assert.throws(report,/标注没有对应截图/);
  for (const invalid of [{scene:''},{round:0},{round:16},{hp:1.5},{shop:-1},{bonds:{精准:-1}},{outcome:'win'},{matchId:9}]) {
    save('labels',{...label,...invalid});
    assert.throws(report,/labels\.jsonl 第 1 行/);
  }
});
