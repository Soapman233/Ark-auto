"""Where are court units lost? Count distinct games per observed stage through R14.

Descriptive holdout audit only. An offer, a legal buy, possession, deployment
and an actual post-layout slot are deliberately different observations.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import read, require, styles
from alpha040_ppo import core_ids
from ark_confirm_score import trial, verify_plan
from ark_final_board import summarize

STAGES = ("shop", "affordable", "buyable", "bought", "owned", "board", "sold",
          "soldLastVisible", "boardR14")


def aggregate(rows, names):
    result = {}
    for tag in STAGES:
        seen = [r[tag] for r in rows]
        require(all(set(s) <= set(names) and len(s) == len(set(s)) for s in seen), "Unexpected core")
        result[tag] = dict(byName={n: sum(n in s for s in seen) for n in names},
                           games=sum(bool(s) for s in seen), allFour=sum(len(s)==4 for s in seen))
    for r in rows:
        require(set(r["bought"]) <= set(r["buyable"]) <= set(r["affordable"]) <= set(r["shop"])
                and set(r["soldLastVisible"]) <= set(r["sold"]) <= set(r["owned"])
                and set(r["board"]) <= set(r["owned"]), "Impossible supply chain")
    return dict(games=len(rows), stages=result, maxTogether=dict(Counter(r["maxTogether"] for r in rows)))


def scan(folder, lookup, names, np):
    boards = summarize(folder)
    final = {r["seed"]: r["core"] for r in boards["rows"]}
    meta = read(folder / "tok.json")
    n, k, t = (meta[z] for z in ("N", "K", "T"))
    def data(file, dtype, shape):
        a = np.memmap(folder / file, dtype=dtype, mode="r")
        require(a.size == np.prod(shape), "Unexpected shape "+file)
        return a.reshape(shape)
    tk = data("ti.i16", "<i2", (t, 12))
    tf = data("tf.f16", "<f2", (t, 32))
    rounds = data("round.i16", "<i2", (n,))
    tn = data("tn.u8", "u1", (n,))
    counts = data("kc.i32", "<i4", (n,))
    picked = data("a.i16", "<i2", (n,))
    kind = data("ct.u8", "u1", (k,))
    ident = data("cA.u16", "<u2", (k,))
    require(tn.sum()==t and counts.sum()==k and (tn>0).all() and (picked>=0).all()
            and (picked<counts).all(), "Invalid offsets or choice")
    tok = tn.cumsum(dtype=np.int64)-tn
    cand = counts.cumsum(dtype=np.int64)-counts
    action = cand+picked
    mask = np.zeros(65536, dtype=np.uint8)
    for code, name in lookup.items():
        mask[code] = 1 << names.index(name)
    units, options = mask[tk[:, 1]], mask[ident]
    owned = (tk[:, 0]==1) & (units!=0)
    shop = (tk[:, 0]==2) & (units!=0) & (tf[:, 0]==1) & (tf[:, 5]==0)
    def collect(valid):
        return np.bitwise_or.reduceat(np.where(valid, units, 0), tok)
    visible = collect(owned)
    # Count duplicate normal/golden names in every own location, including overflow.
    seen_once = np.zeros(n, dtype=np.uint8)
    for i in range(len(names)):
        bit = 1 << i
        copies = np.add.reduceat((owned & (units==bit)).astype(np.int32), tok)
        seen_once[copies == 1] |= bit
    buyable = np.bitwise_or.reduceat(np.where(kind==1, options, 0), cand)
    bought = np.where(kind[action]==1, options[action], 0)
    sold = np.where(kind[action]==2, options[action], 0)
    stages = dict(shop=collect(shop), affordable=collect(shop & (tf[:, 3]==1)), buyable=buyable,
                  bought=bought, owned=visible, board=collect(owned & (tk[:, 11]==1)), sold=sold,
                  soldLastVisible=sold & seen_once)
    rows = []
    for game in read(folder / "games.json")["games"]:
        if game["band"] != "band_bonus":
            continue
        start = game["start"]
        ids = np.arange(start, start+game["n"])
        ids = ids[(rounds[ids]>=1) & (rounds[ids]<=14)]
        require(len(ids) and not ((buyable[ids] & ~stages["affordable"][ids]).any()
                or (sold[ids] & ~visible[ids]).any()), "Inconsistent core token and candidate")
        row = {}
        for tag, arr in stages.items():
            union = int(np.bitwise_or.reduce(arr[ids]))
            row[tag] = [name for i, name in enumerate(names) if union & (1 << i)]
        seed = game["seed"]
        row.update(seed=seed, boardR14=final[seed] or [], observed=final[seed] is not None,
                   maxTogether=max(int(x).bit_count() for x in stages["board"][ids]))
        rows.append(row)
    require(sorted(r["seed"] for r in rows)==boards["seeds"], "Mismatched openings")
    return rows


def run(root, output, first, pin):
    import numpy as np
    require(not output.exists(), "Choose a new output")
    plan = verify_plan(root, first, pin)
    style = styles()["court"]
    names = style["core"]
    lookup = core_ids(dict(court=style))
    rows = {tag: [] for tag in trial.ARMS}
    for b in plan["blocks"]:
        for tag in trial.ARMS:
            folder = root / b["id"] / tag
            batch = scan(folder, lookup, names, np)
            require(sorted(r["seed"] for r in batch)==list(range(b["start"], b["start"]+b["games"])),
                    "Unexpected seed")
            rows[tag].extend(batch)
    totals = {tag: aggregate(data, names) for tag, data in rows.items()}
    save(output, dict(plan=pin, totals=totals, rows=rows, offline=True, deviceInputs=0,
                      deployed=False, verifiedLive=False))
    print(totals)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first", type=int, required=True)
    parser.add_argument("--pin", required=True)
    args = parser.parse_args()
    run(args.root.resolve(), args.output.resolve(), args.first, args.pin)
