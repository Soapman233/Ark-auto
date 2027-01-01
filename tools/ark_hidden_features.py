"""Decision-time inputs for the first seat's R15 Layout in v3_1_1 co-op.

Only the pre-preparation request supplies the public wave. Use the current
decision tensors for the actual roster and starting placement after swaps.
ly.f16 gives candidate deltas from placement zero, not final board positions.
No selected actions, boards.jsonl answers, simulator RNG or outcomes are used.
"""
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_final_board import BAND, CHESS, MODE, VOCAB

LAYOUT, SWAP = 14, 15
STAGES = tuple(f"act3autochess_m{k:02}" for k in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12))
HIDDEN = ("boss_8", "boss_9", "boss_10", "boss_14", "boss_15", "boss_16")
WAVES = "SPECIAL FLY TIMES ELEMENT DOT INVISIBLE REFLECTION CRITIC REBORN".split()
TILES = "mire smog deepsea infection speedup duelGrass other airflow".split()
BONDS = ("yanShip sargonShip victoriaShip kjeragShip egirShip siracusaShip kazimierzShip "
         "ursusShip iberiaShip lethaniaShip preciShip swiftShip skillfulShip steadShip "
         "deputShip visiShip miraShip investShip raidShip indomShip maniShip emptyShip "
         "soloShip suntShip docShip arcaneShip").split()
JOBS = "CASTER SNIPER SPECIAL WARRIOR TANK PIONEER SUPPORT MEDIC OTHER".split()


def _check(test, message):
    if not test:
        raise ValueError(message)


@lru_cache(maxsize=1)
def _cards():
    records = json.loads(CHESS.read_bytes())
    return {i: records[key] for i, key in enumerate(json.loads(VOCAB.read_bytes())["chess"], 1)}


def _rows(folder, name, fmt, start, count):
    record = struct.Struct("<" + fmt)
    with (folder / name).open("rb") as f:
        f.seek(record.size * start)
        raw = f.read(record.size * count)
    _check(len(raw) == record.size * count, "Truncated " + name)
    return list(record.iter_unpack(raw))


def _locate(folder):
    # sh_env writes complete seats in order. The first round reset begins the next seat.
    # The ly stream includes every earlier Swap candidate as well as Layout.
    t = k = ly = step = 0
    previous = -1
    with (folder / "round.i16").open("rb") as rounds, (folder / "tn.u8").open("rb") as sizes, \
            (folder / "kc.i32").open("rb") as counts, (folder / "ct.u8").open("rb") as types:
        while raw := rounds.read(2):
            _check(len(raw) == 2, "Broken round stream")
            rnd, = struct.unpack("<h", raw)
            _check(0 <= rnd <= 15, "Unexpected round")
            if rnd < previous:
                return None
            sz, count = sizes.read(1), counts.read(4)
            _check(len(count) == 4 and sz and sz[0], "Missing decision sizes")
            n, = struct.unpack("<i", count)
            _check(1 <= n <= 65535, "Invalid action count")
            ct = types.read(n)
            _check(len(ct) == n, "Truncated candidates")
            if LAYOUT in ct:
                _check(ct.count(LAYOUT) == n and 2 <= n <= 5, "Ambiguous Layout set")
                if rnd == 15:
                    return step, t, sz[0], k, n, ly
            ly += ct.count(LAYOUT) + ct.count(SWAP)
            t += sz[0]
            k += n
            step += 1
            previous = rnd
    _check(step > 0, "Empty round stream")
    return None


