"""Observable roster for seat zero's first R13 Stay/Swap decision.

baseId is the engine's base chess ID, shared by ordinary and elite copies.
profession is the operator's profession, including the selected DIY form.
fieldCopies counts that base on the board *before* swapping, including the
outgoing card itself. otherCopies counts the same base in all three zones
minus this piece. Both count pieces, not pool copies consumed to promote.
ptr is a step-local UNIT token index, never an instance UID or hand slot.

removesLastCore means the last fielded copy of that specific court core
would leave and the replacement is a different base. coreDelta counts the
change in distinct fielded court core bases. benchesElite/benchesEquipped
describe the outgoing card even if its replacement is equally strong. This
is a move to hand, not a sale. Stay has no cards and zero/false risk fields.
"""
from collections import Counter
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_final_board import BAND, CHESS, MODE, RUNTIME, VOCAB, _vocabulary
from ark_hidden_features import _check, _rows
import ark_swap_value


@lru_cache(maxsize=1)
def _catalog():
    vocab, cores = _vocabulary()
    raw = json.loads(CHESS.read_bytes())
    items = json.loads(VOCAB.read_bytes())["items"]
    return {i: raw[k] for i, k in enumerate(vocab, 1)}, set(cores), len(items)


def _diy(folder, seed, cfg, needed):
    """A DIY slot code alone has no profession. Bind the public pre-swap draft."""
    pool = Path(cfg.get("ECON_DIY_POOL", "")).name.lower()
    _check(pool in ("", "diy_pool.json", "all"), "Unsupported custom DIY pool")
    table = "diy_v3_1_1_all.json" if pool == "all" else "diy_v3_1_1.json"
    data = json.loads((RUNTIME / "engine" / table).read_bytes())
    _check(data["version"] == cfg["ECON_VERSION"], "Wrong DIY data")
    decoder = json.JSONDecoder()
    with (folder / "boards.jsonl").open("rb") as stream:
        for line in stream:
            start = re.match(rb'\s*\{\s*"q"\s*:\s*', line)
            _check(start, "Missing pre-swap request")
            request, _ = decoder.raw_decode(line[start.end():].decode("utf8"))
            st = request["st"]
            if st["band"] != BAND or st["round"] != 13:
                continue
            _check(st["seed"] == seed, "Different DIY seat")
            result = {}
            for tier, char, skill, module, base in st.get("diy", []):
                if base not in needed:
                    continue
                group = data["tiers"][str(tier)]
                matches = [c for c in group["cands"]
                           if (c["charId"], c["skillIndex"], c["uniEquipId"]) == (char, skill, module)]
                _check(len(matches) == 1 and base in group["slots"] and base not in result, "Ambiguous DIY pick")
                result[base] = [f["rec"] for f in matches[0]["forms"]]
            _check(set(result) == needed, "Missing DIY operator identity")
            return result
    raise ValueError("Missing R13 DIY roster")


def _cards(folder, seed, cfg, ti, tf):
    catalog, cores, item_max = _catalog()
    units = {p: t for p, t in enumerate(ti) if t[0] == 1}
    _check(units and all(t[1] in catalog and t[11] in (1, 2, 3) for t in units.values()),
           "Invalid UNIT observations")
    diy = {catalog[t[1]]["baseId"] for t in units.values() if catalog[t[1]]["isDiy"]}
    forms = _diy(folder, seed, cfg, diy) if diy else {}
    counts, field, normal = Counter(), Counter(), Counter()
    for t in units.values():
        record = catalog[t[1]]
        base = record["baseId"]
        counts[base] += 1
        field[base] += t[11] == 1
        normal[base] += not record["isGolden"]
    result = {}
    for p, t in units.items():
        code, zone, f = t[1], t[11], tf[p]
        raw = catalog[code]
        base, elite = raw["baseId"], raw["isGolden"]
        card = forms[base][int(elite)] if raw["isDiy"] else raw
        items = [x for x in t[2:5] if x]
        _check(card["isGolden"] == elite == f[0] and card["tier"] == raw["tier"]
               and abs(f[1]*6 - card["tier"]) < .01 and card["profession"] and card["name"]
               and f[2]*2 == normal[base] and f[3] == (counts[base] > normal[base])
               and f[13]*2 == field[base] and f[5]*2 == len(items)
               and all(1 <= v <= item_max for v in items) and list(t[2:5]) == items + [0]*(3-len(items)),
               "Conflicting UNIT identity, copies or equipment")
        result[p] = dict(ptr=p, zone=zone, code=code, id=raw["chessId"], baseId=base,
                         name=card["name"], profession=card["profession"], elite=elite,
                         tier=card["tier"], items=items, itemCount=len(items),
                         core=raw["chessId"] in cores, fieldCopies=field[base],
                         otherCopies=counts[base]-1, diy=raw["isDiy"])
    return result


