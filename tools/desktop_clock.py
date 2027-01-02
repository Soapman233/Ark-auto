"""Per-session timing budget and optional joint layout scoring. No device access.

Call reserve once per decision *after* inference, and observe on the receipts.
The caller may switch to ready only with a deployed unit and canReady. Clear
pending on a replacement so a skipped command does not become a timing sample.
"""
from collections import defaultdict, deque
from itertools import combinations
import json
import math
from pathlib import Path
import sys
import time


# Seconds, rounded up from R5–9 of the PC joint log. The first set estimates
# time until another decision, not the cost of one mouse event.
# PC R7: the merge purchase, two reward picks and rescan took 26.92 s
# between completed prep actions. Ordinary shop timings cannot predict this.
_MERGE_BUY = "buy+merge"
# Shared with the offline comparison. The higher floors are prospective
# allowances for chained offers, not claims about elapsed device time.
_AWARDS = json.loads((Path(__file__).resolve().parents[1] / "client/data/joint-reserves.json")
                     .read_text(encoding="utf8"))
_COLD = {"buy": 12.1, _MERGE_BUY: 27.0, "sell": 6.2, "move": 3.5, "equip": 5.8,
         "refresh": 4.5, "level": 5.2, "end": 6.8, **_AWARDS["costs"]}
# PC joint R11 and R15 needed 6.64 and 9.44 s from the decision to
# equip a deployed operator until the next decision.
_PC_BOARD_EQUIP = 9.5
_OTHER = 5.9
_FIRST = 4.0
_STEP = 3.1
_WINDOW = 12
_BOUNDARIES = frozenset(("match attached", "prep start", "prep cutoff",
                         "starting battle", "waiting for battle result",
                         "stop", "match end"))


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _estimate(values, floor):
    if not values:
        return floor
    # Nearest-rank p80. Subtract floating representation noise before ceil.
    p80 = sorted(values)[math.ceil(len(values) * .8) - 1]
    return max(floor, math.ceil(p80 * 10 - 1e-9) / 10)


def remaining_seconds(deadline):
    return deadline - time.perf_counter() if _number(deadline) else None


def _chain_likely(cid, own, track):
    """Look for another distinct merge that a free pick could finish."""
    if not all(isinstance(own.get(k), list) for k in ("hand", "board", "temp")):
        return own.get("bandId") == _AWARDS["extraMergeBand"]
    need = 1 if own.get("bandId") == _AWARDS["extraMergeBand"] else 2
    base = track.gd.base_id_of(cid)
    pending = set()
    for area in ("hand", "board", "temp"):
        for p in own[area]:
            if not p or p.get("kind") != "chess" or not p.get("id"):
                continue
            other = track.gd.base_id_of(p["id"])
            if other != base and other not in pending and track._completes_chess_merge(p["id"]):
                pending.add(other)
                if len(pending) >= need:
                    return True
    return False


def _buy_class(index, view, track):
    """Classify the visible slot before input, using the live purchase ledger."""
    if type(index) is not int or type(view) is not dict:
        return None
    own = view.get("self")
    shop = own.get("shop") if isinstance(own, dict) else None
    slots = shop.get("slots") if isinstance(shop, dict) else None
    if not isinstance(slots, list) or not 0 <= index < len(slots):
        return None
    slot = slots[index]
    if not isinstance(slot, dict) or not slot.get("id") or slot.get("sold") is not False:
        return None
    if slot.get("kind") == "item":
        return "buy"
    check = getattr(track, "_completes_chess_merge", None)
    if slot.get("kind") != "chess" or not callable(check):
        return None
    # The ledger also handles variants, golden operators and mode-specific
    # merge counts. Treat unknown classifications as unsafe for a substitution.
    merge = check(slot["id"])
    if type(merge) is bool:
        if merge and _chain_likely(slot["id"], own, track):
            return "buy+bonus"
        return _MERGE_BUY if merge else "buy"
    return None


def _award_class(name, command, view):
    if name not in ("sell", "equip") or not isinstance(view, dict):
        return name
    key, ids = ("uid", "rewardSales") if name == "sell" else ("itemUid", "rewardItems")
    uid = command.get(key)
    own = view.get("self")
    if type(uid) is not int or not isinstance(own, dict):
        return name + "+award"
    # Match the issued command's UID, never its inventory position or the
    # equipment recipient. Missing or conflicting observations cost more.
    seen = [p.get("id") for area in ("temp", "hand", "board")
            for p in (own.get(area) or ()) if isinstance(p, dict) and p.get("uid") == uid]
    if len(seen) != 1 or not seen[0] or seen[0] in _AWARDS[ids]:
        return name + "+award"
    if name == "equip" and seen[0] in _AWARDS["grantItems"]:
        return "equip+grant"
    return name


