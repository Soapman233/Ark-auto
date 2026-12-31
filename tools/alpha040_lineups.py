"""Disjoint four-seat Rust campaigns. No client or device code is imported."""
from pathlib import Path
from hashlib import sha256
from argparse import ArgumentParser
import json
import os
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
from alpha040_rollout import require

# Each party has unique commanders. A separate default seat is never optimized.
PARTIES = {"A": ("court", "xiexu", "sargon", "leithanien"),
           "B": ("assist", "siracusa", "kjerag", "ursus"),
           "C": ("precision", "vision", "victoria", "iberia"),
           "D": ("yan", "meter", "limit", None)}
RUNTIME = ref.ROOT / ".runtime"
CATALOG = ref.ROOT / "client/data/styles.json"
CONFIG = Path(ref.__file__).with_suffix(".json")
ENGINE = RUNTIME / "alpha040/engine/target/release/sh_env.exe"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def styles():
    catalog = read(CATALOG)
    ids = [sid for party in PARTIES.values() for sid in party if sid]
    require(len(ids) == len(catalog) == len(set(ids)) == 15 and set(ids) == {s["id"] for s in catalog},
            "Unexpected roster, review party assignments")
    return {s["id"]: s for s in catalog}


def bands(party):
    catalog = styles()
    out = [catalog[s]["commander"] if s else "band_amiya" for s in PARTIES[party]]
    require(len(set(out)) == len(out) == 4, "Ambiguous commander")
    return out


def schedule(party, phase, first, training, holdout):
    require(0 <= first <= 2**32-40000 and 2 <= training <= 128 and 1 <= holdout <= 128,
            "Invalid experiment sizes")
    start = first + 10000 * list(PARTIES).index(party)
    if phase == "train":
        return start, training
    require(phase in ("base", "trial"), "Invalid split")
    return start + 5000, holdout


def checked(rows, party, first, count):
    wanted = bands(party)
    games = {}
    cursor = 0
    for r in rows:
        coop = r["real"]["coop"]
        seed, seat = r["seed"], coop["seat"]
        require(not r["err"] and coop["mode"] == "mode_multi_abyss" and r["n"] > 0
                and r["start"] == cursor and type(seat) is int and 0 <= seat < 4
                and wanted[seat] == r["band"] and dict(coop["draft"]) == dict(enumerate(wanted)),
                "Missing or substituted seat")
        match = games.setdefault(seed, {})
        require(seat not in match, "Repeated seat")
        match[seat] = r
        cursor += r["n"]
    require(set(games) == set(range(first, first+count))
            and all(set(g) == set(range(4)) for g in games.values()), "Missing games")
    return games


def check_seat(party, phase, seat):
    require(phase == "trial" and type(seat) is int and 0 <= seat < 4
            and PARTIES[party][seat] is not None, "No candidate at this seat")


def settings(party, commands):
    config = read(CONFIG)
    env = config["environment"]
    for key, path in config["files"].items():
        require((RUNTIME/path).exists(), "Missing "+path)
        env[key] = str(RUNTIME/path)
    for name in ref.EXPECTED:
        ref.read_verified((ref.SOURCE if name.endswith(".py") else ref.WEIGHTS.parent)/name)
    wanted = bands(party)
    env.update(ECON_COOP_BANDS=",".join(wanted), OPENBLAS_NUM_THREADS="1")
    if commands:
        env["ECON_CMD_CAND"] = "1"
    return env


def run(root, party, phase, *, first=102100000, training=24, holdout=8, jobs=2, seat=None, commands=False):
    first, count = schedule(party, phase, first, training, holdout)
    env = settings(party, commands)
    wanted = bands(party)
    root = root.resolve()
    family = root/party
    target = family/phase
    if seat is not None:
        check_seat(party,phase,seat)
        target = family/"isolated"/PARTIES[party][seat]
    nets = {}
    if phase == "trial":
        learned = read(family/"model/result.json")
        require(learned["training"] == digest(family/"train/games.json") and
                set(learned["models"]) == set(filter(None, PARTIES[party])), "Mismatched update")
        for idx, (sid, band) in enumerate(zip(PARTIES[party], wanted)):
            if sid and seat in (None,idx):
                stem = family/"model"/sid
                require("," not in str(stem) and "=" not in str(stem)
                        and digest(stem) == learned["models"][sid]["sha256"]
                        and digest(stem) != ref.EXPECTED[ref.WEIGHTS.name]
                        and digest(stem.with_suffix(".json")) == ref.EXPECTED[ref.WEIGHTS.name+".json"],
                        "Unverified policy")
                nets[band] = str(stem)
        env["ECON_COOP_NETS"] = ",".join(k+"="+v for k, v in nets.items())
        control = read(family/"base/plan.json")
        require((control["phase"],control["party"],control["seed"],control["count"]) ==
                ("base",party,first,count) and control["engine"] == digest(ENGINE)
                and control["settings"] == {k:v for k,v in env.items() if k!="ECON_COOP_NETS"},
                "No matching baseline")
        train = read(family/"train/plan.json")
        require(first >= train["seed"]+train["count"] and train["settings"] == control["settings"],
                "Incompatible collection settings or training seed overlap")
    launch(ENGINE, target, party, phase, first, count, jobs, env, nets)


def launch(engine, target, party, phase, first, count, jobs, env, nets):
    require(jobs in (1, 2, 4), "jobs must be 1, 2 or 4")
    args = [str(engine),str(target),"policy",str(count),str(first),str(ref.WEIGHTS),"0",str(jobs)]
    plan = dict(party=party, styles=PARTIES[party], phase=phase, seed=first, count=count,
                args=args, settings=env, engine=digest(engine), config=digest(CONFIG),
                catalog=digest(CATALOG), policies={b:digest(Path(v)) for b,v in nets.items()})
    target.mkdir(parents=True, exist_ok=False)
    (target/"plan.json").write_text(json.dumps(plan,indent=2)+"\n", encoding="utf8")
    parent = {k:v for k,v in os.environ.items() if not k.upper().startswith(("SH_","ECON_","SP_","UPEVAL_"))}
    with (target/"engine.log").open("xb") as log:
        subprocess.run(args, cwd=RUNTIME/"alpha040", env={**parent, **env},
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=max(240,count*120))
    stats = json.loads((target/"engine.log").read_bytes().splitlines()[-1])
    require(stats["games"] == count*4 and not stats["errors"] and not stats["gen"]["errors"]
            and stats["gen"]["applied"] > 0, "Incomplete Rust simulation")
    matches = checked(read(target/"games.json")["games"], party, first, count)
    result = dict(offline=True, deviceInputs=0, verifiedLive=False, matches=len(matches),
                  gamesHash=digest(target/"games.json"), stats=stats, eligible=not stats["gen"]["fallback"])
    (target/"completed.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print(party, phase, count, result["gamesHash"], stats["gen"], flush=True)


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("party", choices=PARTIES)
    ap.add_argument("phase", choices=["train","base","trial"])
    ap.add_argument("--first", type=int, default=102100000)
    ap.add_argument("--training", type=int, default=24)
    ap.add_argument("--holdout", type=int, default=8)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--seat", type=int, choices=range(4), help="Only change this seat for trial")
    ap.add_argument("--commands", action="store_true", help="Include active commander actions")
    run(**vars(ap.parse_args()))
