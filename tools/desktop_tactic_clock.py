"""One-shot timer for the joint 2x3 tactic screen, separate from preparation."""
from math import isfinite
from time import perf_counter

# Seven-segment centres in the game's 1280x720 BGR view. Order is abcdefg.
_POINTS = ((14,27), (23,37), (23,59), (14,70), (3,59), (3,37), (14,48))
_PATTERNS = ("1111110","0110000","1101101","1111001","0110011",
             "1011011","1011111","1110000","1111111","1111011")
STEPS = ("Desktop.TacticRead", "Desktop.TacticPick", "Desktop.TacticConfirm")
FLOORS = (3000, 3000, 2000)
# A whole-second display and a delayed refresh may straddle two ticks.
# This is a consistency tolerance, never extra time to submit an action.
DISPLAY_DRIFT_MS = 2000


def digits(image):
    """Reject partial strokes and mixed palettes. Scene and turn are checked separately."""
    if getattr(image, "shape", ()) != (720,1280,3) or image.dtype.name != "uint8":
        return None
    import numpy as np
    # Sample the centres, avoiding corner bevels and dark unlit bars.
    cells = np.stack([image[y-1:y+2, left+x-1:left+x+2] for left in (1133,1165)
                      for x,y in _POINTS]).reshape(14,9,3)
    b,g,r = cells.transpose(2,0,1)
    orange = ((r >= 165) & (b <= 70) & (g >= 38) & (g <= 154)).sum(axis=1)
    green = ((g >= 165) & (b >= 115) & (r <= 70)).sum(axis=1)
    if (orange.any() and green.any()) or not (orange.any() or green.any()):
        return None
    votes = orange if orange.any() else green
    if ((votes>1)&(votes<8)).any():
        return None
    # A third digit or a white overlay is not an unlit stroke.
    if (cells[votes<=1].min(axis=2)>135).any():
        return None
    leftbar = image[30:67,1120:1127]
    b,g,r = leftbar.transpose(2,0,1)
    if (((g>165)&(b>115)&(r<70)) | ((r>165)&(b<70)&(g>38)&(g<154))).sum() > 10:
        return None
    bits = "".join("1" if v>=8 else "0" for v in votes)
    if bits[:7] not in _PATTERNS or bits[7:] not in _PATTERNS:
        return None
    return _PATTERNS.index(bits[:7])*10 + _PATTERNS.index(bits[7:])


def seconds(frame):
    """Use only a fresh frame with agreeing native OCR and digit geometry."""
    value = digits(frame.image)
    if value is None or not 0 <= value <= 30:
        return None
    rows = frame.rows("Screen.PrepSeconds")
    if (len(rows) != 1 or not .90 <= rows[0].score <= 1
            or rows[0].text.strip() not in (str(value), f"{value:02d}")):
        return None
    return value


class Window:
    def __init__(self):
        self.first = self.deadline = self.checked_at = None
        self._anchor = None
        self.checks = []
        self.names = {}
        self.reused = 0
        self.reuse_now = 0

    def verify_anchor(self):
        if self._anchor is None or self._anchor != (self.first, self.deadline, self.checked_at, len(self.checks)):
            raise RuntimeError("战术倒计时起点或时限已变化，停止点击")

    def check(self, step, value, started, now=None):
        now = perf_counter() if now is None else now
        i = len(self.checks)
        if (i >= 3 or step != STEPS[i] or type(value) is not int or not 0 <= value <= 30
                or not all(type(n) in (int,float) and isfinite(n) for n in (started, now)) or started>now):
            raise RuntimeError("战术倒计时或操作顺序未核实，已停止选牌")
        if self._anchor is not None or i:
            self.verify_anchor()
            last = self.checks[-1]
            if value > last["seconds"] or started < self.checked_at:
                raise RuntimeError("战术倒计时回退，已停止选牌")
        deadline = min(self.deadline, started + value) if i else started + value
        left = int((deadline-now)*1000)
        if left <= FLOORS[i]:
            raise RuntimeError("战术选择余时不足，未继续点击")
        if (started + value - deadline)*1000 > DISPLAY_DRIFT_MS:
            raise RuntimeError("战术读秒疑似停滞，未继续点击，请检查当前画面")
        if not i:
            self.first = started
        self.deadline = deadline
        self.checked_at = now
        self.checks.append(dict(seconds=value, observedMs=int((started-self.first)*1000),
                                checkedMs=int((now-self.first)*1000), leftMs=left))
        self._anchor = self.first, deadline, now, len(self.checks)

    def receipt(self, mode, rnd):
        if len(self.checks) != 3:
            raise RuntimeError("战术选择缺少读秒记录")
        self.verify_anchor()
        return dict(modeId=mode, round=rnd, checks=[dict(c) for c in self.checks], reusedNames=self.reused)


def valid_clock(proof, mode, rnd):
    if (not isinstance(mode,str) or not mode or type(rnd) is not int or not 1<=rnd<=15
            or not isinstance(proof,dict) or proof.get("modeId")!=mode or type(proof.get("round")) is not int
            or proof["round"]!=rnd or type(proof.get("reusedNames")) is not int
            or not 0<=proof["reusedNames"]<=12 or not isinstance(proof.get("checks"),list)
            or len(proof["checks"])!=3):
        return False
    latest, prev, end = 30, 0, 30000
    for i, row in enumerate(proof["checks"]):
        if not isinstance(row,dict):
            return False
        fields = [row.get(k) for k in ("seconds","observedMs","checkedMs","leftMs")]
        if not all(type(n) is int for n in fields):
            return False
        value, start, checked, left = fields
        if start + value*1000 > end + DISPLAY_DRIFT_MS:
            return False
        end = min(end, start + value*1000)
        if (not 0 < value <= latest or not prev <= start <= checked or (not i and start)
                or not FLOORS[i] < left <= value*1000 or abs(end-checked-left)>1):
            return False
        latest, prev = value, checked
    return True
