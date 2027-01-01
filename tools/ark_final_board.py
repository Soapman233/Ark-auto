"""Audit v3_1_1 joint simulation court cores at the end of preparation.

The dump pairs q.st (before prep_finish) with a.board (after layout). Neither
the request's bonds nor the game's terminal bonds describe that final R14 board.
"""
import argparse
import json
from pathlib import Path
import struct


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime/alpha040"
VOCAB = RUNTIME / "training/econ/versions/v3_1_1/full/vocab.json"
CHESS = RUNTIME / "third_party/Stronghold-Protocol/data/versions/act3autochess-v3_1_1/chess.json"
BAND = "band_bonus"
MODE = "mode_multi_abyss"
TARGET = 14


def _read(path):
    return json.loads(path.read_bytes())


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _vocabulary():
    style = next(s for s in _read(ROOT / "client/data/styles.json") if s["id"] == "court")
    names = set(style["core"])
    _check(style["commander"] == BAND and style["main"] == "skillfulShip" and len(names) == 4,
           "Incompatible court definition")
    vocab = _read(VOCAB)["chess"]
    chess = _read(CHESS)
    _check(len(set(vocab)) == len(vocab), "Duplicate vocabulary entry")
    ids = {k: chess[k]["name"] for k in vocab
           if not chess[k]["isDiy"] and chess[k]["name"] in names}
    for name in names:
        pair = [chess[k] for k in ids if ids[k] == name]
        _check(len(pair) == 2 and len({p["baseId"] for p in pair}) == 1
               and {p["isGolden"] for p in pair} == {False, True}, f"Ambiguous core {name}")
    return vocab, ids


def _index(plan, games):
    settings = plan["settings"]
    bands = settings["ECON_COOP_BANDS"].split(",")
    count, first = map(int, plan["args"][3:5])
    _check(settings["ECON_VERSION"] == "act3autochess@V3_1_1" and settings["ECON_MODE"] == MODE
           and len(bands) == len(set(bands)) == 4 and BAND in bands, "Unexpected version or party")
    _check(count > 0 and len(games) == 4 * count and 0 <= first <= 2**32 - count,
           "Incomplete seed range")
    by_key, pairs = {}, {}
    for g in games:
        seed, band, real = g["seed"], g["band"], g["real"]
        coop = real["coop"]
        seat = coop["seat"]
        _check(type(seed) is int and first <= seed < first + count and not g["err"]
               and coop["mode"] == MODE and coop["seats"] == 4 and type(seat) is int
               and 0 <= seat < 4 and bands[seat] == band and (seed, band) not in by_key,
               f"Invalid or duplicate seat {seed}/{band}")
        draft = coop["draft"]
        _check(len(draft) == 4 and all(type(row[0]) is int for row in draft)
               and dict(draft) == dict(enumerate(bands)), f"Wrong draft {seed}/{band}")
        _check(pairs.setdefault(seed, coop["pairs"]) == coop["pairs"], f"Wrong team {seed}")
        lp = real["lp"]
        _check(1 <= len(lp) <= 15 and all(len(row) >= 5 and type(row[0]) is int and row[0] == i
                                          for i, row in enumerate(lp, 1)),
               f"Invalid rounds {seed}/{band}")
        by_key[seed, band] = g
    # The team's R14 result can exist after this seat was eliminated.
    for seed, rounds in pairs.items():
        _check([r for r, _ in rounds] in ([], [14], [14, 15]), f"Invalid boss rounds {seed}")
        for r in (14, 15):
            listed = [i for group in dict(rounds).get(r, []) for i in group]
            present = [i for i, band in enumerate(bands) if len(by_key[seed, band]["real"]["lp"]) >= r]
            _check(all(type(i) is int for i in listed) and sorted(listed) == present,
                   f"Boss seat mismatch {seed}/{r}")
    return by_key


def _last_observations(folder, raw, vocab, cores):
    """Optional R14 pre-decision tokens. Never use an earlier round as fallback."""
    files = [folder / f for f in ("tok.json", "tn.u8", "round.i16", "ti.i16")]
    if not any(p.exists() for p in files):
        return None
    _check(all(p.is_file() for p in files), "Incomplete token dump")
    meta, lens = _read(files[0]), files[1].read_bytes()
    rounds = [r for r, in struct.iter_unpack("<h", files[2].read_bytes())]
    _check(meta["TI"] == 12 and meta["N"] == raw["N"] == len(lens) == len(rounds)
           and all(lens) and sum(lens) == meta["T"] and files[3].stat().st_size == meta["T"] * 24,
           "Invalid token dimensions")
    offset = cursor = 0
    last = {}
    with files[3].open("rb") as stream:
        for g in raw["games"]:
            end = cursor + g["n"]
            _check(g["start"] == cursor < end <= len(lens), "Invalid game offset")
            seen = 0
            for i in range(cursor, end):
                r = rounds[i]
                _check(seen <= r <= seen + 1, "Re-entered or skipped token round")
                if r == TARGET and g["band"] == BAND and (i + 1 == end or rounds[i+1] != r):
                    stream.seek(offset * 24)
                    board = set()
                    for unit in struct.iter_unpack("<12h", stream.read(lens[i] * 24)):
                        if unit[0] == 1 and unit[11] == 1:
                            _check(1 <= unit[1] <= len(vocab), "Invalid board token")
                            key = vocab[unit[1]-1]
                            if key in cores:
                                board.add(cores[key])
                    last[g["seed"]] = sorted(board)
                seen = r
                offset += lens[i]
            _check(seen == len(g["real"]["lp"]), "Token and seat rounds differ")
            cursor = end
    _check(cursor == len(lens), "Unclaimed observations")
    return last


