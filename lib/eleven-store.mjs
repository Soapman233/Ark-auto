import {read,save,exists,frozen} from './silver-archive.mjs';
export const root='../court-11/';
export const get=k=>read(root+k),put=(k,v)=>save(root+k,v),has=k=>exists(root+k),freeze=(k,v)=>frozen(root+k,v);
export const benchmark=Array.from({length:320},(_,i)=>200101+i);
export const arms=['pallas','sargon','variety'];
export const protocol={version:1,arms,benchmark,patience:3,minTrain:6,minValid:2,
  validSize:48,regularPerRound:12,perLine:12,roundStart:130101,
  alpha:['econ-v0.3.1','placement-v0.2.0'],goal:{lowBelow:200,highAbove:500,cap:999}};
