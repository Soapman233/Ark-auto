"""One fixed economic policy update on early, executable preparation prefixes.

The projected clock is for offline supervision only. No deadline or input guard
in the client is changed. Keep previously viewed seeds out of the new blind run.
"""
import argparse
from collections import Counter
from pathlib import Path

import alpha_challenger as base

PREP = (0, 65, 65, 65, 95, 95, 100, 105, 105, 125, 125, 125, 125, 150, 195, 215)
# Rust T_END through T_OFFER, seconds from the cold JS clock.
COST = (0., 12.1, 6.2, 4.5, 5.2, 5.9, 3.5, 3.5, 5.8, 5.9)
OUT = base.coop.ROOT / "runs/desktop/assessment079/tempo"
BLIND = (1549200000, 128)
CHAIN_BLIND = (1549400000, 192)


def eligible(round_id, left, deployed, choices):
    """Before a normal late cut, favor a feasible field over more turnover."""
    return (1 <= round_id <= 13 and 19 <= left <= 35.8 and 0 <= deployed < 1
            and 6 in choices and 0 in choices and any(x in choices for x in (1, 2, 3, 7)))


class Tempo:
    checkpoints = ("tempo-1",)

    def __init__(self, source):
        self.source = source
        self.stats = Counter()

    def prepare(self, run):
        import numpy as np
        chosen = run.koff[:-1] + run.a
        use = np.zeros(run.N, dtype=bool)
        run.urgent = np.zeros(run.N, dtype=bool)
        for g in run.games[::4]:
            current = 0
            for i in range(g["start"], g["start"] + g["n"]):
                rnd = int(run.round[i])
                kind = int(run.ct[chosen[i]])
                if not rnd or kind in (10, 12):
                    continue
                if current != rnd:
                    current = rnd
                    left = PREP[rnd] - 11.823
                    closed = False
                if closed:
                    continue
                lo, hi = run.koff[i:i+2]
                choices = run.ct[lo:hi]
                if kind == 11 or kind == 2 and run.cI[chosen[i]] or kind >= len(COST):
                    self.stats["unsupportedStops"] += 1
                    closed = True
                    continue
                deployed = float(run.tf[run.toff[i], 16])
                floor = 26 if rnd >= 14 else 12
                if deployed > 0 and 0 in choices and left < floor + max(7, COST[kind]):
                    self.stats["budgetStops"] += 1
                    closed = True
                    continue
                if hi-lo > 1:
                    use[i] = True
                    run.urgent[i] = eligible(rnd, left, deployed, choices)
                left -= COST[kind]
                if kind == 0:
                    closed = True
        self.stats["inputDecisions"] += len(run.steps)
        run.steps = run.steps[use[run.steps]]
        self.stats["earlyDecisions"] += len(run.steps)
        self.stats["fieldWindows"] += int(run.urgent.sum())

    @staticmethod
    def penalty(run, steps, b, old, cur):
        import torch
        # Tilt probabilities for close field choices. Leave the teacher's order
        # within each action class untouched. The label uses only current state.
        active = torch.as_tensor(run.urgent[steps], device=cur.device)
        field = b["cmask"] & (b["ct"] == 6)
        legal = b["cmask"] & (b["ct"] != 11) & ~((b["ct"] == 2) & (b["cI"] != 0))
        masked = old.masked_fill(~legal, -1e9)
        target = (masked + 1.4 * field).softmax(1)
        predicted = cur.masked_fill(~legal, -1e9).log_softmax(1)
        return -2.0 * ((target * predicted).sum(1) * active).mean()


