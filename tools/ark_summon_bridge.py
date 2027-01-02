"""Offline three-step repair for a full-hand summoner rotation.

Only the owner and its single deployed summon move. This is a proposed prefix
for a larger layout, never an input command or proof of a completed layout.
The caller checks terrain, owner range and stage rules for each frozen board.
"""
import re

if __package__:
    from .ark_own_board import features, _LAST, _OPERATOR
else:
    from ark_own_board import features, _LAST, _OPERATOR


_DIRS = ("UP", "DOWN", "LEFT", "RIGHT")


def _need(test):
    if not test:
        raise ValueError("Unsupported summon transition")


def _positive(n):
    return type(n) is int and n > 0


def _roster(state):
    """Project to immutable rows after checking every inventory UID once."""
    _need(type(state) is dict and type(state["stage"]) is str
          and re.fullmatch("act3autochess_m(0[1-69]|1[0-2])", state["stage"])
          and _positive(state["round"]) and state["round"] <= 13
          and state["boss"] is False and state["hidden"] is False
          and state["tempDue"] == [] and state["commandMarks"] == [])
    for key, size in (("hand", 10), ("temp", 5)):
        _need(type(state[key]) is list and len(state[key]) == size)
    _need(type(state["board"]) is list and 2 <= len(state["board"]) <= 13)
    seen = set()

    def check(piece, kind):
        _need(type(piece) is dict and piece["k"] == kind and type(piece["id"]) is str)
        uid = piece["u"]
        _need(_positive(uid) and uid not in seen and _positive(piece.get("n", 1))
              and piece.get("n", 1) == 1)
        seen.add(uid)
        items = piece.get("it", [])
        _need(type(items) is list and len(items) <= 2 and (not items or kind == "chess"))
        if kind == "token":
            _need(piece["n"] == 1 and _positive(piece["o"]))
            return
        _need(piece.get("o") is None)
        if kind == "item":
            _need(re.fullmatch("chess_item_[1-6]_[0-9]{2}_e_[ab]", piece["id"]))
            return
        match = _OPERATOR.fullmatch(piece["id"])
        _need(kind == "chess" and match and match[2].isdigit()
              and 1 <= int(match[2]) <= _LAST[int(match[1])])
        for item in items:
            check(item, "item")

    for card in state["hand"]:
        check(card, "chess")  # Any free slot or spare summon is a different case.
    for item in state["temp"]:
        if item is not None:
            check(item, "item")
    rows = []
    for key, piece in state["board"]:
        _need(piece["k"] in ("chess", "token"))
        check(piece, piece["k"])
        rows.append((piece["u"], key, piece["d"], piece["k"], piece["id"], piece.get("o")))
    _need(_positive(state["uidSeq"]) and max(seen) <= state["uidSeq"])
    features(rows)  # Validates grid, orientations and static owner/token compatibility.
    cards = {p[0] for p in rows if p[3] == "chess"}
    _need(_positive(state["cap"]) and len(cards) <= state["cap"])
    token, = (p for p in rows if p[3] == "token")
    _need(type(state["econLinks"]) is list)
    for pair in state["econLinks"]:
        _need(type(pair) is list and len(pair) == 2 and pair[0] != pair[1]
              and all(_positive(n) and n in cards for n in pair)
              and token[5] not in pair)
    return tuple(rows), token[0], token[5]


def _find(state, plan, clear_tiles, legal):
    start, summon, owner = _roster(state)
    _need(type(clear_tiles) in (set, frozenset) and 3 <= len(clear_tiles) <= 36)
    clear = set()
    for cell in clear_tiles:
        _need(type(cell) is tuple and len(cell) == 2 and all(_positive(v) for v in cell)
              and 9 <= cell[0] <= 12 and 2 <= cell[1] <= 10)
        clear.add(f"{cell[0]},{cell[1]}")
    _need(type(plan) in (list, tuple) and len(plan) == len(start))
    old = {p[0]: p[1:3] for p in start}
    goal = {}
    for uid, key, facing in plan:
        _need(_positive(uid) and uid in old and uid not in goal and type(key) is str and key in clear
              and type(facing) is str and facing in _DIRS)
        goal[uid] = key, facing
    occupied = {p[1] for p in start}
    destinations = {key for key, _ in goal.values()}
    _need(occupied <= clear and len(destinations) == len(start))
    origin, direction = old[owner]
    _need(goal[owner][0] == origin and direction != goal[owner][1]
          and goal[summon][0] not in occupied)

    def changed(board, updates):
        # Positions and facing are the only mutable fields of this projection.
        return tuple((uid, *updates.get(uid, (pos, d)), kind, cid, parent)
                     for uid, pos, d, kind, cid, parent in board)

    def valid(board):
        try:
            value = legal(board)
        except Exception as exc:
            # A failed oracle cannot establish that a direct order was illegal.
            raise ValueError("No legality result") from exc
        _need(type(value) is bool)
        return value

    _need(valid(start) and valid(changed(start, goal)))
    # Fail closed if a simpler order exists. Unknown is not an illegal move.
    _need(not valid(changed(start, {owner: goal[owner]}))
          and not valid(changed(start, {summon: goal[summon]})))
    r, c = map(int, origin.split(","))
    spare = sorted((abs(i-r)+abs(j-c), i, j) for i, j in clear_tiles
                   if f"{i},{j}" not in occupied | destinations)
    for facing in (direction, *(d for d in _DIRS if d != direction)):
        for _, i, j in spare:
            pos = f"{i},{j}"
            first = changed(start, {owner: (pos, facing)})
            if not valid(first):
                continue
            second = changed(first, {summon: goal[summon]})
            if valid(second) and valid(changed(second, {owner: goal[owner]})):
                return [[owner, pos, facing], [summon, *goal[summon]], [owner, *goal[owner]]]
    return []


def bridge(state, plan, *, clear_tiles, legal):
    """Propose three empty-tile moves or return [] without modifying either input.

    State uses prepjson fields on a normal board with ten occupied hand slots
    and one deployed summon. Its owner stays on the same tile, turns, and
    is not an endpoint of a protected link. The summon moves to an empty tile.
    The plan lists [uid, "row,col", direction] for all
    deployed units. clear_tiles is the caller's set of calibrated, unobstructed
    (row, col) points in both views. legal receives immutable six-field layout
    rows. It must return True for legal, False only for a proven violation,
    and None for missing evidence. A failed check discards the entire proposal.

    Equipment, hand slots, links and UIDs are fixed by construction. Check
    those invariants again in the execution model before using a candidate.
    """
    try:
        return _find(state, plan, clear_tiles, legal)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RuntimeError, OverflowError):
        return []
