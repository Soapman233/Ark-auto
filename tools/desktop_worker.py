"""Run a single explicitly selected, in-progress game for the desktop client.

Use the portable ArkHarness Python. The worker never clears a stop marker,
starts matchmaking, reuses an old checkpoint or overwrites the kit config.
"""
import argparse
import contextlib
import datetime
import json
from math import isfinite
import os
from pathlib import Path
import re
import sys
import threading
import time
import traceback

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
KIT = ROOT / ".runtime" / "ark-full" / "ArkHarness"
RUNS = ROOT / "runs" / "desktop"
STYLES = ROOT / "client" / "data" / "styles.json"
sys.path.insert(0, str(TOOLS))  # The portable Python uses a restricted ._pth.
import desktop_policy as policy
import desktop_alpha
import desktop_briefing
import desktop_control
import desktop_phase_watch
import desktop_diagnostics as diagnostics
from desktop_pivot import Pivot
from desktop_clock import remaining_seconds, start_layout_worker, timed_layout
from desktop_resolution import JointClock, PENDING_MESSAGE, ensure_clear
import desktop_economy as economy
import desktop_hand_guard as hand_guard
import desktop_first_field
import desktop_replacement
import desktop_squad
import desktop_final_guard
import desktop_reverse
import desktop_shop_debit
import desktop_shop_window
import desktop_rack_layout
from desktop_probe import find_adb, local_token
from desktop_core_guard import protect_core, observe_core_guard
from desktop_prep_link import PrepLink


def _unique_request(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("单局请求存在重复字段，请重新启动本次任务")
    return record


def _pc_ticks():
    import ctypes
    tick = ctypes.WinDLL("kernel32").GetTickCount64
    tick.restype = ctypes.c_ulonglong
    return tick()


def _pc_probe_ceiling(req, rnd):
    """Translate the desktop probe into this process's clock, charging startup."""
    if req.get("device") != "pc" or req.get("mode") != "joint":
        return None
    tick, seconds = req.get("pcProbeTick"), req.get("pcProbeSeconds")
    if "pcProbeTick" not in req and "pcProbeSeconds" not in req:
        # Pre-0.9.0 archives had no cross-process clock.
        version = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(req.get("clientVersion", "")))
        if not version or tuple(map(int, version.groups())) < (0, 9, 0):
            return None
    if (type(tick) is not int or tick <= 0 or type(seconds) is not int or not 5 < seconds <= 215
            or type(rnd) is not int or not 1 <= rnd <= 15
            or type(req.get("round")) is not int or req["round"] != rnd):
        raise ValueError("PC 预检读秒与接管回合不符，未接管")
    now = time.perf_counter()
    age = _pc_ticks() - tick
    if not 0 <= age <= 90000 or age >= (seconds - 5) * 1000:
        raise ValueError("PC 预检读秒已过期，请手动就绪")
    return now + (seconds * 1000 - age) / 1000


def read_request(path):
    path = Path(path).absolute()
    session = path.parent.name
    if (not re.fullmatch(r"[A-Za-z0-9-]{1,80}", session)
            or path != RUNS / session / "request.json" or path.resolve(strict=True) != path):
        raise ValueError("单局请求路径无效")
    req = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_request)
    if not isinstance(req, dict) or req.get("session") != session:
        raise ValueError("请求编号与单局目录不一致")
    version = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", str(req.get("clientVersion", "")))
    if "clientVersion" in req and not version:
        raise ValueError("无法确认发起本次任务的客户端版本")
    if "runId" in req or (version and tuple(map(int,version.groups())) >= (0,8,2)):
        identity = req.get("runId")
        if (not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}",identity)
                or not session.endswith("-"+identity[:6]) or req.get("workerExitRequired") is not True):
            raise ValueError("无法核对本次任务的启动编号，未接管")
    from desktop_stop_channel import event_name
    event_name(req)
    return req


def select_style(req, styles):
    desktop_reverse.requested(req)
    token = req.get("token")
    if not isinstance(token, str) or req.get("mode") not in ("solo", "joint"):
        raise ValueError("设备或游戏模式无效")
    if req.get("device") == "pc":
        if not re.fullmatch(r"[1-9][0-9]{0,19}:[1-9][0-9]{0,9}", token):
            raise ValueError("PC 窗口标识无效")
    elif req.get("device") == "adb":
        if not local_token(token):
            raise ValueError("仅支持本机模拟器 ADB 端口")
    else:
        raise ValueError("设备类型无效")
    rnd = req.get("round")
    if rnd is not None and (type(rnd) is not int or rnd < 1):
        raise ValueError("回合无效，请重新检测")
    style = next((s for s in styles if s["id"] == req.get("style")), None)
    if not style or style.get("status") != "rules" or not style.get("core"):
        raise ValueError("该流派尚未接入实机规则")
    return style


def check_match(req, obs, commander, multi_modes):
    """Validate actual readings. A supplied stage is never used as an OCR hint."""
    mode = obs["config"].get("modeId")
    rnd = obs["match"].get("round")
    if (req["mode"] == "joint" and mode not in multi_modes) or (
            req["mode"] == "solo" and not re.fullmatch(r"mode_single_(1[0-9]|20)", mode or "")):
        raise ValueError("模式不符或无法识别，仅支持独立 N10–N20 和联合模拟")
    if type(rnd) is not int or rnd < 1:
        raise ValueError("无法确认当前整备回合")
    if not req.get("commander") or not commander:
        raise ValueError("未确认本局指挥官，请重新检测")
    for key, label, value in (("modeId", "规程", mode), ("round", "回合", rnd),
                              ("stageId", "地图", obs["match"].get("stageId")),
                              ("commander", "指挥官", commander)):
        if req.get(key) is not None and req[key] != value:
            raise ValueError(label + "已变化或无法复核，请重新检测")


