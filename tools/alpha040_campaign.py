"""Run the local Rust campaigns in parallel, sharing one trainer and one verifier."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_lineups import PARTIES, bands, require, run, schedule


def campaign(root, first, training, holdout, device, workers, commands, isolated, preview=False):
    plan = {}
    for party, ids in PARTIES.items():
        train = schedule(party, "train", first, training, holdout)
        test = schedule(party, "base", first, training, holdout)
        plan[party] = dict(ids=ids, bands=bands(party), train=train, test=test)
    summary = dict(parties=plan, commands=commands, workers=workers, device=device,
                   isolated=isolated, offline=True, deviceInputs=0, verifiedLive=False,
                   matches=4*training+(8+15*isolated)*holdout)
    if preview:
        print(json.dumps(summary,indent=2))
        return
    from alpha040_ppo import experiment
    from alpha040_lineup_report import analyze
    root.mkdir(parents=True,exist_ok=False)
    (root/"campaign.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf8")

    def simulate(party, phase, seat=None):
        run(root,party,phase,first=first,training=training,holdout=holdout,seat=seat,commands=commands)

    def collect(party):
        simulate(party,"train")
        simulate(party,"base")

    def replay(party):
        simulate(party,"trial")
        if isolated:
            for seat, sid in enumerate(PARTIES[party]):
                if sid is not None:
                    simulate(party,"trial",seat)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(collect,PARTIES))
        experiment(root,PARTIES,device)
        list(pool.map(replay,PARTIES))
    result = analyze(root, device, isolated)
    require(result["deploy"] is False, "Research runs cannot switch the client")
    report = root/("paired-seats.json" if isolated else "paired.json")
    report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print(result["overall"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path,help="New output directory")
    cli.add_argument("--first",type=int,required=True,help="Beginning of an unused 40000-seed range")
    cli.add_argument("--training",type=int,default=32,help="Training matches per party")
    cli.add_argument("--holdout",type=int,default=16,help="Paired matches per party")
    cli.add_argument("--workers",type=int,choices=(1,2,3,4),default=4)
    cli.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    cli.add_argument("--commands",action="store_true")
    cli.add_argument("--isolated",action="store_true",help="Also vary one seat at a time")
    cli.add_argument("--preview",action="store_true",help="Show assignments without running the engine")
    campaign(**vars(cli.parse_args()))
