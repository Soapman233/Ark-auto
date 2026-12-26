"""Instrumented one-game N18 MuMu attach. Never queues, reopens or acknowledges a result."""
import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop_worker as worker
from squad_trial_report import receipt_matches

MODEL = "660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17"
SCOPE = dict(style="leithanien", commander="band_jesica", mode="solo", modeId="mode_single_18",
             device="adb", token="127.0.0.1:16384", stageId="act3autochess_m11")


def verify_m11(frame, *, hidden=False):
    """An operator can cover the central landmark. Use four non-overlapping terrain crops
    from the verified first prep frame in this match. Never guess from a request."""
    import hashlib
    from PIL import Image
    import numpy as np
    ref = worker.ROOT / ".runtime/trial10" / ("r14-end.png" if hidden else "round1b.png")
    digest = ("6b51b488fc5f80bb201aebc51efd2c3b152e8123072b4672d6057496618c188b" if hidden else
              "aa5457cf83c712ad4185ae8361c5edbea108451cdcfd4e8a7afbc5fdf2c33bfd")
    if not ref.is_file() or hashlib.sha256(ref.read_bytes()).hexdigest() != digest:
        return False
    if frame.ndim != 3 or frame.shape[2] != 3 or frame.shape[1]*9 != frame.shape[0]*16:
        return False
    with Image.open(ref) as src:
        expected = np.asarray(src.convert("RGB").resize((960, 540)))
    actual = np.asarray(Image.fromarray(frame[:, :, ::-1]).resize((960, 540)))
    patches = ([(122,105,151,109),(214,218,100,104),(516,117,130,114),(505,231,152,50)]
               if hidden else [(122,105,151,109),(202,218,100,111),(502,114,112,85),(640,97,124,115)])
    for x,y,w,h in patches:
        a = actual[y:y+h, x:x+w].ravel()
        b = expected[y:y+h, x:x+w].ravel()
        if a.std() < 5 or not np.corrcoef(a,b)[0,1] > .96:
            return False
    return True


def eligible(reply):
    return (reply.get("ok") is True and reply.get("blocked") == [] and reply.get("readOnly") is False
            and reply.get("take") is True and reply.get("modelSha256") == MODEL
            and reply.get("mode") == SCOPE["modeId"] and reply.get("style") == SCOPE["style"]
            and (reply.get("first") or {}).get("take") is True and bool(reply.get("commands")))


