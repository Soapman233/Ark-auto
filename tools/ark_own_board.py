"""Normalized, own-board-only descriptors for the v3_1_1 layout schema.

Each row is [uid, "row,col", direction, kind, id, owner]. Coordinates must
already be in engine space. UP increases the row. A board carries no evidence
of active bonds, items, skill effects, terrain legality or screen freshness.
"""
from itertools import combinations
import re
from typing import NamedTuple


NAMES_UNDIRECTED = (
    "operatorFill", "distinctShare", "tierMean", "tierSixShare", "eliteShare",
    "highEliteShare", "diyShare", "tokenShare", "summonerShare", "tokenOwnerDistance",
    "rowMean", "colMean", "rowGap", "colGap", "nearPairShare", "isolatedShare",
    "coreCoverage", "hasPepe", "courtNeighborhood",
)
NAMES = NAMES_UNDIRECTED + (
    "facingOperator", "rightShare", "downShare", "courtGeometry", "silverCourt",
)

_STEP = {"UP": (1,0), "DOWN": (-1,0), "RIGHT": (0,1), "LEFT": (0,-1)}
_CELL = re.compile(r"(9|1[0-2]),([2-9]|10)")
_OPERATOR = re.compile(r"chess_char_([1-6])_([0-9]{2}|diy[1-6])_([ab])")
_LAST = (0, 20, 24, 27, 27, 26, 20)
_PEPE, _SILVER, _MON, _AMIYA = "5_06", "5_08", "5_20", "5_26"
_COURT = frozenset((_PEPE, _SILVER, _MON, _AMIYA))

# Static v3_1_1 families. Both grades share a token list. Custom operators
# cannot establish token ownership from their slot ID alone.
_TOKENS = {
    "2_17": ("10037_mitm_trshrb",),
    "3_14": ("10028_vigil_wolf",),
    "3_19": ("10018_robrta_mach",),
    "3_21": ("10041_cathy_catsld",),
    "3_23": ("10022_kazema_shadow",),
    "4_01": ("10024_ebnhlz_rcube",),
    "4_05": ("10009_weedy_cannon",),
    "4_14": ("10032_jesca2_jckshd",),
    "4_15": ("10027_ironmn_pile1","10027_ironmn_pile2","10027_ironmn_pile3"),
    "4_17": ("10008_cqbw_box",),
    "4_20": ("10029_slent2_protrb",),
    "4_22": ("10003_cgbird_bird",),
    "5_07": ("10058_sbell2_icetgt",),
    "5_08": ("10057_svash2_eagle1","10057_svash2_eagle2","10057_svash2_eagle3"),
    "5_10": ("10039_ulpia_block",),
    "5_14": ("10040_siege2_vlion",),
    "5_15": ("10012_rosmon_shield",),
    "5_20": ("10050_monstr_prosts",),
    "5_21": ("10066_closur_ourbase",),
    "5_23": ("10026_bgsnow_subbow",),
    "6_03": ("10017_skadi2_dedant",),
    "6_05": ("10019_nearl2_sword",),
    "6_07": ("10054_phatm2_encdool","10055_phatm2_mndclv"),
    "6_15": ("10069_mcnist_mcgraf",),
    "6_17": ("10015_dusk_drgn",),
    "6_19": ("10030_mlyss_wtrman",),
}


class _Unit(NamedTuple):
    row: int
    col: int
    direction: str | None
    family: str
    tier: int
    elite: bool

    def facing(self, sign=1):
        dr, dc = _STEP[self.direction]
        return self.row + sign*dr, self.col + sign*dc


