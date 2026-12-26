"""One read-only Match replay and production AlphaPolicy comparisons. No device access.

.runtime/ark-full/ArkHarness/runtime/python.exe -I -B -X utf8 tools/desktop_dice_probe.py
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
OUT = ROOT / "runs/desktop/assessment042/dice"
ARCHIVE = ROOT / "runs/desktop/assessment041/ready-probe/9f50a8e54cc9/held/court/286513500.json"
NODE = KIT / "runtime/node.exe"
PYTHON = KIT / "runtime/python.exe"
sys.path[:0] = [str(KIT), str(ROOT/"tools")]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf8")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


# The Node match waits on stdin while the same single-thread Python layout
# adapter as v041 computes each placement. Python waits for Node otherwise.
# Capture at the policy choice BEFORE returning the index to the engine.
TRACE = r"""
import './tools/squad-pressure.mjs';
import {fromEngine} from './.runtime/ark-full/ArkHarness/bridge/screen.mjs';
import {selectExecutable} from './tools/desktop_candidates.mjs';
import {registerHooks} from 'node:module';
import {readFileSync,readSync,writeSync} from 'node:fs';
import assert from 'node:assert/strict';
const runner=new URL('./tools/squad-economy.mjs',import.meta.url).href;
const ref=JSON.parse(readFileSync(process.argv[1],'utf8'));
assert.equal(ref.seed,286513502);
const rows=ref.games.standard.logs;
const prior=[];
function send(obj){
  const message=Buffer.from(JSON.stringify(obj)+'\n');
  let sent=0;
  while(sent<message.length)sent+=writeSync(1,message,sent,message.length-sent);
}
globalThis.replayLayout=packet=>{
  send({packet});
  const buf=Buffer.alloc(131072);
  let n=0;
  do {
    const bytes=readSync(0,buf,n,buf.length-n);
    assert.ok(bytes>0); n+=bytes;
  }while(buf[n-1]!==10);
  const result=JSON.parse(buf.subarray(0,n));
  assert.ok(!result.error,result.error);
  return result;
};
globalThis.capture=(m,ps,logs,current,act,cands,logits,best,index,errors)=>{
  const a=current.actions.at(-1);
  const clean=x=>JSON.parse(JSON.stringify(x));
  assert.deepEqual(clean(a),rows[m.round-1].actions[current.actions.length-1]);
  if(m.round!==15)return;
  if(a.id!=='chess_item_5_06_e_a'||a.name!=='equip'){
    prior.push(clean(act));return;
  }
  assert.deepEqual(errors,[]);
  assert.equal(prior.length,18);
  for(let i=0;i<14;i++){
    assert.deepEqual(clean(logs[i].actions),rows[i].actions);
    for(const k of ['round','reserve','left','margin','layout','steps','extra','exit','ready'])
      assert.equal(logs[i][k],rows[i][k]);
  }
  assert.deepEqual(clean(current.actions),rows[14].actions.slice(0,19));
  const state=fromEngine(m,ps);
  const tiles=Object.fromEntries(ps.deployMap());
  const find=uid=>ps.find(uid)?.piece.id;
  const choice=selectExecutable(cands,logits,best,find);
  const actions=cands.map(c=>c.act);
  const probability=i=>1/Array.from(logits).reduce((sum,x)=>sum+Math.exp(x-logits[i]),0);
  send({capture:{state,tiles,field:m.deployFieldOf(ps),prior,at:a.at,budget:a.budget,
    simulation:{proposed:actions[best],selected:actions[index],probability:probability(best),
      choice,actions,logits:Array.from(logits),best,index}}});
  process.exit(0);
};
registerHooks({load(url,ctx,next){
  const src=next(url,ctx);if(url!==runner)return src;
  let code=Buffer.from(src.source).toString();
  function edit(s,r){assert.equal(code.split(s).length,2,s);code=code.replace(s,r);}
  edit('async function setup(', 'export async function setup(');
  edit('const answer=globalThis.placements.get(key)??request(packet);',
       'const answer=globalThis.replayLayout(packet);');
  edit('debit(cost);','globalThis.capture(m,ps,logs,current,act,cands,logits,best,index,errors);debit(cost);');
  return {...src,source:code};
}});
const {setup}=await import(runner);
const play=await setup('court','mode_multi_normal',new SharedArrayBuffer(131072));
await play({seed:ref.seed,opening:ref.games.standard.opening});
throw Error("target not reached");
"""


def single_cpu():
    os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
                      NUMEXPR_NUM_THREADS="1", UV_THREADPOOL_SIZE="1", PYTHONDONTWRITEBYTECODE="1",
                      PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"])
    if os.name == "nt":
        # Only the current disposable probe and its own children inherit this mask.
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.GetCurrentProcess())
        mine = ctypes.c_size_t()
        system = ctypes.c_size_t()
        require(kernel.GetProcessAffinityMask(handle, ctypes.byref(mine), ctypes.byref(system)), "get affinity")
        require(kernel.SetProcessAffinityMask(handle, ctypes.c_size_t(mine.value & -mine.value)), "set affinity")


def capture():
    source = KIT/"engines/alpha-ark"
    env = dict(os.environ, ARK_DESKTOP_REPLAY_ROOT=str(ROOT), SP_REPO=str(KIT/"engines/newsim-lifted"),
               ECON_VERSION="act3autochess@V3_1_1", SH_TABLES=str(source/"engine/tables_v3_1_1.json"))
    workers, layouts = [], []
    try:
        js = subprocess.Popen([str(NODE), "--permission", "--allow-fs-read=*", "--input-type=module",
                               "-e", TRACE, str(ARCHIVE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT)
        workers.append(js)
        planner = subprocess.Popen([str(PYTHON), "-I", "-B", "-X", "utf8", str(ROOT/"tools/desktop_economy_replay.py")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT, env=env)
        workers.append(planner)
        for line in js.stdout:
            req = json.loads(line)
            if "capture" in req:
                require(js.wait(timeout=10) == 0, "Match failed")
                return dict(req["capture"], layouts=layouts)
            packet = req["packet"]
            planner.stdin.write(json.dumps(packet, allow_nan=False).encode()+b"\n")
            planner.stdin.flush()
            reply = planner.stdout.readline()
            require(reply, "placement process exited")
            decoded = json.loads(reply)
            require("error" not in decoded, decoded.get("error"))
            layouts.append(dict(rnd=packet["state"]["round"], kind=decoded["kind"],
                                steps=len(decoded.get("steps", []))))
            js.stdin.write(reply)
            js.stdin.flush()
        raise RuntimeError(f"Match exited without the dice state, code {js.wait(timeout=10)}")
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=10)
            worker.stdin.close()
            worker.stdout.close()

# Separate diagnostic invocation only. Keep the stock and DesktopSidecar
# calls untouched and verify that returning the candidate list for inspection
# in this additional subprocess changes none of the stock prediction fields.
CANDIDATES = r"""
import {registerHooks} from 'node:module';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const entry=pathToFileURL(process.argv[1]);
const adapter=new URL('./alpha_ark.mjs',entry);
registerHooks({load(url,ctx,next){
  const src=next(url,ctx); if(url!==adapter.href)return src;
  const code=Buffer.from(src.source).toString();
  const found='return { value, probability, action: candidates[logits.indexOf(max)].act, count: candidates.length };';
  assert.equal(code.split(found).length,2);
  return {...src,source:code.replace(found,
    'return {value, probability, action:candidates[logits.indexOf(max)].act, count:candidates.length,'+
    'observed:{actions:candidates.map(c=>c.act), logits:Array.from(logits)}};')};
}});
await import(entry.href);
"""


def prepare(trace):
    from harness.planning.layout import calibrated_layout_tiles, layout_tiles, tile_key
    state = deepcopy(trace["state"])
    stage = state["match"]["stageId"]
    field = {"bossL": "bossLeft", "bossR": "bossRight"}[trace["field"]]
    folder = KIT/"calib"
    calib = folder/f"board.{stage.rsplit('_', 1)[-1]}.{field}.json"
    board = read(calib)
    require(board["stageId"] == stage and board["deployField"] == field, "calibration field")
    # Resolve the shared ground geometry used by read_board, without importing
    # device or screen modules. Both the normal and drag views must be known.
    seen = set()
    while "groundGeometry" in board:
        require(calib not in seen, "calibration cycle")
        seen.add(calib)
        calib = (calib.parent / board["groundGeometry"]).resolve()
        require(calib.is_relative_to(folder), "invalid geometry path")
        parent = read(calib)
        for name in ("normal", "drag"):
            if "groundCenters" not in board["views"][name] and "groundCenters" in parent["views"][name]:
                board["views"][name]["groundCenters"] = parent["views"][name]["groundCenters"]
        board.pop("groundGeometry")
        if "groundGeometry" in parent:
            board["groundGeometry"] = parent["groundGeometry"]
    calibrated = {tile_key(t) for t in calibrated_layout_tiles(board)}
    catalog = read(KIT/"data/catalog-newsim.json")["raw"]
    tiles = layout_tiles(catalog["stages"][stage], field)
    deploy = {k: v for k, v in tiles.items() if k in calibrated}
    require(deploy == trace["tiles"], "engine versus calibrated deployment map differs")
    state["self"].update(deployTiles=deploy, deployField=field)
    return state, catalog


def options(trace):
    prior = trace["prior"]
    counts = Counter(a["kind"] for a in prior)
    require(not set(counts) - {"offer", "field", "bench", "buy", "sell", "refresh", "equip", "freeze"},
            "unexpected action for preparation counters")
    def params(steps):
        return dict(stats=dict(buys=counts["buy"], sells=counts["sell"], refreshes=counts["refresh"], steps=steps),
                    frozen=counts["freeze"] > 0,
                    fielded=sorted({a["uid"] for a in prior if a["kind"] == "field"}),
                    benched=sorted({a["uid"] for a in prior if a["kind"] == "bench"}))
    # Live._receipt increments actions, io_reward_submit logs directly.
    # upeval_ai instead increments st.steps for each choice, including offers.
    return dict(desktopReceipts=params(len(prior)-counts["offer"]), matchSteps=params(len(prior)))


def diagnostic(state, variants, engine, version, checkpoint, stock):
    requests = [dict(id=stock[name]["id"], op="alphaArk", path=str(checkpoint), phase="econ", state=state,
                     **params) for name, params in variants.items()]
    payload = "".join(json.dumps(req, allow_nan=False)+"\n" for req in requests)
    result = subprocess.run(
        [str(NODE), "--permission", "--allow-fs-read=*", "--input-type=module", "-e", CANDIDATES,
         str(KIT/"bridge/sidecar.mjs"), engine, "--version", version],
        cwd=KIT, input=payload.encode(), stdout=subprocess.PIPE, check=True, timeout=45)
    lines = result.stdout.splitlines()
    require(len(lines) == len(requests), "diagnostic predictions missing")
    observed = {}
    for name, line in zip(variants, lines):
        row = json.loads(line)
        observed[name] = row.pop("observed")
        require(row == stock[name], "diagnostic must exactly reproduce all Sidecar outputs")
    return observed


def run_predictions(state, variants):
    from harness.catalog import NEWSIM_VERSION
    from harness.config import settings
    from harness.decision import checkpoint_backend
    from harness.adapters.alpha import AlphaPolicy
    from harness.sidecar import Sidecar
    from desktop_candidates import DesktopSidecar
    require(Path(sys.executable).samefile(PYTHON), "use the bundled production Python")
    backend = checkpoint_backend(KIT/"models/alpha-ark/econ-v0.3.0")
    require(isinstance(backend.policy, AlphaPolicy), "unexpected policy")
    engine = str(settings("paths").newsim_engine)
    initial = deepcopy(state)
    results, capabilities = {}, []
    try:
        for cls in (Sidecar, DesktopSidecar):
            sc = cls(engine, version=NEWSIM_VERSION, **backend.engine_options)
            try:
                capabilities.append(sc.request("capabilities", {}))
                results[cls.__name__] = {name: backend.policy.predict(sc, state, "econ", **params)
                                         for name, params in variants.items()}
                require(state == initial, "mutated observation")
            finally:
                sc.close()
                sc.p.wait(timeout=10)
                sc.p.stdin.close()
                sc.p.stdout.close()
        require(capabilities[0] == capabilities[1], "engine capability mismatch")
        observed = diagnostic(state, variants, engine, NEWSIM_VERSION, backend.policy.checkpoint, results["Sidecar"])
        return results, observed
    finally:
        backend.close()


def evaluate(trace, state, catalog, variants, results, observed):
    from desktop_candidates import DICE, validate_result
    from harness.sidecar import SidecarError
    from harness.adapters.alpha import decode
    ref = trace["simulation"]
    own = state["self"]
    rack = [p for p in own["temp"][:5] if p and p["id"] == DICE]
    require(len(rack) == 1 and own["commandDrafts"] == [], "visible pre-dice state expected")
    uid = rack[0]["uid"]
    core = next(s["core"] for s in read(ROOT/"client/data/styles.json") if s["id"] == "court")
    def source(act):
        key = act.get("uid", act.get("target"))
        places = [(area, p["id"]) for area in ("hand", "board") for p in own[area] if p and p["uid"] == key]
        require(len(places) == 1, "action owner ambiguous")
        area, piece = places[0]
        name = catalog["chess"][piece]["name"]
        return dict(uid=key, area=area, id=piece, name=name, inConfiguredCore=name in core)
    def dice(act):
        return act["kind"] == "equip" and act["item"] == uid
    def filtered(actions):
        # Destinations are filled in by the bridge, not the simulation.
        return [{k:v for k,v in a.items() if k != "to"} for a in actions if a["kind"] not in ("link", "skipOffer")]
    reference = filtered(ref["actions"])
    def signatures(actions):
        return Counter(json.dumps(a, sort_keys=True) for a in actions)
    require(dice(ref["proposed"]) and ref["proposed"] == ref["selected"], "simulation did not choose dice")
    summary = {}
    for key in variants:
        raw, joint = results["Sidecar"][key], results["DesktopSidecar"][key]
        guard = joint["candidateGuard"]
        observation = observed[key]
        actions, scores = observation["actions"], observation["logits"]
        require(raw["ok"] and joint["ok"] and raw["value"] == joint["value"], "value changed")
        require(raw["count"] == joint["count"] == len(actions) == len(scores), "candidate count differs")
        comparable = filtered(actions)
        require(len(actions) == len(comparable) and signatures(comparable) == signatures(reference),
                "candidate identity sets differ beyond link/skipOffer and deployment destination")
        require(dice(raw["action"]) and raw["action"] == guard["original"] == ref["proposed"], "original differs")
        require(guard["originalProbability"] == raw["probability"], "probability denominator differs")
        require(sum(map(dice, actions)) == guard["blocked"] and not dice(joint["action"]), "dice survived")
        require(actions[max(range(len(actions)), key=scores.__getitem__)] == raw["action"], "stock argmax")
        safe = max((i for i, a in enumerate(actions) if not dice(a)), key=scores.__getitem__)
        require(safe == guard["selectedIndex"] and actions[safe] == joint["action"], "guarded argmax")
        validate_result(state, joint)
        try:
            validate_result(state, raw)
        except SidecarError:
            pass
        else:
            raise AssertionError("unfiltered dice passed the Python guard")
        _, command = decode(joint["action"], own)
        summary[key] = dict(options=variants[key], stock=raw, guarded=joint, decoded=command,
                            actionSource=source(joint["action"]),
                            bridgeKinds=Counter(a["kind"] for a in actions),
                            sameMultisetAfterFilter=True, sameOrderAfterFilter=comparable == reference,
                            changedIndices=sum(a != b for a, b in zip(comparable, reference)),
                            matchesSimulationFallback=ref["choice"]["action"] == joint["action"])
    row = read(ARCHIVE)["games"]["standard"]["logs"][-1]
    return dict(live=False, deviceInputs=0, seed=286513502, round=15, actionIndex=18,
                at=trace["at"], budget=trace["budget"], field=own["deployField"],
                deployTileCount=len(own["deployTiles"]), placementReplays=trace["layouts"],
                historicalReady=row["readyProbe"], dice=uid, target=source(ref["proposed"]),
                rawSimulation=ref["proposed"], simulationFallback=ref["choice"],
                simulationKinds=Counter(a["kind"] for a in ref["actions"]),
                simulationCount=len(ref["actions"]), simulationAfterFilter=len(reference), results=summary,
                notes=[
                    "单个离线 Match 复演。前 14 回合动作和计时、目标回合前 19 项动作逐项匹配。采集时间在第 19 项应用前，未执行投机骰子或替代动作。",
                    "ScreenState 来自 bridge/screen.mjs 的 fromEngine，附生产标定的 deployField、deployTiles。标定与实际 Match 的可部署格逐项相同。该输入假设完美识别。",
                    "desktopReceipts 以 Live._receipt 计入操作，奖励经 io_reward_submit 直接记日志。matchSteps 另计四次选奖。两组使用相同状态，均调用打包的 Python、Node 和 AlphaPolicy.predict。",
                    "生产 Sidecar 与 DesktopSidecar 顺序运行。独立诊断进程仅额外输出候选和分数，原始预测字段与原版 Sidecar 完全一致。模拟和桥接器的候选过滤、状态重建和计数会影响排序。",
                    "候选身份对比剔除模拟的 link 和 skipOffer，忽略桥接器追加的 to 字段，保留 action 的其余字段及重复次数。不按候选索引跨环境替换动作。",
                    "本次验证模型候选与拦截，不验证替代出售的收益、最终是否发出、就绪回执或多人稳定性。历史拒绝回执来自原归档。"
                ])


def main():
    single_cpu()
    OUT.mkdir(parents=True, exist_ok=True)
    trace = capture()
    save(OUT/"trace.json", trace)
    state, catalog = prepare(trace)
    save(OUT/"screen.json", state)
    variants = options(trace)
    results, observed = run_predictions(state, variants)
    save(OUT/"candidates.json", observed)
    report = evaluate(trace, state, catalog, variants, results, observed)
    files = [ARCHIVE, KIT/"bridge/screen.mjs", KIT/"bridge/alpha_ark.mjs", KIT/"bridge/sidecar.mjs",
             KIT/"harness/adapters/alpha.py", ROOT/"tools/desktop_candidates.py", ROOT/"tools/desktop_candidates.mjs",
             OUT/"screen.json", OUT/"trace.json", OUT/"candidates.json"]
    report["sha256"] = {p.relative_to(ROOT).as_posix(): digest(p) for p in files}
    save(OUT/"evidence.json", report)
    print(json.dumps({k:r["decoded"] for k,r in report["results"].items()}))


if __name__ == "__main__":
    main()
