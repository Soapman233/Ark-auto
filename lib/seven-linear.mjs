import {createHash} from 'node:crypto';

const target = new URL('../.runtime/alpha/training/econ/full/attn/attn.mjs',import.meta.url).href;
const upstream = 'cdaaaedf02c3d71d20e27a35f1a762c077648f12de2fdd17fa7a7b4b771da5c5';

// Compute four rows and four output columns together. Reuse input and weight
// loads, but keep each dot product in its original k order, with one final
// float32 rounding. The small scalar heads retain the original implementation.
function lin(L, x, n) {
  const {W,b,i,o} = L;
  if (o % 4) return scalarLinear(L,x,n);
  const y = new Float32Array(n*o);
  let r = 0;
  for (; r+3<n; r+=4) {
    const x0=r*i, x1=x0+i, x2=x1+i, x3=x2+i;
    const y0=r*o, y1=y0+o, y2=y1+o, y3=y2+o;
    for (let j=0; j<o; j+=4) {
      const w0=j*i, w1=w0+i, w2=w1+i, w3=w2+i;
      let a0=b?b[j]:0, a1=b?b[j+1]:0, a2=b?b[j+2]:0, a3=b?b[j+3]:0;
      let b0=a0, b1=a1, b2=a2, b3=a3;
      let c0=a0, c1=a1, c2=a2, c3=a3;
      let d0=a0, d1=a1, d2=a2, d3=a3;
      for (let k=0; k<i; k++) {
        const p=W[w0+k], q=W[w1+k], s=W[w2+k], t=W[w3+k];
        const u=x[x0+k], v=x[x1+k], h=x[x2+k], z=x[x3+k];
        a0+=p*u; a1+=q*u; a2+=s*u; a3+=t*u;
        b0+=p*v; b1+=q*v; b2+=s*v; b3+=t*v;
        c0+=p*h; c1+=q*h; c2+=s*h; c3+=t*h;
        d0+=p*z; d1+=q*z; d2+=s*z; d3+=t*z;
      }
      y[y0+j]=a0; y[y0+j+1]=a1; y[y0+j+2]=a2; y[y0+j+3]=a3;
      y[y1+j]=b0; y[y1+j+1]=b1; y[y1+j+2]=b2; y[y1+j+3]=b3;
      y[y2+j]=c0; y[y2+j+1]=c1; y[y2+j+2]=c2; y[y2+j+3]=c3;
      y[y3+j]=d0; y[y3+j+1]=d1; y[y3+j+2]=d2; y[y3+j+3]=d3;
    }
  }
  for (; r<n; r++) {
    const xo=r*i, yo=r*o;
    for (let j=0; j<o; j+=4) {
      const w0=j*i, w1=w0+i, w2=w1+i, w3=w2+i;
      let a=b?b[j]:0, c=b?b[j+1]:0, d=b?b[j+2]:0, e=b?b[j+3]:0;
      for (let k=0; k<i; k++) {
        const u=x[xo+k];
        a+=W[w0+k]*u; c+=W[w1+k]*u; d+=W[w2+k]*u; e+=W[w3+k]*u;
      }
      y[yo+j]=a; y[yo+j+1]=c; y[yo+j+2]=d; y[yo+j+3]=e;
    }
  }
  return y;
}

// Scope the hook to the validated implementation in this worker only.
export function accelerateLinear(path,result) {
  if (path!==target) return result;
  const code=Buffer.from(result.source).toString('utf8');
  const start=code.indexOf('function lin(L, x, n) {'), end=code.indexOf('function ln(',start);
  const block=code.slice(start,end).trimEnd().replaceAll('\r\n','\n');
  if (start<0 || end<0 || createHash('sha256').update(block).digest('hex')!==upstream) {
    throw Error('经济网络线性层版本不匹配');
  }
  return {...result, source:code.slice(0,start)+lin.toString()+'\n'+
    code.slice(start).replace('function lin(', 'function scalarLinear(')};
}
