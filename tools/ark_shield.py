"""Optional life-point buy, then protect each last court operator through round 14."""
from functools import lru_cache
from itertools import accumulate
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_life_labels as labels
import ark_buy_retain as retain
from ark_life_point import _inputs, audit, branch, pairs, read, receipt, require


@lru_cache(maxsize=1)
def families():
    court = retain._book()[2]
    return {code: (normal, elite) for code, (_, normal, elite) in court.items()}


def plan(q, c=None):
    """No roster look-ahead. The four families are static; ownership is rescanned each step."""
    require(all(type(q[k]) is int for k in ("seed","step","round","expected","count"))
            and 8 <= q["round"] <= 13 and q["step"] >= 0 and 0 <= q["expected"] < q["count"],
            "Invalid life-point decision")
    selected = None
    if c is not None:
        require(c["kind"] == "buy" and type(c["code"]) is int and c["code"] > 0
                and type(c["slot"]) is int and 0 <= c["slot"] < 8, "Expected an operator purchase")
        receipt(q,c)
        selected = {k:c[k] for k in ("code","slot","index")}
    book = families()
    require(len(book) == 8 and len(set(book.values())) == 4
            and all(code in cards and cards[0] != cards[1] for code,cards in book.items()),
            "Wrong court identities")
    return dict(seed=q["seed"], step=q["step"], round=q["round"], expected=q["expected"],
                count=q["count"], buy=selected, families=[list(p) for p in sorted(set(book.values()))])


def invocation(home, dst, exe, sha, q, c=None):
    task = plan(q,c)
    spec = read(Path(home)/"plan.json")
    require(spec["args"][2:5] == ["policy","1",str(q["seed"])] and
            spec["settings"]["ECON_COOP_BANDS"].split(",")[0] == "band_bonus"
            and not any(k.startswith("ARK_") for k in spec["settings"]), "Expected original control")
    if c is not None:
        spec = pairs.spec_for(Path(home),Path(dst),receipt(q,c),exe,sha)
    else:
        spec["args"][:2] = [str(exe),str(dst)]
        spec["settings"]["SH_PREP_DUMP"] = str(Path(dst)/"boards.jsonl")
        spec["engine"] = sha
    spec["settings"]["ARK_SHIELD"] = json.dumps(task)
    return spec


def decision(inputs, top, step, rnd):
    kinds, ids = inputs[2], inputs[4]
    require(type(top) is int and 0 <= top < len(kinds) == len(ids), "Unbound candidate")
    if kinds[top] != 2 or ids[top] not in families() or not 8 <= rnd <= 14:
        return None
    require(inputs[0] and inputs[0][0][3:5] == (rnd,1), "Unexpected sale phase")
    sale = retain.last_sale(inputs, top, families()[ids[top]], step)
    if sale is None or sale["zone"] == 3:
        return None
    return dict(sale["second"], round=rnd, code=sale["sale_code"], zone=sale["zone"], copies=1)


def first(folder, q, c=None):
    """First differing decision in a same-buy archive, or in the unmodified control if c=None."""
    folder = Path(folder)
    task = plan(q,c)
    off = list(accumulate((n for n, in struct.iter_unpack("<i",(folder/"kc.i32").read_bytes())),initial=0))
    steps = (folder/"a.i16").read_bytes()
    rounds = (folder/"round.i16").read_bytes()
    kinds = (folder/"ct.u8").read_bytes()
    codes = (folder/"cA.u16").read_bytes()
    require(read(folder/"plan.json")["args"][3:5] == ["1", str(task["seed"])], "Wrong seed")
    game = read(folder/"games.json")["games"][0]
    require(game["seed"] == task["seed"] and game["band"] == "band_bonus"
            and game["start"] == 0 and task["step"] < game["n"] < len(off),
            "Missing first-seat intervention")
    last = task["round"]
    for i in range(task["step"],game["n"]):
        rnd, = struct.unpack_from("<h",rounds,i*2)
        require(rnd >= last, "Out-of-order round")
        if rnd > 14:
            break
        last = rnd
        a, = struct.unpack_from("<h",steps,2*i)
        k = off[i] + a
        require(off[i] <= k < off[i+1], "Invalid chosen action")
        code, = struct.unpack_from("<H",codes,k*2)
        if i == task["step"]:
            require(rnd == task["round"] and off[i+1]-off[i] == task["count"] and
                    ((c is None and a == task["expected"] and kinds[k] == 3) or
                     (c is not None and a == c["index"] and kinds[k] == 1 and code == c["code"])),
                    "Wrong initial choice")
        elif kinds[k] == 2 and code in families():
            hit = decision(_inputs(folder,i),a,i,rnd)
            if hit:
                return hit
    return None


def _timings(run, q, actions, costs):
    """The simulator clocks economic steps only, including those before the fork."""
    ids = [i for i in range(run.games[0]["n"]) if 8 <= run.round[i] <= 14
           and run.ct[run.koff[i] + run.a[i]] <= 9]
    require(ids == [i for i, (b, _) in actions.items() if 8 <= b["round"] <= 14]
            == [t["step"] for t in costs] and q["step"] in ids, "Incomplete economic receipts")
    for i, t in zip(ids, costs):
        require(t["seed"] == q["seed"] and t["round"] == int(run.round[i]) == actions[i][0]["round"]
                and type(t["ns"]) is int and t["ns"] >= 0, "Unbound timer")
    return {t["step"]:t["ns"] for t in costs if t["round"] >= q["round"]}


