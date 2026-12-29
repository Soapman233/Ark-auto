"""One four-seat PPO update with observable action costs and legal prefix supervision."""
import argparse
from pathlib import Path

import alpha_tempo as tempo
import alpha_challenger as base

VOCAB = base.coop.SOURCE / "training/econ/full/vocab.json"
RULES = base.coop.ROOT / "client/data/joint-reserves.json"
OUT = base.coop.ROOT / "runs/desktop/assessment080/clock-policy"
HASHES = {VOCAB:"c1fade6ecf5d597e2ab6de6c1dba6612fed93b35aa53e67eeea8c57316fcade8",
          RULES:"a3241a8e080ef1133b336f746a1c20f9513a7c0529ed3d56e72ff5261d2ad193"}
BLIND = (1550100000, 192)
RATE = .000012


def quotes(vocab, rules):
    result = {}
    for label, section, kind in (("sell+award","chess","rewardSales"),
                                  ("equip+award","items","rewardItems"),
                                  ("equip+grant","items","grantItems")):
        tokens = vocab[section]
        ids = [tokens.index(card) + 1 for card in rules[kind]]
        if len(set(ids)) != len(ids) or any(tokens.count(card) != 1 for card in rules[kind]):
            raise ValueError("Duplicate quote")
        result[label] = (ids, rules["costs"][label])
    if set(result["equip+award"][0]) & set(result["equip+grant"][0]):
        raise ValueError("Ambiguous equipment")
    return result


class ClockPolicy(tempo.Chained):
    checkpoints = ("clock-1",)

    def __init__(self, source, mapping):
        super().__init__(source)
        self.mapping = mapping

    def commitments(self, run, costs):
        import numpy as np
        # Quote only the trained seat. Do not change the cost debited per
        # observed action. Mandatory offers are charged when they occur.
        required = np.empty(run.K, dtype=np.float32)
        for g in run.games[::4]:
            start, end = g["kstart"], g["kstart"] + g["k"]
            sl = slice(start, end)
            types = run.ct[sl]
            quoted = required[sl]
            quoted[:] = costs[types]
            buys = np.flatnonzero(types == 1)
            features = run.cd[start + buys, 5]
            if not np.isin(features, [0, 1]).all():
                raise ValueError("Unknown merge indicator")
            # Rust logs expose merge eligibility but not the full shop and
            # inactive-bond context. Use the highest desktop merge allowance.
            merged = buys[features == 1]
            quoted[merged] = 44.7
            self.stats["mergeCandidates"] += len(merged)
            for label, (ids, price) in self.mapping.items():
                sell = label == "sell+award"
                keys = run.cA[sl] if sell else run.cI[sl]
                match = (types == (2 if sell else 8)) & np.isin(keys, ids)
                quoted[match] = price
                self.stats[label] += int(match.sum())
        return required

    @staticmethod
    def penalty(run, steps, b, old, cur):
        # Lower field preference than chain-1. Keep the original policy
        # close when the clock cannot distinguish two feasible decisions.
        return .25 * tempo.Tempo.penalty(run, steps, b, old, cur)


def experiment():
    base.verify_inputs()
    for file, digest in HASHES.items():
        base.coop.verify(file, digest)
    return dict(initial=base.coop.HASHES[base.coop.TEST], train=base.SPLITS["train"], salts=[0,1,2],
                blind=list(BLIND), rate=RATE, epoch=1, commitment=44.7, fieldLossScale=.25,
                engine=base.coop.digest(base.coop.ENGINE), vocab=HASHES[VOCAB], rules=HASHES[RULES],
                cost=list(tempo.COST), prep=list(tempo.PREP), entry=11.823,
                gate="no fewer main/hidden wins, lower 95% paired contribution bound above zero")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["fit","blind","verify"])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--source", type=Path, default=base.DEFAULT)
    parser.add_argument("--jobs", type=int, choices=range(1,9), default=4)
    args = parser.parse_args()
    root, source = args.out.resolve(), args.source.resolve()
    plan = experiment()
    if args.stage == "fit":
        groups = base.read(source/"grouped/plan.json")
        if (base.read(source/"plan.json")["train"] != plan["train"] or groups["train"] != plan["train"]
                or groups["salts"] != plan["salts"]):
            raise ValueError("Incompatible training splits")
        root.mkdir(exist_ok=False, parents=True)
        base.save(root/"plan.json", plan)
        adapter = ClockPolicy(source, quotes(base.read(VOCAB), base.read(RULES)))
        base.fit(root, "cuda", grouped=True, adaptation=adapter, rate=RATE)
        fit = base.read(root/"fit.json")
        epoch, = fit["epochs"]
        if (epoch["name"] != ClockPolicy.checkpoints[0] or fit["games"] != 1536
                or not all(fit["adaptation"][key] for key in (*adapter.mapping,"mergeCandidates","fieldWindows"))):
            raise ValueError("Missing training examples")
        base.save(root/"selection.json", dict(name=epoch["name"], sha256=epoch["sha256"],
                                               reference=plan["initial"], deployment=False))
        return
    epoch, = base.read(root/"fit.json")["epochs"]
    name, = ClockPolicy.checkpoints
    frozen = dict(name=name, sha256=epoch["sha256"], reference=plan["initial"], deployment=False)
    if (base.read(root/"plan.json") != plan or epoch["name"] != name
            or base.read(root/"selection.json") != frozen):
        raise ValueError("Registration changed")
    policy = root/"weights"/name/"model"
    base.coop.verify(policy, frozen["sha256"])
    base.coop.verify(policy.with_suffix(".json"), base.coop.META)
    seed, n = BLIND

    if args.stage == "verify":
        # Reconstruct both arms from per-match records. Never relaunch a blind
        # run while checking its report, even when one arm is missing.
        rows = [base.read_rows(root/"blind"/arm, n, seed) for arm in ("reference", name)]
        report = base.comparison(*rows)
        if report != base.read(root/"blind/report.json"):
            raise ValueError("Recorded blind comparison differs from games")
        print(report)
        return

    def play(label, weights):
        return base.coop.run(root/"blind"/label, base.coop.config(base.GEN), weights,
                             n, seed, args.jobs, base.coop.ENGINE, teammate=base.coop.TEST)[0]
    comparison = base.comparison(play("reference", base.coop.TEST), play(name, policy))
    base.save(root/"blind/report.json", comparison)
    print(comparison)


if __name__ == "__main__":
    main()