def _wave(folder, seed, stage, boss):
    # Decode q only. Native SH_PREP_DUMP places the answer after the request.
    decoder = json.JSONDecoder()
    with (folder / "boards.jsonl").open("rb") as stream:
        for line in stream:
            match = re.match(rb'\s*\{\s*"q"\s*:\s*', line)
            _check(match, "Missing prep request")
            q, _ = decoder.raw_decode(line[match.end():].decode("utf8"))
            st = q["st"]
            if st["round"] != 15 or st["band"] != BAND:
                continue
            _check(st["seed"] == seed and st["stage"] == stage and st["hiddenBossId"] == boss
                   and st["hidden"] is True and st["boss"] is True and type(st["pair"]) is bool,
                   "Inconsistent R15 request")
            picks = st["picks"]
            _check(len(picks) > 15 and isinstance(picks[15], dict), "Missing R15 wave")
            pick = picks[15]
            _check(pick["round"] == 15 and pick["type"] in WAVES and type(pick["fly"]) is bool
                   and isinstance(pick["key"], str) and pick["key"], "Invalid R15 wave")
            return dict(type=pick["type"], key=pick["key"], normal=pick.get("normal"),
                        elite=pick.get("elite"), fly=pick["fly"], pair=st["pair"])
    raise ValueError("No matching R15 wave")


def _state(ti, tf, team, stage, boss, wave):
    g = tf[0]
    out = dict(lp=round(g[2]*40), funds=round(g[1]*20), deployCap=round(g[10]*10),
               airWave=wave["fly"], paired=wave["pair"],
               matesAlive=sum(m[53] for m in team), matesDeployed=sum(round(m[55]*10) for m in team),
               matesActiveLayers=sum(sum(m[k]*100 for k in range(0, 52, 2) if m[k+1]) for m in team))
    for group, values, current in (("stage", STAGES, stage), ("hidden", HIDDEN, boss),
                                   ("wave", WAVES, wave["type"])):
        out.update({f"{group}.{v}": v == current for v in values})
    out.update({prefix + name: 0 for name in TILES for prefix in ("tiles.", "on.")})
    for packed in ti[0][7:12]:
        if packed:
            kind, count = divmod(packed - 1, 15)
            _check(0 <= kind < len(TILES) and not out["tiles."+TILES[kind]], "Invalid terrain code")
            out["tiles."+TILES[kind]] = count + 1
    out.update({"job."+job: 0 for job in JOBS})
    out.update({"facing."+face: 0 for face in ("none", "up", "right", "down", "left")})
    cards = _cards()
    board, cells, bonds = [], set(), set()
    for row, f in zip(ti, tf):
        if row[0] == 3:
            i = row[1]
            _check(1 <= i <= len(BONDS) and i not in bonds and f[1] in (0, 1), "Bad bond token")
            bonds.add(i)
            out["active."+BONDS[i-1]] = f[1]
            out["layers."+BONDS[i-1]] = round(f[3]*100)
        elif row[0] == 1 and row[11] == 1:
            code, cell, facing = row[1], row[5], row[6]
            _check(code in cards and 1 <= cell <= 36 and cell not in cells and 0 <= facing <= 4
                   and f[0] in (0, 1) and all(v in (0, 1) for v in f[23:31]), "Bad board token")
            cells.add(cell)
            r, c = divmod(cell - 1, 9)
            card = cards[code]
            profession = card["profession"] or "OTHER"
            _check(profession in JOBS, "Unknown profession")
            out["job."+profession] += 1
            out["facing."+("none", "up", "right", "down", "left")[facing]] += 1
            for key, flag in zip(TILES, f[23:31]):
                out["on."+key] += flag
            board.append(dict(code=code, name=card["name"], elite=bool(f[0]), tier=round(f[1]*6),
                              items=[x for x in row[2:5] if x], row=r+9, col=c+2, facing=facing,
                              airflowAttack=f[31]))
    _check(board and len(bonds) == len(BONDS) and abs(g[16]*out["deployCap"] - len(board)) < .02,
           "Incomplete board or bonds")
    out.update(deployed=len(board), elites=sum(u["elite"] for u in board),
               itemCount=sum(len(u["items"]) for u in board), tierSum=sum(u["tier"] for u in board),
               uniqueOperators=len({cards[u["code"]]["baseId"] for u in board}),
               melee=sum(cards[u["code"]]["position"] == "MELEE" for u in board),
               antiAir=sum(cards[u["code"]]["canHitFly"] is True for u in board),
               occupiedRows=len({u["row"] for u in board}), occupiedCols=len({u["col"] for u in board}),
               airflowAttack=sum(u["airflowAttack"] for u in board))
    return {k: float(v) for k, v in out.items()}, board


