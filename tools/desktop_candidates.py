"""Joint-only AlphaArk candidate selection in a dedicated portable Node process."""
import math
import os
from pathlib import Path
import subprocess
import threading

from harness.config import ROOT as KIT
from harness.sidecar import ENGINE, Sidecar, SidecarError
from desktop_facing import pc_blind_tiles
import desktop_first_field
import desktop_replacement
import desktop_shop_field
import desktop_shop_orders
import desktop_beacon
import desktop_squad


DICE = "chess_item_5_06_e_a"
_HOOK = Path(__file__).resolve().with_suffix(".mjs")


def _equipment(state, action):
    """Resolve one visible rack source and a known operator from the same observation."""
    own = state["self"]
    item, target = action["item"], action["target"]
    if (type(item) is not int or type(target) is not int or min(item, target) < 1
            or item == target or not all(isinstance(own[k], list) for k in ("temp", "hand", "board"))):
        raise SidecarError("无法确认装备或干员编号")
    rack, operators = own["temp"], own["hand"] + own["board"]
    pieces = [p for p in rack + operators if p is not None]
    source = [p for p in rack[:5] if p and p.get("uid") == item and p.get("kind") == "item"]
    carrier = [p for p in operators if p and p.get("uid") == target and p.get("kind") == "chess"]
    if (len(source) != 1 or len(carrier) != 1 or not source[0].get("id") or not carrier[0].get("id")
            or type(source[0]["uid"]) is not int or type(carrier[0]["uid"]) is not int
            or any(sum(p.get("uid") == uid for p in pieces) != 1 for uid in (item, target))):
        raise SidecarError("装备来源或目标与当前整备记录不符")
    return source[0]["id"]


def validate_result(state, result):
    """Reject a leaked command draft before AlphaBackend.decode changes counters."""
    try:
        action = result["action"]
        if action["kind"] == "equip" and _equipment(state, action) == DICE:
            raise SidecarError("多人底模无法执行指令选择，已拦截投机骰子")
        if "candidateGuard" not in result:
            return
        guard = result["candidateGuard"]
        original, count = guard["original"], result["count"]
        before, after = guard["originalIndex"], guard["selectedIndex"]
        blocked = guard["blocked"]
        top, chosen = guard["originalProbability"], result["probability"]
        if (guard["reason"] != "commandChoice" or guard["itemId"] != DICE
                or original.get("kind") != "equip" or type(guard["itemUid"]) is not int
                or original["item"] != guard["itemUid"] or _equipment(state, original) != DICE
                or not all(type(i) is int for i in (before, after, count, blocked))
                or before == after or not (0 <= before < count and 0 <= after < count and 0 < blocked < count)
                or not all(type(p) in (float, int) and math.isfinite(p) for p in (top, chosen))
                or not 0 <= chosen <= top <= 1 or top + chosen > 1 + 1e-9
                # Scores retain the original denominator. Every blocked candidate
                # is <= top, and every other candidate is <= the selected one.
                or blocked * top + (count - blocked) * chosen < 1 - 1e-9):
            raise SidecarError("指令选择过滤记录与底模候选不符")
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise SidecarError("缺少可核验的多人底模候选记录") from exc


