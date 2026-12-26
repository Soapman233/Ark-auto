"""Rebuild projections first, then compare with separate desktop runs. No fitting."""
from pathlib import Path
from copy import deepcopy
from hashlib import sha256
from math import isclose
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "runs/desktop"
DIR = BASE / "assessment055"
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"), str(KIT), str(ROOT / "tools")]
from alliance_visible import evaluate, project
import desktop_alliance as alliance
from desktop_candidates import DesktopSidecar
from harness.catalog import NEWSIM_VERSION
from harness.decision import checkpoint_backend

OLD = KIT / "models/alpha-ark/econ-v0.3.0"
NEW = ROOT / ".runtime/upstream/alpha-ark-v0.3.2/econ-v0.3.2"


def load(p):
    return json.loads(p.read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def fixtures():
    styles = {s["id"]: s for s in load(APP / "client/data/styles.json")}
    cases = {}
    for path in sorted((BASE / "assessment053/parity/corrected").glob("449*.json")):
        data = load(path)
        orig = ROOT / "runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus" / path.name
        assert data["provenance"]["originalSha256"] == digest(orig)
        assert data["split"] == "valid" and data["seed"] not in cases
        style = styles[data["style"]]
        f = data["first"]["fixture"]
        before = deepcopy(f)
        visible = project(f, style)
        changed = deepcopy(f)
        own = changed["state"]["self"]
        changed["target"] = 999
        changed["state"]["opponents"] = [1]
        changed["state"]["match"]["pool"] = {"unused": 975}
        own["links"] = [[1,2]]
        own["board"][0]["linkEndpoints"] = [1,2]
        own.setdefault("diy", {})["not_in_hand_or_shop"] = {"charId": "never"}
        if f["kw"]["phase"] == "offer":
            own["shop"]["slots"] = [{"id":"covered","price":9}]
            assert visible["state"]["self"]["shop"]["slots"] == []
        assert visible == project(changed, style) and f == before
        cases[data["seed"]] = (style, f, digest(path))
    assert len(cases) == 100
    return cases


def run(net, cases):
    model = alliance.weights()
    sc = DesktopSidecar(str(KIT / "engines/newsim-lifted"), version=NEWSIM_VERSION,
                        **checkpoint_backend(OLD).engine_options)
    try:
        return [dict(seed=seed, style=style["id"], sourceSha256=source_hash,
                     **evaluate(sc, net, f, style, alliance.FEATURES, model))
                for seed,(style,f,source_hash) in cases.items()]
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()


def check():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    assert digest(OLD) == "ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131"
    assert digest(NEW) == "2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c"
    assert digest(Path(str(NEW)+".json")) == digest(Path(str(OLD)+".json"))
    cases = fixtures()
    runs = {"old":run(OLD, cases), "new":run(NEW, cases)}
    previous = load(BASE / "assessment054/alpha032/desktop.json")
    release = load(DIR / "bundle/alliance-holdout.json")
    manifest = json.loads((DIR / "bundle/summary.json").read_text("utf-8-sig"))
    assert manifest["passed"] and manifest["version"] == "0.5.5"
    assert release["model"] == alliance.HASH
    assert manifest["previewModel"].lower() == alliance.HASH
    out = dict(offline=True, verifiedLive=False, deviceInputs=0, split="valid", fittingAllowed=False,
               sample="First recorded divergence, seat 0. No rewards, transitions or labels reused.",
               openings=104, withoutFixture=release["noCandidate"], evaluated=len(cases),
               projection=digest(ROOT/"tools/alliance_visible.py"), engineHashes=[digest(OLD),digest(NEW)],
               desktopSource="project" if APP == ROOT else "extracted",
               referenceExeSha256=manifest["sha256"],
               runtime={f:digest(APP/"tools"/f) for f in ("desktop_squad.mjs","desktop_candidates.mjs",
                        "desktop_alliance.mjs","desktop_candidates.py","desktop_alliance.py")},
               archiveHashes=[digest(BASE/"assessment054/alpha032/desktop.json"),
                              digest(DIR/"bundle/alliance-holdout.json")])
    for label, rows in runs.items():
        reference = {(r["seed"],r["device"]):r for r in previous[label]["records"]}
        assert len(reference)==200
        for r in rows:
            for device in ("pc","adb"):
                ref = reference[r["seed"],device]
                for k in ("action", "count", "style", "wouldChange"):
                    assert r[k] == ref[k], (label, r["seed"], k, r[k], ref[k])
                assert r["alternative"] == ref["proposal"], (label, r["seed"], r, ref)
                if ref["score"] is None:
                    assert r["score"] is None
                else:
                    assert isclose(r["score"],ref["score"],rel_tol=1e-10,abs_tol=1e-10)
        out[label] = dict(decisions=len(rows), scored=sum(r["score"] is not None for r in rows),
                          recommended=sum(r["wouldChange"] for r in rows), matchedArchives=len(reference),
                          rows=rows)
    current = {r["seed"]: r for r in runs["old"]}
    assert len(release["records"])==200
    for record in release["records"]:
        r = current[record["seed"]]
        dec = record["on"]["decision"]
        assert record["desktop"]["prediction"]["action"] == r["action"]
        assert r["modelInputs"] == (dec and dec["modelInputs"])
        assert r["alternative"] == (dec and dec["alternative"])
    out["releaseMatches"] = len(release["records"])
    out["baseChanges"] = [r["seed"] for r in runs["new"] if r["action"] != current[r["seed"]]["action"]]
    out["differentFromFullInformation"] = sorted(set(r["seed"] for r in release["records"] if not r["exact"]))
    assert len(out["withoutFixture"]) == 4
    assert all(digest(ROOT/"tools"/file)==value for file,value in out["runtime"].items())
    assert sorted(out["baseChanges"]) == sorted(r["seed"] for r in previous["delta"] if r["change"])
    (DIR / "visible-replay.json").write_text(json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2)+"\n",encoding="utf-8")
    print("PASS", out["releaseMatches"], "release checks",len(out["baseChanges"]), "changes, no device inputs")


if __name__ == "__main__":
    check()
