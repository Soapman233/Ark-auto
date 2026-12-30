"""Read-only progress of one failed joint Ready call. Never an authorization or a receipt."""

from desktop_ready_dispatch import ONCE, CLICK, CONFIRM

JOINT_MODES = ("mode_multi_funny", "mode_multi_normal", "mode_multi_hard", "mode_multi_abyss")


def _id(n):
    return type(n) is int and n > 0


def _action(node):
    return getattr(node.action.action, "value", node.action.action)


class Attempt:
    """Owned by one worker.flow. No global state and no matching by time or PID."""

    def __init__(self, game, rnd, mode):
        self.game, self.rnd, self.mode = game, rnd, mode
        self.entered = self.started = False
        self.result = self.dispatch = None
        self.hud = None
        self.settle = None
        self.invalid = False

    def enter(self, rnd, mode):
        if (self.entered or not _id(self.rnd) or not _id(rnd) or self.rnd != rnd or self.mode != mode
                or type(self.game) is not int or self.game < 0):
            self.invalid = True
        self.entered = True

    def _evidence(self):
        if self.invalid or not self.entered:
            return "unknown", "unbound"
        if not self.started:
            return "not_sent", "before_task"
        job, dispatch = self.result, self.dispatch
        if not dispatch or dispatch.error is not None:
            return "unknown", "task"
        records = dispatch.records
        if job is None:
            return "unknown", "action_started" if records else "task"
        nodes = list(job.nodes)
        actions = [n for n in nodes if n.name in (CLICK, CONFIRM)]
        prefix = ["Battle.ReadyBattle", "Scene.Navigate", "Scene.PrepAccess"]
        names = [n.name for n in nodes]
        if not actions:
            # Missing callbacks or an empty task alone do not prove absence of input.
            if (not records and dispatch.presses == 0 and job.finished("Desktop.ReadyAborted")
                    and names in (prefix+["Desktop.ReadyAborted"], prefix+[ONCE,"Desktop.ReadyAborted"])
                    and all(n.completed is True and n.action.success is True and _action(n)=="DoNothing"
                            for n in nodes)):
                return "not_sent", "aborted"
            return "unknown", "action_started" if records else "task"
        if (names.count(ONCE)!=1 or [n.name for n in actions] not in ([CLICK],[CLICK,CONFIRM])
                or names.index(ONCE)+1 != names.index(CLICK) or len(actions)!=len(records)
                or any(n.name=="Battle.ResumeReady" for n in nodes) or not _id(dispatch.task)
                or any(_action(n)!="DoNothing" for n in nodes if n.name not in (CLICK, CONFIRM))):
            return "unknown", "task"
        last_action = last_recognition = 0
        for node,record in zip(actions,records):
            if (node.completed is not True or node.action.success is not True
                    or _action(node) not in ("Click","LongPress","LongPressKey")
                    or not all(_id(record[k]) for k in ("taskId","recognitionId","actionId"))
                    or record["taskId"] != dispatch.task or not _id(node.recognition.reco_id)
                    or record["recognitionId"] != node.recognition.reco_id or not _id(node.action.action_id)
                    or record["actionId"] != node.action.action_id
                    or record["actionId"] <= last_action or record["recognitionId"] <= last_recognition):
                return "unknown", "action_started"
            last_action, last_recognition = record["actionId"], record["recognitionId"]
        return "sent", "confirm" if len(actions)==2 else "click"

    def failure(self):
        try:
            state, stage = self._evidence()
        except Exception:
            # Damaged native detail must not replace the original failure.
            state, stage = "unknown", "task"
        return dict(game=self.game, round=self.rnd, mode=self.mode, input=state, stage=stage)


def matches(info, game, rnd, mode):
    return (type(info) is dict and type(game) is int and type(info.get("game")) is int and
            info["game"] == game >= 0 and _id(rnd) and _id(info.get("round")) and info["round"] == rnd and
            len(info)==5 and mode in JOINT_MODES and info.get("mode") == mode and
            (info.get("input"),info.get("stage")) in (
                ("not_sent","before_task"),("not_sent","aborted"),("sent","confirm"),("sent","click"),
                ("unknown","action_started"),("unknown","task"),("unknown","unbound")))


def observe(doc, row):
    """Last failed operation only. Do not infer a missing input from empty logs."""
    kind, rnd = row.get("decision"), row.get("round")
    previous = doc.pop("readyInterruption", None)
    if doc.get("mode") != "joint":
        return
    if kind == "stop":
        if previous and (rnd is None or _id(rnd) and rnd == previous["round"]):
            doc["readyInterruption"] = previous
        return
    if not _id(rnd) or rnd > 15:
        return
    if kind == "ready unverified":
        failure = row.get("readyFailure")
        if (type(failure) is dict and matches(failure, failure.get("game"), rnd, failure.get("mode"))
                and doc.get("modeId",failure["mode"]) == failure["mode"]):
            doc["readyInterruption"] = dict(failure)
        return
    if kind != "deployment unverified":
        return
    if previous:
        if (rnd == previous["round"] and row.get("readyRequested") is True
                and row.get("readyInput") == previous["input"]):
            doc["readyInterruption"] = previous
        return
    if (row.get("recoveryStage") != "distinct_frame" or row.get("readyInput") != "not_requested"
            or row.get("readyRequested") is not False or row.get("readyTerminalVerified") is not False):
        return
    from desktop_move_guard import valid_no_input
    proof = row.get("moveProof")
    if (isinstance(proof,dict) and proof.get("round")==rnd and valid_no_input(proof,row.get("command"))
            and proof.get("modeId") in JOINT_MODES
            and doc.get("modeId",proof["modeId"])==proof["modeId"]):
        doc["readyInterruption"] = dict(round=rnd,game=proof["noInput"]["game"],
                                        mode=proof["modeId"],input="not_requested",stage="distinct_frame")
