"""Outcome-only audit of an R12 court Buy, Refresh or End in one four-seat archive.

The decision tensors expose unit codes and zones, never a stable instance UID.
The placement dump has UIDs, but only at the end of preparation. Never label
the actual bought copy as sold, upgraded or fielded from this evidence.
"""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_final_board import BAND, CHESS, _check, _frame, _index, _read, _vocabulary

END, BUY, SELL, REFRESH = 0, 1, 2, 3
ROUNDS = (12, 13, 14)
MERGE_SIZE = 3


@lru_cache(maxsize=1)
def _book():
    vocab, names = _vocabulary()
    data = _read(CHESS)
    codes = {key: i for i, key in enumerate(vocab, 1)}
    families = {}
    for key, name in names.items():
        row = data[key]
        _check(data[row["baseId"]]["upgradeNum"] == MERGE_SIZE, "Changed court merge rule")
        families[codes[key]] = (name, codes[row["baseId"]], codes[data[row["baseId"]]["goldenId"]])
    return codes, names, families


def _observations(folder, raw, game, step, code, vocabulary_size):
    """Read the first seat only. Verify lengths and every seat boundary before slicing."""
    meta = _read(folder / "tok.json")
    n, k, t = (meta[key] for key in ("N", "K", "T"))
    _check(raw["mode"] == "policy" and raw["N"] == n and raw["K"] == k
           and meta["TI"] == 12 and meta["TF"] == 32, "Wrong trajectory schema")

    def data(name, count, width, limit):
        path = folder / name
        _check(path.stat().st_size == width * count, "Wrong length for " + name)
        with path.open("rb") as stream:
            return stream.read(width * limit)

    tn = data("tn.u8", n, 1, n)
    kc = struct.unpack(f"<{n}i", data("kc.i32", n, 4, n))
    _check(sum(tn) == t and all(tn) and sum(kc) == k and all(0 < c <= 65535 for c in kc),
           "Bad trajectory offsets")
    cursor = offset = 0
    for seat, g in enumerate(raw["games"]):
        size = g["n"]
        _check(type(size) is int and size > 0 and g["real"]["coop"]["seat"] == seat
               and g["start"] == cursor and g["kstart"] == offset
               and g["k"] == sum(kc[cursor:cursor+size]), "Invalid seat offsets")
        cursor += size
        offset += g["k"]
    _check(cursor == n and offset == k and game["band"] == BAND and 0 <= step < game["n"],
           "Not a first-seat action")
    length, choices = game["n"], game["k"]
    size = sum(tn[:length])
    rounds = struct.unpack(f"<{length}h", data("round.i16", n, 2, length))
    actions = struct.unpack(f"<{length}h", data("a.i16", n, 2, length))
    kinds = data("ct.u8", k, 1, choices)
    ids = struct.unpack(f"<{choices}H", data("cA.u16", k, 2, choices))
    ptr = data("cp.i16", k, 4, choices)
    ti = data("ti.i16", t, 24, size)
    tf = data("tf.f16", t, 64, size)
    _check(rounds[step] == 12 and rounds[-1] == len(game["real"]["lp"])
           and all(a <= b <= a + 1 for a, b in zip((0,) + rounds, rounds)), "Invalid round sequence")

    offset = start = 0
    result = {r: [] for r in ROUNDS}
    for i, rnd in enumerate(rounds):
        j = offset + actions[i]
        _check(0 <= actions[i] < kc[i], "Unbound selected action")
        kind = kinds[j]
        if rnd in result and kind not in (14, 15):  # swap and layout choices follow End
            tok = list(struct.iter_unpack("<12h", ti[start*24:(start + tn[i])*24]))
            _check(tok[0][0] == 0 and tok[0][3] == rnd and tok[0][4] in (1, 2)
                   and 0 <= kind <= 9, "Unrecognized preparation step")
            cards = Counter((x[1], x[11]) for x in tok if x[0] == 1)
            _check(all(0 < c <= vocabulary_size and z in (1, 2, 3) for c, z in cards), "Unbound inventory")
            row = dict(step=i, kind=kind, code=ids[j], cards=cards)
            if i == step:
                _check(kind in (END, BUY, REFRESH) and tok[0][4] == 1, "Wrong treatment")
                buys = [b for b in range(offset, offset + kc[i]) if kinds[b] == BUY and ids[b] == code]
                _check(buys and (kind != BUY or j in buys), "No corresponding court Buy")
                seen = set()
                for b in buys:
                    p, other = struct.unpack_from("<hh", ptr, b * 4)
                    _check(0 < p < len(tok) and other == -1 and p not in seen and tok[p][:3] == (2, code, 0)
                           and 1 <= tok[p][5] <= 8 and sum(t[0] == 2 and t[5] == tok[p][5] for t in tok) == 1,
                           "Invalid purchase pointer")
                    seen.add(p)
                    f = struct.unpack_from("<32e", tf, (start + p)*64)
                    _check(f[0] == f[3] == f[14] == 1 and f[1] == f[5] == f[15] == 0
                           and f[10] in (0, 1), "Unverified shop offer")
                    if j == b:
                        row.update(slot=tok[p][5]-1, instant=bool(f[10]),
                                   shopCopies=f[7]*2, shopElite=f[8])
            if kind == SELL:
                p, other = struct.unpack_from("<hh", ptr, j*4)
                _check(0 < p < len(tok) and other == -1 and
                       ((tok[p][0] == 1 and tok[p][1] == ids[j]) or (tok[p][0] == 4 and not ids[j])),
                       "Unbound sale identity")
                row["zone"] = tok[p][11]
            result[rnd].append(row)
        start += tn[i]
        offset += kc[i]
    return result


