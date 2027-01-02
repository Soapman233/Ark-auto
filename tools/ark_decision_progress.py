"""Read only the sealed, completed independent trial. Never start simulation or training."""
from hashlib import sha256
import json
from math import isclose

import ark_scout_score as score

PINS = {
    "frozen": score.PIN,
    "complete": "52d10f08dba608f440088f3960b8c32b006654ad2c5fe6d97ecd771673655d42",
    "forecast": "ecaf8c205c0cda55127c6244fb68c9bb106d3c866ebbaf194b82e20580aebf90",
    "pairs": "f40176db50697d5c5c0f431b583b085d1251896301a2bba05a17022cf3166a4f",
    "report": "f31ae98da52a444edd557a7b9dfd646a1c2fa70c63647bf674a1f98427b28768",
    "sealed": "331ccee9d88d358a8d0f5e41574af4d180d23fc59af20bc1c61129c7b39ac49f",
}


def load(root, name):
    folder = "stats" if name == "sealed" else "independent"
    raw = (root/folder/(name+".json")).read_bytes()
    if sha256(raw).hexdigest() != PINS[name]:
        raise ValueError("Changed trial file")
    return json.loads(raw)


def identical(a, b):
    return json.dumps(a,sort_keys=True,allow_nan=False)==json.dumps(b,sort_keys=True,allow_nan=False)


def compare(group, reference):
    a, b = (v["strategies"]["single"] for v in (group, reference))
    score.require(all(identical(group[k],reference[k]) for k in ("n","main","entry","fallbacks","r14"))
                  and all(type(x[k]) is int for x in (a,b) for k in ("changed","pieces"))
                  and a["changed"] == b["changed"] == a["pieces"] == b["pieces"]
                  and type(b["tokens"]) is int and b["tokens"] == 0, "Inconsistent scope")
    for key, value in a["hcl"].items():
        other = b["hcl"][key]
        score.require(type(value) is type(other) and (isclose(value, other, abs_tol=1e-14, rel_tol=0)
                      if type(value) is float else value == other), "Inconsistent arithmetic")


def independent(root):
    done, plan, forecast, pairs, report, second = (
        load(root, name) for name in ("complete","frozen","forecast","pairs","report","sealed"))
    rows = pairs["rows"]
    score.require(done["plan"] == forecast["plan"] == second["registration"] == score.PIN
                  and done["predictions"] == PINS["forecast"] and forecast["weights"] == plan["model"]
                  and pairs["complete"] == PINS["complete"] and report["pairs"] == PINS["pairs"]
                  and done["controls"] == 2*len(rows)
                  and done["interventions"] == second["replayCount"] == sum(len(r["outcomes"]) for r in rows)
                  and second["mode"] == "sealed", "Wrong trial")
    for row, choice in zip(rows,forecast["rows"],strict=True):
        score.require(identical({k:row[k] for k in ("seed","block","cohort","pick","fallback")},choice)
                      and all(type(choice[k]) is int for k in ("seed","block","fallback"))
                      and all(type(i) is int and i>=0 for i in choice["pick"].values()),
                      "Forecast changed")
    actual = score.summarize(plan, rows)
    score.require(all(identical(report[k],value) for k,value in actual.items())
                  and actual["superiority"] is second["superiority"]
                  and actual["layoutFallbacks"] == second["fallbacks"], "Wrong primary result")
    compare(actual["overall"], second["overall"])
    for name, group in actual["teams"].items():
        compare(group, second["teams"][name])
    total = actual["overall"]
    primary = total["strategies"]["single"]
    return dict(checked=True, batch=135, contender=actual["contender"], model=plan["model"],
                plan=score.PIN, originalEngine=plan["original"], baseline=plan["teacher"],
                main=total["main"], entry=total["entry"], changed=primary["changed"], hcl=primary["hcl"],
                fallbackSeeds=actual["layoutFallbacks"], superiority=actual["superiority"],
                deployed=actual["deployed"])


def combined(root, locations):
    single = locations.get("singleFile") if isinstance(locations,dict) else None
    live = isinstance(single,dict) and single.get("reviewCandidate") is True
    try:
        trial = independent(root)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        trial = dict(checked=False)
    # This offline candidate is absent from Joint130. Its own policy hash must
    # eventually be attested per session, in addition to the base Alpha model.
    return dict(independent=trial, liveSeries=live, samePolicyVerified=False,
                reviewCandidate=False, releaseAllowed=False)


def display(review):
    data = review["independent"]
    if data["checked"]:
        h = data["hcl"]
        print(f'独立四人整局 {h["n"]} 对，隐藏战胜场为完整 AlphaArk 0.4.0 {h["original"]}，'
              f'自训单移 {h["candidate"]}，翻胜 {h["gains"]}，失胜 {h["losses"]}。')
        print(f'胜率差 {100*h["delta"]:+.4f} 个百分点，95% 区间 '
              f'[{100*h["lower95"]:+.4f}, {100*h["upper95"]:+.4f}]，'
              f'布局回退 {len(data["fallbackSeeds"])} 局。独立优势' +
              ("通过。" if data["superiority"] else "未通过。"))
    else:
        print("独立复赛材料缺失、变化或核对失败，胜率优势待核对。")
    print("实机连续记录" + ("已达计数要求" if review["liveSeries"] else "未达计数要求")
          + "，尚无同一自训策略的实机凭证。双重验收未通过，暂缓发布。")
