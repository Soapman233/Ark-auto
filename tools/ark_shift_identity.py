"""Memory-only prototype for comparing synthetic trial and desktop identities.

The caller supplies the frozen identity and target build separately from the
session records. The records describe what a desktop capture *would* assert.
They cannot authenticate bytes, attest to input or prove a completed match.
No output from this module qualifies as live evidence.
"""
from hashlib import sha256
import json
import re

if __package__:
    from . import desktop_alpha
else:
    import desktop_alpha


_BASELINE = "econ-v0.4.0"
_MODES = ("mode_multi_normal", "mode_multi_hard", "mode_multi_abyss", "mode_multi_funny")
_HASHES = {"trialSha256", "policySha256", "weightsSha256", "alphaModelSha256"}
_SCOPE = {"modeId", "seat"}
_CONTEXT = _SCOPE | {"session", "build"}
_SESSION = _CONTEXT | {"identity", "source", "offline", "controlled", "alphaModelLoaded",
                        "policyLoaded", "actions", "receipts"}
_LINK = _CONTEXT | {"identitySha256", "round", "commandId", "commandSha256", "taskId"}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _fields(row, keys, name):
    _require(type(row) is dict and row.keys() == keys, f"Unexpected {name} fields")


def _digest(value):
    return (type(value) is str and re.fullmatch("[0-9a-f]{64}", value)
            and value != "0" * 64)


def _scope(row):
    mode, seat = row["modeId"], row["seat"]
    _require(type(mode) is str and mode in _MODES and type(seat) is int and 0 <= seat < 4,
             "Invalid mode or zero-based seat")
    return mode, seat


def identity_sha256(candidate):
    """Hash the exact ordered support list and rule, checkpoint and trial pins."""
    _fields(candidate, _HASHES | {"alphaModel", "scopes"}, "candidate")
    _require(all(_digest(candidate[k]) for k in _HASHES), "Missing or invalid digest")
    _require(candidate["alphaModel"] == _BASELINE
             and candidate["alphaModelSha256"] == desktop_alpha.HASHES[_BASELINE],
             "Unexpected AlphaArk baseline")
    _require(len({candidate[k] for k in _HASHES}) == len(_HASHES)
             and candidate["weightsSha256"] not in desktop_alpha.HASHES.values(),
             "Expected distinct trial, rule and candidate weight pins")
    scopes = candidate["scopes"]
    _require(type(scopes) is list and scopes, "Missing supported modes and seats")
    seen = set()
    for entry in scopes:
        _fields(entry, _SCOPE, "support")
        scope = _scope(entry)
        _require(scope not in seen, "Repeated support pair")
        seen.add(scope)
    raw = json.dumps(candidate, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(raw.encode("ascii")).hexdigest()


def _link(event, row, pin):
    _require(_scope(event) == _scope(row) and event["session"] == row["session"]
             and event["build"] == row["build"] and event["identitySha256"] == pin,
             "Evidence belongs to another session, build, model or seat")
    last = 14 if row["modeId"] == "mode_multi_funny" else 15
    _require(type(event["round"]) is int and 1 <= event["round"] <= last
             and type(event["taskId"]) is int and event["taskId"] > 0
             and type(event["commandId"]) is str and re.fullmatch("[0-9a-f]{32}", event["commandId"])
             and _digest(event["commandSha256"]), "Invalid action reference")


def _actions(row, pin):
    actions, receipts = row["actions"], row["receipts"]
    _require(type(actions) is list and type(receipts) is list and actions and len(actions) == len(receipts),
             "Expected one verification per candidate action")
    tasks, commands = set(), set()
    last = 0
    for action, receipt in zip(actions, receipts):
        _fields(action, _LINK | {"policyUsed", "submitted"}, "action")
        _fields(receipt, _LINK | {"applied", "verified"}, "receipt")
        _link(action, row, pin)
        _link(receipt, row, pin)
        _require(action["policyUsed"] is True and action["submitted"] is True
                 and receipt["applied"] is True and receipt["verified"] is True
                 and all(receipt[k] == action[k] for k in _LINK), "Unverified or mismatched action")
        _require(action["round"] >= last and action["taskId"] not in tasks
                 and action["commandId"] not in commands, "Repeated or reordered action")
        tasks.add(action["taskId"])
        commands.add(action["commandId"])
        last = action["round"]
    return len(actions)


def review(candidate, sessions, *, build):
    """Check a synthetic series, raising ValueError on incomplete or mixed records.

    Each game has one distinct session. Within each game the actions and receipts
    are aligned in submission order. commandSha256 denotes the exact proposed
    command bytes, independently reported on each side of the link.
    """
    pin = identity_sha256(candidate)
    _require(type(build) is str and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]*", build),
             "Expected a fixed build")
    _require(type(sessions) is list and sessions, "No sessions")
    supported = {_scope(s) for s in candidate["scopes"]}
    seen = set()
    count = 0
    scope = None
    for row in sessions:
        _fields(row, _SESSION, "session")
        sid = row["session"]
        _require(type(sid) is str and re.fullmatch("[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", sid)
                 and sid not in seen, "Invalid or repeated session")
        seen.add(sid)
        _require(row["build"] == build and row["source"] == "desktop"
                 and row["offline"] is False and row["controlled"] is True,
                 "Expected the specified desktop build and active control")
        _require(row["alphaModelLoaded"] is True and row["policyLoaded"] is True
                 and identity_sha256(row["identity"]) == pin, "Wrong or unloaded policy")
        current = _scope(row)
        _require(current in supported and (scope is None or current == scope),
                 "Unsupported or changed mode and seat")
        scope = current
        count += _actions(row, pin)
    return dict(status="manualReviewOnly", synthetic=True, identitySha256=pin,
                sessions=len(seen), actions=count, verifiedLive=False,
                samePolicyVerified=False, reviewCandidate=False, releaseAllowed=False)
