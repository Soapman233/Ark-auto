"""Offline WPF selection -> worker configuration -> three solo economy policies.

The historical states are independent requests, with empty per-turn histories.
Never construct a controller or send a game action.
"""
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT / "runs/desktop/assessment106/integration")).resolve()
sys.path[:0] = [str(APP / "tools"), str(KIT)]
import desktop_alpha as alpha
import desktop_worker as worker

NEW, PREVIOUS, OLD = "econ-v0.4.0", "econ-v0.3.2", "econ-v0.3.0"
ARCHIVES = ("20261222-015924-n17", "trial10-n18-r1", "trial10-n18-r8", "trial10-n18-r15b")


def choices():
    if APP == ROOT:
        return [dict(mode="solo", device="adb", start="attach", alphaModel=name,
                     alphaModelSha256=alpha.HASHES[name]) for name in (NEW, PREVIOUS, OLD)]
    smoke = json.loads((OUT / "check.json").read_bytes())
    assert smoke["alphaDefault"] == alpha.DEFAULT == NEW and smoke["passed"]
    assert Path(smoke["exe"]).resolve().parent == APP
    assert (APP / "licenses/AlphaArk-0.3.2/NOTICE.md").is_file()
    assert (APP / "licenses/AlphaArk-0.4.0/NOTICE.md").is_file()
    return smoke["alphaChoices"]


def configurations(inputs):
    import yaml
    assert worker.KIT.resolve() == KIT
    engines = {}
    observed = set()
    for row in inputs:
        req = dict(row, token="offline", clientVersion="v0.12.0")
        assert req["mode"] in ("solo", "joint") and req["device"] in ("adb", "pc")
        assert req["start"] in ("attach", "jointBriefing")
        model = alpha.select(req)
        observed.add((req["mode"], req["device"], req["start"], model))
        with TemporaryDirectory(dir=OUT) as tmp:
            cfg = yaml.safe_load(worker.prepare_config(req, Path(tmp), Path("offline")).read_bytes())
        assert cfg["live"]["multi"] == (req["mode"] == "joint")
        assert cfg["live"]["policy"] == cfg["paths"]["fallback_policy"] == f"models/alpha-ark/{model}"
        path = KIT / cfg["live"]["policy"]
        assert sha256(path.read_bytes()).hexdigest() == req["alphaModelSha256"]
        engines[model] = path
    assert set(engines) == {NEW, PREVIOUS, OLD}
    if APP != ROOT:
        for model in (NEW, PREVIOUS, OLD):
            assert ("joint", "adb", "jointBriefing", model) in observed
            for device in ("adb", "pc"):
                assert ("joint", device, "attach", model) in observed
        assert {name for mode, _, _, name in observed if mode == "solo"} == {NEW, PREVIOUS, OLD}
        default = yaml.safe_load((KIT / "config.yaml").read_bytes())
        assert default["live"]["policy"] == default["paths"]["fallback_policy"] == f"models/alpha-ark/{NEW}"
    return engines


def predict(model, path, samples):
    from harness import live
    records = []
    with TemporaryDirectory(dir=OUT) as folder:
        report = worker.Report(Path(folder), dict(session="offline", mode="solo", device="adb",
                               alphaModel=model, alphaModelSha256=alpha.HASHES[model]))
        report.write("running", "offline")
        with alpha.bind(live, KIT, model, report):
            replay_states(live, path, samples, records)
        saved = json.loads((Path(folder)/"status.json").read_bytes())
        assert saved == report.doc and saved["alphaModelLoaded"] is True and saved["alphaModel"] == model
        assert saved["alphaModelSha256"] == alpha.HASHES[model]
    return records


def replay_states(live, path, samples, records):
    from harness.adapters.alpha import decode
    from harness.catalog import NEWSIM_VERSION
    from desktop_candidates import DesktopSidecar as Sidecar
    from contextlib import closing
    with closing(live.checkpoint_backend(path)) as backend:
        sc = Sidecar(str(KIT / "engines/newsim-lifted"), version=NEWSIM_VERSION, **backend.engine_options)
        try:
            for index, (_, _, state) in enumerate(samples):
                ctx = SimpleNamespace(actions=0, freezes=bool(state["self"]["shop"]["frozen"]))
                prediction = backend.decide(state, "prep", ctx=ctx, sc=sc, state=SimpleNamespace(game=index))
                result = prediction.row["alphaArk"]
                assert result["ok"] is True and result["count"] > 0
                assert 'pairEvidence' not in result
                assert math.isfinite(result["value"]) and 0 <= result["probability"] <= 1
                _, command = decode(result["action"], state["self"])
                assert prediction.command == command
                records.append((command, result["value"]))
            assert len(sc.ms["alphaArk"]) == len(samples)
        finally:
            sc.close()
            sc.p.wait(timeout=8)
            sc.p.stdin.close()
            sc.p.stdout.close()


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"], OMP_NUM_THREADS="2")
    os.chdir(KIT)
    OUT.mkdir(exist_ok=True, parents=True)
    inputs = choices()
    paths = configurations(inputs)
    data, files = [], {}
    for case in ARCHIVES:
        raw = (ROOT / "runs/desktop" / case / "live/alpha-ark/game00/decisions.jsonl").read_bytes()
        files[case] = sha256(raw).hexdigest()
        for line, event in enumerate(map(json.loads, raw.splitlines()), 1):
            if event.get("decision") == "prep" and "state" in event:
                data.append((case, line, event["state"]))
    assert len(data) == 212
    new, old, legacy = (predict(name, paths[name], data) for name in (NEW, PREVIOUS, OLD))
    assert len(legacy) == len(data) and legacy != old
    differences = []
    for (case, line, state), (now, _), (then, _) in zip(data, new, old, strict=True):
        if now != then:
            differences.append(dict(source=case, line=line, round=state["match"]["round"], new=now, old=then))
    summary = dict(offline=True, deviceInputs=0, verifiedLive=False, default=alpha.DEFAULT,
                   wpfRequests=len(inputs) if APP != ROOT else 0, historicalStates=len(data),
                   modes=Counter(s["config"]["modeId"] for _, _, s in data),
                   changedCommands=len(differences), changedValues=sum(a[1]!=b[1] for a,b in zip(new,old)))
    assert summary["changedValues"] > 0
    print(json.dumps(summary))
    (OUT / "alpha-solo.json").write_text(json.dumps(dict(summary, files=files, differences=differences),
                                              indent=2, allow_nan=False)+"\n",encoding="utf8")


if __name__ == "__main__":
    main()
