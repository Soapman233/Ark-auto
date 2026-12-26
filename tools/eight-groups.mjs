// Only INFO_CHECK. Reserve the groups before evaluating any gameplay.
import assert from 'node:assert/strict';
import {eligibleOpenings,restrictedOpenings} from '../lib/silver-openings.mjs';
import {freeze} from '../lib/eight-archive.mjs';
const consecutive=Array.from({length:128},(_,i)=>88101+i);
const eligible=await eligibleOpenings(89101,128);
const {noCore,doubleDraw}=await restrictedOpenings(91101,32);
const restricted=[...noCore,...doubleDraw];
assert.equal(new Set([...consecutive,...eligible,...restricted]).size,320);
freeze('groups',{consecutive,eligible,restricted,noCore,doubleDraw});
console.log('reserved',consecutive.at(-1),eligible.at(-1),noCore.at(-1),doubleDraw.at(-1));
