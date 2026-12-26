import {endianness} from 'node:os';

const littleEndian=endianness()==='LE';
const TI=12,TF=32,DYN=92,MAX=256,TIMEOUT=60000;

// One worker owns the slot until its entire response has been copied. The
// broker may mark even an idle slot failed if the Python service exits.
export function createForward(buffer,signal,index){
  const state=new Int32Array(buffer,0,1),header=new Uint32Array(buffer,4,3);
  const ints=new Int16Array(buffer),floats=new Float32Array(buffer);
  const stats={calls:0,fallbacks:0,close:0,waitMs:0};
  const error=message=>Error('经济推理线程 '+index+' '+message);

  function forward(cpu,net,ti,tf,ptr,cands,tp){
    stats.calls++;
    const t=ti.length/TI,k=cands.length;
    if(!littleEndian||net.pool||net.dynW!==DYN||!Number.isInteger(t)||t<1||t>MAX||k<1||k>MAX||
       tf.length!==t*TF||ptr.length!==k||cands.some(c=>c.dyn.length!==DYN)){
      stats.fallbacks++;
      return cpu(net,ti,tf,ptr,cands,tp);
    }
    if(Atomics.load(state,0)!==0)throw error('共享槽不可用');
    // Wire format in brick-econ.py: 8-byte payload header, token IDs,
    // token floats, then 16 bytes of metadata and 92 floats per candidate.
    header[0]=8+t*152+k*384;
    header[1]=t;
    header[2]=k;
    ints.set(ti,8);
    floats.set(tf,4+t*6);
    let pos=4+t*38; // float offset
    for(let j=0;j<k;j++){
      const c=cands[j],p=ptr[j],base=pos*2;
      ints[base]=c.t;
      ints[base+1]=c.A??0;
      ints[base+2]=c.B??0;
      ints[base+3]=c.I??0;
      ints[base+4]=c.Y??0;
      ints[base+5]=p[0];
      ints[base+6]=p[1];
      ints[base+7]=0;
      floats.set(c.dyn,pos+4);
      pos+=4+DYN;
    }
    const start=performance.now();
    if(Atomics.compareExchange(state,0,0,1)!==0)throw error('共享槽已关闭');
    Atomics.add(signal,0,1);
    Atomics.notify(signal,0,1);
    try{
      while(Atomics.load(state,0)===1){
        const remaining=TIMEOUT-(performance.now()-start);
        if(remaining<=0||Atomics.wait(state,0,1,remaining)==='timed-out')throw error('等待响应超时');
      }
    }finally{
      stats.waitMs+=performance.now()-start;
    }
    if(Atomics.load(state,0)!==2)throw error('服务返回失败');
    const value=floats[2],logits=floats.slice(3,3+k);
    Atomics.compareExchange(state,0,2,0);
    if(!Number.isFinite(value))throw error('价值输出无效');
    let first=-Infinity,second=-Infinity;
    for(const v of logits){
      if(!Number.isFinite(v))throw error('候选分数无效');
      if(v>first){second=first;first=v;}
      else if(v>second)second=v;
    }
    if(first-second<.02){
      stats.close++;
      stats.fallbacks++;
      return cpu(net,ti,tf,ptr,cands,tp);
    }
    return {value,logits};
  }
  forward.stats=stats;
  return forward;
}