def _steps(dst, q, c, run, actions, records, timings, np):
    """Replay every greedy sale proposal, including proposals made after a prior replacement."""
    book = range(1, len(retain._book()[0])+1)
    ids = np.memmap(dst/"cA.u16", "<u2", mode="r")
    allowed = families()
    changes = []
    for step, elapsed in timings.items():
        if step < q["step"]:
            continue
        before, after = actions[step]
        low, high = map(int, run.koff[step:step+2])
        top, chosen = int(run.lg[low:high].argmax()), int(run.a[step])
        kind = int(run.ct[low+chosen])
        op = json.loads(before["act"])
        require(kind == 9 or op["kind"] == retain.KINDS[kind], "Wrong applied action")
        if step == q["step"]:
            expected = {"kind":"refresh"} if c is None else {"kind":"buy", "idx":c["slot"]}
            require(after["ok"] and op == expected and top == q["expected"]
                    and high-low == q["count"] and before["round"] == q["round"], "Wrong initial action")
            continue
        code = int(ids[low+top])
        if run.ct[low+top] != 2 or code not in allowed:
            require(chosen == top, "Unrelated override")
            continue
        rnd = before["round"]
        data = _inputs(dst,step)
        old, new = retain.inventory(before,book), retain.inventory(after,book)
        require(sorted(old.values()) == sorted((u[1],u[11]) for u in data[0] if u[0] == 1),
                "Card tensor and UID ledger disagree")
        cards = [u for u,(k,_) in old.items() if k in allowed[code]]
        mark = decision(data,top,step,rnd)
        if not mark:
            uid = op["uid"]
            require(chosen == top and old[uid][0] == code and (len(cards)>1 or old[uid][1]==3),
                    "Unprotected last copy")
            continue
        require(len(cards) == 1 and old[cards[0]] == (code,mark["zone"])
                and chosen == mark["alternative"] and len(changes) < len(records),
                "Missed protection or wrong candidate")
        uid = cards[0]
        row = retain._override(records[len(changes)],before,after,dict(retain.mark(mark),seed=q["seed"]),
                               uid=uid,code=code,zone=mark["zone"],kind=retain.KINDS[kind])
        require(row["ns"] <= elapsed,"Inconsistent guard timing")
        changes.append(dict(row, held=uid in new and new[uid][0] in allowed[code],
                            heldFamily=any(k in allowed[code] for k,_ in new.values()), decisionNs=elapsed))
    require(len(records)==len(changes),"Unmatched protection receipt")
    return changes


def verify(home, buy_folder, dst, q, c=None):
    """Validate a single seat and all teammates. The caller binds engine hashes and source plans."""
    import numpy as np
    home, buy_folder, dst = (Path(p).resolve() for p in (home,buy_folder,dst))
    task = plan(q,c)
    s = q["seed"]
    label = receipt(q,c) if c is not None else None
    original, events, bands = labels.base(home,q,np)
    require(bands[0] == "band_bonus" and bands.count("band_bonus")==1, "Ambiguous seat")
    if "fingerprint" in q:
        audit.match(_inputs(home,q["step"])[-1],q["fingerprint"],"Changed decision inputs")
    if label is None:
        require(buy_folder == home,"Refresh comparison must use the unmodified control")
        prior, old = original, events
    else:
        audit.check_log(buy_folder,1,label)
        prior, old = audit.trajectory(buy_folder,[s],bands,np,plan=label["plan"])
        audit.confirm_prefix(events[s][1],old[s][1],label["plan"])
        audit.check_peers(original,prior,original.games,prior.games,q["round"])
    audit.check_log(dst,1,label)
    audit.match(json.loads(read(dst/"plan.json")["settings"]["ARK_SHIELD"]),task,"Wrong trial plan")
    records = retain.raw(dst,b"ARK_SHIELD ")
    hit = first(buy_folder,q,c)
    require(bool(hit)==bool(records),"Missing or extra protection")
    if hit:
        audit.match({k:records[0][k] for k in hit},hit,"Wrong initial risk")
    override = ([label["plan"]] if label else []) + records
    altered = tuple((r["step"],r["expected"],r["alternative"]) for r in override)
    run, out = audit.trajectory(dst,[s],bands,np,changes=altered)
    retain.prefix(old[s][1],out[s][1],records)
    audit.check_peers(prior,run,prior.games,run.games,hit["round"] if hit else 16)
    holds,actions,finish = retain.receipts(dst,s)
    require(not holds,"Unexpected extra intervention")
    timings = _timings(run,q,actions,retain.raw(dst,b"ARK_COST "))
    changes = _steps(dst,q,c,run,actions,records,timings,np)
    import ark_guard_rounds
    rounds = ark_guard_rounds.verify(dst,q,run,actions,finish,timings,changes,families())
    for row in rounds.values():
        if row["reached"]:
            row["elite"] = any(z==1 and k==families()[k][1] for _,k,z in row["uid"]["end"])
    choice = labels.control(q) if c is None else c
    return dict(seed=s, choice=choice["index"], first=hit, changes=changes, rounds=rounds,
                team=branch.team(run.games,s)[1],
                baseline=labels.observe(buy_folder,q,choice,prior,np), trial=labels.observe(dst,q,choice,run,np))
