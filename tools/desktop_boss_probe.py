"""Offline regression for field destinations on one archived multiplayer map.

Run with the selected app's ArkHarness runtime/python.exe -I -B -X utf8.
The source archive stays local. No controller, gameplay actions or screen reads.
The last game05 state predates the failing deployment. Only the destination of
an existing field candidate is compared, including when the model chose equip.
"""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
KIT = Path(".runtime/ark-full/ArkHarness")
# (game, line, round, field, candidate UID, original destination column).
# These states all have seven deployed operators and one free deployment.
CASES = (
    (0, 49, 7, "normal", 16, 7),
    (4, 7, 14, "bossLeft", 1, 3),
    (4, 18, 14, "bossLeft", 4, 7),
    (4, 31, 14, "bossLeft", 19, 8),
    (5, 14, 15, "bossRight", 2, 9),
    (5, 15, 15, "bossRight", 2, 9),
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sample(archive, game, line, rnd, field, uid):
    path = archive / f"game{game:02}" / "decisions.jsonl"
    raw = path.read_bytes().splitlines()[line - 1]
    event = json.loads(raw)
    state = event["state"]
    own = state["self"]
    assert event["decision"] == "prep" and event["round"] == state["match"]["round"] == rnd
    assert state["config"]["modeId"] == "mode_multi_abyss"
    assert state["match"]["stageId"] == "act3autochess_m06" and own["deployField"] == field
    assert own["deployCount"] == 7 and own["deployCap"] == 8
    slots = [i for i, p in enumerate(own["hand"]) if p and p["uid"] == uid and p["kind"] == "chess"]
    assert len(slots) == 1
    if field == "bossRight":
        assert slots == [9] and own["hand"][9]["id"] == "chess_char_4_18_a"
    return state, hashlib.sha256(raw).hexdigest()


def candidate(reply, own, uid):
    # Inspect the bridge's own post-legality, pre-selection shortlist. Do not
    # recreate the simulator's _legal or guess a tile if the action is absent.
    evidence = reply["pairEvidence"]
    assert evidence["version"] == 1 and evidence["count"] == reply["count"]
    hits = []
    for role in ("first", "second", "rival"):
        item = evidence[role]
        if item and item["action"]["kind"] == "field" and item["action"]["uid"] == uid:
            hits.append((role, item))
    assert hits and all(item == hits[0][1] for _, item in hits), "Missing or ambiguous archived field candidate"
    info = hits[0][1]
    assert 0 <= info["index"] < reply["count"]
    to = info["action"]["to"]
    assert to["area"] == "board" and type(to["row"]) is int and type(to["col"]) is int
    row, col = to["row"], to["col"]
    assert f"{row},{col}" in own["deployTiles"]
    assert all((p["row"], p["col"]) != (row, col) for p in own["board"] if p)
    return dict(roles=[k for k, _ in hits], index=info["index"], tile=[row, col],
                selected=reply["action"] == info["action"], selectedKind=reply["action"]["kind"])


def run(app, archive, expected):
    kit = app / KIT
    if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode
            and Path(sys.executable).samefile(kit / "runtime/python.exe")):
        raise SystemExit("Use the selected ArkHarness runtime/python.exe -I -B -X utf8")
    for key in tuple(os.environ):
        if key.upper().startswith(("NODE_", "ARK_", "SH_", "ECON_", "SP_")):
            del os.environ[key]
    os.environ.update(RAYON_NUM_THREADS="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                      UV_THREADPOOL_SIZE="1", NODE_OPTIONS="--v8-pool-size=1")
    sys.path[:0] = [str(app / "tools"), str(kit)]
    import desktop_alpha
    import desktop_alpha040
    from desktop_candidates import DesktopSidecar
    from harness import catalog

    model = kit / "models/alpha-ark/econ-v0.4.0"
    manifest = kit / "engines/alpha040/assets.json"
    engine = manifest.parent / "ark_alpha040.exe"
    assert digest(model) == desktop_alpha.HASHES[model.name]
    assert digest(manifest) == desktop_alpha040.MANIFEST
    assert digest(engine) == json.loads(manifest.read_bytes())[engine.name]
    hooks = [app / "tools" / filename for filename in ("desktop_candidates.py", "desktop_candidates.mjs",
                                                       "desktop_facing.py", "desktop_pair_evidence.mjs")]
    hooks.append(kit / "bridge/alpha_ark.mjs")
    assert Path(inspect.getfile(DesktopSidecar)).samefile(hooks[0])
    params = inspect.signature(DesktopSidecar).parameters
    supported = "pc_joint" in params
    assert supported or expected == "original"
    if supported:
        assert params["pc_joint"].default is False
    report = dict(offline=True, controllers=0, deviceInputs=0, exactReplay=False,
                  expected=expected, pcJointParameter=supported, counters="independent, zeroed",
                  sha256={p.name: digest(p) for p in (*hooks, model, engine, Path(__file__))}, rows=[])
    for pc in (False, True):
        opts = {"pc_joint": True} if pc and supported else {}
        sc = DesktopSidecar(str(kit / "engines/newsim-lifted"), version=catalog.NEWSIM_VERSION,
                            allow_direct=False, **opts)
        try:
            for game, line, rnd, field, uid, original_col in CASES:
                state, sha = sample(archive, game, line, rnd, field, uid)
                reply = sc.request("alphaArk", state, path=str(model), phase="econ",
                                   alphaMode="coop", econLinks=[], fielded=[], benched=[],
                                   frozen=state["self"]["shop"]["frozen"],
                                   stats=dict(buys=0, sells=0, refreshes=0, steps=0))
                desktop_alpha040.receipt(reply, "coop")
                result = candidate(reply, state["self"], uid)
                target = 5 if pc and field == "bossRight" and expected == "guarded" else original_col
                tag = f"game{game:02}.{line}"
                assert result["tile"] == [9, target], (tag, pc, target, result)
                report["rows"].append(dict(sample=tag, lineHash=sha, pc=pc, field=field, round=rnd,
                                           uid=uid, count=reply["count"], **result))
            assert sc.seq == len(CASES)
        finally:
            sc.p.stdin.close()
            try:
                sc.p.wait(timeout=8)
            except Exception:
                sc.close()
                sc.p.wait(timeout=8)
                raise
            finally:
                sc.p.stdout.close()
    for a, b in zip(report["rows"], report["rows"][len(CASES):]):
        assert a["lineHash"] == b["lineHash"] and a["sample"] == b["sample"]
        # Changing the proposed tile must not change this shortlist's identity
        # or be reported as a different selection.
        assert dict(a, pc=True, tile=b["tile"]) == b
    assert all(digest(p) == report["sha256"][p.name] for p in hooks)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=ROOT, help="worktree or extracted desktop directory")
    parser.add_argument("--archive", type=Path, default=ROOT / KIT / "logs/live/alpha-ark",
                        help="local directory containing game00, game04 and game05")
    parser.add_argument("--expect", choices=("original", "guarded"), required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.app.resolve(), args.archive.resolve(), args.expect), indent=2))


if __name__ == "__main__":
    main()
