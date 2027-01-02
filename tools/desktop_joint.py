"""Joint-mode budget check before expensive, optional inventory scans."""
from collections import deque
from math import ceil, isfinite

from desktop_clock import remaining_seconds
from desktop_phase_watch import invalidate_scan, is_break

NATIVE = ["Prep.EndDirty", "Prep.EndResume", "Prep.DeployDelta", "Prep.Init"]
EARLY = "Desktop.ReadyBeforeScan"


def install(resource):
    # Patch only this session's in-memory routing table, never the game files.
    node = resource.get_node_data("Prep.State") or {}
    edges = node.get("next") or []
    action = node.get("action") or {}
    params = action.get("param") or {}
    names = getattr(resource, "node_list", None)
    if (action.get("type") != "Custom" or params.get("custom_action") != "ArkLive"
            or params.get("custom_action_param") != ["ledger"]
            or not all(isinstance(edge, dict) for edge in edges)
            or [edge.get("name") for edge in edges] != NATIVE
            or (EARLY in names if isinstance(names, (list, tuple, set)) else resource.get_node_data(EARLY))
            or any(e.get("anchor") or e.get("jump_back") for e in edges)):
        return False
    return resource.override_pipeline({
        "Prep.State": {"next": [EARLY, *NATIVE]},
        EARLY: dict(recognition="Custom", custom_recognition="ArkLiveFact",
                    custom_recognition_param=dict(readyBeforeScan=True),
                    action="Custom", custom_action="ArkLive", custom_action_param=["budget_ready"],
                    pre_delay=0, post_delay=0, next=["Live.BattleWait"], timeout=300)})


def scan_window(starting, rnd, pc, mode, previous):
    """Opening inventory includes preview time. Rereads have a separate history."""
    baseline = 18 if starting else 12
    if pc is True and mode == "mode_multi_abyss" and rnd >= 5:
        # Archived desktop game00/02/03/04/05. No extrapolation to MuMu
        # or a shorter cutoff based on an as-yet unverified optimization.
        baseline = (34 if rnd >= 10 else 19) if starting else 13.2
    p90 = sorted(previous)[ceil(len(previous) * .9) - 1] if previous else 0
    return dict(baseSec=baseline, samples=len(previous), p90Sec=round(p90, 3),
                scanSec=round(min(max(baseline, p90), 35), 3))


