"""Post-training check of capacity, award and follow-up risk. Never used in fitting."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_sale_audit import PIN, digest, point, read, require, seal
from ark_sale_experiment import _AWARDS, features

VERIFIED = "86bcc1a649b5f1e70096c0ac29695d35a84393cb01165be96a433f54643c56e7"


def signals(q, tokens, award):
    unseen = 10-q["x"][3]-sum(t[0] in (1,4) and t[11] == 2 for t in tokens)
    require(unseen >= 0 and type(award) is bool, "Invalid hand evidence")
    card = q["other"]
    same = sum(t[0] == 1 and (t[1],t[11]) == (card["code"],card["zone"]) for t in tokens)
    require(same > 0, "No matching operator")
    return dict(award=award, possibleSummon=bool(q["original"]["zone"] == 1 and unseen),
                duplicate=same > 1, review=award or bool(unseen and q["original"]["zone"] == 1))


def compare(baseline, changed):
    room = baseline["room"] != changed["room"]
    cash = baseline["net"] != changed["net"]
    incoming = bool(changed["newCards"] or changed["newOffers"])
    return dict(different=room or cash or incoming, room=room, cash=cash, incoming=incoming,
                soldAgain=changed["soldStep"] is not None, later=bool(changed["laterSale"]))


def report(base, save):
    root = base/"assessment152/sales"
    tasks = read(root/"frozen.json", PIN)["tasks"]
    cards = features._cards()[0]
    prior = []
    for q in tasks:
        home = base/"assessment142/train"/str(q["seed"])
        inputs = point._inputs(home,q["step"])
        require(inputs[-1] == q["fingerprint"],"Changed sale inputs")
        prior.append(signals(q,inputs[0],cards[q["other"]["code"]]["chessId"] in _AWARDS["rewardSales"]))
    groups = {k:Counter() for k in ("all","review","unflagged","duplicate","award","possibleSummon")}
    evidence = []
    for q,signals_,row in zip(tasks,prior,read(root/"verified.json",VERIFIED)["rows"],strict=True):
        require(q["seed"] == row["seed"] and not row["fallback"],"Wrong comparison")
        outcome = compare(row["original"],row["other"])
        for k,counts in groups.items():
            if k == "all" or signals_.get(k,k == "unflagged" and not signals_["review"]):
                counts.update(n=1,**{name:int(v) for name,v in outcome.items()})
        evidence.append(dict(seed=q["seed"],signals=signals_,outcome=outcome))
    data = dict(verified=VERIFIED, runner=digest(Path(__file__)), postHoc=True,
                independent=False, deployed=False, deviceInputs=0, groups=groups, evidence=evidence)
    print(seal(root/"effects.json",data,save),groups)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    report(args.base.resolve(),args.save)