def _risks(enter=None, leave=None):
    same = bool(enter and enter["baseId"] == leave["baseId"])
    loss = bool(leave and leave["core"] and leave["fieldCopies"] == 1 and not same)
    gain = bool(enter and enter["core"] and enter["fieldCopies"] == 0)
    return dict(removesLastCore=loss, benchesElite=bool(leave and leave["elite"]),
                benchesEquipped=bool(leave and leave["itemCount"]), sameBase=same,
                coreDelta=int(gain)-int(loss))


def extract(folder, state=None):
    """Return per-index observations, or None when no first R13 Swap exists.

    Optional state is a consistency check against ark_swap_value.extract.
    This function never looks up the applied action, final board or game log.
    """
    folder = Path(folder)
    plan = json.loads((folder/"plan.json").read_bytes())
    cfg, args = plan["settings"], plan["args"]
    bands = cfg["ECON_COOP_BANDS"].split(",")
    _check(args[2:4] == ["policy", "1"] and args[6] == "1" and bands[0] == BAND
           and len(set(bands)) == len(bands) == 4 and cfg["ECON_MODE"] == MODE
           and cfg["ECON_VERSION"] == "act3autochess@V3_1_1" and cfg["ECON_SWAP"] == "8:8:3",
           "Incompatible R13 roster run")
    seed = int(args[4])
    native = ark_swap_value.extract(folder)
    if state is not None:
        _check(native is not None and all(state[k] == native[k] for k in ("step", "count", "expected"))
               and tuple(state["scores"]) == native["scores"]
               and [tuple(r) for r in state["rows"]] == native["rows"], "Different R13 choice")
    if native is None:
        return None
    step, n = native["step"], native["count"]
    sizes = [v for v, in _rows(folder, "tn.u8", "B", 0, step+1)]
    _check(all(sizes), "Missing observations")
    t = sum(sizes[:-1])
    k = sum(v for v, in _rows(folder, "kc.i32", "i", 0, step))
    ti = _rows(folder, "ti.i16", "12h", t, sizes[-1])
    tf = _rows(folder, "tf.f16", "32e", t, sizes[-1])
    cp = _rows(folder, "cp.i16", "2h", k, n)
    _check(ti[0][0] == 0 and ti[0][3:5] == (13, 1) and all(math.isfinite(x) for f in tf for x in f)
           and cp[0] == (-1, -1) and len(set(cp)) == n and not any(native["rows"][0][137:142]),
           "Invalid R13 Stay/Swap pointers or phase")
    cards = _cards(folder, seed, cfg, ti, tf)
    options = [dict(index=0, incoming=None, outgoing=None, risks=_risks())]
    for i, (h, b) in enumerate(cp[1:], 1):
        _check(h in cards and b in cards and cards[h]["zone"] == 2 and cards[b]["zone"] == 1,
               "Swap must point from hand to board")
        incoming, outgoing = cards[h], cards[b]
        _check((incoming["code"], incoming["items"]) != (outgoing["code"], outgoing["items"])
               and native["rows"][i][137:142] == (incoming["elite"], outgoing["elite"],
                    incoming["itemCount"], outgoing["itemCount"], incoming["tier"]-outgoing["tier"]),
               "Swap differs from original candidate")
        options.append(dict(index=i, incoming=incoming, outgoing=outgoing, risks=_risks(incoming, outgoing)))
    return dict(step=step, count=n, expected=native["expected"], options=options)
