"""Bind each joint prep proposal to its separate worker projection.

A consistency check between local logs, not an authenticated attestation.
"""
import hashlib
import json

KEYS = ("round", "commandId", "command", "proposedCommand", "decisionSource", "action",
        "actionId", "alphaArk", "timeLeftSec", "reserveSec", "result")


def _json(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=str, allow_nan=False)


def receipt(row, session, seq):
    if (row.get("decision") != "prep" or not isinstance(session, str) or not session
            or type(seq) is not int or seq < 1):
        raise ValueError("Invalid prep identity")
    alpha = row.get("alphaArk") or {}
    marks = [key for key in ("fillBeforeBuy", "fillBeforeRemoval") if key in alpha]
    if len(marks) > 1:
        raise ValueError("Conflicting placement proposals")
    info = dict(session=session, seq=seq, commandId=row.get("commandId"),
                source=marks[0] if marks else "ordinary")
    fields = {k: row[k] for k in KEYS if k in row}
    digest = hashlib.sha256(_json([info, fields]).encode("utf8")).hexdigest()
    return dict(info, sha256=digest)


def matches(rows, worker, session):
    """Allow diagnostics, but require each receipt before the next decision."""
    try:
        expected = [r for r in rows if r.get("decision") == "prep"]
        if any("policyReceipt" in r for r in rows):
            return False
        index = 0
        pending = False
        for row in worker:
            if "policyReceipt" in row:
                if (not pending or set(row) != {"policyReceipt"}
                        or _json(row["policyReceipt"]) != _json(receipt(expected[index], session, index+1))):
                    return False
                pending = False
                index += 1
            elif "decision" in row:
                if pending:
                    return False
                if row["decision"] == "prep":
                    if index >= len(expected):
                        return False
                    pending = True
        return not pending and index == len(expected)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError, OverflowError):
        return False