class DesktopSidecar(Sidecar):
    """Keep the upstream IPC and engine options, scoped to this worker only."""

    def __init__(self, engine: str = ENGINE, *, version: str | None = None, dynamic_upper=False,
                 boss10_budget=None, allow_direct=True, pc_joint=False):
        self.pc_joint = pc_joint is True
        command = [str(KIT / "runtime/node.exe"), "--import", _HOOK.as_uri(),
                   str(KIT / "bridge/sidecar.mjs"), engine]
        if version is not None:
            command.extend(("--version", version))
        env = os.environ.copy()
        if dynamic_upper:
            env.update(ARK_UPPER_EQUIP="1", ARK_BANDS="61")
        if boss10_budget is not None:
            env["ARK_HARNESS_BOSS10_BUDGET"] = str(boss10_budget)
        if not allow_direct:
            env.pop("ARK_DIRECT_ROLLOUT_MODEL", None)
        self.p = subprocess.Popen(command, stdin=subprocess.PIPE, env=env,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1, cwd=str(KIT),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.lock = threading.Lock()
        self.seq = 0
        self.ms: dict[str, list] = {}

    def request(self, op: str, state: dict, **kw) -> dict:
        kw.pop("jointAvoidField", None)
        kw.pop("jointSpentSlots", None)
        kw.pop("jointBeaconTargets", None)
        kw.pop("jointBeaconProtected", None)
        kw.pop("jointCandidateGuard", None)
        kw.pop("jointOpeningMs", None)
        kw.pop("jointOpeningBudget", None)
        kw.pop("jointShopField", None)
        kw.pop("jointFillBeforeRemoval", None)
        kw.pop("squad10", None)
        mode = (state.get("config") or {}).get("modeId") if op == "alphaArk" else None
        joint = kw.get("phase") == "econ" and isinstance(mode, str) and mode.startswith("mode_multi_")
        beacon_targets, protected = [], []
        if joint:
            kw["jointCandidateGuard"] = True
            if getattr(self,"pc_joint",False) and (avoid := pc_blind_tiles(state)):
                kw["jointAvoidField"] = [f"{row},{col}" for row,col in avoid]
            if desktop_beacon.present(state):
                beacon_targets, protected = desktop_shop_orders.beacon_policy(self, state)
                kw["jointBeaconTargets"] = list(beacon_targets)
                kw["jointBeaconProtected"] = list(protected)
            spent = desktop_shop_orders.exclude(self,state)
            if spent:
                kw["jointSpentSlots"] = spent
            left = desktop_first_field.remaining_ms(self, state)
            plan = None
            if left is not None:
                kw["jointOpeningMs"] = left
                plan = kw["jointOpeningBudget"] = desktop_first_field.budget(state)
        profile = desktop_squad.prepare(self,state,kw.get("phase")) if mode else None
        if profile:
            kw["squad10"] = profile[2]
        fallback = desktop_shop_field.prepare(self, state, kw) if joint and not profile and left is None else None
        if fallback:
            kw["jointShopField"] = list(fallback.slots)
        fill = None
        # The read-only preview shares the base logits. An executable specialist
        # still owns its entire decision and cannot request this fallback.
        if (joint and left is None and not fallback
                and (not profile or profile[2].get("plan") == "alliance-13")):
            fill = desktop_replacement.prepare(self, state, kw)
            if fill:
                kw["jointFillBeforeRemoval"] = True
        result = super().request(op, state, **kw)
        # Only the local scorer below can produce an evaluated preview.
        if "alliance13" in result:
            raise SidecarError("试评来源无法核实，请手动接管")
        proposal = result.pop("squadProposal",None)
        if profile:
            result = profile[0].choose(profile[1],state,kw["phase"],result,proposal)
        if joint:
            validate_result(state, result)
            action = result["action"]
            if (action["kind"] == "equip" and _equipment(state, action) == desktop_beacon.ITEM
                    and (action["target"] not in beacon_targets
                         or action["target"] not in desktop_shop_orders.beacon_policy(self, state)[0])):
                raise SidecarError("信标将移除未核实的干员，已拦截")
            if action["kind"] == "sell" and action["uid"] in protected:
                raise SidecarError("信标操作不能改为出售最后一张核心手牌")
            if not desktop_first_field.valid_result(state, result, left, plan):
                raise SidecarError("无法核对开局操作及首部署候选，请手动接管")
            if "shopBackup" in result:
                return desktop_shop_field.choose(fallback, state, result)
            if "fieldBackup" in result:
                return desktop_replacement.choose(fill, state, result)
        return result