def _finishes(folder, game, codes, names, family, observations):
    """q.st is the pre-layout inventory. Only a.board establishes a final position."""
    frames = {}
    with (folder / "boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line in stream:
            entry = json.loads(line)
            state = entry["q"]["st"]
            rnd = state["round"]
            if state["band"] != BAND or rnd not in ROUNDS:
                continue
            expected = len(game["real"]["lp"])
            _check(state["seed"] == game["seed"] and rnd <= expected and rnd not in frames,
                   "Wrong seed or repeated preparation")
            answer = entry["a"]
            _, court = _frame(state, answer, game["real"], codes, names)
            steps = observations[rnd]
            counts = Counter(x["kind"] for x in steps)
            # coop.rs prep_step increments these three counters only after apply_cand succeeds.
            us = entry["q"]["us"]
            _check(steps and steps[-1]["kind"] == END and counts[END] == 1
                   and all(type(us[key]) is int and us[key] == count for key, count in (
                       ("steps", len(steps)), ("buys", counts[BUY]), ("sells", counts[SELL]),
                       ("refreshes", counts[REFRESH]))), "Missing End or failed economic action")
            areas = ([p for _, p in state["board"]], state["hand"], state["temp"])
            cards = Counter((codes[p["id"]], zone) for zone, area in enumerate(areas, 1)
                            for p in area if p and p["k"] == "chess")
            _check(cards == steps[-1]["cards"], "End inventory does not match layout request")
            final = [codes[p[4]] for p in answer["board"] if p[3] == "chess"]
            frames[rnd] = dict(reached=True, fielded=any(c in family for c in final),
                               cores=len(court), sales=us["sells"], steps=us["steps"],
                               fieldedElite=family[1] in final,
                               ownedBeforeLayout=sum(n for (c, _), n in cards.items() if c in family))
    for rnd in ROUNDS:
        reached = rnd <= len(game["real"]["lp"])
        _check(reached == (rnd in frames) == bool(observations[rnd]), "Missing seat preparation")
        if not reached:
            frames[rnd] = dict(reached=False, fielded=None, fieldedElite=None, ownedBeforeLayout=None,
                               cores=None, sales=None, steps=None)
    return {str(r): frames[r] for r in ROUNDS}


def _counts(row, family):
    return tuple(sum(row["cards"][code, zone] for zone in (1, 2, 3)) for code in family)


def _outcomes(obs, step, code, family):
    selected, = [x for x in obs[12] if x["step"] == step]
    index = obs[12].index(selected)
    action = {BUY:"buy", REFRESH:"refresh", END:"end"}[selected["kind"]]
    before = _counts(selected, family)
    after = _counts(obs[12][index+1], family) if selected["kind"] != END else None
    acquired = merged = False
    if action == "buy":
        _check(selected["shopCopies"] == before[0] and selected["shopElite"] == int(before[1] > 0),
               "Shop and held copies disagree")
        # The shop's completes_chess_merge flag and the inventory delta must agree.
        if selected["instant"]:
            expected = (before[0] + 1 - MERGE_SIZE, before[1] + 1)
            merged = True if code == family[0] and after == expected else None
            acquired = merged
        else:
            expected = tuple(n + (c == code) for n, c in zip(before, family))
            acquired = True if after == expected and (code == family[1] or after[0] < MERGE_SIZE) else None
            merged = False if acquired else None
    sales = []
    for rnd, rows in obs.items():
        for row, nxt in zip(rows, rows[1:]):
            if row["step"] <= step or row["kind"] != SELL or row["code"] not in family:
                continue
            prev = _counts(row, family)
            expected = tuple(n - (c == row["code"]) for n, c in zip(prev, family))
            sales.append(dict(round=rnd, step=row["step"], code=row["code"], zone=row["zone"],
                              copies=sum(prev), lastCopy=sum(prev) == 1,
                              removed=True if _counts(nxt, family) == expected else None))
    return dict(action=action, slot=selected.get("slot"), acquired=acquired, merged=merged,
                before=list(before), after=list(after) if after is not None else None,
                saleCount=len(sales), firstSale=next(iter(sales), None),
                firstLastSale=next((x for x in sales if x["lastCopy"]), None))


def follow(folder: Path, step: int, code: int) -> dict:
    """Follow the same base/elite family through R14, not the purchased UID.

    'before' and 'after' count [normal, elite]. Acquisition and immediate
    merge refer only to the intervention step. Sales count later selected
    Sell actions with corroborated round counters, excluding automatic
    cleanup and tail sales. 'removed' means a matching inventory decrement.
    A round the seat did not reach is unknown. Incomplete or inconsistent
    evidence for a reached round is rejected, not treated as a negative.
    """
    folder = Path(folder)
    _check(type(step) is int and step >= 0 and type(code) is int and code > 0, "Invalid Buy key")
    codes, names, book = _book()
    _check(code in book, "Expected a court core")
    name, base, elite = book[code]
    raw = _read(folder / "games.json")
    _check(len(raw["games"]) == 4, "Expected one four-seat game")
    _index(_read(folder / "plan.json"), raw["games"])
    game = raw["games"][0]
    obs = _observations(folder, raw, game, step, code, len(codes))
    frames = _finishes(folder, game, codes, names, (base,elite), obs)
    flags = [x["fielded"] for x in frames.values()]
    return dict(seed=game["seed"], step=step, code=code, name=name, identity="sameBaseNotUid",
                rounds=frames, fieldedBy14=True if any(flags) else None if None in flags else False,
                **_outcomes(obs, step, code, (base,elite)))