class Report:
    def __init__(self, directory, req):
        self.directory = directory
        self.done = False
        self.error = None
        self.supply_stop = None
        self.supply_observation = None
        self.standard_wait = (req.get("device") == "adb" and req.get("token") == "127.0.0.1:16384"
                              and req.get("mode") == "joint" and req.get("start") == "jointBriefing")
        self.protected_ids = set()
        self.doc = dict(session=req["session"], style=req.get("style"), device=req.get("device"),
                        clientVersion=req.get("clientVersion"), buildId=req.get("buildId"),
                        mode=req.get("mode"), pid=os.getpid(),
                        round=None, inferMs=None, actions=0, biases=0, rewardBiases=0)
        if "runId" in req:
            self.doc["runId"] = req["runId"]
        if req.get("mode") == "training" or req.get("start") == "trainingLesson":
            self.doc["model"] = "入门引导"
        else:
            self.doc.update(model="AlphaArk 待加载", alphaModelLoaded=False)
            # Keep an error report available for malformed requests. launch()
            # performs mandatory validation before any device initialization.
            with contextlib.suppress(ValueError):
                desktop_alpha.pending(self, desktop_alpha.select(req))
        if req.get("mode") == "joint":
            self.doc["readyEvidence"] = "same-round-v1"
            self.doc["candidateChanges"] = 0
            self.doc.update(tacticPicks=0, tacticHandoffs=0, supplyPicks=0, supplyHandoffs=0)
        if req.get("reverse") is True:
            self.doc.update(reverse=True, reverseSummary="等待第一轮整备", reverseTrades=0, reverseNet=0)

    def record_style(self, check):
        if not check or not check.get("style"):
            return
        # A pivot changes the core list, so keep separate counts for each strategy.
        by_style = self.doc.setdefault("styleStats", {})
        counts = by_style.setdefault(check["style"], {})
        kind = check["kind"]
        counts[kind] = counts.get(kind, 0) + 1
        if check.get("coreSold"):
            counts["lastSold"] = check["coreSold"]
        labels = (("no_core", "未见核心"), ("no_same_cost", "无同价核心"),
                  ("original_core", "模型已选核心"), ("other_guard", "保留原选择"),
                  ("item", "道具"), ("unknown", "卡牌未核实"), ("switched", "改购"))
        parts = [label + " " + str(counts[k]) for k, label in labels if counts.get(k)]
        if check.get("unavailableCore"):
            parts.insert(0, "常规商店缺少 " + "、".join(check["unavailableCore"]))
        if counts.get("lastSold"):
            parts.append("最近售出核心 " + counts["lastSold"])
        self.doc["styleSummary"] = " · ".join(parts)

    def write(self, state, message, **changes):
        self.doc.update(state=state, message=message, **changes,
                        updatedAt=datetime.datetime.now().astimezone().isoformat(timespec="milliseconds"))
        temp = self.directory / "status.tmp"
        temp.write_text(json.dumps(self.doc, ensure_ascii=False), encoding="utf-8")
        # A short-lived Windows reader may be holding the destination open.
        for attempt in range(6):
            try:
                temp.replace(self.directory / "status.json")
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(.02)

    def observe(self, row):
        if self.doc.get("mode") == "joint":
            from desktop_ready_failure import observe
            observe(self.doc, row)
        self.supply_observation = None
        kind = row.get("decision")
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        if kind == "tactic draft" and result.get("tacticTiming"):
            self.doc["tacticPicks"] = self.doc.get("tacticPicks",0)+1
        if kind == "tactic handoff":
            self.doc["tacticHandoffs"] = self.doc.get("tacticHandoffs",0)+1
            from desktop_draft import clear_tactic_progress
            clear_tactic_progress(self, row, result)
        if kind == "supply draft" and result.get("supplyTiming"):
            self.doc["supplyPicks"] = self.doc.get("supplyPicks",0)+1
        if kind == "supply handoff":
            self.doc["supplyHandoffs"] = self.doc.get("supplyHandoffs",0)+1
        proof = row.get("moveProof") or {}
        if kind == "deployment unverified":
            self.doc["unverifiedDeployments"] = self.doc.get("unverifiedDeployments",0)+1
        if (kind == "prep" and proof.get("guarded") is True and proof.get("gesture") is True
                and result.get("submitted") is True and proof.get("id")
                and proof.get("id") == proof.get("targetId")
                and proof.get("observedRound") == row.get("round") == proof.get("afterRound")
                and type(proof.get("count")) is int and proof.get("observedAfterCount") == proof["count"] + 1):
            self.doc["verifiedDeployments"] = self.doc.get("verifiedDeployments",0)+1
        review = result.get("facingReview") or {}
        if kind in ("prep start", "holdings refresh") and review.get("changed"):
            self.doc["facingConflicts"] = self.doc.get("facingConflicts", 0) + review["changed"]
        facing = row.get("facingGuard") or result.get("facingGuard") or {}
        blocked = facing.get("blocked") in ("move", "layout")
        if blocked and kind == "prep":
            self.doc["facingBlocked"] = self.doc.get("facingBlocked", 0) + 1
        if kind == "prep cutoff":
            self.doc["cutoffs"] = self.doc.get("cutoffs", 0) + 1
        if kind == "starting battle":
            self.doc["prepMs"] = (row.get("result") or {}).get("activePrepMs")
            self.doc["readyRounds"] = self.doc.get("readyRounds", []) + [row.get("round")]
            timing = row.get("readyTiming") or {}
            before, elapsed = timing.get("beforeSec"), timing.get("elapsedMs")
            if self.doc.get("mode") == "joint" and type(before) in (float, int) and type(elapsed) is int and elapsed > 0:
                margin = round(before - elapsed / 1000, 3)
                self.doc["minReadyMarginSec"] = min(margin, self.doc.get("minReadyMarginSec", margin))
                self.doc["timedReady"] = self.doc.get("timedReady", 0) + 1
        if kind == "ready unverified":
            self.doc["unverifiedReady"] = self.doc.get("unverifiedReady", 0) + 1
            self.write("running", "本轮就绪未能确认，请检查游戏画面", round=row.get("round"))
            return
        if kind == "prep" and row.get("preferenceSkipped") == "merge_budget":
            self.doc["skippedMergeBias"] = self.doc.get("skippedMergeBias", 0) + 1
        if kind == "prep" and (row.get("alphaArk") or {}).get("candidateGuard"):
            self.doc["candidateChanges"] = self.doc.get("candidateChanges", 0) + 1
        if kind == "prep" and (row.get("alphaArk") or {}).get("openingGuard"):
            self.doc["openingMoves"] = self.doc.get("openingMoves", 0) + 1
        if kind == "prep" and row.get("mergeWindow"):
            self.doc["mergeWindows"] = self.doc.get("mergeWindows", 0) + 1
        if ((row.get("coreGuard") or {}).get("status") == "confirmed" and row.get("commandId")
                and row["commandId"] not in self.protected_ids):
            self.protected_ids.add(row["commandId"])
            self.doc["protected"] = self.doc.get("protected", 0) + 1
        if row.get("decisionSource") in ("clock", "scan-clock", hand_guard.SOURCE, desktop_shop_window.EQUIP_CLOCK) and kind == "prep":
            guarded = row.get("handGuard")
            if not guarded or guarded.get("status") == "confirmed":
                self.doc["earlyReady"] = self.doc.get("earlyReady", 0) + 1
                if guarded:
                    self.doc["handGuardReady"] = self.doc.get("handGuardReady", 0) + 1
        if "timeLeftSec" in row:
            self.doc["decisionLeftSec"] = row["timeLeftSec"]
        if kind == "stop":
            self.error = row.get("error")
            if (row.get("screen") == "equipmentSelection" and isinstance(self.error, str)
                    and self.error.startswith("道具补给")):
                self.supply_stop = self.error
            return
        if kind == "match end":
            result = row.get("result")
            result = result if isinstance(result, dict) else {}
            outcome = result.get("outcome")
            passed = result.get("passedRounds")
            self.doc.update(outcome=outcome if outcome in ("completed", "interrupted") else "unknown",
                            passedRounds=passed if type(passed) is int and passed >= 0 else None)
            if type(row.get("round")) is int:
                self.doc["round"] = row["round"]
            self.done = True
            return
        messages = {"match start": "已接管本局开局", "match attached": "已接管本局", "prep start": "正在整备",
                    "waiting for battle result": "正在战斗", "starting battle": "正在就绪",
                    "prep cutoff": "整备时间已到，等待下一次识别"}
        if kind == "prep" and "result" in row:
            self.doc["actions"] += 1
            self.doc["inferMs"] = row.get("inferMs")
            self.record_style(row.get("styleCheck"))
            message = "正在整备"
            if (row.get("decisionSource") == "style" and isinstance(row["result"], dict)
                    and row["result"].get("submitted") is True):
                self.doc["biases"] += 1
                message = "按流派优先购买 " + row["preferredName"]
            elif row.get("decisionSource") == "shop-guard":
                message = ("已阻止重复购卡并就绪" if result.get("submitted") is True
                           and result.get("startedRound") == row.get("round") else "已阻止重复购卡，请核对就绪状态")
            elif blocked:
                receipt = result.get("ready") or result
                message = ("朝向冲突，已保留阵容并就绪" if receipt.get("submitted") is True
                           and receipt.get("startedRound") == row.get("round") else "朝向冲突，未核实就绪，请检查游戏画面")
            elif row.get("decisionSource") == desktop_shop_window.EQUIP_CLOCK:
                message = "整备时间缩短，已跳过装备，优先就绪"
            elif row.get("decisionSource") in ("clock", "scan-clock", hand_guard.SOURCE):
                message = "整备倒计时，优先就绪"
                if row.get("handGuard"):
                    if row["handGuard"]["status"] != "confirmed":
                        message = "满手牌保护未确认就绪，请检查游戏画面"
                    elif row["decisionSource"] == hand_guard.SOURCE:
                        message = "手牌已满，拟态物质无法确认合成，已就绪"
                    else:
                        message = "手牌已满，领奖复核时间不足，已就绪"
            elif row.get("decisionSource") == economy.SOURCE:
                detail = row.get("economyClock") or {}
                message = "提前布阵未能确认，请检查游戏画面"
                if detail.get("status") == "confirmed":
                    self.doc["earlyLayout"] = self.doc.get("earlyLayout", 0) + 1
                    message = "提前结束整备，已确认就绪"
                    if detail.get("shortCompleted"):
                        self.doc["shortLayouts"] = self.doc.get("shortLayouts", 0) + 1
                        message = "已完成短布阵并就绪"
        elif kind == "recruitment reward" and row.get("decisionSource") == "style_reward":
            receipt = (row.get("result") or {}).get("receipt") or {}
            if (receipt.get("submitted") is not True or receipt.get("kind") != "chess"
                    or receipt.get("price") != 0 or receipt.get("round") != row.get("round")
                    or not row.get("preferredId") or receipt.get("id") != row["preferredId"]
                    or receipt.get("slot") != row["command"]["slot"]):
                return
            self.doc["rewardBiases"] += 1
            message = "按流派免费招募 " + row["preferredName"]
        elif kind == "prep recovery":
            self.doc["recoveries"] = self.doc.get("recoveries", 0) + 1
            reason = (row.get("result") or {}).get("reason")
            if reason == "deployment_not_sent":
                self.doc["keptRosterReady"] = self.doc.get("keptRosterReady",0) + 1
            if reason == "shop_confirmation":
                self.doc["shopInterruptions"] = self.doc.get("shopInterruptions", 0) + 1
            messages = {"shop_preflight": ("干员姓名未核实，未点击购买，重新读取商店" if result.get("operatorNameUnverified")
                                           else "干员已满，未点击购买，重新核对手牌" if result.get("operatorFull")
                                           else "购卡前校验未通过，未点击，重新读取商店"),
                        "deployment_not_sent": "未拖动手牌，已复核在场人数并保留阵容就绪",
                        "shop_confirmation": ("未确认卡牌到账，复核满员后已就绪" if result.get("continuation") == "ready"
                                              else "未收到选卡确认，正在重读棋盘、手牌和道具"),
                        "rank_unverified": "干员精英状态不明，已核对部署并保留阵容就绪",
                        "layout_picker_missing": "调阵方向未确认，重新读取棋盘",
                        "hand_sale_mismatch": "出售前发现手牌不符，未点击出售，正在复核"}
            message = messages.get(reason, "方向选择未打开，重新读取棋盘")
        elif kind == "holdings refresh" and result.get("shopReconciled") is True:
            self.doc["shopReconciled"] = self.doc.get("shopReconciled", 0) + 1
            message = "棋盘、手牌和道具已核对，继续整备"
        elif kind == "deployment unverified":
            if row.get("readyRequested") is True:
                message = "保留阵容后的就绪回执待核对，正在退出"
            elif (self.doc.get("readyInterruption") or {}).get("stage") == "distinct_frame":
                message = "未取得两张独立且一致的整备画面，未拖动或请求就绪"
            else:
                message = ("部署未核实，等待复核棋盘，未重复拖动" if proof.get("guarded")
                           else "部署前画面未核实，未拖动")
        elif kind in messages:
            message = messages[kind]
        else:
            return
        self.write("running", message, round=row.get("round"))

    def finish(self):
        label = {"completed": "本局已完成", "interrupted": "本局中断",
                 "unknown": "本局已结算，结果未识别"}[self.doc["outcome"]]
        passed = self.doc["passedRounds"]
        progress = f"，通过 {passed} 回合" if passed is not None else ""
        self.write("done", f"{label}{progress}，未开启下一局")


