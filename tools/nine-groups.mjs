import assert from 'node:assert/strict';
import {eligibleOpenings,restrictedOpenings} from '../lib/silver-openings.mjs';
import {freeze} from '../lib/nine-archive.mjs';
// Only public card pools are used. Do not advance into preparation.
const consecutive=Array.from({length:128},(_,i)=>94101+i);
const eligible=await eligibleOpenings(95101,64);
const {noCore,doubleDraw}=await restrictedOpenings(97101,48);
const restricted=[...noCore,...doubleDraw];
assert.equal(new Set([...consecutive,...eligible,...restricted]).size,288);
freeze('groups',{consecutive,eligible,restricted,noCore,doubleDraw});
console.log('locked',consecutive.at(-1),eligible.at(-1),noCore.at(-1),doubleDraw.at(-1));