class Chained(Tempo):
    """Condition on legal alternatives, discard overrunning compulsory reward chains."""
    checkpoints = ("chain-1",)

    def prepare(self, run):
        import numpy as np
        chosen = run.koff[:-1] + run.a
        use = np.zeros(run.N, dtype=bool)
        run.urgent = np.zeros(run.N, dtype=bool)
        run.usable = (run.ct < len(COST)) & ~((run.ct == 2) & (run.cI != 0))
        costs = np.full(256, np.inf)
        costs[:len(COST)] = COST
        commitments = self.commitments(run, costs) if hasattr(self, "commitments") else None
        for g in run.games[::4]:
            current = 0
            for i in range(g["start"], g["start"] + g["n"]):
                rnd, kind = int(run.round[i]), int(run.ct[chosen[i]])
                if not rnd or kind in (10, 12):
                    continue
                if current != rnd:
                    current, left, trigger, closed = rnd, PREP[rnd] - 11.823, i, False
                if closed:
                    continue
                if kind != 9:
                    trigger = i
                lo, hi = run.koff[i:i+2]
                choices = run.ct[lo:hi]
                reserve = 26 if rnd >= 14 else 12
                allowed = run.usable[lo:hi]
                required = costs[choices] if commitments is None else commitments[lo:hi]
                allowed &= required + reserve <= left
                if left < reserve + 7 and 0 in choices:
                    allowed &= choices == 0
                if not run.usable[chosen[i]]:
                    if kind == 9:
                        # Use the observed continuation to exclude the entire
                        # chain from learning, never as a prediction feature.
                        self.stats["rewardOverruns"] += 1
                        self.stats["removedPrefixes"] += int(use[trigger:i].sum())
                        for j in range(trigger, i):
                            if use[j]:
                                a, b = run.koff[j:j+2]
                                self.stats["rolledBackMasks"] += int((~run.usable[a:b]).sum())
                        use[trigger:i] = run.urgent[trigger:i] = False
                    self.stats["cutoffs"] += 1
                    closed = True
                    continue
                if allowed.sum() > 1:
                    use[i] = True
                    self.stats["maskedCandidates"] += int((~allowed).sum())
                    run.urgent[i] = eligible(rnd, left, float(run.tf[run.toff[i], 16]), choices[allowed])
                left -= COST[kind]
                if kind == 0:
                    closed = True
        self.stats["inputDecisions"] += len(run.steps)
        run.steps = run.steps[use[run.steps]]
        self.stats["earlyDecisions"] += len(run.steps)
        self.stats["fieldWindows"] += int(run.urgent.sum())
        self.stats["retainedMasks"] = self.stats["maskedCandidates"] - self.stats["rolledBackMasks"]

    @staticmethod
    def project(run, steps, indices, batch):
        import torch
        mask = batch["cmask"]
        return mask & torch.as_tensor(run.usable[indices], device=mask.device)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("fit","blind"))
    parser.add_argument("--source", type=Path, default=base.DEFAULT)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--chain", action="store_true")
    parser.add_argument("--jobs", type=int, choices=range(1,9), default=6)
    args = parser.parse_args()
    root = (args.out or (OUT.with_name("chain") if args.chain else OUT)).resolve()
    source = args.source.resolve()
    variant, blind = (Chained, CHAIN_BLIND) if args.chain else (Tempo, BLIND)
    base.verify_inputs()
    plan = dict(train=base.SPLITS["train"], blind=list(blind), epoch=1,
                initial=base.coop.HASHES[base.coop.TEST], rollout="sample-0..3", auxiliary="late field probability",
                cost=list(COST), seconds=list(PREP), entry=11.823, paired="no main or hidden loss in count and positive lower damage bound")
    if args.chain:
        plan.update(conditional=True, discardLateRewardTriggers=True, checkpoint="chain-1")
    if args.stage == "fit":
        if base.read(source/"plan.json")["train"] != plan["train"]:
            raise ValueError("Training split changed")
        root.mkdir(exist_ok=False, parents=True)
        base.save(root/"plan.json", plan)
        base.fit(root, "cuda", adaptation=variant(source))
        fit = base.read(root/"fit.json")
        if not fit["adaptation"]["fieldWindows"] or len(fit["epochs"]) != 1:
            raise ValueError("No usable training windows")
        best, = fit["epochs"]
        base.save(root/"selection.json", dict(name=best["name"], sha256=best["sha256"],
                                             reference=plan["initial"], deployment=False))
        return
    selected = base.read(root/"selection.json")
    fit = base.read(root/"fit.json")
    epoch, = fit["epochs"]
    if (base.read(root/"plan.json") != plan or fit["engine"] != base.coop.digest(base.coop.ENGINE)
            or epoch["name"] != variant.checkpoints[0] or selected != dict(name=epoch["name"],
              sha256=epoch["sha256"], reference=plan["initial"], deployment=False)):
        raise ValueError("Experiment changed")
    policy = root/"weights"/epoch["name"]/"model"
    base.coop.verify(policy, epoch["sha256"])
    base.coop.verify(policy.with_suffix(".json"), base.coop.META)
    seed, n = blind
    def play(name, weights):
        return base.coop.run(root/"blind"/name, base.coop.config(base.GEN), weights,
                             n, seed, args.jobs, base.coop.ENGINE, teammate=base.coop.TEST)[0]
    report = base.comparison(play("reference", base.coop.TEST), play(epoch["name"], policy))
    base.save(root/"blind/report.json", report)
    print(report)


if __name__ == "__main__":
    main()