class Guard:
    def __init__(self, req, directory):
        self.pc = req["device"] == "pc"
        self.token = req["token"]
        self.event = threading.Event()
        self.reason = None
        self._owner_lock = threading.Lock()
        self._owner_handle = None
        self.stop_channel = None
        marker = "STOP-PC" if self.pc else "STOP-MUMU"
        self.markers = (directory / "STOP", ROOT / ".runtime" / marker)

    def _poll_stop_channel(self):
        channel = self.stop_channel
        if channel is None:
            return
        try:
            if not channel.signaled():
                return
            reason = "已收到停止请求"
        except OSError:
            reason = "无法核对停止通道，已停止接管"
        self.reason = self.reason or reason
        self.event.set()

    def bind_stop_channel(self, req, resources):
        from desktop_stop_channel import StopChannel
        channel = self.stop_channel = StopChannel(req)
        resources.callback(channel.close)
        self._poll_stop_channel()
        if not self.event.is_set():
            # Independent of the foreground, filesystem and ADB watchdogs.
            watcher = threading.Thread(target=self.watch, args=(self._poll_stop_channel, .05), daemon=True)
            watcher.start()
            resources.callback(watcher.join)
            resources.callback(self.event.set)

    def check(self):
        self._poll_stop_channel()
        if not self.reason and any(marker.exists() for marker in self.markers):
            self.reason = "已收到停止请求"
            self.event.set()
        # On PC, a focus change between watchdog polls must veto this input
        # even if focus returns before the next poll. Never block here on ADB.
        focus = getattr(self, "foreground", None)
        if self.pc and focus is not None and not self.event.is_set():
            try:
                focus()
            except Exception as exc:
                self.reason = self.reason or str(exc)
                self.event.set()
        # The idle watchdog can be half a second behind the UI. Recheck the
        # original process synchronously at the input gate, without waiting.
        if not self.event.is_set():
            self._check_owner()
        # Focus, file and owner probes may outlast one watchdog period.
        self._poll_stop_channel()
        if self.event.is_set():
            raise RuntimeError(self.reason or "已停止")

    def _check_owner(self):
        # Other input and foreground checks can outlive the owner watcher.
        # Keep the zero-time wait and handle retirement mutually exclusive.
        with self._owner_lock:
            if self._owner_handle is None:
                return
            import _winapi
            try:
                if _winapi.WaitForSingleObject(self._owner_handle, 0) == _winapi.WAIT_TIMEOUT:
                    return
                reason = "桌面助手已退出，已停止接管"
            except OSError:
                reason = "无法核对桌面助手状态，已停止接管"
            self.reason = self.reason or reason
            self.event.set()
            raise RuntimeError(self.reason)

    def watch(self, check, interval):
        while not self.event.wait(interval):
            try:
                check()
            except Exception as exc:
                self.reason = self.reason or str(exc)
                self.event.set()

    @contextlib.contextmanager
    def watch_owner(self, pid, created):
        """Wait on the original UI process, even when UAC changes the direct parent."""
        import _winapi
        if type(pid) is not int or not 0 < pid <= 0xffffffff or pid == os.getpid():
            raise ValueError("桌面助手进程编号无效，未接管")
        if type(created) is not int or created <= 0:
            raise ValueError("缺少桌面助手启动时间，请重新读取本局")
        try:
            # SYNCHRONIZE and PROCESS_QUERY_LIMITED_INFORMATION. Query and
            # monitor one handle so a reused PID cannot impersonate the UI.
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | 0x1000, False, pid)
        except OSError as exc:
            raise RuntimeError("无法确认桌面助手仍在运行，未接管") from exc

        try:
            try:
                actual = desktop_control.created_at(handle)
            except OSError as exc:
                raise RuntimeError("无法核对桌面助手的启动时间，未接管") from exc
            if actual != created:
                raise RuntimeError("原桌面助手进程已变化，未接管，请重新读取本局")
            with self._owner_lock:
                self._owner_handle = handle
            self._check_owner()
            watcher = threading.Thread(target=self.watch, args=(self._check_owner, .5), daemon=True)
            watcher.start()
            try:
                yield
            finally:
                self.event.set()
                watcher.join()
        finally:
            self.event.set()
            with self._owner_lock:
                self._owner_handle = None
            _winapi.CloseHandle(handle)

    def start(self, report, adb):
        self.check()
        if self.pc:
            import ctypes
            from ctypes import wintypes
            from harness.screen.device.win32 import TARGET, selected_window, user, window_pid, windows
            user.SetProcessDPIAware()
            if self.token not in windows().values():
                raise ValueError("所选明日方舟窗口已变更")
            if not ctypes.windll.shell32.IsUserAnAdmin():
                raise ValueError("PC 前台输入需要系统授权")
            os.environ[TARGET] = self.token
            handle, pid = selected_window()
            hwnd = wintypes.HWND(handle)

            def foreground():
                if (window_pid(hwnd) != pid or user.IsIconic(hwnd)
                        or user.GetForegroundWindow() != handle):
                    raise RuntimeError("游戏窗口已失焦或变更，已停止")

            report.write("starting", "请在 10 秒内将所选游戏窗口切到前台")
            deadline = time.monotonic() + 10
            while user.GetForegroundWindow() != handle and time.monotonic() < deadline:
                self.check()
                time.sleep(.1)
        else:
            from ladder_adb import foreground as android_foreground

            def foreground():
                current = android_foreground(adb, self.token)
                resumed = [s for s in current.splitlines() if b"topResumedActivity=" in s]
                if len(resumed) != 1 or b" com.hypergryph.arknights/" not in resumed[0]:
                    raise RuntimeError("模拟器当前前台不是官服明日方舟，已停止")

        self.foreground = foreground
        if not self.pc:
            foreground()
        self.check()
        # Device checks may wait for ADB. Always poll stop files separately.
        watches = [(self.check, .1)]
        if not self.pc:
            watches.append((foreground, .5))
        for fn, interval in watches:
            threading.Thread(target=self.watch, args=(fn, interval), daemon=True).start()


