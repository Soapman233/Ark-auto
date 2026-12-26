import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {existsSync,linkSync,lstatSync,mkdirSync,readFileSync,renameSync,rmSync,writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {dirname,isAbsolute,join} from 'node:path';

// A browser or virus scanner can briefly hold an open handle to progress.js
// without FILE_SHARE_DELETE. Keep the old file intact during the retry.
function replace(tmp,file){
  for(let attempt=0;;attempt++){
    try{return renameSync(tmp,file);}
    catch(e){
      if(process.platform!=='win32'||attempt===4||!['EBUSY','EPERM','EACCES'].includes(e.code))throw e;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,10*2**attempt);
    }
  }
}

// Keep the temporary file on the same volume as the destination. Readers
// of a checkpoint or the dashboard can only see a complete version.
function publish(file,content,once=false){
  const folder=dirname(file);
  mkdirSync(folder,{recursive:true});
  const tmp=join(folder,'.'+randomUUID()+'.tmp');
  try{
    writeFileSync(tmp,content,{encoding:'utf8',flag:'wx',flush:true});
    if(once)linkSync(tmp,file);
    else replace(tmp,file);
  }catch(e){
    rmSync(tmp,{force:true});
    throw e;
  }
  if(once)rmSync(tmp);
}

function encode(value){
  const json=JSON.stringify(value,(_,v)=>{
    if(typeof v==='number'&&!Number.isFinite(v))throw Error('训练记录含有非有限数值');
    return v;
  });
  if(json===undefined)throw Error('训练记录无法序列化');
  return json;
}

export function storage(dir){
  if(!isAbsolute(dir))throw Error('训练目录必须是绝对路径');
  const marker=join(dir,'.pause');
  function path(key,suffix='.json'){
    if(typeof key!=='string'||!key||isAbsolute(key))throw Error('训练记录路径无效');
    const parts=key.split(/[\\/]/);
    if(!parts.at(-1)||/[. ]$/.test(parts.at(-1)))throw Error('训练记录路径无效');
    parts[parts.length-1]+=suffix;
    let file=dir;
    for(const part of parts){
      if(!part||/[. ]$|[:\0]/.test(part)||/^\.(?:pause$|train-lock)/i.test(part))
        throw Error('训练记录路径无效');
      file=join(file,part);
      if(lstatSync(file,{throwIfNoEntry:false})?.isSymbolicLink())throw Error('训练记录路径包含符号链接');
    }
    return file;
  }
  const read=k=>JSON.parse(readFileSync(path(k),'utf8'));
  const has=k=>existsSync(path(k));
  const write=(k,v)=>publish(path(k),encode(v));
  const text=(k,str)=>publish(path(k,''),str);
  function freeze(k,v){
    const file=path(k),json=encode(v);
    if(!existsSync(file)){
      try{return publish(file,json,true);}
      catch(e){if(e.code!=='EEXIST')throw e;}
    }
    assert.deepEqual(read(k),JSON.parse(json),'训练存档与本次配置不一致 '+k);
  }
  function lock(){
    mkdirSync(dir,{recursive:true});
    // SQLite uses an OS file lock. A killed process releases it automatically.
    // Never delete the lock file or use its existence as a liveness check.
    const {DatabaseSync}=createRequire(import.meta.url)('node:sqlite');
    let db=new DatabaseSync(join(dir,'.train-lock'));
    try{db.exec('PRAGMA journal_mode=MEMORY; BEGIN EXCLUSIVE');}
    catch(e){
      db.close();
      if(e.errcode===5||e.errcode===6)throw Error('该目录已有训练进程运行 '+dir);
      throw e;
    }
    return ()=>{db?.close();db=null;};
  }
  function pause(){
    mkdirSync(dir,{recursive:true});
    try{writeFileSync(marker,'',{flag:'wx'});}
    catch(e){if(e.code!=='EEXIST')throw e;}
  }
  const resume=()=>rmSync(marker,{force:true});
  const paused=()=>existsSync(marker);
  return {read,has,write,freeze,text,lock,pause,resume,paused};
}