def _option(j, logit, x, count):
    # Boss rounds have no trial battles. Both aggregates include the preparation
    # contributions. Never fit trial LP, leaks or simulated battle duration here.
    _check(x[143] == (j == 0) and x[142].is_integer() and 0 <= x[142] <= count
           and x[:26] == x[26:52] and not any(x[52:78]) and not any(x[130:138])
           and x[138] == x[139] and not any(x[140:142]) and (j or not any(x[:143])),
           "Unexpected boss Layout features")
    delta = [x[i] + x[i+78] + x[i+104] for i in range(26)]
    tolerance = .002 + .001 * sum(abs(a) for a in x[:26] + x[78:130])
    _check(abs(sum(delta) - x[138]) <= tolerance, "Layout total mismatch")
    features = dict(moved=x[142], placementZero=x[143], layerDelta=x[138],
                    gains=sum(max(v, 0.) for v in delta), losses=sum(max(-v, 0.) for v in delta))
    for i, name in enumerate(BONDS):
        features["predicted."+name] = x[i]
        features["prep."+name] = x[78+i]
        features["nextPrep."+name] = x[104+i]
    return dict(index=j, logit=logit, moved=int(x[142]), features=features)


def extract(folder):
    """One greedy simulation, first seat band_bonus. None means no R15 choice."""
    folder = Path(folder)
    plan = json.loads((folder / "plan.json").read_bytes())
    args, settings = plan["args"], plan["settings"]
    bands = settings["ECON_COOP_BANDS"].split(",")
    _check(args[2:4] == ["policy", "1"] and args[6] == "1" and len(set(bands)) == len(bands) == 4
           and bands[0] == BAND and settings["ECON_MODE"] == MODE and settings["ECON_VERSION"] == "act3autochess@V3_1_1"
           and settings["ECON_LAYOUT_CHOICE"] == "5:0" and settings["ECON_LAYOUT_BOSS"] == "1"
           and settings["SH_MAP_FEAT"] == settings["ECON_LAYER_FULL"] == "1", "Unexpected hidden Layout run")
    seed = int(args[4])
    pos = _locate(folder)
    if pos is None:
        return None
    step, t, size, k, n, ly = pos
    ti = _rows(folder, "ti.i16", "12h", t, size)
    tf = _rows(folder, "tf.f16", "32e", t, size)
    team = _rows(folder, "tmf.f16", "64e", 3*step, 3)
    layout = _rows(folder, "ly.f16", "144e", ly, n)
    logits = [x for x, in _rows(folder, "lg.f32", "f", k, n)]
    _check(all(pair == (-1, -1) for pair in _rows(folder, "cp.i16", "2h", k, n))
           and all(math.isfinite(x) for row in tf + team + layout + [logits] for x in row), "Bad Layout input")
    header = ti[0]
    _check(header[0] == 0 and header[3:5] == (15, 1) and 1 <= header[5] <= len(HIDDEN)
           and 1 <= header[6] <= len(STAGES), "Not a hidden R15 decision")
    stage, boss = STAGES[header[6]-1], HIDDEN[header[5]-1]
    wave = _wave(folder, seed, stage, boss)
    common, board = _state(ti, tf, team, stage, boss, wave)
    options = [_option(j, logits[j], x, len(board)) for j, x in enumerate(layout)]
    return dict(seed=seed, step=step, round=15, expected=max(range(n), key=logits.__getitem__),
                n=n, stage=stage, hiddenBoss=boss, wave=wave, board=board, common=common, options=options)


def vector(row, index):
    """Combine numeric observations for one legal option. Reference logit is greedy."""
    options = row["options"]
    _check(type(index) is int and 0 <= index < len(options) == row["n"]
           and options[index]["index"] == index, "Unknown Layout index")
    best = options[row["expected"]]
    choice = options[index]
    return {**row["common"], **choice["features"], "logitDelta": choice["logit"] - best["logit"]}