class DesktopLive(PrepLink):
    """Mixin placed before ArkHarness.Live in the per-process class."""
    _biased_round = None
    squad10 = None
    pivot = None
    reverse = None
    _pc_attach_clock = None
    _pc_probe_deadline = None

    def _check_pc_attach_clock(self, rnd):
        # A changed OCR round would make GameState.arm_prep_clock start a
        # whole new budget. Check before either the timer or Live.io_read
        # can write that round, including Python's True == 1 case.
        state, game, mode, stage, expected, ceiling = self._pc_attach_clock
        if (self.state is not state or type(state.game) is not int or state.game != game
                or state.mode_id != mode or state.stage_id != stage or state.reconnecting
                or any(type(r) is not int or r != expected for r in (rnd, state.round, state.clock_round))
                or type(state._deadline) not in (int, float) or not isfinite(state._deadline)
                or state._deadline > ceiling):
            raise RuntimeError("PC 接管后的整备回合或时限已变化，已停止接管，请重新检测")

    def _pc_attach_hud(self, action="read"):
        snap = self._observation
        self._check_pc_attach_clock(snap.get("round"))
        if (snap.get("screen") != "preparation" or snap.get("canReady") is not True
                or snap.get("prepSeconds") is not None and type(snap["prepSeconds"]) is not int):
            raise RuntimeError("PC 接管后的整备画面或倒计时异常，已停止接管")
        self.state.check_prep_time(action)

    def io_shop_entry(self, entry):
        if self._pc_attach_clock is not None:
            self._pc_attach_hud(entry)
        return super().io_shop_entry(entry)

    def _read_checked(self, screen_tasks, entry):
        # ReadScreen, ReadRoster and the first post-attach shop run on
        # separate captures. Never trust a previous portrait or stage hint.
        if self._pc_probe_deadline is not None and (
                entry == "Screen.ReadPreparation" and self._pc_attach_clock is not None or
                entry in ("ReadScreen", "Screen.ReadRoster") and self.facts.get("start") == "attach"):
            from desktop_pc_stage import verify_identity
            with verify_identity(self.reader, self.req):
                return super().read_observation(screen_tasks=screen_tasks, entry=entry)
        return super().read_observation(screen_tasks=screen_tasks, entry=entry)

    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        if self._pc_attach_clock is not None and entry == "Screen.ReadPreparation":
            self._pc_attach_hud()
            observed = self._read_checked(screen_tasks, entry)
            self._pc_attach_hud()
            match = observed["match"]
            self._check_pc_attach_clock(match.get("round"))
            if (observed["config"].get("modeId") != self.state.mode_id
                    or match.get("stageId") not in (None, self.state.stage_id)
                    or observed["self"].get("canReady") is not True):
                raise RuntimeError("PC 接管后的商店与本局整备画面不一致，未更新阵容")
            self._pc_attach_clock = None
            self._pc_probe_deadline = None
            return observed
        if self.reverse is None or entry!="Screen.ReadPreparation":
            return self._read_checked(screen_tasks, entry)
        self.reverse.free_view=self.reverse.paid_view=None
        with desktop_reverse.fresh_price(self.reader) as free:
            observed=super().read_observation(screen_tasks=screen_tasks,entry=entry)
        if free==[0]:
            self.reverse.free_view=observed
        elif free==[1]:
            self.reverse.paid_view=observed
        return observed

    def _refresh(self, action, st):
        if self.reverse is None or self.row.get("decisionSource")!=desktop_reverse.SOURCE:
            return super()._refresh(action,st)
        from harness.screen.shop import change_shop
        self.guard.check()
        cost=self.reverse.pending["price"]
        if (self.reverse.free_view if cost==0 else self.reverse.paid_view) is not self.observed:
            raise RuntimeError("倒转刷新缺少当前价格")
        self.reverse.free_view=self.reverse.paid_view=None
        key=(self.state.round,st["self"]["shop"]["level"],st["self"]["funds"])
        with desktop_reverse.fresh_price(self.reader,click=(self,key,cost)) as confirmed:
            receipt=change_shop(self.tasker,self.reader,"refresh")
        if confirmed!=[cost]:
            raise RuntimeError("倒转刷新未核实本次价格")
        if cost==0:
            self.state.tactic_free_refreshes=max(0,self.state.tactic_free_refreshes-1)
        return receipt
    clock = None
    _uncertain_attach_round = None
    _ready_started = None
    _ready_timing = None
    _defer_core_guard = False
    _briefing_armed = False

    def _connect(self):
        # This is the only point at which capture can fall back. The session
        # has not yet submitted a game action. Never retry a gesture.
        self.guard.check()
        try:
            super()._connect()
        except (RuntimeError, OSError) as exc:
            if not self.a.use_mumu:
                raise
            self.guard.check()
            self.a.use_mumu = False
            self.report.write("starting", "增强截图初始化失败，切回 ADB",
                              captureFallback=type(exc).__name__)
            super()._connect()
        self.guard.check()
        capture = "win32" if self.guard.pc else "mumu" if self.a.use_mumu else "adb"
        if self.a.multi:
            self.tasker.screen_recognizers.desktop_dispatch_required = True
            if self.guard.pc:
                self.tasker.screen_recognizers.desktop_pc_controller = self.controller
                import desktop_pc_settle
                import desktop_pc_stage
                import desktop_pc_timer
                self.report.doc["pcStageGuard"] = desktop_pc_stage.install(self.reader)
                self.report.doc["pcTimerGuard"] = desktop_pc_timer.install(self.tasker.screen_recognizers.resource)
                desktop_pc_settle.install(self)
            import desktop_joint
            import desktop_read_timing
            self.report.doc["scanBudget"] = desktop_joint.install(self.tasker.screen_recognizers.resource)
            self._equip_ready_route = desktop_shop_window.install(self.tasker.screen_recognizers.resource)
            self.report.doc["equipmentReadyRoute"] = self._equip_ready_route
            desktop_read_timing.install(self)
            import desktop_text
            self.report.doc.update(desktop_text.warm_joint(self.tasker, pc=self.guard.pc))
            self.guard.check()
        self.report.write("starting", "正在复核本局和指挥官", capture=capture)

    def run(self, games, **kw):
        if (self.a.start != "attach" or self.a.multi != (self.req["mode"] == "joint")
                or games != 1 or self.a.loop or self.a.restart
                or self.backend.capabilities.adapter != "alpha-ark"):
            raise ValueError("控制器配置与单局请求不一致")
        self.guard.check()
        self.report.write("starting", "正在复核整备界面和规程")
        if (self.clock is not None and self.backend.worker is None
                and not hasattr(self.backend.policy, "preparation")):
            from harness.adapters.alpha import SOURCE
            # AlphaBackend.close owns this one per-session worker as usual.
            self.backend.worker = start_layout_worker(self.newsim_engine, SOURCE, self.backend.policy.checkpoint.parent)
        if desktop_briefing.requested(self.req):
            desktop_briefing.wait_for_briefing(self)
        try:
            with desktop_rack_layout.monitor(self):
                return super().run(1, **kw)
        finally:
            if self.a.multi:
                from desktop_ready_dispatch import drain
                drain(getattr(getattr(self, "tasker", None), "screen_recognizers", None))

    def command_band(self):
        from desktop_portrait import identify_commander
        from harness.core.errors import Stop
        band = identify_commander(self.tasker, self.guard.pc)
        if not band:
            raise Stop("无法复核当前指挥官头像，请确认整备页无遮挡后重新读取。")
        return band

    def io_snapshot(self):
        from desktop_phase_watch import verify_waiting
        self.guard.check()
        super().io_snapshot()
        verify_waiting(self)
        scene = self.facts["screen"]
        if self._briefing_armed:
            if scene != "briefing" or not self.facts.get("noMode") or not self.facts.get("multi"):
                raise ValueError("联合简报已变化，未执行操作")
            self.facts["start"] = "current"
            return
        attaching = self.facts["start"] == "attach"
        if attaching:
            self._pc_probe_deadline = _pc_probe_ceiling(self.req, self.req.get("round"))
        if scene == "operatorDetails" and self.a.multi and self.req.get("mode") == "joint":
            # Never fall through to Live.OperatorDetails -> Shop.SetView.
            # Its generic JumpBack close may click a lingering panel repeatedly.
            import desktop_operator_details as details
            expected = self.req.get("round") if attaching else self.state.round
            self._operator_deadline = None
            if not details.recover(self):
                if not attaching:
                    raise ValueError(details.MANUAL)
                self.report.write("running", details.MANUAL)
            self.guard.check()
            super().io_snapshot()
            self.guard.check()
            scene = self.facts["screen"]
            if (scene != "preparation" or type(self._observation.get("round")) is not int
                    or self._observation["round"] != expected or self._observation.get("canReady") is not True):
                raise ValueError(details.MANUAL)
            if not attaching:
                self.start_prep_timer(expected, self._snapshot_at, max(0, self._operator_deadline - self._snapshot_at))
                self.state.check_prep_time("operator details")
                self._operator_deadline = None
        if attaching:
            # Live.Takeover can otherwise watch a different round and close panels.
            if scene != "preparation":
                raise ValueError("请在本局整备界面重新检测并启动")
            before = self.read_observation(entry="ReadScreen")
            self._verified_band = self.command_band()
            check_match(self.req, before, self._verified_band, self.multi_modes)
            if self._pc_probe_deadline is not None:
                # The engine has not selected its mode yet. Use the mode just
                # verified from the read-only screen, not a requested hint.
                mode = self.reader.mode_records.get(before["config"]["modeId"]) or {}
                self._pc_probe_deadline, _ = self._attach_budget(before["match"]["round"], mode)
            self.guard.check()
        if scene in {"privateRoom", "briefing", "entrance", "multiEntrance", "lobby",
                     "gameHome", "title", "difficultySelection", "squadSelection", "strategySelection"}:
            raise ValueError("已离开对局，禁止继续或开新局")

    def io_phase(self):
        desktop_phase_watch.before_phase(self)
        return super().io_phase()

    def io_attach_state(self):
        check_match(self.req, self._attach_observation, self._verified_band, self.multi_modes)
        self.guard.check()
        super().io_attach_state()

    def _attach_budget(self, rnd, mode):
        # A passive reread can fill a gap. It never restarts the clock.
        self.guard.check()
        snap = self._observation
        seconds = snap.get("prepSeconds")
        if (seconds is None and snap.get("screen") == "preparation"
                and snap.get("canReady") is True and type(snap.get("round")) is int and snap["round"] == rnd):
            # One passive re-read for missing digits. Keep the original
            # timestamp so another capture cannot extend this round.
            if self.observe() != "preparation":
                raise ValueError("复核倒计时期间画面已变化，未打开对局信息")
            self.guard.check()
            snap = self._observation
            seconds = snap.get("prepSeconds")
        limit = mode.get("rounds", {}).get(str(rnd), {}).get("prepTime")
        if (snap.get("screen") != "preparation" or snap.get("canReady") is not True
                or type(snap.get("round")) is not int or snap["round"] != rnd
                or type(limit) is not int or not 0 < limit <= 215
                or type(seconds) is not int or not 0 <= seconds <= limit):
            raise ValueError("无法核实接管时的多人整备倒计时，未打开对局信息")
        deadline = self._snapshot_at + seconds
        probe = _pc_probe_ceiling(self.req, rnd)
        if probe is not None:
            deadline = min(deadline, probe, self._pc_probe_deadline or probe)
        panel = getattr(self, "_operator_deadline", None)
        if panel is not None:
            deadline = min(deadline, panel)
        now = time.perf_counter()
        if not self._snapshot_at <= now < deadline - 5:
            raise ValueError("接管时整备余量不足，未打开对局信息，请手动就绪")
        return deadline, seconds

    def io_attach_roster(self, entry):
        if self._pc_probe_deadline is not None:
            # Screen.ReadRoster can enter Scene.Navigate before Attach.Info.
            # Recheck after the native attach has allocated a new GameState.
            self.guard.check()
            now = time.perf_counter()
            if not self._snapshot_at <= now < self._pc_probe_deadline - 5:
                raise ValueError("接管时整备余量不足，未进入阵容读取，请手动就绪")
        return super().io_attach_roster(entry)

    def io_attach_info(self):
        if self.clock is not None:
            # Roster OCR may already have spent the budget.
            rnd = self.state.round
            deadline, seconds = self._attach_budget(rnd, self.gd.mode)
            self.start_prep_timer(rnd, self._snapshot_at, min(seconds, deadline - self._snapshot_at))
            self.guard.check()
            remaining = self.prep_deadline()
            if (type(remaining) not in (int, float) or not isfinite(remaining)
                    or remaining > deadline or remaining - time.perf_counter() <= 5):
                raise ValueError("接管时整备余量不足，未打开对局信息，请手动就绪")
            if self.req.get("device") == "pc":
                s = self.state
                self._pc_attach_clock = (s, s.game, s.mode_id, s.stage_id, rnd, remaining)
                self._check_pc_attach_clock(rnd)
        return super().io_attach_info()

    def io_attach_finish(self):
        if self.req.get("commander") and self.req["commander"] != self.state.band_id:
            raise ValueError("指挥官不一致，请重新检测")
        if (self.style.get("main") in self.gd.mode_inactive_bonds
                or policy.blocked_main(self.style, self.gd.raw["bonds"], self.state.incomplete_bonds)):
            raise ValueError("所选流派的主盟约已禁用，请重新选择")
        if self.clock is not None:
            # A full round's nominal duration is unsafe on a mid-round attach.
            self._uncertain_attach_round = self.state.round
        super().io_attach_finish()
        if (self.req.get("mode") == "joint" and self.req.get("modeId") == desktop_briefing.STANDARD
                and self.req.get("token") == "127.0.0.1:16384" and "start" not in self.req):
            from desktop_mumu_supply_view import bind_attachment
            bind_attachment(self)

    def start_prep_timer(self, rnd, entered_at, remaining=None):
        if self._pc_attach_clock is not None:
            state, game, mode, stage, old, _ = self._pc_attach_clock
            # A native cutoff can reach Battle.WaitBattle before the first
            # shop read. Its verified next-prep link owns that transition.
            link = getattr(self, "_desktop_after_battle", None) or self._desktop_first_prep
            if (self.state is state and state._deadline is None and not state.reconnecting
                    and type(state.game) is int and (state.game, state.mode_id, state.stage_id) == (game, mode, stage)
                    and all(type(r) is int and r == old for r in (state.round, state.clock_round))
                    and type(rnd) is int and rnd == old + 1 and rnd <= 15
                    and isinstance(link, tuple) and len(link) in (4, 5)
                    and type(link[0]) is int and type(link[2]) is int and link[:3] == (game, mode, rnd)):
                self._pc_attach_clock = None
                self._pc_probe_deadline = None
            else:
                self._check_pc_attach_clock(rnd)
        if self.clock is not None and remaining is not None:
            limit = self.gd.mode["rounds"].get(str(rnd), {}).get("prepTime")
            if type(remaining) not in (int, float) or not limit or not 0 <= remaining <= limit:
                remaining = None
        super().start_prep_timer(rnd, entered_at, remaining)
        if self._pc_attach_clock is not None:
            self._check_pc_attach_clock(rnd)
            self._pc_attach_clock = (*self._pc_attach_clock[:-1], self.state._deadline)
        if self.clock is not None and self._uncertain_attach_round == rnd and remaining is not None:
            self._uncertain_attach_round = None

    def prep_deadline(self):
        if self.clock is not None and (self._uncertain_attach_round == self.state.round
                                      or self.state.clock_round != self.state.round):
            return None
        return self.state._deadline

    def _joint_ready_bounds(self):
        """Keep the current round's ceiling even before an attached HUD is trusted.

        The ceiling alone cannot authorize an input. Both Ready captures still
        need their own countdown and may only shorten this bound. In particular
        it must never become an economy budget on a mid-round attach.
        """
        state = self.state
        deadline = getattr(state, "_deadline", None)
        if (self.clock is None or type(state.round) is not int or type(getattr(state, "clock_round", None)) is not int
                or state.clock_round != state.round or type(deadline) not in (int, float)
                or not isfinite(deadline)):
            raise RuntimeError("多人整备未绑定本回合时限，未提交多人就绪")
        mode = getattr(getattr(self, "gd", None), "mode", {})
        limit = mode.get("rounds", {}).get(str(state.round), {}).get("prepTime")
        if type(limit) is not int or not 0 < limit <= 215 or deadline - time.perf_counter() > limit:
            raise RuntimeError("多人整备时限超出本回合范围，未提交多人就绪")
        return deadline, limit

    def no_opening(self, *args, **kwargs):
        raise ValueError("仅接管当前局，禁止另开、匹配或放弃")

    io_enter_briefing = io_begin = io_multi_launch = io_interrupt = no_opening

    def io_multi_briefing(self):
        if not self._briefing_armed:
            self.no_opening()
        from harness.screen.navigation import briefing
        desktop_briefing.confirm_standard(self, super().io_multi_briefing, briefing)

    def io_joint_commander(self):
        from desktop_opening import joint_commander
        return joint_commander(self)

    def io_phase_entry(self, entry, override=None):
        if entry == "Scene.ExitResult" and self.facts.get("limit"):
            self.facts["phaseNode"] = "Live.Done"
            return
        if entry == "Multi.PrivateOpen" and self._briefing_armed and self.facts.get("screen") == "briefing":
            # Already at the briefing. Never execute the private-room navigation node.
            self.facts["phaseNode"] = "Joint.Briefing"
            return
        if (entry in ("Entry.LiveSquad", "Entry.LivePreparation")
                and self.req.get("start") == "jointBriefing" and self.facts.get("multi")
                and self.state.mode_id == desktop_briefing.STANDARD
                and (self.state.pending_opening or {}).get("modeId") == desktop_briefing.STANDARD):
            self.guard.check()
            return super().io_phase_entry(entry, override)
        if entry == "Multi.PrivateOpen" or entry.startswith("Entry."):
            self.no_opening()
        # A phase task may open a panel before the next watchdog tick.
        self.guard.check()
        super().io_phase_entry(entry, override)

    def log(self, row):
        if self.clock is not None:
            from desktop_move_guard import observe_move_log
            observe_move_log(self, row)
        if row.get("decision") == "ready unverified":
            from desktop_ready_failure import matches
            failure = getattr(self, "_ready_failure", None)
            if (failure and self.state.round == row.get("round") and
                    matches(failure, self.state.game, row.get("round"), self.state.mode_id)):
                row["readyFailure"] = dict(failure)
                # Keep rejected clock samples out of the five-field failure
                # contract and out of every successful receipt.
                sample = getattr(self, "_failed_ready_hud", None)
                if sample is not None and sample[0] is failure:
                    row["rejectedHud"] = dict(sample[1])
                settle = getattr(self, "_failed_ready_settle", None)
                if settle is not None:
                    row["rejectedPcSettle"] = dict(settle)
        if desktop_phase_watch.is_break(row):
            if row.get("decision") != "stop":
                self._supply_attached = None
            desktop_phase_watch.interrupt(self, row)
        if row.get("decision") == "match start" and self.req.get("start") == "jointBriefing":
            if not self.state.band_id or self.state.mode_id != desktop_briefing.STANDARD:
                raise ValueError("未能确认标准模拟指挥官")
            choice = getattr(self, "_briefing_choice", None)
            if (not choice or choice["requested"] != self.req["style"] or choice["chosen"] != self.style["id"]
                    or row["action"].get("mode") != self.state.mode_id):
                raise ValueError("开局流派与已核实的标准简报不一致")
            row["action"]["styleSelection"] = dict(choice)
            self.req.update(commander=self.state.band_id, modeId=self.state.mode_id)
            self.report.doc.update(commander=self.state.band_id, modeId=self.state.mode_id)
        economy.observe(self, row)
        hand_guard.observe(self, row)
        observe_core_guard(self, row)
        if self.clock is not None:
            desktop_final_guard.observe(self, row)
        if row.get("decision") == "starting battle" and self._ready_started:
            start, left = self._ready_started
            row["readyTiming"] = self._ready_timing or dict(
                beforeSec=left, elapsedMs=round((time.perf_counter()-start)*1000))
        if row.get("decision") == "prep" and row.get("state") and "result" in row:
            check = diagnostics.purchase_summary(self.style, row, self.gd.raw["chess"])
            disabled = row["state"].get("match", {}).get("disabledBonds")
            if isinstance(disabled, list):
                key = (self.style["id"], frozenset(disabled))
                if getattr(self, "_stock_key", None) != key:
                    self._missing_core = diagnostics.unavailable_core(self.style, self.rules, disabled)
                    self._stock_key = key
                check["unavailableCore"] = self._missing_core
            row["styleCheck"] = check
        super().log(row)
        if row.get("decision") == "prep" and self.req.get("mode") == "joint" and self.req.get("session"):
            from desktop_policy_receipt import receipt
            self._prep_index = getattr(self, "_prep_index", 0) + 1
            envelope = receipt(row, self.req["session"], self._prep_index)
            print(json.dumps({"policyReceipt": envelope}, ensure_ascii=False, default=str), flush=True)
        if self.reverse is not None:
            self.reverse.receipt(self,row)
        if self.clock is not None:
            self.clock.observe(row)
            desktop_replacement.observe(self, row)
        self.report.observe(row)
        if getattr(self, "_supply_observation", None) is not None:
            from desktop_mumu_supply_view import take_observation
            self.report.supply_observation = take_observation(self, row)

    def flow(self, action, *, screen_tasks=None, **kw):
        if action != "ready-battle" or not self.a.multi:
            return super().flow(action, screen_tasks=screen_tasks, **kw)
        self.guard.check()
        ensure_clear(self)
        expected = kw.get("expected_round")
        key = (self.state.game, self.state.round)
        if (type(expected) is not int or expected != key[1] or expected < 1
                or getattr(self, "_ready_attempt", None) == key):
            raise RuntimeError("本轮就绪已请求或回合已变化，不重复提交")
        session = (self.tasker if screen_tasks is None else screen_tasks).screen_recognizers
        self._ready_attempt = key
        origin = desktop_phase_watch.segment(self)
        # A standalone navigation probe can have HUDs but no game catalog.
        # Every live Ready, including a nested one, has an armed round clock.
        bound = self._ready_started is not None or getattr(self, "gd", None) is not None
        if bound:
            deadline, limit = self._joint_ready_bounds()
            if self._ready_started:
                start, initial = self._ready_started
                deadline = min(deadline, start + initial)
        else:
            limit = 215
            deadline = self.prep_deadline() if self.clock is not None else None
        mode = getattr(self.state, "mode_id", None) or (getattr(self, "req", None) or {}).get("modeId")

        def current_deadline():
            # Recognition can outlive a reconnect or a shorter preparation
            # budget. Recheck the issuing worker before granting an input.
            if (session.desktop_ready_check is not current_deadline
                    or session.desktop_expected_ready != expected or session.desktop_ready_mode != mode
                    or self._ready_attempt != key or desktop_phase_watch.segment(self) != origin
                    or getattr(self.state, "reconnecting", False)):
                raise RuntimeError("多人就绪任务或回合已变化，已停止输入")
            if bound:
                current, cap = self._joint_ready_bounds()
                if cap != limit or session.desktop_ready_limit != limit:
                    raise RuntimeError("多人整备时限已变化，已停止输入")
                return min(deadline, current)
            return deadline

        session.desktop_ready_check = current_deadline
        session.desktop_expected_ready = expected
        session.desktop_ready_mode = mode
        session.desktop_ready_limit = limit
        session.desktop_ready_deadline = deadline
        session.desktop_ready_proof = None
        from desktop_ready_failure import Attempt
        self._ready_failure = None
        self._failed_ready_hud = None
        self._failed_ready_settle = None
        trace = session.desktop_ready_trace = Attempt(key[0], expected, mode)
        try:
            result = super().flow(action, screen_tasks=screen_tasks, **kw)
            self.guard.check()
            proof = session.desktop_ready_proof
            if (not isinstance(result, dict) or result.get("submitted") is not True
                    or type(result.get("startedRound")) is not int or result["startedRound"] != expected
                    or not proof or proof["round"] != expected or desktop_phase_watch.segment(self) != origin
                    or getattr(self.state,"reconnecting",False)):
                raise RuntimeError("本轮多人就绪回执无效")
            # Use the same timestamp for accepting a receipt and logging it.
            # A shorter HUD budget must also reach the report and offline audit.
            if bound:
                current = current_deadline()
                tighter = session.desktop_ready_deadline
                if type(tighter) not in (int, float) or not isfinite(tighter) or tighter > deadline:
                    raise RuntimeError("多人就绪回执时限不一致，未能核实本轮就绪")
                deadline = min(current, tighter)
            else:
                deadline = session.desktop_ready_deadline
            # Sample wall time first so a scheduling gap cannot extend the
            # reconstructed deadline. Live.log may run after this receipt.
            verified_at = time.time()
            now = time.perf_counter()
            if deadline is not None and not now + .001 <= deadline:
                raise RuntimeError("多人就绪回执超时，未能核实本轮就绪，不重复提交")
            if self._ready_started:
                start, initial = self._ready_started
                elapsed = round((now-start)*1000)
                budget = initial
                if initial is not None and deadline is not None:
                    budget = min(initial, round(deadline-start, 3))
                if budget is not None and round(budget*1000) <= elapsed:
                    raise RuntimeError("多人就绪回执超时，未能核实本轮就绪，不重复提交")
                self._ready_timing = dict(beforeSec=budget, elapsedMs=elapsed, verifiedAt=verified_at)
                if initial != budget:
                    self._ready_timing["initialBeforeSec"] = initial
            if self.squad10 is not None:
                self.squad10.ready(self,expected)
            self._desktop_verified_ready = (self.state.game, self.state.mode_id, expected)
            return dict(result, readyProof=proof)
        except Exception:
            if (session.desktop_ready_trace is trace and self._ready_attempt == key
                    and (self.state.game, self.state.round) == key and getattr(self.state,"mode_id",None) == mode):
                self._ready_failure = trace.failure()
                if trace.hud is not None:
                    self._failed_ready_hud = self._ready_failure, trace.hud
                if trace.settle is not None:
                    self._failed_ready_settle = dict(trace.settle)
            raise
        finally:
            session.desktop_ready_trace = None
            session.desktop_ready_check = None
            session.desktop_expected_ready = session.desktop_ready_proof = None
            session.desktop_ready_deadline = session.desktop_ready_mode = session.desktop_ready_limit = None

    def ready_battle(self, replay_state, *, screen_tasks=None):
        desktop_shop_debit.require_clear(self)
        self._ready_failure = None
        self._failed_ready_hud = None
        self._failed_ready_settle = None
        self.guard.check()
        if self.a.multi:
            # Model "end" and a repeated move can reach Ready without the
            # clock policy. Reject before ArkHarness records a pending input.
            state = self.state
            view = replay_state if isinstance(replay_state, dict) else {}
            own, match = view.get("self") or {}, view.get("match") or {}
            count, cap = own.get("deployCount"), own.get("deployCap")
            observed = getattr(self, "observed", None) or {}
            model_view = view is getattr(self, "model_state", None) or view is getattr(getattr(self, "end", None), "st", None)
            if (not state.mode_id or (view.get("config") or {}).get("modeId") != state.mode_id
                    or not state.stage_id or match.get("stageId") != state.stage_id
                    or type(match.get("round")) is not int or match["round"] != state.round
                    or model_view and (observed.get("self") or {}).get("deployCount") == 0
                    or type(count) is not int or type(cap) is not int or not 0 < count <= cap):
                raise RuntimeError("本回合未确认有干员在场，未提交多人就绪，请手动接管")
            # These two checked HUD paths intentionally precede tracker sync.
            # Never use a prior round's tracker as evidence on an empty HUD.
            scan = (view is observed and count == cap
                    and getattr(self, "_scan_identity", None) == (state.game, state.mode_id, state.band_id)
                    and (state.prep_round != state.round or state.dirty_areas))
            rank = (getattr(self, "_fallback_key", None) == (state.game, state.round)
                    and self.facts.get("holdingsApplied") is False and "board" in state.dirty_areas)
            if (model_view or not (scan or rank)) and not self.track.deployed_chess_count():
                raise RuntimeError("部署记录中没有在场干员，未提交多人就绪，请手动接管")
        if self.a.multi and (self.clock is not None or getattr(self, "gd", None) is not None):
            deadline, _ = self._joint_ready_bounds()
        else:
            deadline = self.prep_deadline()
        start = time.perf_counter()
        self._ready_started = (start, round(deadline-start, 3) if deadline is not None else None)
        try:
            return super().ready_battle(replay_state, screen_tasks=screen_tasks)
        finally:
            self._ready_started = None
            self._ready_timing = None

    def io_decide(self):
        self._desktop_decide()
        if not self._defer_core_guard:
            protect_core(self)
        self.guard.check()
        desktop_shop_window.remember_equip(self)
        from desktop_prep_evidence import attach
        attach(self)

    def _desktop_decide(self):
        if getattr(self, "_coupon_scan", None) is not None:
            from desktop_coupon import MISSING
            raise RuntimeError(MISSING)
        desktop_shop_debit.require_clear(self)
        self.guard.check()
        marks = {}
        counters_before = {}
        backend = getattr(self, "backend", None)
        if backend is not None and (self.reverse is not None or isinstance(self.clock, JointClock)):
            if getattr(backend, "turn", None) == (getattr(self.state, "game", None), self.state.round):
                marks = {k: set(v) for k in ("fielded", "benched")
                         if isinstance(v := getattr(backend, k, None), set)}
                counts = getattr(backend, "counts", None)
                counters_before = counts.copy() if isinstance(counts, dict) else None
        if self.clock is not None:
            ensure_clear(self)
            economy.check_once(self)
            hand_guard.check_once(self)
        import desktop_shop_orders
        with (desktop_first_field.decision(self), desktop_squad.decision(self),
              desktop_replacement.decision(self), desktop_shop_orders.decision(self)):
            super().io_decide()
        self.guard.check()
        if self.reverse is not None:
            self.reverse.decide(self)
            if self.row.get("decisionSource")==desktop_reverse.SOURCE:
                for k in ("fielded","benched"):
                    setattr(self.backend,k,marks.get(k,set()))
                return
        if self.clock is not None:
            ensure_clear(self)
        rnd = self.state.round
        seconds = remaining_seconds(self.prep_deadline())
        if seconds is not None:
            self.row["timeLeftSec"] = round(seconds, 2)
        boss = rnd in (self.gd.boss_round, self.gd.hidden_round)
        deployed = self.track.deployed_chess_count()
        can_ready = self.model_state["self"].get("canReady")
        force_ready = False
        ready_source = "clock"
        if self.clock is not None and seconds is None:
            self.clock.clear_pending()
            self.row["clockUnverified"] = True
            force_ready = deployed and can_ready and self.command["name"] != "ready"
        if self.clock is not None and seconds is not None:
            options = {}
            if isinstance(self.clock, JointClock):
                options["unavailable"] = marks.get("benched",set()) | marks.get("fielded",set())
            reserve = self.clock.reserve(self.command, seconds, rnd=rnd, boss=boss,
                                         view=self.model_state, track=self.track, **options)
            if isinstance(self.clock, JointClock) and self.clock.last_window:
                self.row["mergeWindow"] = self.clock.last_window
            if isinstance(self.clock, JointClock) and self.clock.last_sale:
                self.row["pcSaleWindow"] = self.clock.last_sale
            if isinstance(self.clock, JointClock) and self.clock.last_roster:
                self.row["rosterWindow"] = self.clock.last_roster
            if isinstance(self.clock, JointClock) and self.clock.last_replacement:
                self.row["replacementWindow"] = self.clock.last_replacement
            guarded = hand_guard.consider(self, seconds, reserve, boss=boss, deployed=deployed)
            if guarded:
                ready_source, reserve = guarded
            self.row["reserveSec"] = reserve
            if not getattr(self, "facing_pending", False) and economy.consider(self, seconds, reserve, boss):
                return
            force_ready = ((guarded is not None or seconds <= reserve) and deployed and can_ready
                           and self.command["name"] != "ready")
        if not force_ready and desktop_rack_layout.intercept(self, boss=boss, deployed=deployed, can_ready=can_ready):
            force_ready = True
            ready_source = "rack-guard"
        if force_ready or policy.should_ready(self.command, seconds, deployed=deployed,
                                              can_ready=can_ready, boss=boss):
            if self.clock is not None:
                self.clock.clear_pending()
            # AlphaBackend marks moves during prediction, before any gesture.
            # Preserve marks from earlier actions, even for the same operator.
            if (isinstance(self.clock, JointClock) and self.command.get("name") == "move"
                    and backend is not None and backend is self.backend
                    and getattr(backend, "turn", None) == (getattr(self.state, "game", None), rnd)):
                uid = self.command.get("uid")
                choice = (self.row.get("alphaArk") or {}).get("action") or {}
                area = (self.command.get("to") or {}).get("area")
                key = {("field", "board"): "fielded", ("bench", "hand"): "benched"}.get(
                    (choice.get("kind"), area))
                if (key and type(uid) is int and type(choice.get("uid")) is int and choice["uid"] == uid
                        and uid not in marks.get(key, ()) and isinstance(current := getattr(backend, key, None), set)):
                    current.discard(uid)
            # AlphaBackend counts its proposal before the clock can veto it.
            if (isinstance(self.clock, JointClock) and backend is not None and backend is getattr(self, "backend", None)
                    and getattr(backend, "turn", None) == (self.state.game, rnd)):
                desktop_replacement.undo_count(backend, self.command, self.row, counters_before)
            self.replace_command(ready_source, {"name": "ready"}, None, "ready")
            if "economyClock" in self.row:
                self.row["economyClock"]["decision"] = "ready"
            return
        if ((self.row.get("alphaArk") or {}).get("squad10") or {}).get("accepted") is True:
            if self.command.get("name")=="buy":
                self._biased_round=rnd
            return
        if (not self._shop_open or self.state.dirty_areas or self._biased_round == rnd
                or self.state.shop_level_uncertain or (self.a.multi and seconds is None)):
            return
        if self.pivot is not None and self.req["mode"]=="solo":
            change = self.pivot.consider(self.style, self.model_state, self.gd.raw["chess"],
                                         self.gd.raw["bonds"], self.gd.mode_inactive_bonds, seconds)
            if change:
                self.style = change
                self.row["pivot"] = self.pivot.applied
                self.report.write("running", "已调整购卡偏好至"+change["name"],
                                  pivot=self.pivot.applied, style=change["id"], round=rnd)
        index = policy.prefer_core(self.style, self.command, self.model_state, self.observed,
                                   self.gd.raw["chess"], sold_bases=self.state.sold_bases, seconds=seconds)
        if index is not None:
            from desktop_shop_recovery import repeats_paid
            if repeats_paid(self, self.model_state, index):
                self.row["preferenceSkipped"] = "unconfirmed_purchase"
                return
            if self.clock is not None:
                preferred = self.clock.buy_reserve(index, self.model_state, boss=boss, track=self.track)
                self.row["preferredReserveSec"] = preferred
                if preferred is None or seconds is None or seconds <= preferred:
                    self.row["preferenceSkipped"] = "merge_budget"
                    return
                window = self.row.get("economyClock")
                if window:
                    window["preferredSec"] = round(window["endSec"] + preferred - window["readySec"], 1)
                    if window["nextSec"] < seconds <= window["preferredSec"]:
                        self.row["preferenceSkipped"] = "layout_budget"
                        return
                    window["decision"] = "preference"
                self.row["reserveSec"] = preferred
            from harness.core.actions import ACT
            slot = self.model_state["self"]["shop"]["slots"][index]
            self._biased_round = rnd
            self.row.update(preferredName=self.gd.chess(slot["id"])["name"], style=self.style["id"])
            action = ACT["BUY"] + index
            self.replace_command("style", {"name": "buy", "slot": index}, action, self.policy_action_name(action))

    def io_command_options(self):
        if self.a.multi:
            self.guard.check()
            raise RuntimeError(PENDING_MESSAGE)
        return super().io_command_options()

    def io_reward_decide(self):
        with desktop_squad.decision(self):
            super().io_reward_decide()
        if self.req.get("preferReward") is True and self.req["mode"] == "solo":
            import desktop_reward
            desktop_reward.apply(self)

    def replace_command(self, source, command, action, name):
        self.row.update(proposedCommand=self.command, proposedActionId=self.action,
                        proposedAction=self.row["action"], decisionSource=source,
                        action=name, actionId=action, command=command)
        self.command, self.action = command, action
        self.facts.update(command=command["name"], moveVisits=0)

    def io_end_plan(self):
        from desktop_end_guard import protect
        result = super().io_end_plan()
        protect(self)
        return result

    def io_end_layout(self):
        from desktop_end_guard import skip_retained_summons, skip_unknown_facing, skip_unplaceable
        if not skip_retained_summons(self) and not skip_unknown_facing(self) and not skip_unplaceable(self):
            return super().io_end_layout()

    def io_end_temp(self):
        from desktop_end_guard import check_retained
        held = check_retained(self)
        result = super().io_end_temp()
        if held and not check_retained(self):
            raise ValueError("满手保阵状态已变化，未执行暂存操作")
        return result

    def io_end_ready(self):
        from desktop_end_guard import check_retained
        check_retained(self, ready=True)
        return super().io_end_ready()

    def io_end_tail(self):
        from desktop_end_guard import keep_full_tail
        if not keep_full_tail(self):
            return super().io_end_tail()

    def execute_end_layout(self, st, board, final, state, layout, receipts):
        deadline = self.prep_deadline()
        if (self.clock is not None or deadline) and self.track.deployed_chess_count():
            from harness.planning.layout import calibrated_layout_tiles, plan_layout
            tiles = calibrated_layout_tiles(board)

            def preflight(candidate):
                return len(plan_layout(self.track, state, candidate, tiles))

            if self.clock is not None:
                boss = self.state.round in (self.gd.boss_round, self.gd.hidden_round)
                layout, info = timed_layout(self.clock, state, layout, receipts.get("adapterLayout", {}),
                                            preflight, deadline, boss)
                receipts["layoutTiming"] = info
                if layout is None:
                    if "native040" in receipts.get("adapterLayout", {}):
                        self.backend.policy.preparation.links = []
                    receipts["layout"] = {"actions": [], "skipped": "clock", "moves": info["fullSteps"]}
                    return
            else:
                steps = preflight(layout)
                if steps and deadline - time.perf_counter() < 8 + 3.1 * steps:
                    if "native040" in receipts.get("adapterLayout", {}):
                        self.backend.policy.preparation.links = []
                    receipts["layout"] = {"actions": [], "skipped": "clock", "moves": steps}
                    return
        return super().execute_end_layout(st, board, final, state, layout, receipts)