def check(live):
    s, facts, obs = live.state, live.facts, live.observed
    if (not live.clock or not live.a.multi or facts.get("screen") != "preparation"
            or not isinstance(obs, dict) or not all(isinstance(obs.get(k), dict) for k in ("match", "self", "config"))):
        return None
    # A full field cannot prove the last purchase arrived. Keep the normal
    # debit/holdings route and its own deadline guard until both receipts clear.
    if getattr(live, "_pending_debit", None) is not None or getattr(live, "_debit_scan", None) is not None:
        return None
    if (not s.band_id or not s.stage_id or s.mode_id not in live.multi_modes
            or type(s.round) is not int or s.round <= 0 or type(s.clock_round) is not int
            or s.round != s.clock_round or s.end_round == s.round
            or any(getattr(s, name, None) is not None for name in ("layout_step", "layout_before", "pending_action",
                    "pending_equipment_reward", "pending_mimic_recruit", "pending_upgrade_round",
                    "pending_opening"))
            or getattr(s, "reconnecting", False) or getattr(s, "shop_level_uncertain", False)
            or any(facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward", "ending"))
            or (s.prep_round == s.round and not s.dirty_areas)):
        return None
    match, own = obs["match"], obs["self"]
    shop = own.get("shop") or {}
    cap = own.get("deployCap")
    if (obs["config"].get("modeId") != s.mode_id or match.get("stageId") != s.stage_id
            or type(match.get("round")) is not int or match["round"] != s.round or own.get("canReady") is not True
            or own.get("bandId") not in (None, s.band_id)
            or type(cap) is not int or not 1 <= cap <= 12 or type(own.get("deployCount")) is not int
            or own["deployCount"] != cap or type(own.get("funds")) is not int or own["funds"] < 0
            or not isinstance(shop, dict) or not shop or shop.get("rewardOffer") is not None
            or any(shop.get(k) for k in ("rewardPending", "levelPreview", "rewardPhase"))):
        return None
    boss = s.round in (live.gd.boss_round, live.gd.hidden_round)
    left = remaining_seconds(live.prep_deadline())
    if left is None or left <= 3:
        return None
    starting = s.prep_round != s.round
    previous = getattr(live, "_scan_costs", {}).get(starting, ())
    window = scan_window(starting, s.round, getattr(live.clock, "pc", False), s.mode_id, previous)
    if getattr(live, "_shop_rescan", None) is not None:
        # A new HUD reading can shorten the clock between returning from
        # the missing popup and reaching Prep.State. This is a full scan.
        from desktop_rescan_budget import full_window
        live._check_shop_rescan(obs)
        if starting or left <= 5 or live.track.deployed_chess_count() != cap:
            return None
        window["shopSec"] = full_window(live)["scanSec"]
        window["scanSec"] = max(window["scanSec"], window["shopSec"])
    budget = live.clock.layout_reserve(0, boss=boss) + window["scanSec"]
    if left > budget:
        return None
    return dict(round=s.round, funds=own["funds"], deployed=cap, stageId=s.stage_id, start=starting,
                deployCap=cap, scanWindow=window, reserveSec=round(budget, 2), timeLeftSec=round(left, 2))


def _only_rank_issues(gd, result, count):
    if not isinstance(result, dict) or result.get("applied") is not False:
        return False
    rows = result.get("unresolvedBoard")
    if not isinstance(rows, list) or not 0 < len(rows) <= count:
        return False
    issues = []
    for row in rows:
        if (not isinstance(row, dict) or row.get("kind") not in (None, "chess") or row.get("id") is not None
                or any(type(row.get(k)) is not int or row[k] < 0 for k in ("row", "col"))):
            return False
        base, ids = row.get("baseId"), row.get("candidateIds")
        if (not isinstance(ids, list) or len(ids) != 2 or not all(isinstance(i, str) and i for i in ids)
                or base not in ids or len(set(ids)) != 2 or not row.get("name")):
            return False
        # base_id_of also strips suffixes on unknown IDs. Check both records.
        for cid in ids:
            info = gd.chess(cid)
            if (not info or gd.base_id_of(cid) != base or info.get("name") != row["name"]
                    or info.get("isGolden") is not (cid != base)):
                return False
        issues.append(f"board:{row['row']},{row['col']}: exact identity unresolved")
    return len(set(issues)) == len(issues) and issues == result.get("issues")


def _ready_context(live):
    state, facts = live.state, live.facts
    if (not live.clock or not live.a.multi or state.mode_id not in live.multi_modes
            or facts.get("screen") != "preparation" or facts.get("holdingsApplied") is not False
            or not state.stage_id or not state.band_id or type(state.round) is not int or state.round < 1
            or type(state.clock_round) is not int or state.clock_round != state.round
            or "board" not in state.dirty_areas or state.end_round is not None
            or getattr(live, "_fallback_key", None) == (state.game, state.round)
            or any(getattr(state, attr, None) is not None for attr in ("layout_step", "layout_before",
                    "pending_action", "pending_opening", "pending_mimic_recruit", "pending_upgrade_round",
                    "pending_equipment_reward"))
            or state.reconnecting or state.shop_level_uncertain
            or any(facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward", "ending"))):
        return None
    obs = live.observed or {}
    own, match = obs.get("self") or {}, obs.get("match") or {}
    count, cap = own.get("deployCount"), own.get("deployCap")
    if (type(count) is not int or type(cap) is not int or not 0 < count <= cap
            or own.get("canReady") is not True or match.get("stageId") != state.stage_id
            or match.get("round") != state.round or (obs.get("config") or {}).get("modeId") != state.mode_id):
        return None
    return state.game, state.round, state.mode_id, state.stage_id, state.band_id, own.get("lp"), own.get("funds"), cap, count


def unresolved_ready(live, calibration):
    """Preserve a verified deployment if a board unit's promotion level is ambiguous."""
    from desktop_recovery import _frame, ready_context
    live.guard.check()
    state, key = live.state, _ready_context(live)
    if (not key or not isinstance(calibration, dict) or calibration.get("decision") != "calibration"
            or calibration.get("screen") != "preparation" or type(calibration.get("round")) is not int
            or calibration["round"] != state.round or not _only_rank_issues(live.gd, calibration.get("result"), key[-1])):
        return False
    # _frame independently verifies the mode, map, round, commander, timer,
    # funds, LP and capacity. Confirm the deployed count on both captures.
    for _ in range(2):
        last = _frame(live, live.guard.check)
        if not last or last["self"]["deployCount"] != key[-1] or _ready_context(live) != key:
            return False
    state.check_prep_time("deployed board ready")
    live.guard.check()
    left = remaining_seconds(live.prep_deadline())
    if left is None or left <= 5:
        return False
    board = ready_context(live, last)
    live._fallback_key = key[:2]
    live.clock.clear_pending()
    # Do not claim the uncertain identity or change the inventory. The dirty
    # areas remain in the checkpoint and must be reconciled next round.
    receipt = live.ready_battle(last)
    if (not isinstance(receipt, dict) or receipt.get("submitted") is not True
            or type(receipt.get("startedRound")) is not int or receipt["startedRound"] != key[1]):
        raise RuntimeError("保留阵容就绪缺少当前回合回执")
    live.log(dict(screen="preparation", round=state.round, decision="prep recovery", timeLeftSec=round(left, 3),
                  result=dict(reason="rank_unverified", inputReplayed=False,
                              deployed=last["self"]["deployCount"], verifiedBoard=board,
                              ready=receipt, continuation="ready")))
    live.facts["screen"] = "battle"
    live.io_battle()
    return True


class JointTiming:
    _failed_scan = None

    def io_watch(self, entry, message=None):
        if (self.a.multi and entry == "Live.Wait" and self.facts.get("screen") == "preparation"
                and self.facts.get("holdingsApplied") is False):
            if self._failed_scan:
                row, self._failed_scan = self._failed_scan, None
                if unresolved_ready(self, row):
                    return
                raise RuntimeError("本回合无法核对场上干员或部署状态，请立即手动接管")
            if message is None and self.facts.get("multi") is True and self.facts.get("start") == "current":
                raise RuntimeError("本回合缺少整备校准记录，请立即手动接管")
        return super().io_watch(entry, message)

    def io_ledger(self):
        super().io_ledger()
        self._scan_check = check(self) if self.a.multi else None
        self._scan_identity = (self.state.game, self.state.mode_id, self.state.band_id) if self._scan_check else None
        self.facts["readyBeforeScan"] = self._scan_check is not None

    def io_budget_ready(self):
        self.guard.check()
        previous = getattr(self, "_scan_check", None)
        self._scan_check = None
        current = check(self)
        if (not previous or not current or self.facts.get("readyBeforeScan") is not True
                or self._scan_identity != (self.state.game, self.state.mode_id, self.state.band_id)
                or any(current[key] != previous[key] for key in ("round", "stageId", "funds", "deployed",
                                                              "start", "scanWindow", "reserveSec"))):
            raise RuntimeError("就绪前回合或部署情况已变化")
        self.state.check_prep_time("ready before scan")
        self.clock.clear_pending()
        self.facts["readyBeforeScan"] = False
        # Use the native ready flow, including an input-frame round check.
        receipt = self.ready_battle(self.observed)
        if (not isinstance(receipt, dict) or receipt.get("submitted") is not True
                or type(receipt.get("startedRound")) is not int or receipt["startedRound"] != current["round"]):
            raise RuntimeError("未收到本回合就绪回执")
        self.log(dict(screen="prep", decision="prep", decisionSource="scan-clock", command={"name":"ready"},
                      action="ready", result=receipt, **current))
        self.facts["screen"] = "battle"

    def log(self, row):
        if is_break(row) or row.get("decision") in ("prep start", "starting battle", "match start", "match attached"):
            # Reconnecting in the same round still invalidates the earlier inventory.
            invalidate_scan(self)
        elif row.get("decision") == "calibration":
            self._failed_scan = row
        elif row.get("decision") == "holdings refresh":
            # refresh_dirty_holdings logs its duration even on failure, between
            # the detailed calibration log and the Prep.UnresolvedMulti route.
            if ((row.get("result") or {}).get("applied") is not False or not self._failed_scan
                    or self._failed_scan.get("round") != row.get("round")):
                self._failed_scan = None
        if self.clock and row.get("decision") in ("prep start", "holdings refresh"):
            start = row["decision"] == "prep start"
            elapsed = (row.get("result") or {}).get("prepMs" if start else "scanMs")
            if type(elapsed) in (float, int) and isfinite(elapsed) and elapsed > 0:
                if not hasattr(self, "_scan_costs"):
                    self._scan_costs = {key: deque(maxlen=12) for key in (True, False)}
                self._scan_costs[start].append(elapsed / 1000)
        return super().log(row)