class PrepClock:
    def __init__(self):
        self._samples = defaultdict(lambda: deque(maxlen=_WINDOW))
        self._first = deque(maxlen=_WINDOW)
        self._steps = deque(maxlen=_WINDOW)
        self._full_scans = deque(maxlen=_WINDOW)
        self._last_cost = {}
        self.clear_pending()

    def clear_pending(self):
        self._pending = None
        self._pending_at = None
        self._buy_slot = None
        self._deferred_buy = None
        self._verified_style = False

    def style_timer(self, source, target, view, track):
        """Identify the exact proposal. Quoting a substitute never restarts the timer."""
        if (self._pending and self._pending[1] == "buy" and type(source) is int
                and source == self._buy_slot and source != target
                and _buy_class(target, view, track) == "buy"):
            return self._pending

    def confirm_style_buy(self, original, cid, order):
        """Resume the original timer once, only after a verified ordinary delivery."""
        saved, self._deferred_buy = self._deferred_buy, None
        if (saved and saved[0] is original and saved[2] == cid and saved[3] == order
                and self._pending is None):
            self._pending, self._pending_at = saved[:2]
            self._verified_style = True

    def _reserve_for(self, name, boss):
        duration = max(_estimate(self._samples.get(name), _COLD.get(name, _OTHER)),
                       self._last_cost.get(name, 0))
        return round((26 if boss else 12) + duration, 1)

    def buy_reserve(self, index, view, *, boss, track):
        """Recheck a same-price alternative without advancing the clock."""
        name = _buy_class(index, view, track)
        return self._reserve_for(name, boss) if name else None

    def reserve(self, command, seconds, *, rnd, boss, view=None, track=None):
        """Minimum seconds to keep before starting the proposed optional action."""
        floor = 26 if boss else 12
        previous, started, style = self._pending, self._pending_at, self._verified_style
        self.clear_pending()
        if not _number(seconds) or type(rnd) is not int or rnd < 1:
            return floor
        now = time.perf_counter()
        if previous and previous[0] == rnd:
            _, prior_name, prior_left = previous
            elapsed = prior_left - seconds
            if elapsed > 0:
                # ArkHarness may shorten the deadline after reading the HUD.
                # Limit the impact of a single correction or a paused session.
                measured = min(elapsed, max(0, now - started), 30.0)
                # A HUD correction during an override is not a measured
                # purchase delay. Keep legacy estimates for direct actions.
                self._samples[prior_name].append(measured if style else min(elapsed, 30.0))
                # Five or more samples can hide the latest stall at p80.
                # Price the next action of this class at least as high as
                # its most recent *measured* delay. A HUD correction alone
                # must not count as a stall. Drop it after a faster sample.
                self._last_cost[prior_name] = math.ceil(measured * 10 - 1e-9) / 10
        name = command.get("name")
        if name == "ready":
            return floor
        if name == "buy" and (view is not None or track is not None):
            self._buy_slot = command.get("slot")
            name = _buy_class(command.get("slot"), view, track) or (
                "buy+bonus" if isinstance(view, dict) and (view.get("self") or {}).get("bandId")
                == _AWARDS["extraMergeBand"] else _MERGE_BUY)
        else:
            name = _award_class(name, command, view)
        if name != "end" and seconds > 0:
            self._pending = (rnd, name, seconds)
            self._pending_at = now
        reserve = self._reserve_for(name, boss)
        # The initial hand-only deployment has a separate budget. Preserve
        # higher learned costs and the distinct grant and award classes.
        if name == "equip" and getattr(self, "pc", False) and isinstance(view, dict):
            target = command.get("targetUid")
            board = (view.get("self") or {}).get("board") or ()
            if type(target) is int and any(isinstance(p, dict) and p.get("uid") == target
                                           and p.get("kind") == "chess" for p in board):
                reserve = max(reserve, floor + _PC_BOARD_EQUIP)
        return reserve

    def layout_reserve(self, steps, *, boss):
        """Seconds needed at actual layout entry, including time to ready."""
        floor = 26 if boss else 12
        if steps <= 0:
            return floor
        first = _estimate(self._first, _FIRST)
        step = _estimate(self._steps, _STEP)
        return round(floor + first + (steps - 1) * step, 1)

    def end_window(self, reserve, cap, *, boss):
        """Budget at the economy decision, before END plans the actual moves.

        Normal rounds can use a legal short plan. Boss plans are indivisible,
        so allow a first attempt only with one move per deployed unit budgeted.
        timed_layout rechecks the real plan and the current time at entry.
        """
        if type(cap) is not int or not 1 <= cap <= 12 or not _number(reserve):
            return None
        floor = self.layout_reserve(0, boss=boss)
        steps = cap if boss else min(2, cap)
        setup = _estimate(self._samples.get("end"), _COLD["end"])
        end = round(setup + self.layout_reserve(steps, boss=boss), 1)
        return dict(readySec=floor, entrySec=setup, plannedSteps=steps, endSec=end,
                    nextSec=round(end + reserve - floor, 1))

    def recovery_reserve(self, *, boss):
        """Keep the observed cost of a complete preparation read plus Ready."""
        return round(_estimate(self._full_scans, 30) + self.layout_reserve(0, boss=boss), 1)

    def observe(self, row):
        """Consume only completed events. Reward and inspection waits count."""
        kind = row.get("decision")
        if kind in _BOUNDARIES:
            self.clear_pending()
        elif self._deferred_buy or self._verified_style or self._buy_slot is not None:
            from desktop_phase_watch import is_break
            if (is_break(row) or row.get("error") or kind in ("match start", "prep recovery")
                    or (self._deferred_buy or self._verified_style) and kind in (
                        "prep", "holdings refresh", "recruitment reward")):
                self.clear_pending()
        if kind == "prep start":
            # R10 on PC took 33.16 s (27.36 s for inventory alone).
            # Ignore partial refreshes and failed scans. Include the HUD
            # verification time rather than learning just the inventory cost.
            data = row.get("result")
            if isinstance(data, dict) and data.get("boardSource") == "screen":
                total, scan, reads = data.get("prepMs"), data.get("scanMs"), data.get("reads")
                if (_number(total) and _number(scan) and 0 < scan <= total
                        and data.get("applied") is not False and isinstance(reads, dict)
                        and {"hand", "temp", "board"} <= reads.keys()):
                    self._full_scans.append(total / 1000)
        if kind != "prep":
            return
        command = row.get("command") or {}
        result = row.get("result")
        # The native receipt arrives before debit.submitted. Quarantine the
        # time here. An unconfirmed click can never become a sample by itself.
        if command.get("name") in ("end", "ready") or row.get("decisionSource") in ("clock", "style"):
            prior, at = self._pending, self._pending_at
            self.clear_pending()
            if (prior and prior[1] == "buy" and row.get("decisionSource") == "style"
                    and command.get("name") == "buy" and row.get("round") == prior[0]
                    and isinstance(result, dict) and result.get("submitted") is True
                    and result.get("slot") == command.get("slot") and not row.get("error")):
                keys = ("round", "shopLevel", "slot", "id", "kind", "fundsBefore", "price", "screenSlot")
                self._deferred_buy = prior, at, row.get("commandId"), {k: result.get(k) for k in keys}
        if not isinstance(result, dict):
            return
        if result.get("submitted") is False:
            self.clear_pending()
        layout = result.get("layout")
        timing = result.get("layoutTiming")
        if command.get("name") == "end" and isinstance(timing, dict):
            decision, entry = row.get("timeLeftSec"), timing.get("leftSec")
            if (_number(decision) and _number(entry) and decision > entry > 0
                    and isinstance(result.get("ready"), dict) and result["ready"].get("submitted") is True):
                self._samples["end"].append(min(decision - entry, 30.0))
        if not isinstance(layout, dict) or layout.get("skipped"):
            return
        for index, action in enumerate(layout.get("actions") or ()):
            ms = action.get("ms") if isinstance(action, dict) else None
            if _number(ms) and ms > 0:
                (self._first if index == 0 else self._steps).append(ms / 1000)