def prepare_config(req, directory, adb, *, renderer=None):
    import yaml
    model = desktop_alpha.select(req)
    cfg = yaml.safe_load((KIT / "config.yaml").read_text(encoding="utf-8-sig"))
    if model is not None:
        cfg["live"]["policy"] = cfg["paths"]["fallback_policy"] = "models/alpha-ark/" + model
    if req["device"] == "pc":
        cfg["device"].update(controller="win32", win32_input="seize", win32_ipc=False, ocr_provider="default")
    else:
        cfg["device"].update(controller="adb", adb=str(adb), address=req["token"], ocr_provider="cpu")
        if renderer is not None:
            cfg["device"]["mumu"] = str(renderer)
    cfg["live"].update(mode="auto", multi=req["mode"] == "joint", games=1, loop=False,
                       restart=False, use_mumu=req["device"]=="adb" and renderer is not None,
                       commander=None, bond=None, overrides=False,
                       save_battle_layout=False, backend="local",
                       recognition_overlay=False, observe_record=False)
    for key in ("hud", "doctor", "recording"):
        cfg[key]["enabled"] = False
    path = directory / "config.yaml"
    with path.open("x", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f)
    return path


def _guard_withdrawal(recognition, guard):
    """Validate the native, name-matched icon before Maa can click it."""
    from desktop_move_audit import valid_withdraw_box
    button = recognition.button

    def checked(self, frame):
        if getattr(self, "_withdraw_blocked", False):
            return None
        box = button(self, frame)
        if box is None:
            return None
        try:
            if not valid_withdraw_box(box):
                raise RuntimeError("撤回图标尺寸或位置异常，未点击")
            guard.check()
        except RuntimeError as exc:
            # Maa may retry recognition during the timeout. A veto is final
            # for this selection, even if focus subsequently returns.
            self.reason = str(exc)
            self._withdraw_blocked = True
            return None
        return box

    recognition.button = checked


