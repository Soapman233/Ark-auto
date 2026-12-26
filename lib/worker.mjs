import { workerData, parentPort } from 'node:worker_threads';
import { simulate } from './sim.mjs';
import { schedule } from './study.mjs';

const { config } = workerData;
const rows = [];
for (const task of schedule(config,rows)) {
  const report = round => parentPort.postMessage({task, round});
  report(0);
  const row = await simulate(config, task, report);
  rows.push(row);
  parentPort.postMessage({row});
}
parentPort.postMessage({done:true});