def _frame(state, answer, real, known, cores, *, acquired_at_cleanup=None):
    """Check the dump against seat-specific preparation records before counting."""
    r = state["round"]
    lp = real["lp"][r-1]
    _check(state["boss"] is (r >= 14) and state["hidden"] is (r == 15)
           and ("command" not in state or state["command"]["bandId"] == state["band"])
           and state["lp"] == lp[1] and state["shop"]["level"] == lp[2], "Wrong preparation")
    # The engine adds battle results to real.lc after writing the dump.
    for key in ("lc", "sw"):
        saved = [x for x in real.get(key, []) if x["r"] == r]
        dumped = answer[key] if key == "sw" else ([] if answer[key] is None else [answer[key]])
        _check(len(saved) == len(dumped) and all(x.get("r") == r for x in dumped)
               and all(all(y.get(k) == v for k, v in x.items() if k not in ("uids", "sig"))
                       for x, y in zip(dumped, saved)), f"Unrelated {key} record")
    before, after, owned = set(), set(), {}
    initial = [p for _, p in state["board"]]
    _check(len(initial) == len({slot for slot, _ in state["board"]}), "Repeated source slot")
    for p in initial + state["hand"] + state["temp"]:
        if p and p["k"] == "chess":
            uid, ident = p["u"], p["id"]
            _check(type(uid) is int and uid > 0 and uid not in owned and ident in known,
                   "Invalid inventory")
            owned[uid] = ident
    # A separate inventory receipt can attest a new UID created during
    # overflow resolution. Ordinary board-only callers still require ownership
    # before layout. Never replace an existing UID, even with a known name.
    if acquired_at_cleanup is not None:
        for uid, ident in acquired_at_cleanup.items():
            _check(type(uid) is int and uid > 0 and uid not in owned and ident in known,
                   "Invalid cleanup acquisition")
            owned[uid] = ident
    for p in initial:
        if p["k"] == "chess" and p["id"] in cores:
            before.add(cores[p["id"]])
    slots, uids = set(), set()
    deployed = 0
    for uid, slot, _, kind, ident, _ in answer["board"]:
        _check(type(uid) is int and uid > 0 and uid not in uids
               and isinstance(slot, str) and slot and slot not in slots
               and kind in ("chess", "token", "item"), "Invalid or repeated board entry")
        slots.add(slot)
        uids.add(uid)
        if kind == "chess":
            _check(owned.get(uid) == ident and ident in known, "Unowned final chess")
            deployed += 1
            if ident in cores:
                after.add(cores[ident])
    _check(deployed == lp[3], "Final deployment count mismatch")
    return sorted(before), sorted(after)


def _delta(before, after):
    if before is None or after is None:
        return None, None, None
    return before != after, sorted(set(after) - set(before)), sorted(set(before) - set(after))


def summarize(folder):
    """Return one court row per seed. Missing R14 has null names, counts and deltas.

    changed/added/removed compare q.st.board to a.board. lastChanged and the
    other last* fields compare the final R14 pre-decision tokens to a.board.
    """
    folder = Path(folder)
    raw = _read(folder / "games.json")
    games = _index(_read(folder / "plan.json"), raw["games"])
    vocab, cores = _vocabulary()
    known = set(vocab)
    last = _last_observations(folder, raw, vocab, cores)
    seen = dict.fromkeys(games, 0)
    targets = {}
    with (folder / "boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, 1):
            rec = json.loads(line)
            state = rec["q"]["st"]
            seed, band, r = state["seed"], state["band"], state["round"]
            key = seed, band
            _check(type(seed) is int and key in games and type(r) is int and r == seen[key] + 1
                   and r <= len(games[key]["real"]["lp"]), f"Unmatched or repeated frame {line_no}")
            before, after = _frame(state, rec["a"], games[key]["real"], known, cores)
            seen[key] = r
            if band == BAND and r == TARGET:
                targets[seed] = before, after
    _check(all(seen[k] == len(g["real"]["lp"]) for k, g in games.items()), "Missing frames")
    _check(last is None or last.keys() == targets.keys(), "Unpaired R14 observations")
    seeds = sorted(seed for seed, band in games if band == BAND)
    rows = []
    for seed in seeds:
        before, after = targets.get(seed, (None, None))
        prev = last.get(seed) if last is not None else None
        changed, added, removed = _delta(before, after)
        diff, plus, minus = _delta(prev, after)
        rows.append(dict(seed=seed, seat=games[seed, BAND]["real"]["coop"]["seat"], round=TARGET,
                         beforeCore=before, core=after, coreCount=len(after) if after is not None else None,
                         changed=changed, added=added, removed=removed, lastCore=prev,
                         lastChanged=diff, lastAdded=plus, lastRemoved=minus,
                         skillfulActive=None, joint=None))
    return dict(seeds=seeds, seats=len(games), frames=sum(seen.values()), observed=len(targets),
                missing=[s for s in seeds if s not in targets],
                coreCount=sum(len(x[1]) for x in targets.values()),
                changed=sum(row["changed"] is True for row in rows),
                lastChanged=None if last is None else sum(row["lastChanged"] is True for row in rows),
                rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(summarize(parser.parse_args().folder), ensure_ascii=False, indent=2))
