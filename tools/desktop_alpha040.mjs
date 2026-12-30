// Session-local CPU inference. The host supplies the executable candidates and
// their observed prices. Rust owns the six attention layers and prepfin.
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {join, resolve} from 'node:path';
import {seat040} from './desktop_alpha_state.mjs';

const kit = fileURLToPath(new URL('../.runtime/ark-full/ArkHarness/', import.meta.url));
const checkpoint = join(kit, 'models', 'alpha-ark', 'econ-v0.4.0');
let worker, serial = 0, last;

export function modern(path) {
  return resolve(path) === checkpoint;
}

function launch(mode) {
  const cwd = join(kit, 'engines', 'alpha040');
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(ECON_|SH_|SP_REPO)/i.test(k)));
  const child = spawn(join(cwd, 'ark_alpha040.exe'), [mode], {cwd, env, windowsHide: true,
    stdio: ['pipe', 'pipe', 'inherit']});
  // A controller may exit without calling Sidecar.close(). Forward EOF so
  // neither the Node event loop nor the native model outlives the session.
  process.stdin.once('close', () => child.stdin.end());
  const lines = createInterface({input: child.stdout, crlfDelay: Infinity})[Symbol.asyncIterator]();
  let error;
  const fail = e => { error = e; child.kill(); };
  child.on('error', fail);
  child.stdin.on('error', fail);
  async function read(ms) {
    let timer;
    try {
      const item = await Promise.race([lines.next(), new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('AlphaArk 0.4.0 timed out')), ms);
      })]);
      if (item.done || error) throw error ?? new Error('AlphaArk 0.4.0 exited');
      return JSON.parse(item.value);
    } catch (e) {
      child.kill();
      throw e;
    } finally {
      clearTimeout(timer);
    }
  }
  const ready = read(8000).then(r => {
    if (r.ready !== true || r.mode !== mode || r.model !== 'econ-v0.4.0' || r.missing?.length !== 0) {
      child.kill();
      throw new Error('AlphaArk 0.4.0 startup failed: ' + JSON.stringify(r.missing));
    }
  });
  return {mode, async request(payload) {
    await ready;
    const id = ++serial;
    child.stdin.write(JSON.stringify({id, ...payload}) + '\n');
    const response = await read(payload.st ? 3000 : 2500);
    if (response.id !== id || response.error || !response.out) throw Error(response.error ?? 'Wrong response ID');
    last = {model: 'econ-v0.4.0', mode, team: Boolean(payload.tm), us: response.us};
    return response.out;
  }};
}

export function inputs040({m, ps}, V, C, ti, tf, ptr, candidates) {
  const tp = new Array(ti.length / 12).fill(0);
  const gd = ps.gd;
  const own = new Map();
  // Shadow pieces sometimes omit poolCopies or leave it at zero.
  for (const p of [...ps.board.values(), ...ps.hand, ...ps.temp]) {
    if (p?.kind !== 'chess') continue;
    const b = gd.baseIdOf(p.id);
    own.set(b, (own.get(b) ?? 0) + (gd.isGolden(p.id) ? 3 : 1));
  }
  for (let i = 0; i < tp.length; ++i) {
    const k = i * 12, f = i * 32;
    const type = ti[k], idx = ti[k + 1] - 1;
    if (type === 3) {
      const layers = ps.bonds?.[C.BONDS[idx]]?.layers ?? 0;
      tf[f+3] = Math.min(9.99, layers / 100);
    }
    // Shop items and sold slots do not have a remaining-pool input.
    if (type !== 1 && !(type === 2 && tf[f] === 1 && !tf[f+5])) continue;
    const id = V.chess[idx];
    if (!id) continue;
    const base = gd.baseIdOf(id);
    const cap = m.pool.cap(base);
    if (cap > 0) tp[i] = Math.max(0, (cap - (own.get(base) ?? 0)) / cap);
  }
  const cs = candidates.map(c => [c.t, c.A, c.B, c.I, c.Y, Array.from(c.dyn)]);
  for (const [key, vec] of [['token',tf],['pool',tp], ...cs.map((c,i)=>['candidate '+i,c[5]])]) {
    const bad = vec.findIndex(x => !Number.isFinite(x));
    if (bad >= 0) throw Error('Non-finite '+key+' feature '+bad+' type '+ti[12*Math.floor(bad/32)]);
  }
  return {ti: Array.from(ti), tf: Array.from(tf), ptr, tp, cs};
}

export async function score040(sh, V, C, ti, tf, ptr, candidates) {
  const r = await worker.request(inputs040(sh, V, C, ti, tf, ptr, candidates));
  if (r.logits?.length !== candidates.length || !Number.isFinite(r.value) ||
      !r.logits.every(Number.isFinite)) throw Error('Invalid native AlphaArk scores');
  return r;
}

export async function run040(E, sh, req, predict) {
  const mode = req.state.config?.modeId;
  const role = mode?.startsWith('mode_multi_') ? 'coop' : mode?.startsWith('mode_single_') ? 'solo' : null;
  if (!role || req.alphaMode !== role || (worker && role !== worker.mode)) throw Error('Wrong AlphaArk mode');
  worker ??= launch(role);
  last = null;
  sh.ps._econLinks = new Map(req.econLinks ?? []);
  let result;
  if (req.phase === 'finish') {
    const seat = seat040(E, sh, req);
    result = await worker.request({...seat, us:req.stats, summons:false, trial:false, search:false});
  } else {
    result = await predict(E, sh, req);
  }
  if (!last) throw Error('Missing AlphaArk response');
  return {...result, native040:last};
}
