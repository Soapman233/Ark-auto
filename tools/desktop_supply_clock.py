"""Single-use time budget for the six-item joint supply screen. No device access."""
from copy import deepcopy
from math import isfinite
from time import perf_counter


READ, PICK, CONFIRM = STEPS = ("Desktop.SupplyRead", "Desktop.SupplyPick", "Desktop.SupplyConfirm")
MAX_FRAME_MS = 2000
MAX_STEP_MS = 3000
# Allow a complete new observation, processing and input between each gate.
# Do not begin a pick if the confirmation can't retain its own 2 s margin.
FLOORS = (8000, 5000, 2000)
_MODES = ("mode_multi_funny", "mode_multi_normal", "mode_multi_hard", "mode_multi_abyss")


def _ids(page):
    """Bind the clock to all visible slots, independently of the model's choice."""
    if not isinstance(page, list) or len(page) != 6:
        return None
    ids = []
    for i, item in enumerate(page):
        if (not isinstance(item, dict) or type(item.get("idx")) is not int or item["idx"] != i
                or item.get("soldOut", False) is not False or not isinstance(item.get("id"), str)
                or not item["id"].strip()):
            return None
        ids.append(item["id"])
    return ids


def _validate(rows):
    """Replay a prefix of the live checks using only the recorded millisecond fields."""
    deadline, last_value, last_start, last_check = 30000, 30, -1, 0
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise RuntimeError("机密商店缺少倒计时记录")
        ids = row.get("ids")
        if (not isinstance(ids, list) or len(ids) != 6 or ids != rows[0].get("ids")
                or not all(isinstance(key, str) and key.strip() for key in ids)):
            raise RuntimeError("机密商店六格装备未核实或已变化")
        value, start, checked, left = (row.get(k) for k in ("seconds","observedMs","checkedMs","leftMs"))
        if (not all(type(n) is int for n in (value, start, checked, left))
                or not 0 < value <= last_value or not last_check <= start <= checked
                or (not i and start != 0) or start <= last_start):
            raise RuntimeError("机密商店倒计时回退或观测顺序不符")
        if checked-start > MAX_FRAME_MS or (i and checked-last_check > MAX_STEP_MS):
            raise RuntimeError("机密商店画面核验延迟过高")
        # A displayed whole second can span two short reads. It cannot
        # legitimately put the timer far beyond its oldest monotonic bound.
        if start + value*1000 > deadline + 1500:
            raise RuntimeError("机密商店倒计时停滞或画面过期")
        deadline = min(deadline, start + value*1000)
        if left != deadline-checked or left <= FLOORS[i]:
            raise RuntimeError("机密商店余时不足或时间记录不一致")
        last_value, last_start, last_check = value, start, checked
    return deadline


def valid_clock(proof, mode, rnd, *, page=None):
    """Check the complete receipt. Optionally bind it to the archived offers."""
    if (mode not in _MODES or type(rnd) is not int or not 1 <= rnd <= 15
            or not isinstance(proof, dict) or proof.get("modeId") != mode
            or type(proof.get("round")) is not int or proof["round"] != rnd):
        return False
    rows = proof.get("checks")
    if not isinstance(rows, list) or len(rows) != len(STEPS):
        return False
    try:
        _validate(rows)
    except RuntimeError:
        return False
    return page is None or _ids(page) == rows[0]["ids"]


class Window:
    """Call once per fresh observation, immediately before accepting it or issuing input."""

    def __init__(self):
        self._first = self._checked_at = self._deadline = self._binding = None
        self._checks = []
        self._failed = False

    @property
    def checks(self):
        return deepcopy(self._checks)

    def check(self, step, value, started, now=None, *, page=None):
        # A failed frame cannot be replaced by a later one to retry an input.
        if self._failed:
            raise RuntimeError("本次机密商店读秒已中止，不重复提交")
        self._failed = True
        i = len(self._checks)
        now = perf_counter() if now is None else now
        if (i >= len(STEPS) or step != STEPS[i] or type(value) is not int or not 0 < value <= 30
                or not all(type(t) in (int, float) and 0 <= t < 1e15 and isfinite(t) for t in (started, now))
                or started > now or (i and started < self._checked_at)):
            raise RuntimeError("机密商店倒计时或操作顺序未核实")
        if not i:
            self._first = started
        if now - self._first > 30:
            raise RuntimeError("机密商店画面已过期")
        start = int((started-self._first)*1000)
        checked = int((now-self._first)*1000)
        deadline = min(30000 if not i else self._deadline, start + value*1000)
        row = dict(seconds=value, observedMs=start, checkedMs=checked,
                   leftMs=deadline-checked, ids=_ids(page))
        self._deadline = _validate([*self._checks, row])
        self._checked_at = now
        self._checks.append(row)
        self._failed = False

    def receipt(self, mode, rnd):
        proof = dict(modeId=mode, round=rnd, checks=self.checks)
        if (self._failed or not valid_clock(proof, mode, rnd)
                or self._binding is not None and self._binding != (mode, rnd)):
            self._failed = True
            raise RuntimeError("机密商店缺少本轮完整读秒回执")
        self._binding = mode, rnd
        return proof