def install_checks(guard):
    """Install after ArkHarness config is loaded and before creating a session."""
    import desktop_funds
    import desktop_shop
    import ladder_recovery
    import desktop_recovery
    import desktop_terrain
    import desktop_roster
    import desktop_move_guard

    if not guard.pc:
        desktop_funds.install()
    desktop_shop.install()
    desktop_terrain.install()
    desktop_roster.install()
    desktop_move_guard.install()
    ladder_recovery.install(guard.check, pc=guard.pc)
    desktop_recovery.install(guard.check)
    from harness.screen import holdings as ledger
    original = ledger.reconcile_holdings
    def diagnose(track, scan, **kwargs):
        result = original(track, scan, **kwargs)
        if not result["applied"]:
            result["unresolvedBoard"] = [
                {k: row.get(k) for k in ("row", "col", "kind", "name", "id", "baseId", "candidateIds", "facing")}
                for row in scan.get("board") or [] if not row.get("id")]
        return result
    ledger.reconcile_holdings = diagnose
    import desktop_task_stop
    desktop_task_stop.install(guard)


def launch(req, report, guard):
    # Check after the report exists so an expired probe leaves an actionable
    # terminal status, before initializing any capture or input controller.
    _pc_probe_ceiling(req, req.get("round"))
    reverse = desktop_reverse.requested(req)
    model = desktop_alpha.select(req)
    lesson = model is None
    specialist = None
    if lesson:
        if req.get("squad10") or req.get("alliance13"):
            raise ValueError("入门协议不支持多人专项模型")
        import desktop_course
        desktop_course.validate(req)
    else:
        catalog = json.loads(STYLES.read_text(encoding="utf-8-sig"))
        style = select_style(req, catalog)
        if req.get("modeId")==desktop_briefing.STANDARD:
            issue=desktop_briefing.standard_issue(style["id"])
            if issue:
                raise ValueError(issue)
        specialist = desktop_squad.load(req, style, report)
        if not desktop_briefing.requested(req) and not req.get("commander"):
            raise ValueError("未确认本局指挥官，请重新检测")
    guard.check()
    os.chdir(KIT)
    os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                      OMP_WAIT_POLICY="PASSIVE", KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
    adb = enhanced = None
    if not guard.pc:
        from ladder_adb import local_server
        if not local_server():
            raise ValueError("请关闭外部 ADB 重定向后重试")
        adb = find_adb()
        if not adb or not adb.is_file():
            raise ValueError("找不到 ADB 程序")
        from desktop_capture import renderer, pin_capture_library
        enhanced = renderer(req["token"])
        if enhanced:
            try:
                guard.renderer_handles = pin_capture_library(enhanced)
            except OSError:
                enhanced = None
    config = prepare_config(req, report.directory, adb, renderer=enhanced)
    # ArkHarness loads settings at module import. Select the session file first.
    sys.argv = [sys.argv[0], "--attach", "--config", str(config)]
    from harness.launch import parse_launch
    options = parse_launch(live=True)
    guard.start(report, adb)
    if lesson:
        report.write("starting", "正在加载入门协议识别", model="入门引导")
        return desktop_course.start(KIT, req, report, guard, adb, enhanced)
    report.write("starting", "正在加载 " + desktop_alpha.label(model) + " 和画面识别")
    from harness import live
    from harness.core.modes import MULTI_MODES
    from desktop_fastview import FastView, joint_hand_scan, joint_facing_scan
    from desktop_facing import FacingGuard
    from desktop_move_guard import MoveGuard
    from desktop_shop_recovery import ShopRecovery
    from desktop_joint import JointTiming
    from desktop_round_read import pc_joint
    from desktop_draft import JointDraftMixin
    from desktop_supply import JointSupply
    from desktop_solo_perf import SoloPerf, install as install_perf
    from ladder_performance import install_field_budget
    import ladder_vision
    live.LOGS = report.directory / "live"
    install_checks(guard)
    install_field_budget(2)
    install_perf(req, KIT)
    if req["mode"] == "joint" or model == desktop_alpha.DEFAULT:
        from desktop_candidates import DesktopSidecar
        from functools import partial
        live.Sidecar = partial(DesktopSidecar, pc_joint=req["mode"]=="joint" and req["device"]=="pc")
    if req["mode"] == "joint":
        from harness.screen.withdraw import WithdrawRecognition
        _guard_withdrawal(WithdrawRecognition, guard)
        import desktop_sale_guard
        desktop_sale_guard.install()
        import desktop_rank
        desktop_rank.install()
    vision = ladder_vision.install()

    class Session(DesktopLive, ShopRecovery, FacingGuard, MoveGuard, JointDraftMixin, JointSupply, JointTiming, SoloPerf, FastView, live.Live):
        multi_modes = MULTI_MODES

    Session.guard, Session.req, Session.report, Session.style = guard, req, report, style
    Session.catalog = catalog
    Session.squad10 = specialist
    if reverse:
        Session.reverse = desktop_reverse.Reverse()
    if req["mode"]=="joint":
        Session.clock = JointClock(pc=guard.pc)
    if req.get("allowPivot") is True and req["mode"]=="solo":
        Session.pivot = Pivot(catalog)
    evidence = None
    guard.check()
    try:
        if req["mode"] == "joint" and req.get("boardEvidence") is True:
            import desktop_board_evidence
            evidence = desktop_board_evidence.install(req, report.directory, guard)
        samples=contextlib.nullcontext()
        if req["mode"]=="joint":
            from desktop_text import joint_observations
            samples=joint_observations()
        with desktop_alpha.bind(live, KIT, model, report), samples, \
                pc_joint(enabled=req["mode"]=="joint" and guard.pc), \
                (desktop_sale_guard.pc_hand_rounds(guard) if req["mode"]=="joint" and guard.pc
                 else contextlib.nullcontext()), \
                joint_facing_scan(req["mode"]=="joint" and guard.pc) as fast_facing, \
                joint_hand_scan(req["mode"]=="joint" and not guard.pc) as fast_hand:
            report.doc["fastFacingScan"] = fast_facing
            report.doc["fastHandScan"] = fast_hand
            live.main(live_type=Session, launch=options, stop_event=guard.event)
    finally:
        try:
            if evidence is not None:
                report.doc["boardEvidence"] = evidence.close()
            report.doc["vision"] = vision.stats()
        finally:
            vision.uninstall()