class Sidecar:
    def __init__(self, directory):
        self.directory = directory
        self.lines = queue.Queue()
        self.proc = None
        self.active = True

    def start(self):
        with (self.directory / "trial.stderr").open("xb") as err:
            self.proc = subprocess.Popen(["node", "--disable-warning=ExperimentalWarning",
                                          str(worker.TOOLS / "squad-live.mjs"), SCOPE["style"], SCOPE["modeId"]],
                                         cwd=worker.ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=err, creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self.read, daemon=True).start()
        self.call(dict(phase="ping"), 25)

    def read(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def record(self, **record):
        with (self.directory / "trial.jsonl").open("a", encoding="utf-8") as log:
            print(json.dumps(dict(at=time.time(), **record), ensure_ascii=False, separators=(",", ":")), file=log)

    def call(self, payload, timeout=8):
        start = time.perf_counter()
        self.proc.stdin.write(json.dumps(payload, allow_nan=False).encode() + b"\n")
        self.proc.stdin.flush()
        line = self.lines.get(timeout=timeout)
        if not line:
            raise RuntimeError("第十批进程未返回结果")
        result = json.loads(line)
        self.record(request=payload, reply=result, elapsedMs=round((time.perf_counter()-start)*1000, 2))
        if (result.get("phase") != payload["phase"] or result.get("modelSha256") != MODEL
                or result.get("mode") != SCOPE["modeId"] or result.get("style") != SCOPE["style"]
                or result.get("round") != payload.get("state", {}).get("match", {}).get("round")
                or not result.get("ok")):
            raise RuntimeError("第十批回执异常 " + str(result.get("error", result.get("blocked"))))
        return result

    def abort(self, message):
        self.active = False
        self.record(disabled=str(message))
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(b'{"phase":"abort"}\n')
                self.proc.stdin.flush()
            except OSError:
                pass

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()


def context(backend, state, rnd):
    same = backend.turn == (state.game, rnd)
    counts = backend.counts if same else dict(buys=0, sells=0, refreshes=0)
    return dict(stats=dict(counts, steps=state.actions), frozen=bool(state.freezes),
                fielded=sorted(backend.fielded) if same else [], benched=sorted(backend.benched) if same else [])


def update_backend(backend, before, act):
    backend.counts = {k: before["stats"][k] for k in ("buys", "sells", "refreshes")}
    backend.fielded, backend.benched = set(before["fielded"]), set(before["benched"])
    counter = {"buy": "buys", "sell": "sells", "refresh": "refreshes"}.get(act["kind"])
    if counter:
        backend.counts[counter] += 1


class Trial(worker.DesktopLive):
    last_layout = None
    pending_trial = None
    _defer_core_guard = True

    def run(self, games, **kw):
        if (any(self.req.get(k) != v for k, v in SCOPE.items()) or self.req.get("preferReward")
                or self.req.get("allowPivot")):
            raise ValueError("本次仅接管指定 N18 单人整备")
        self.trial = Sidecar(self.report.directory)
        from harness.screen.native import Frame
        original = Frame.stage_id
        def stage(frame):
            native = original(frame)
            if native is None and verify_m11(frame.image, hidden=self.req.get("round") == 15):
                self.trial.record(terrainMatch="act3autochess_m11")
                return "act3autochess_m11"
            return native
        try:
            self.guard.check()
            self.trial.start()
            if self.req.get("round", 0) >= 8:
                Frame.stage_id = stage
            return super().run(games, **kw)
        finally:
            Frame.stage_id = original
            if self.pending_trial:
                self.reject_pending("missing final receipt")
            self.trial.close()

    def reject_pending(self, reason):
        pending, self.pending_trial = self.pending_trial, None
        if pending:
            update_backend(self.backend, pending["before"], {"kind": None})
            self._biased_round = pending["biased"]
            self.trial.abort(reason)

    def confirm_trial(self, row):
        pending = self.pending_trial
        if not pending:
            return
        if row.get("decision") in ("prep recovery", "stop", "match end"):
            self.reject_pending("interrupted before receipt")
            return
        if row.get("commandId") != pending["id"] or "result" not in row:
            return
        if (row.get("round") != pending["round"] or row.get("decisionSource") != "squad-10"
                or row.get("command") != pending["cmd"] or not receipt_matches(pending["cmd"], row)):
            self.reject_pending("unverified command receipt")
            return
        update_backend(self.backend, pending["before"], pending["act"])
        if pending["act"]["kind"] == "buy":
            self._biased_round = pending["round"]
        self.pending_trial = None
        self.trial.record(confirmed=pending["cmd"], round=pending["round"], commandId=pending["id"])

    def log(self, row):
        if self.pending_trial:
            self.confirm_trial(row)
        return super().log(row)

    def decide(self, st, kind, **kw):
        if self.pending_trial:
            self.reject_pending("new decision before receipt")
        if kind in ("prep", "reward"):
            self.before = context(self.backend, self.state, st["match"]["round"])
        return super().decide(st, kind, **kw)

    def propose(self, phase, view, **fields):
        if not self.trial.active:
            return None
        self.guard.check()
        try:
            response = self.trial.call(dict(phase=phase, state=view, **fields))
        except (ValueError, RuntimeError, OSError, queue.Empty) as exc:
            self.trial.abort(repr(exc))
            return None
        self.guard.check()
        return response

    def io_decide(self):
        super().io_decide()
        if self.req.get("finishLayoutOnly") is True:
            from harness.adapters.alpha import decode
            view = self.row["state"]
            own = view["self"]
            if (self.req["round"] != 15 or self.state.round != 15 or own["funds"] != 0
                    or not own.get("canReady") or own["deployCount"] != own["deployCap"]
                    or self.track.deployed_chess_count() != own["deployCount"]):
                raise ValueError("隐藏战收尾需要确认零金币、已满编且可就绪")
            self.trial.record(recovery="layoutOnly", original=self.command, round=15)
            if self.command["name"] != "end":
                code, cmd = decode(dict(kind="end"), own)
                self.replace_command("recovery", cmd, code, self.policy_action_name(code))
                self.model_state = view
            return
        if self.row.get("decisionSource") != "clock":
            self.review("econ")
        if worker.protect_core(self) and self.trial.active:
            self.trial.abort("核心保护已改变原始轨迹")

    def io_reward_decide(self):
        super().io_reward_decide()
        if self.row.get("decision") == "reward":
            self.review("offer")

    def review(self, phase):
        row = self.row
        alpha, view = row["alphaArk"], row["state"]
        # An on-board triple consumes pieces before the reward is claimed.
        # The native tracker must rescan the board after the chain. Do not
        # feed stale UIDs into the specialist or invent an updated roster.
        own = view["self"]
        if (phase == "offer" and "board" in self.state.dirty_areas and
                own["deployCount"] != sum(1 for p in own["board"] if p and p["kind"] == "chess")):
            self.trial.record(deferred="mergeOffer", round=self.state.round,
                              commandId=row.get("commandId"), dirty=sorted(self.state.dirty_areas))
            return
        desktop = alpha["action"]
        if row.get("decisionSource") == "style":
            desktop = dict(kind="buy", idx=self.command["slot"])
        result = self.propose(phase, view, alphaArk=alpha, desktopAction=desktop, desktopCommand=self.command,
                              commandId=row.get("commandId"), **self.before)
        if not result:
            return
        row["squadTrial"] = {k: result[k] for k in ("ms", "take", "blocked", "scored")}
        if not eligible(result):
            return
        try:
            self.adopt(phase, view, result)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            self.trial.abort(repr(exc))

    def adopt(self, phase, view, result):
        from harness.adapters.alpha import decode
        from harness.screen.read import shop_reward_choices
        candidate = result["action"]
        base = result["baseline"]
        kind = candidate["kind"]
        if (not base["matched"] or not base["desktopMatched"] or len(result["commands"]) != 1
                or candidate != result["commands"][0]["candidate"] or self.state.dirty_areas
                or self.state.shop_level_uncertain or self.state.pending_action or self.state.reconnecting
                or self.state.round != view["match"]["round"] or self.observed["match"]["round"] != self.state.round
                or kind not in (("offer",) if phase == "offer" else ("buy", "refresh", "end", "equip"))):
            raise ValueError("未满足经济动作复核条件")
        own, screen = view["self"], self.observed["self"]
        code, cmd = decode(candidate, own)
        if kind in ("buy", "offer", "refresh"):
            if screen["funds"] != own["funds"] or screen["shop"]["level"] != own["shop"]["level"]:
                raise ValueError("资源不一致")
            slots = screen["shop"]["slots"]
            if kind == "offer":
                choices = shop_reward_choices(slots, min_cards=1, kind=self.facts["rewardKind"] or "chess",
                                              reward_phase=bool(screen["shop"].get("rewardPending")))
                _, _, mapping = self.backend.reward_view({"self":{"shop":{}}}, choices)
                index = mapping[cmd["slot"]]
                card = own["shop"]["rewardOffer"]["slots"][cmd["slot"]]
                if card["price"] != 0 or self.command["name"] != "reward":
                    raise ValueError("非免费招募")
            else:
                if not self._shop_open or screen["shop"].get("rewardPending"):
                    raise ValueError("商店不可用")
                if kind == "buy":
                    index = cmd["slot"]
                    card = own["shop"]["slots"][index]
            if kind != "refresh" and (not card or card.get("sold") or card["price"] > own["funds"]
                    or not slots[index] or any(card.get(k) != slots[index].get(k) for k in ("kind","id","sold","price"))):
                raise ValueError("卡槽不一致")
        self.guard.check()
        self.replace_command("squad-10", cmd, code, self.policy_action_name(code))
        self.pending_trial = dict(before=self.before, id=self.row["commandId"], cmd=dict(cmd),
                                  act=candidate, round=self.state.round, biased=self._biased_round)
        if kind == "offer":
            self.reward_slot, self.offer = index, card
        if kind == "end":
            self.model_state = view
        self.trial.record(adopted=cmd, commandId=self.row.get("commandId"), round=self.state.round)

    def inspect_layout(self, st):
        view = self.screen_state(st, include_overflow=True, preparation=True, holdings_changed=True)
        view["self"]["deployCount"] = self.track.deployed_chess_count()
        self.last_layout = self.state.round
        return self.propose("layout", view)

    def execute_end_layout(self, st, board, final, state, layout, receipts):
        result = super().execute_end_layout(st, board, final, state, layout, receipts)
        if self.trial.active and self.last_layout != self.state.round:
            reply = self.inspect_layout(st)
            if reply and eligible(reply):
                from squad_live_layout import apply_squad_layout
                from harness.core.errors import Stop
                if len(reply["commands"]) != 1 or reply["commands"][0]["candidate"] != reply["action"]:
                    self.trial.abort("不支持同回合多组布局指令")
                    return result
                pair = reply["commands"][0]
                try:
                    apply_squad_layout(self, st, board, state, receipts, pair, execute=False)
                except Stop as exc:
                    self.trial.abort(str(exc))
                    return result
                self.guard.check()
                receipt = apply_squad_layout(self, st, board, state, receipts, pair, execute=True)
                self.trial.record(layoutReceipt=receipt, round=self.state.round)
        return result

    def ready_battle(self, replay_state, *, screen_tasks=None):
        if self.trial.active and self.last_layout != self.state.round and replay_state and "self" in replay_state:
            reply = self.inspect_layout(replay_state)
            if reply and eligible(reply):
                self.trial.abort("无可复核的布局执行窗口")
        return super().ready_battle(replay_state, screen_tasks=screen_tasks)


if __name__ == "__main__":
    worker.DesktopLive = Trial
    raise SystemExit(worker.main())
