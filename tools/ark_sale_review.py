"""Read-only reconstruction of the final hand-sale risk checks on captured rows.

Passing this diagnostic is not a receipt and grants no permission to sell.
An external, independently reviewed roster supplies last-core status.
"""
from ark_policy import Evidence, action_veto, number

SCORES = ("titleScore","catalogNameScore","levelScore","buttonScore","roundScore","timerScore")


def positive(value):
    return type(value) is int and value > 0


def review(row, *, pc, sole_core=None):
    """Return only risk flags. No default for an unverified core or missing OCR."""
    result = dict(offline=True, deviceInputs=0, removalVerified=False, authorized=False)
    try:
        command, ev = row["command"], row["handSaleEvidence"]
        slot, uid = ev["slot"], ev["uid"]
        state = row["state"]
        if (type(pc) is not bool or row.get("error") or row["decision"] != "prep"
                or command["name"] not in ("sell","g.sell") or ev["node"] != "HandSale.Click"
                or not isinstance(row["commandId"],str) or not row["commandId"].strip()
                or row["commandId"] != ev["commandId"]
                or not all(positive(ev[k]) for k in ("actionId","taskId","recognitionId","uid","round"))
                or not positive(row["round"]) or not positive(state["match"]["round"])
                or not ev["round"] == row["round"] == state["match"]["round"]
                or not positive(command["uid"]) or uid != command["uid"]
                or type(slot) is not int or not 0 <= slot < 10
                or not isinstance(state["self"]["hand"],list) or len(state["self"]["hand"]) != 10
                or ev.get("pcPressChecked",False) is not pc):
            return dict(result,reason="unbound-order")
        card = state["self"]["hand"][slot]
        receipt = row["result"]
        if (card["kind"] != "chess" or not positive(card["uid"]) or card["uid"] != uid
                or not isinstance(card["id"],str) or not card["id"]
                or type(receipt["handSlot"]) is not int or receipt["handSlot"] != slot
                or receipt["estimated"] is not True or receipt.get("submitted",True) is not True
                or any(not positive(receipt[k]["round"]) or receipt[k]["round"] != ev["round"]
                       for k in ("before","after"))):
            return dict(result,reason="unbound-order")
        if (ev["localOnly"] is not False or not positive(ev["hudSec"])
                or not all(positive(ev[k]) for k in ("leftMs","requiredMs"))
                or not number(ev["afterSec"]) or ev["afterSec"] <= 0
                or type(ev["spentMs"]) is not int or ev["spentMs"] < 0
                or not number(row["reserveSec"]) or row["reserveSec"] < ev["afterSec"]
                or ev["requiredMs"] + 1 < max(ev["afterSec"]*1000,row["reserveSec"]*1000-ev["spentMs"])):
            return dict(result,reason="clock")
        values = ev.get("scores")
        confidence = None
        if isinstance(values,dict) and all(number(values.get(k)) and 0 <= values[k] <= 1 for k in SCORES):
            confidence = min(values[k] for k in SCORES)
        # requiredMs is the final guard's whole remaining budget including
        # Ready and post-click time. Do not subtract the reserve a second time.
        left = min(ev["leftMs"]/1000,ev["hudSec"])
        evidence = Evidence(confidence,ev["requiredMs"]/1000,ev.get("identityVerified"),sole_core)
        veto = action_veto(2,evidence,slack=left)
        return dict(result,reason=veto or "no-veto",confidence=confidence,
                    slackMs=int(left*1000)-ev["requiredMs"])
    except (KeyError,IndexError,TypeError,AttributeError,OverflowError):
        return dict(result,reason="missing-evidence")