def run(req, directory):
    with contextlib.ExitStack() as locks:
        return _run_locked(req, directory, locks)


def _run_locked(req, directory, locks):
    report = Report(directory, req)
    guard = Guard(req, directory)
    engine_stop = False
    exit_failed = False
    report.write("starting", "正在核对单局请求")
    try:
        if "stopChannel" in req:
            guard.bind_stop_channel(req, locks)
        guard.check()
        desktop_control.claim(locks, RUNS, ROOT)
        with guard.watch_owner(req.get("ownerPid"), req.get("ownerCreatedUtcFileTime")):
            guard.check()
            result = launch(req, report, guard)
            if req.get("mode") == "training" and result in ("manual", "deployment", "deployed", "inspectDeployment"):
                return 0
    except SystemExit as exc:
        # ArkHarness.main signals normal completion as SystemExit(0) as well.
        exit_failed = exc.code is not None and not (type(exc.code) is int and exc.code == 0)
        engine_stop = type(exc.code) is int and exc.code == 2
        if exc.code and not report.error:
            report.error = str(exc.__cause__ or (exc.code if isinstance(exc.code, str)
                               else "引擎未能完成单局，请查看 worker.log"))
    except Exception as exc:
        exit_failed = True
        if not guard.reason:
            traceback.print_exc()
        report.error = str(exc)
    finally:
        guard.event.set()
        guard._poll_stop_channel()
    if report.done:
        # The owner watcher also sets its Event on a normal exit. Only a
        # separate stop marker or reason should override a clean settlement.
        if not guard.reason:
            try:
                if any(marker.exists() for marker in guard.markers):
                    guard.reason = "已收到停止请求"
            except OSError:
                guard.reason = "退出时无法核实停止状态"
        if guard.reason:
            report.doc["stopReason"] = guard.reason
        elif exit_failed:
            report.doc["stopReason"] = "本局已结算，控制进程退出异常"
        report.finish()
        if exit_failed:
            return 2
    elif guard.reason:
        # The stop signal can follow a verified supply interruption by a
        # single callback. Keep both messages; neither proves a purchase.
        supply = report.supply_stop or report.error
        if (req.get("mode") == "joint" and req.get("device") == "adb"
                and isinstance(supply, str) and supply.startswith("道具补给")):
            report.write("stopped", supply, stopReason=guard.reason)
        else:
            report.write("stopped", guard.reason)
    else:
        # This is a fresh stop observation, never an instruction to start sampling.
        # Neither the user's choice nor marker identity is persisted in a request.
        proof = report.supply_observation
        if (engine_stop and proof is not None and proof.fresh()
                and report.error == report.supply_stop == proof.message):
            if proof.attached is not None:
                from desktop_mumu_supply_view import STAGE
                report.doc.update(start="attach", attachedRound=proof.attached.first,
                                  equipmentAfterRound=proof.key[1], commander=proof.attached.band,
                                  modeId=desktop_briefing.STANDARD, stageId=STAGE)
            report.doc["equipmentStopMs"] = proof.seen_ms
        report.write("error", report.error or "未检测到本局结算，已停止")
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--request", type=Path, required=True)
    args = parser.parse_args()
    if Path(sys.executable).resolve() != KIT / "runtime" / "python.exe":
        raise SystemExit("请使用本地 ArkHarness Python")
    req = read_request(args.request)
    directory = RUNS / req["session"]
    # One request can start at most once, even after a stop or failed launch.
    (directory / "started").touch(exist_ok=False)
    with (directory / "worker.log").open("x", encoding="utf-8", buffering=1) as log:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            return run(req, directory)


if __name__ == "__main__":
    raise SystemExit(main())
