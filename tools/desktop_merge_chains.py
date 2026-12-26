"""Offline v041 merge-chain audit.

Run from this checkout with python -B tools/desktop_merge_chains.py and Node 24.
No game, controller, browser, local server or external service is used. The
in-memory Match probes use the Node permission model with read access only.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs/desktop"
SIM = RUNS / "assessment041/simulation/951c1ae9dbbb"
PROBE = RUNS / "assessment041/ready-probe/9f50a8e54cc9"
OUTPUT = RUNS / "assessment042/merge/evidence.json"
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(KIT))
from harness.catalog import load, NEWSIM_CATALOG
from harness.planning.rules import Rules

ARMS = ("standard", "planned", "specialist", "explore")
MODE = {"court": "mode_multi_normal", "leithanien": "mode_multi_funny"}
STAR = "chess_char_2_18_a"
BONUS = "band_bonus"


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def check_signature(folder, data):
    signature = json.dumps(data["signature"], separators=(",", ":")).encode()
    check(digest(signature)[:12] == folder.name, "archive signature mismatch")


# Reuse the v041 adapter in memory. Neither inspected seed scheduled any
# placement moves before or during the target round. An empty placement
# replay is valid only for these verified skip/direct records. Compare every
# action and the round clocks before accepting the extra piece-level facts.
TRACE = r"""
import './tools/squad-pressure.mjs';
import {registerHooks} from 'node:module';
import {readFileSync, writeSync} from 'node:fs';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const runner=pathToFileURL(resolve("tools/squad-economy.mjs")).href;
const ref=JSON.parse(readFileSync(process.argv[2],"utf8")),target=Number(process.argv[3]);
const rows=ref.games.standard.logs.slice(0,target);
assert.equal(rows.length,target);
assert.ok(rows.every(r=>!r.steps&&!r.extra&&['skip','direct'].includes(r.layout)));
const seen=[];
globalThis.skipLayout=packet=>{
  assert.equal(rows[packet.state.round-1].layout,"skip");
  return {kind:'skip'};
};
globalThis.observeMerge=(m,ps,current,act)=>{
  const a=current.actions.at(-1);
  assert.deepEqual(JSON.parse(JSON.stringify(a)), rows[m.round-1].actions[current.actions.length-1]);
  if(m.round!==target)return;
  const ids=xs=>[...xs].filter(p=>p?.kind==='chess').map(p=>p.id);
  const choices=ps.offers[0]?.slots.map(c=>c.id);
  seen.push({name:a.name, at:a.at, id:a.id, level:ps.shop.level, board:ids(ps.board.values()),
    hand:ids(ps.hand), temp:ids(ps.temp),origin:ps.offers[0]?.source,
    choices,selected:act.kind==='offer'?choices[act.idx]:undefined});
};
globalThis.traceDone=(m,ps,logs,errors)=>{
  if(m.round!==target)return;
  assert.deepEqual(errors,[]);
  assert.equal(logs.length,target);
  for(let i=0;i<target;i++){
    assert.deepEqual(JSON.parse(JSON.stringify(logs[i].actions)),rows[i].actions);
    for(const k of ['round','reserve','left','margin','layout','exit','ready'])
      assert.equal(logs[i][k],rows[i][k]);
  }
  writeSync(1,JSON.stringify(seen));process.exit(0);
};
registerHooks({load(url,ctx,next){
  const src=next(url,ctx);if(url!==runner)return src;
  let code=Buffer.from(src.source).toString();
  function edit(s,r){assert.equal(code.split(s).length,2,s);code=code.replace(s,r);}
  edit('async function setup(', 'export async function setup(');
  edit('const answer=globalThis.placements.get(key)??request(packet);',
       'const answer=globalThis.skipLayout(packet);');
  edit('debit(cost);','globalThis.observeMerge(m,ps,current,act);debit(cost);');
  edit('current.ready=!!ps.ready;','current.ready=!!ps.ready;globalThis.traceDone(m,ps,logs,errors);');
  return {...src,source:code};
}});
const {setup}=await import(runner);
const play=await setup('court','mode_multi_normal',new SharedArrayBuffer(131072));
await play({seed:ref.seed,opening:ref.games.standard.opening});
throw Error("trace did not reach target round");
"""


def trace(path, rnd, gd):
    data = read(path)
    row = data["games"]["standard"]["logs"][rnd-1]
    result = subprocess.run(
        ["node", "--permission", "--allow-fs-read=*", "--input-type=module", "-", str(path), str(rnd)],
        input=TRACE.encode(), stdout=subprocess.PIPE, cwd=ROOT, timeout=90, check=True)
    seen = json.loads(result.stdout)
    start = next(i for i, a in enumerate(row["actions"]) if a["name"] == "buy" and a["cost"] == 27)
    end = start+1
    while end < len(seen) and seen[end]["name"] == "offer":
        end += 1
    sequence = seen[start:end]
    check(len(seen) == len(row["actions"]), "missing action")
    pre = sequence[0]
    counts = Counter(gd.base_id_of(i) for k in ("hand", "board", "temp") for i in pre[k]
                     if not gd.is_golden(i))
    target = min(6, pre["level"]+1)
    pairs = [i for i, count in counts.items() if i != pre["id"] and count+1 == gd.merge_count(i)]
    same_tier = [i for i in pairs if gd.chess(i)["tier"] == target]
    labels = {cid: gd.chess(cid)["name"] for cid in counts if gd.chess(cid)}
    selected = []
    for j, s in enumerate(sequence[1:], start=1):
        key = s["selected"]
        labels[key] = gd.chess(key)["name"]
        owned = [i for k in ("hand", "board", "temp") for i in s[k]]
        elite = gd.golden_id_of(key)
        merged = owned.count(key)+1 == gd.merge_count(key)
        if merged:
            check(j+1 < len(sequence), "expected another offer")
            nxt = sequence[j+1]
            after = [i for k in ("hand", "board", "temp") for i in nxt[k]]
            check(after.count(elite) == owned.count(elite)+1 and nxt["origin"] == "merge", "missing upgrade")
        selected.append(dict(n=j, source=s["origin"], candidates=s["choices"], id=key,
                             name=labels[key], heldBefore=owned.count(key), need=gd.merge_count(key),
                             newElite=elite if merged else None))
    charge = round(sum(a["cost"] for a in row["actions"][start:end]), 3)
    return dict(seed=data["seed"], round=rnd, replayArm="standard", verifiedRounds=rnd,
                verifiedActions=sum(len(l["actions"]) for l in data["games"]["standard"]["logs"][:rnd]),
                before=pre, initialCopies=counts, names=labels, otherOneAway=pairs,
                rewardTier=target, otherOneAwayAtRewardTier=same_tier,
                picks=selected, budget=row["actions"][start]["budget"], chargedSec=charge,
                floor=row["reserve"], afterChainSec=round(pre["at"]-charge, 3), roundEndMargin=row["margin"])


def archived_desktop(catalog):
    """Check archived dynamic and mode-static bans against every saved prep state."""
    paths = [KIT/f"logs/live/alpha-ark/game{i:02}" for i in (0, 2, 3, 4, 5)]
    paths.append(RUNS/"joint034-live-01-c/live/alpha-ark/game00")
    entries = []
    for folder in paths:
        state = read(folder/"state.json")["state"]
        mode = catalog.for_mode(state["mode_id"])
        off = state["incomplete_bonds"]
        rows = [json.loads(l) for l in (folder/"decisions.jsonl").read_bytes().splitlines() if l.strip()]
        prep = [r["state"] for r in rows if r.get("decision") == "prep"]
        valid = sum(s["config"]["modeId"] == state["mode_id"]
                    and s["self"]["bandId"] == state["band_id"]
                    and set(s["match"]["disabledBonds"]) == set(off) | mode.mode_inactive_bonds
                    and set(s["match"]["drawnDisabledBonds"]) == set(off) - mode.mode_inactive_bonds
                    for s in prep)
        entries.append(dict(directory=folder.relative_to(ROOT).as_posix(), mode=state["mode_id"],
                            commander=state["band_id"], prep=len(prep), matchesState=valid,
                            miraInDraw="miraShip" in off, miraStatic="miraShip" in mode.mode_inactive_bonds,
                            starInInitialPool=STAR in Rules(mode).pool_initial(off)))
    return entries


def merge_rows(record, arm, star):
    """Preconditions use only the opening and actions already committed this round."""
    game = record["games"][arm]
    band = game["opening"]["bands"][0]
    level = 1
    check(len(game["logs"]) == len(game["rounds"]), "round count")
    for row, end in zip(game["logs"], game["rounds"]):
        actions = row["actions"]
        command_seen = False
        for i, a in enumerate(actions):
            if a["name"] == "level":
                level += 1
            if a["name"] == "offer" and a.get("origin") == "command":
                command_seen = True
            if a["name"] != "buy" or a["cost"] != 27:
                continue
            check(a["budget"] in (27, 38.8) and not a["offerCount"], "unexpected merge admission")
            # No future offer information in these groups.
            instance = dict(seed=record["seed"], rnd=row["round"], index=i, arm=arm, band=band, level=level,
                            star=star, commandSeen=command_seen, low=a["budget"] == 27, canEnd=a["canEnd"],
                            boss=row["reserve"] == 26, free=a["slotCount"], headroomSec=round(
                                a["at"]-row["reserve"]-a["budget"], 3))
            post = []
            for b in actions[i+1:]:
                if not b["offerCount"]:
                    break
                post.append(b)
            check(post and post[0]["origin"] == "merge", "unexpected opening offer")
            picks = [b for b in post if b["name"] == "offer"]
            cost = round(a["cost"]+sum(b["cost"] for b in post), 3)
            yield dict(instance, picks=len(picks), nonPicks=len(post)-len(picks), chainSec=cost,
                       sequence=[b.get("origin") if b["name"] == "offer" else b["name"] for b in post],
                       overSec=round(cost-a["budget"], 3), chainMarginSec=round(a["at"]-cost-row["reserve"], 3),
                       roundMarginSec=row["margin"])
        check(level == end["level"], "shop level differs from independent round-end check")


def stats(rows):
    count = len(rows)
    extended = sum(r["picks"] >= 3 for r in rows)
    return dict(merges=count, byPicks=Counter(r["picks"] for r in rows), atLeast3=extended,
                ratePct=round(100*extended/count, 4) if count else None,
                exceedsBudget=sum(r["overSec"] > 0 for r in rows),
                consumesReadyReserve=sum(r["chainMarginSec"] < 0 for r in rows),
                interleaved=sum(r["nonPicks"] > 0 for r in rows))


def groups(rows):
    bonus = [r for r in rows if r["band"] == BONUS]
    other = [r for r in rows if r["band"] != BONUS]
    low = [r for r in bonus if r["low"]]
    high = [r for r in bonus if not r["low"]]
    dual = [r for r in low if r["star"] and r["level"] == 1 and not r["commandSeen"]]
    boss = [r for r in high if r["boss"] and not r["commandSeen"]]
    return dict(all=stats(rows), low=stats([r for r in rows if r["low"]]),
                high=stats([r for r in rows if not r["low"]]), bonusLow=stats(low), bonusHigh=stats(high),
                otherLow=stats([r for r in other if r["low"]]), otherHigh=stats([r for r in other if not r["low"]]),
                bonusLowLevelOneStar=stats(dual), bonusHighBossNoCommandSeen=stats(boss),
                bonusHighLevel4Plus=stats([r for r in high if r["level"] >= 4]),
                bonusHighAtMost2Free=stats([r for r in high if r["free"] <= 2]),
                directBoundary={k: [[r["seed"], r["rnd"], r["index"]] for r in candidate
                                    if r["canEnd"] and 0 < r["headroomSec"] <= delta]
                                for k, candidate, delta in (("dual32.9", dual, 5.9), ("dual38.8", dual, 11.8),
                                                            ("boss44.7", boss, 5.9))})


def audit():
    catalog = load(NEWSIM_CATALOG)
    rules = {style: Rules(catalog.for_mode(mode)) for style, mode in MODE.items()}
    gd = rules["court"].gd
    bonus = gd.raw["bands"][BONUS]
    reward = gd.raw["config"]["economy"]["rewardOffer"]
    check(reward["tierOffset"] == 1 and reward["maxTier"] == 6, "reward tiers changed")
    two = sorted(k for k in gd.raw["chess"] if gd.merge_count(k) == 2)
    check(two == [STAR] and gd.chess(STAR)["bonds"] == ["miraShip"], "catalog changed")
    verified = read(SIM/"verified.json")
    check_signature(SIM, verified)
    sources = {p.relative_to(SIM).as_posix(): p for p in sorted(SIM.glob("*/*/[0-9]*.json"))}
    check(len(sources) == 180 and set(sources) == set(verified["hashes"]), "missing or additional seed")
    rows, seeds, membership = [], set(), Counter()
    for key, path in sources.items():
        raw = path.read_bytes()
        check(digest(raw) == verified["hashes"][key], key)
        data = json.loads(raw)
        batch, style, _ = key.split("/")
        games = data["games"]
        check(data["style"] == style and set(games) == set(ARMS)
              and data["signature"] == verified["signature"], key)
        opening = games["standard"]["opening"]
        check(opening["modeId"] == MODE[style] and all(g["opening"] == opening for g in games.values()), key)
        check(data["seed"] not in seeds, "duplicate seed")
        seeds.add(data["seed"])
        check(set(opening["staticOff"]) == rules[style].gd.mode_inactive_bonds, "mode bans differ")
        star = STAR in rules[style].pool_initial(opening["disabled"])
        membership[f"{style}/{'available' if star else 'excluded'}"] += 1
        for arm in ARMS:
            rows.extend(dict(r, batch=batch, style=style) for r in merge_rows(data, arm, star))
    # Both probes duplicate held matches. Verify agreement without pooling them.
    responses = []
    for path in sorted(PROBE.glob("*/*/[0-9]*.json")):
        data, prior = read(path), read(SIM/path.relative_to(PROBE))
        check_signature(PROBE, data)
        check(data["seed"] == prior["seed"], "different probe seed")
        for arm in ARMS:
            logs = data["games"][arm]["logs"]
            check([{k: v for k, v in l.items() if k != "readyProbe"} for l in logs]
                  == prior["games"][arm]["logs"], "ready probe does not reproduce the archived trajectory")
            for row in logs:
                if not row["ready"] or row["margin"] < 0:
                    responses.append(dict(seed=data["seed"], arm=arm, rnd=row["round"],
                                          margin=row["margin"], ready=row["ready"], receipt=row["readyProbe"]))
    check(len(responses) == 8, "expected two probe rounds per arm")
    traces = [trace(PROBE/"held/court/286504500.json", 3, gd),
              trace(SIM/"replay/court/286313501.json", 15, gd)]
    check([p["id"] for p in traces[0]["picks"][:2]] == [STAR, STAR], "two-choice reproduction")
    check(len(traces[1]["picks"]) == 5, "long chain reproduction")
    primary = [r for r in rows if r["arm"] == "planned"]
    return dict(
        live=False, deviceInputs=0, uniqueSeeds=len(seeds), source=SIM.relative_to(ROOT).as_posix(),
        readyProbe=PROBE.relative_to(ROOT).as_posix(), archiveIndexSHA256=digest((SIM/"verified.json").read_bytes()),
        catalogSHA256=digest(Path(NEWSIM_CATALOG).read_bytes()), command=bonus["name"],
        commandEffect=bonus["buffs"], rewardOffer=reward, twoCopyIds=two, starByOpening=membership,
        byArm={arm: groups([r for r in rows if r["arm"] == arm]) for arm in ARMS},
        plannedByBatch={batch: groups([r for r in primary if r["batch"] == batch])
                        for batch in ("fresh", "replay", "held")},
        plannedOverBudget=[r for r in primary if r["overSec"] > 0],
        actionProbes=traces, readyResponses=responses, historicalStates=archived_desktop(catalog),
        interpretation=[
            "以 planned 为主。四臂共享开局，重复的 ready-probe 用于核对操作回执，不叠加样本量。ratePct 是至少三次选奖的比例。",
            "low 采用原先 27 秒的准入预算，high 为 38.8 秒。紧邻合成的前两次选奖已经计入合成，插入普通动作会使未用额度失效，额外一次扣 5.9 秒。链超支与侵占就绪预留分别统计。",
            "Node 只读复演两例的 standard 臂。原记录目标回合及之前无调阵步数，仅回填跳过布局。逐动作与剩余时间核对后，额外记录选择 ID 和领取前棋盘。数据没有用来训练或改变策略。",
            "复奏每回合首个干员合成额外给一轮选择。两次独立选择允许同一张卡。一级店的二阶星极只需两张，即便没有其他对子也可能出第三轮。",
            "在合成前检查复奏、当前店级、可用初始池以及本轮指挥奖励是否已可靠消耗。一级店可能给星极时，27 秒档至少多保留 5.9 秒。禁用状态缺失时保守处理。",
            "判断可用性时使用 live.rules.pool_initial(live.state.incomplete_bonds)，先检查名单已知，再由规则并入 live.gd.mode_inactive_bonds。初始可入池不代表实际库存或一定出现。",
            "高档合成仍有长尾。复奏首个合成若有两个同奖励阶且各缺一张的非精英组，尤其首领轮手牌紧张时，可考虑 44.7 秒。观测到五连的仅一个种子，不能当成奖励上限。",
            "合成前只剩一格时，领首奖后可能满手。286500004 和 286502514 在奖励待选期间插入其他动作，后者合计扣费 48.1 秒。实机需要重新确认可见状态和容量，不能照搬模拟操作。",
            "多数旧轨迹无完整持有 ID。boss44.7 统计复奏高档、首领轮、未见指挥奖励的较宽分组，没有推测全库的对子数。只用当前或过去信号筛选，未见 command 不保证仍可用。",
            "directBoundary 的各项依次为实际种子、回合、从零起的动作索引。仅测动作开始前保留时间变化，不包含提前 END、后续选择或重跑效果。模拟秒与 Ready 标记均非实机耗时或回执。",
            "286513502 的命令选择尚未处理，属于独立就绪阻塞。不得把该次拒绝归入合成或通过重复点击清除。"
        ],
        references=["lib/joint-economy.mjs:15-25", "tools/desktop_clock.py:52-95",
                    ".runtime/engine/server/match/player/acquire.js:142,228-247",
                    ".runtime/engine/server/match/bandCommandEffects.js:231-242",
                    ".runtime/engine/server/match/gamedata.js:329-338,369-376",
                    "ArkHarness/harness/core/track.py:287-305", "ArkHarness/harness/catalog.py:137-150",
                    "ArkHarness/harness/live.py:466-472", "ArkHarness/harness/planning/rules.py:106-117"])


if __name__ == "__main__":
    result = audit()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(OUTPUT)
    print(json.dumps(result["byArm"]["planned"]["low"]))