def score_short_layouts(model, scorer, state, result):
    """Keep whole, legal subsets of the normal-round model's proposed changes.

    A subset refers to final assignments, never a prefix of physical moves.
    The parent still checks real facings, calibration, inventory and move count.
    """
    if state["boss"] or "score" not in result:
        return
    pieces = [p for p in state["pieces"] if p["at"]]
    if any(p.get("kind") for p in pieces):
        return  # summons and pinned special pieces
    current = {p["uid"]: [p["uid"], p["at"], p["d"]] for p in pieces}
    target = result["plan"]
    if len(current) != len(target) or set(current) != {p[0] for p in target}:
        return
    changed = [p[0] for p in target if p != current[p[0]]]
    if not 2 <= len(changed) <= 10:
        return
    started = time.perf_counter()
    masks, plans = [], [list(current.values())]
    for n in range(1, len(changed)):
        for mask in combinations(changed, n):
            plan = [p if p[0] in mask else current[p[0]] for p in target]
            if model.online.plan_legal(state, plan):
                continue
            masks.append(mask)
            plans.append(plan)
            if len(masks) >= 64:
                break
        if len(masks) >= 64:
            break
    if not masks:
        return
    scores = [float(s) for s in model.rate(scorer, state, plans)]
    if not all(map(math.isfinite, scores)):
        return
    result.update(baseScore=scores[0], shortCandidates=len(masks),
                  shortMs=round((time.perf_counter() - started) * 1000, 2),
                  shortMoves=[[mask, s] for mask, s in zip(masks, scores[1:]) if s >= scores[0]])


