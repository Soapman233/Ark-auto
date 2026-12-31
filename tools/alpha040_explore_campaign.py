"""Collect simultaneous four-seat training games, then run PPO and paired controls offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_explore import PARTIES, run, schedule
from alpha040_explore_build import build
from alpha040_explore_parity import parity
from alpha040_explore_ppo import train
from alpha040_explore_report import evaluate, campaign_arms
from alpha040_retention import review


def campaign(root, first, training=24, holdout=16, device="cpu", workers=4, preview=False, delayed=False):
    plan = {p:dict(train=schedule(p, "train", first, training, holdout),
                   test=schedule(p, "base", first, training, holdout), seats=ids)
            for p, ids in PARTIES.items()}
    # Reserve a separate part of A's seed block for the sanity check.
    pilot = first+6000
    arms = campaign_arms(delayed)
    info = dict(groups=plan, arms=arms, workers=workers, device=device, offline=True, deviceInputs=0,
                deployed=False, verifiedLive=False, pilotSeed=pilot, pilotSimulations=6,
                training=training*4, testOpenings=holdout*4, simulations=4*(training+len(arms)*holdout))
    if preview:
        print(json.dumps(info, indent=2))
        return
    root.mkdir(parents=True, exist_ok=False)
    (root/"campaign.json").write_text(json.dumps(info, indent=2)+"\n", encoding="utf8")
    build()
    for phase in ("original", "base"):
        run(root/"pilot", "A", phase, first=pilot-5000, training=2, holdout=3)
    check = parity(root/"pilot"/"A")
    (root/"parity.json").write_text(json.dumps(check, indent=2)+"\n", encoding="utf8")

    def simulate(party, phase):
        run(root, party, phase, first=first, training=training, holdout=holdout)

    def sample(party):
        for phase in ("train","base","guide"):
            simulate(party, phase)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(sample, PARTIES))
        train(root, PARTIES, device)
        if delayed:
            train(root, PARTIES, device, delayed=True)
        for arm in arms[2:]:
            list(pool.map(lambda p:simulate(p, arm), PARTIES))
    evaluate(root, device, delayed=delayed)
    review(root, delayed=delayed)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path, help="Unused output directory")
    cli.add_argument("--first", type=int, required=True, help="First seed of 40000 unused seeds")
    cli.add_argument("--training", type=int, default=24)
    cli.add_argument("--holdout", type=int, default=16)
    cli.add_argument("--workers", type=int, choices=(1,2,3,4), default=4)
    cli.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    cli.add_argument("--preview", action="store_true")
    cli.add_argument("--delayed", action="store_true", help="Also fit round-end credit on the same training split")
    campaign(**vars(cli.parse_args()))