def _parse(board, directed):
    if not isinstance(board, (list,tuple)) or not 1<=len(board)<=36:
        raise ValueError("Expected a nonempty deployment grid")
    ids, cells, roster, tokens = set(), set(), {}, []
    for entry in board:
        if not isinstance(entry, (list,tuple)) or len(entry)!=6:
            raise ValueError("Expected six layout fields")
        uid, pos, direction, kind, key, owner = entry
        if type(uid) is not int or uid<=0 or uid in ids:
            raise ValueError("Invalid or duplicate UID")
        ids.add(uid)
        cell = _CELL.fullmatch(pos) if type(pos) is str else None
        if not cell or pos in cells:
            raise ValueError("Invalid or duplicate board cell")
        cells.add(pos)
        row, col = map(int,cell.groups())
        if direction is not None or directed:
            if type(direction) is not str or direction not in _STEP:
                raise ValueError("Missing or invalid direction")
        if type(key) is not str or type(kind) is not str:
            raise ValueError("Invalid piece")
        if kind=="token":
            if type(owner) is not int or owner<=0 or not key.startswith("token_"):
                raise ValueError("Unbound summon")
            tokens.append((row,col,key[6:],owner))
            continue
        match = _OPERATOR.fullmatch(key)
        if kind!="chess" or owner is not None or not match:
            raise ValueError("Invalid operator")
        tier, slot, grade = match.groups()
        tier = int(tier)
        if not (tier>=5 if slot.startswith("diy") else 1<=int(slot)<=_LAST[tier]):
            raise ValueError("Unknown v3_1_1 operator slot")
        roster[uid] = _Unit(row,col,direction if directed else None,f"{tier}_{slot}",tier,grade=="b")
    if not 1<=len(roster)<=12:
        raise ValueError("Unsupported operator count")
    # Resolve all references before dropping UIDs. Count distinct owners by
    # their occupied cells, so renaming identities never changes a feature.
    owners, distance = set(), 0
    for row,col,name,owner in tokens:
        p = roster.get(owner)
        if p is None or name not in _TOKENS.get(p.family,()):
            raise ValueError("Summon lacks a compatible deployed owner")
        owners.add((p.row,p.col))
        distance += abs(p.row-row) + abs(p.col-col)
    return list(roster.values()), len(tokens), len(owners), distance


def _near(a,b):
    return max(abs(a.row-b.row),abs(a.col-b.col))==1


def _court(units, directed):
    # Score a single center at a time, never combining two different Pepes.
    # The fourth operator is distinct from the two adjacent supports.
    grid = {(p.row,p.col):p for p in units}
    neighborhood = 0
    full = silver = False
    for center in units:
        if center.family!=_PEPE:
            continue
        around = [u for u in units if _near(center,u)]
        sides = [u for u in around if u.row==center.row or u.col==center.col]
        amiya = [u for u in sides if u.family==_AMIYA]
        mon = [u for u in around if u.family==_MON]
        rear_possible = any(u.family==_SILVER for u in sides)
        neighborhood = max(neighborhood, int(bool(amiya))+int(bool(mon))+int(rear_possible))
        if directed:
            rear = grid.get(center.facing(-1))
            if (rear is not None and any(u is not rear for u in mon)
                    and any(u is not rear and u.facing()==(center.row,center.col) for u in amiya)):
                full = True
                silver |= rear.family==_SILVER
    return neighborhood/3, float(full), float(silver)


def _features(board, directed):
    units, tokens, owners, distance = _parse(board,directed)
    n = len(units)
    pairs = max(1,n*(n-1)//2)
    families = {p.family for p in units}
    occupied = {(p.row,p.col) for p in units}
    row_gap = col_gap = near = 0
    isolated = set(occupied)
    for a,b in combinations(units,2):
        row_gap += abs(a.row-b.row)
        col_gap += abs(a.col-b.col)
        if _near(a,b):
            near += 1
            isolated.discard((a.row,a.col))
            isolated.discard((b.row,b.col))
    neighborhood, full, silver = _court(units,directed)
    # Mean row and column and pairwise absolute gaps use the whole 4x9
    # deployment rectangle. Token distance uses its Manhattan diameter (11).
    result = [
        n/12, len(families)/n, sum(p.tier for p in units)/(6*n),
        sum(p.tier==6 for p in units)/n, sum(p.elite for p in units)/n,
        sum(p.elite and p.tier>=5 for p in units)/n,
        sum("_diy" in p.family for p in units)/n, tokens/(n+tokens), owners/n,
        distance/(11*max(1,tokens)),
        sum(p.row-9 for p in units)/(3*n), sum(p.col-2 for p in units)/(8*n),
        row_gap/(3*pairs), col_gap/(8*pairs), near/pairs, len(isolated)/n,
        len(families & _COURT)/4, float(_PEPE in families), neighborhood,
    ]
    if directed:
        result.extend((sum(p.facing() in occupied for p in units)/n,
                       sum(p.direction=="RIGHT" for p in units)/n,
                       sum(p.direction=="DOWN" for p in units)/n, full, silver))
    return result


def features(board) -> list[float]:
    """All NAMES. A missing facing invalidates the entire strict record."""
    return _features(board, True)


def features_undirected(board) -> list[float]:
    """NAMES_UNDIRECTED. Ignore all facings, accepting None but no invalid codes."""
    return _features(board, False)