def timed_layout(clock, state, layout, adapter, preflight, deadline, boss):
    """Return a preflighted whole layout or None to skip. Scores are model utilities."""
    full = preflight(layout)
    candidates = adapter.pop("shortMoves", ())
    base, score = adapter.get("baseScore"), adapter.get("score")
    options = [(full, score, layout)]
    if (not boss and full > 1 and candidates and _number(base) and _number(score)
            and score >= base and adapter.get("source") == "alpha-ark"):
        current = {p["uid"]: p for p in state["pieces"]}
        # Preserve the model's full predicted improvement where possible. Only
        # when the original does not fit, consider >=95% of the predicted gain.
        floor = base + .95 * (score - base)
        for mask, value in candidates:
            if not _number(value) or value < floor or not set(mask) <= current.keys():
                continue
            board = []
            for piece in layout["board"]:
                uid = piece["uid"]
                origin = current[uid]
                if uid in mask:
                    board.append(piece)
                elif origin.get("dir") and origin.get("key"):
                    board.append(dict(uid=uid, to=list(map(int, origin["key"].split(","))), dir=origin["dir"]))
                else:
                    # The encoder substitutes RIGHT for an unknown facing. Never
                    # assume that such a unit is already pointing the right way.
                    break
            if len(board) != len(current):
                continue
            alternate = {"board": board}
            try:
                steps = preflight(alternate)
            except ValueError:
                continue
            if steps < full:
                options.append((steps, value, alternate))
    left = remaining_seconds(deadline)
    budget = clock.layout_reserve(full, boss=boss)
    info = dict(fullSteps=full, fullReserveSec=budget, leftSec=round(left, 2) if left is not None else None)
    if not full:
        return layout, dict(info, selectedSteps=0, reserveSec=budget)
    if left is not None:
        feasible = [o for o in options if clock.layout_reserve(o[0], boss=boss) <= left
                    and (o[2] is layout or o[1] >= score or left < budget)]
        if feasible:
            steps, value, choice = min(feasible, key=lambda o: (o[0], -(o[1] or 0)))
            return choice, dict(info, selectedSteps=steps, selectedScore=value,
                                reserveSec=clock.layout_reserve(steps, boss=boss))
    return None, dict(info, selectedSteps=0, reserveSec=clock.layout_reserve(0, boss=boss))


def start_layout_worker(engine, source, weights):
    """Warm up the existing AlphaArk worker while the joint screen is being read."""
    import os
    import subprocess
    env = dict(os.environ, SP_REPO=str(engine.resolve()), ECON_VERSION="act3autochess@V3_1_1",
               SH_TABLES=str(source / "engine/tables_v3_1_1.json"))
    return subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), str(source), str(weights)],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _joint_worker():
    # Load a private instance of the bundled worker only inside this child.
    # The stock parser, model sessions, seeds, boss policy and IPC stay intact.
    import importlib.util
    path = Path(__file__).resolve().parents[1] / ".runtime/ark-full/ArkHarness/harness/adapters/alpha_layout.py"
    spec = importlib.util.spec_from_file_location("alpha_layout", path)
    model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(model)
    original = model.generate

    def generate(state, generator, scorer):
        result = original(state, generator, scorer)
        try:
            score_short_layouts(model, scorer, state, result)
        except Exception as exc:
            result["shortFallback"] = type(exc).__name__
        return result

    model.generate = generate
    model.main()


if __name__ == "__main__":
    _joint_worker()
