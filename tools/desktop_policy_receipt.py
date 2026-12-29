"""Bind each joint prep proposal to its separate worker projection.

A consistency check between local logs, not an authenticated attestation.
"""
import hashlib
import json

# The unversioned v0.7.9 envelope is immutable. In particular, its digest
# cannot establish what proposedAction or proposedActionId used to be.
_LEGACY_KEYS = ("round", "commandId", "command", "proposedCommand", "decisionSource", "action",
                "actionId", "alphaArk", "timeLeftSec", "reserveSec", "result")
# harness.live.Live.log writes only these fields to stdout. The command ID
# belongs in the subsequent envelope, never on that projection itself.
_PROJECTED = ("screen", "round", "decision", "action", "result", "error", "fieldCheck", "screenshot")
KEYS = frozenset(_LEGACY_KEYS + _PROJECTED + ("proposedAction", "proposedActionId"))


def _json(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=str, allow_nan=False)


def receipt(row, session, seq):
    return _receipt(row, session, seq, legacy=False)


def _receipt(row, session, seq, *, legacy):
    if (row.get("decision") != "prep" or not isinstance(session, str) or not session
            or type(seq) is not int or seq < 1):
        raise ValueError("Invalid prep identity")
    alpha = row.get("alphaArk") or {}
    marks = [key for key in ("fillBeforeBuy", "fillBeforeRemoval") if key in alpha]
    if len(marks) > 1:
        raise ValueError("Conflicting placement proposals")
    info = dict(session=session, seq=seq, commandId=row.get("commandId"),
                source=marks[0] if marks else "ordinary")
    if not legacy:
        info["version"] = 2
    keys = _LEGACY_KEYS if legacy else KEYS
    fields = {k: row[k] for k in keys if k in row}
    digest = hashlib.sha256(_json([info, fields]).encode("utf8")).hexdigest()
    return dict(info, sha256=digest)


def matches(rows, worker, session, *, require_integrity=False):
    """Match typed projection and ordered receipt. Never mix formats within a run."""
    try:
        expected = [r for r in rows if r.get("decision") == "prep"]
        if any("policyReceipt" in r for r in rows):
            return False
        index = 0
        pending = False
        legacy = False if require_integrity else None
        for row in worker:
            if "policyReceipt" in row:
                envelope = row["policyReceipt"]
                if not pending or set(row) != {"policyReceipt"} or not isinstance(envelope, dict):
                    return False
                if legacy is None:
                    legacy = "version" not in envelope
                proof = _receipt(expected[index], session, index+1, legacy=legacy)
                if _json(envelope) != _json(proof):
                    return False
                pending = False
                index += 1
            elif "decision" in row:
                if pending:
                    return False
                if row["decision"] == "prep":
                    if index >= len(expected):
                        return False
                    decision = expected[index]
                    projected = {key: decision[key] for key in _PROJECTED if key in decision}
                    if _json(row) != _json(projected):
                        return False
                    pending = True
        return not pending and index == len(expected)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError, OverflowError):
        return False
