import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {existsSync,mkdirSync,mkdtempSync,readFileSync,readdirSync,rmSync,symlinkSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {basename,dirname,join,resolve} from 'node:path';
import {storage} from '../lib/webtrain-storage.mjs';

function scratch(t){
  const parent=resolve(tmpdir()),prefix='ark-webtrain-';
  const dir=mkdtempSync(join(parent,prefix));
  t.after(()=>{
    assert.equal(dirname(resolve(dir)),parent);
    assert.ok(basename(dir).startsWith(prefix));
    rmSync(dir,{recursive:true,force:true,maxRetries:3});
  });
  return dir;
}

test('checkpoint replacement is UTF-8, fail-safe and independent between runs',t=>{
  const root=scratch(t),dir=join(root,'实验 A'),s=storage(dir);
  const key='cycle/001/state',v={seed:3111,route:'帕拉斯',net:[0.1,-0.5]};
  assert.equal(s.has(key),false);
  assert.equal(existsSync(dir),false);
  s.write(key,v);
  assert.ok(s.has(key));
  assert.deepEqual(s.read(key),v);
  assert.equal(readFileSync(join(dir,key+'.json'),'utf8'),JSON.stringify(v));
  s.write(key,{n:2});
  assert.throws(()=>s.write(key,{n:NaN}),/非有限/);
  assert.deepEqual(s.read(key),{n:2});
  s.text('cycle/001/progress.js','window.arkStatus="暂停";');
  assert.equal(readFileSync(join(dir,'cycle/001/progress.js'),'utf8'),'window.arkStatus="暂停";');
  assert.deepEqual(readdirSync(join(dir,'cycle/001')).sort(),['progress.js','state.json']);
  assert.equal(storage(join(root,'实验 B')).has(key),false);
});

test('freeze verifies a persistent configuration and rejects a damaged or mismatched archive',t=>{
  const dir=scratch(t),s=storage(dir);
  s.freeze('config',{seed:11,goal:999});
  storage(dir).freeze('config',{goal:999,seed:11});
  assert.throws(()=>s.freeze('config',{seed:12,goal:999}),/不一致/);
  assert.deepEqual(s.read('config'),{seed:11,goal:999});
  writeFileSync(join(dir,'config.json'),'{');
  assert.throws(()=>s.freeze('config',{seed:11}),SyntaxError);
  assert.equal(readFileSync(join(dir,'config.json'),'utf8'),'{');
});

test('pause and resume can be requested repeatedly without acquiring the training lock',t=>{
  const dir=join(scratch(t),'run'),owner=storage(dir),other=storage(dir);
  assert.ok(!owner.paused());
  other.resume();
  const release=owner.lock();
  try{
    other.pause();other.pause();
    assert.ok(owner.paused());
    other.resume();other.resume();
    assert.ok(!owner.paused());
  }finally{release();}
});

test('run paths reject traversal, reserved files and symbolic links',t=>{
  const root=scratch(t),dir=join(root,'run'),s=storage(dir);
  assert.throws(()=>storage('relative'));
  for(const key of ['.','..','name/','./entry'])assert.throws(()=>s.write(key,0),/路径/);
  for(const key of ['../sibling','a/../../sibling','..\\sibling',join(root,'a'),'.train-lock','.pause','C:foo']){
    assert.throws(()=>s.text(key,'data'),/路径/);
  }
  mkdirSync(dir);
  symlinkSync(root,join(dir,'out'),process.platform==='win32'?'junction':'dir');
  assert.throws(()=>s.write('out/file',true),/符号链接/);
  assert.ok(!existsSync(join(root,'file.json')));
});

test('each run is locked independently and duplicate release is harmless',t=>{
  const dir=scratch(t),s=storage(dir);
  const release=s.lock();
  try{
    assert.throws(()=>storage(dir).lock(),/已有训练进程/);
    storage(join(dir,'other')).lock()();
  }finally{release();}
  const newer=s.lock();
  try{
    release();
    assert.throws(()=>s.lock(),/已有训练进程/);
  }finally{newer();}
});

test('another process is excluded until the owner is killed, then the same directory can resume',
  {timeout:15000},async t=>{
    const dir=scratch(t),s=storage(dir);
    const src=new URL('../lib/webtrain-storage.mjs',import.meta.url).href;
    const code='import {storage} from '+JSON.stringify(src)+';'+
      'const release=storage(process.argv[1]).lock();process.send("ready");setInterval(()=>{},1000)';
    const child=spawn(process.execPath,['--input-type=module','-e',code,dir],
      {windowsHide:true,stdio:['ignore','ignore','pipe','ipc']});
    let error='';
    child.stderr.on('data',data=>error+=data);
    const closed=once(child,'close');
    try{
      const [msg]=await Promise.race([once(child,'message'),closed]);
      assert.equal(msg,'ready',error);
      assert.throws(()=>s.lock(),/已有训练进程/);
    }finally{
      if(child.exitCode===null)child.kill('SIGKILL');
      await closed;
    }
    s.lock()();
  });
