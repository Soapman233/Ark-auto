import assert from 'node:assert/strict';
import {eligibleOpenings,restrictedOpenings} from '../lib/silver-openings.mjs';
import {freeze} from '../lib/ten-archive.mjs';
// Only public card pools are used. Do not advance into preparation.
const consecutive=Array.from({length:128},(_,i)=>105101+i);
const eligible=await eligibleOpenings(106101,64);
const {noCore,doubleDraw}=await restrictedOpenings(107101,48);
const restricted=[...noCore,...doubleDraw];
assert.equal(new Set([...consecutive,...eligible,...restricted]).size,288);
freeze('groups',{consecutive,eligible,restricted,noCore,doubleDraw});
console.log('locked',consecutive.at(-1),eligible.at(-1),noCore.at(-1),doubleDraw.at(-1));