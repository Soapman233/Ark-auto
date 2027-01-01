"""Version binding checks. --policy runs the real local desktop sidecars without a controller."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT / "runs/desktop/assessment074/engine-inventory")).resolve()
sys.path[:0] = [str(APP / "tools"), str(KIT), str(ROOT / "tests")]
import desktop_alpha as alpha

OLD, NEW = "econ-v0.3.0", "econ-v0.3.2"
LATEST = "econ-v0.4.0"
HASH = {
    LATEST: "fff9ab4cd64867fc10311d0bebe95e0bcd771b8488c649d2595e3241e853af3f",
    OLD: "ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131",
    NEW: "2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c",
}
META = "b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6"
CASES = ("court-buy-yes", "court-protect-yes", "adapted-leithanien-buy-yes",
         "leithanien-buy-no", "adapted-court-offer-yes", "adapted-court-offer-no", "alliance")


def fields(model):
    return dict(clientVersion="0.9.7", alphaModel=model, alphaModelSha256=HASH[model])


class AlphaPolicyTests(unittest.TestCase):
    def test_explicit_and_default_versions(self):
        self.assertEqual(alpha.DEFAULT, LATEST)
        self.assertEqual(alpha.select({"mode": "joint"}), LATEST)
        self.assertEqual(alpha.select({"mode": "joint", "clientVersion": "v0.7.3"}), OLD)
        self.assertIsNone(alpha.select({"mode": "training"}))
        for model in (OLD, NEW, LATEST):
            self.assertEqual(alpha.select(fields(model)), model)
            self.assertEqual(alpha.label(model), "AlphaArk " + model[6:])
            self.assertEqual(alpha.HASHES[model], HASH[model])

    def test_malformed_or_mixed_requests(self):
        valid = fields(NEW)
        for change in ({"clientVersion": "v0.7.3"}, {"clientVersion": "0.7"},
                       {"clientVersion": True}, {"alphaModel": "../" + NEW},
                       {"alphaModel": OLD}, {"alphaModel": "econ-v0.3.1"},
                       {"alphaModelSha256": HASH[OLD]}, {"alphaModelSha256": HASH[NEW].upper()},
                       {"alphaModelSha256": None}, {"mode": "training"}, {"start": "trainingLesson"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                alpha.select(dict(valid, **change))
        for missing in (("alphaModel",), ("alphaModelSha256",), ("alphaModel", "alphaModelSha256")):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                alpha.select({k: v for k, v in valid.items() if k not in missing})


@contextmanager
def reject():
    try:
        yield
    except ValueError:
        return
    raise AssertionError("Invalid AlphaArk request was accepted")


def digest(data):
    return sha256(json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()).hexdigest()


def configured_path(model, device):
    import yaml
    from desktop_worker import prepare_config
    req = dict(fields(model), mode="joint", device=device, token="offline")
    with TemporaryDirectory(dir=OUT) as folder:
        path = prepare_config(req, Path(folder), None)
        config = yaml.safe_load(path.read_bytes())
    assert config["live"]["multi"] and config["live"]["backend"] == "local"
    assert config["paths"]["fallback_policy"] == config["live"]["policy"] == "models/alpha-ark/" + model
    return (KIT / config["live"]["policy"]).resolve()


def check_assets(live):
    original = live.checkpoint_backend
    with TemporaryDirectory(dir=OUT) as tmp:
        folder = Path(tmp) / "models/alpha-ark"
        folder.mkdir(parents=True)
        for invalid in ("missing", "weight", "metadata"):
            if invalid != "missing":
                for name in (OLD, NEW, OLD + ".json", NEW + ".json", "placement.onnx", "scorer.onnx"):
                    corrupt = NEW if invalid == "weight" else NEW + ".json"
                    file = KIT / "models/alpha-ark" / name
                    (folder / name).write_bytes(b"invalid" if name == corrupt else file.read_bytes())
            report = NS(doc={})
            with reject(), alpha.bind(live, Path(tmp), NEW, report):
                live.checkpoint_backend(folder / NEW)
            assert live.checkpoint_backend is original and report.doc.get("alphaModelLoaded") is not True


def stop_sidecar(sc):
    sc.close()
    sc.p.wait(timeout=8)
    sc.p.stdin.close()
    sc.p.stdout.close()


def fixture(name, catalog, device, enabled, model):
    from test_desktop_squad import sample
    if name == "alliance":
        from test_desktop_alliance import MODE, RULES, recaptured, request
        row, _ = recaptured("sargon", catalog.for_mode(MODE), 0, "train")
        data, style = row["first"]["fixture"], RULES["sargon"]
        req = request(row, device, enabled)
    else:
        data, style, req = sample(name)
        req.update(device=device, squad10=enabled)
    req.update(fields(model))
    assert alpha.select(req) == model
    return data, style, req


def prediction(worker, sc, catalog, name, device, enabled, model, path):
    from harness.adapters.alpha import AlphaBackend, decode
    import desktop_squad as squad
    import desktop_alliance as alliance
    data, style, req = fixture(name, catalog, device, enabled, model)
    # The squad helper simulates a previous Ready. Preview requires no previous round.
    instance = worker(data, style, req, seconds=100, prior=name != "alliance")
    assert type(instance.backend) is AlphaBackend  # required by desktop_economy._verified
    assert instance.backend.checkpoint_ref() == path
    captured = []
    request = sc.request

    def trace(op, state, **kwargs):
        if op == "alphaArk":
            assert kwargs["path"] == str(path)
            captured.append(digest([state, {k:v for k,v in kwargs.items() if k not in {"path","alphaMode","econLinks"}}]))
        return request(op, state, **kwargs)

    with patch.object(sc, "request", trace):
        if data["kw"]["phase"] == "offer":
            instance.io_reward_decide()
        else:
            instance.io_decide()
    assert not squad._current.get()
    request_hash, = captured
    result = instance.row["alphaArk"]
    assert result["ok"] and result["count"] > 1 and math.isfinite(result["value"])
    assert 0 <= result["probability"] <= 1
    from test_desktop_squad import check_command
    decoded = decode(result["action"], data["state"]["self"])[1]
    check_command(instance, data, decoded)
    detail, preview = result.get("squad10"), result.get("alliance13")
    assert not (detail and preview)
    if not enabled:
        assert detail is preview is None and instance.squad10 is None
    elif name == "alliance":
        assert instance.report.doc["alliance13Sha256"] == alliance.HASH
        assert preview and preview["accepted"] is False and preview["original"] == result["action"]
    else:
        assert instance.report.doc["squad10Sha256"] == squad.HASH
        no_change = {
            "court-protect-yes": dict(kind="equip", item=269, target=184),
            "adapted-court-offer-yes": dict(kind="offer", idx=3),
            "adapted-court-offer-no": dict(kind="offer", idx=3),
        }
        if model == LATEST and name in no_change:
            assert detail is None and result["action"] == no_change[name]
        else:
            assert detail and detail["accepted"] == data["expected"]["accept"]
    evidence = result.get("pairEvidence")
    if model == LATEST and data["kw"]["phase"] == "econ":
        assert evidence["version"] == 1 and evidence["count"] == result["count"]
        first, second, rival = (evidence[k] for k in ("first", "second", "rival"))
        # All four prep fixtures have a supported rival, including a case in
        # which the first two are equip and the best different kind is sell.
        for item in (first, second, rival):
            assert 0 <= item["index"] < result["count"] and math.isfinite(item["logit"])
            decode(item["action"], data["state"]["self"])
        assert first["logit"] >= second["logit"] >= rival["logit"]
        assert first["index"] != second["index"]
        assert first["action"]["kind"] != rival["action"]["kind"]
        assert first["action"] == (detail["original"] if detail else result["action"])
        if name == "court-protect-yes":
            assert second["action"]["kind"] == "equip" and rival["action"]["kind"] == "sell"
    else:
        assert "pairEvidence" not in result
    return dict(case=name, device=device, enabled=enabled, inputSha256=request_hash,
                pairEvidence=evidence,
                mode=req["modeId"], phase=data["kw"]["phase"], count=result["count"],
                value=result["value"], probability=result["probability"], action=result["action"],
                proposedCommand=decoded, command=instance.command, squadAccepted=bool(detail and detail["accepted"]),
                alliancePreview=bool(preview))


def placement(backend, sc, engine, state):
    from desktop_clock import start_layout_worker
    from harness.adapters.alpha import SOURCE
    own = state["self"]
    if backend.checkpoint_ref().name == LATEST:
        result = backend.plan_end(sc, state)
        layout = result["adapterLayout"]
        # This historical fixture has inconsistent active bond counts. Keep it
        # as a negative case, then exercise native placement on a valid seat.
        assert layout["retained"] and layout["check"]["bonds"] and result["board"] == own["board"]
        from test_desktop_squad import sample
        state = sample("court-buy-yes")[0]["state"]
        own = state["self"]
        result = backend.plan_end(sc, state)
        layout = result["adapterLayout"]
        assert layout["native040"]["mode"] == "coop" and not layout["retained"], layout
        assert len({p["uid"] for p in result["board"]}) == len(own["board"])
        return dict(units=len(result["board"]), placement=layout["placement"], swaps=layout["swaps"])
    backend.worker = start_layout_worker(engine, SOURCE, backend.checkpoint_ref().parent)
    try:
        result = backend.plan_end(sc, state)
        layout = result["adapterLayout"]
        assert not result["ops"] and layout["source"] == "alpha-ark"
        assert layout["candidates"] > 0 and math.isfinite(layout["score"]) and not layout.get("shortFallback")
        board = result["board"]
        tiles = {f"{p['row']},{p['col']}" for p in board}
        assert len(tiles) == len(board) > 0 and tiles <= own["deployTiles"].keys()
        assert sorted(p["uid"] for p in board) == sorted(p["uid"] for p in own["board"] if p["kind"] == "chess")
        assert all(p["dir"] in ("LEFT", "RIGHT", "UP", "DOWN") for p in board)
        return dict(units=len(board), candidates=layout["candidates"], score=layout["score"])
    finally:
        backend.close()


def evaluate(model, catalog, sessions, stack):
    from harness import live
    from harness.catalog import NEWSIM_VERSION
    from test_desktop_squad import DesktopSidecar, make_worker, sample
    other = NEW if model == OLD else OLD
    engine = KIT / "engines/newsim-lifted"
    path = configured_path(model, "adb")
    assert path == configured_path(model, "pc")
    assert sha256(path.read_bytes()).hexdigest() == HASH[model]
    assert sha256(path.with_name(model + ".json").read_bytes()).hexdigest() == (
        "38fc2d6619bb91cce96203ab951a26ac0dee55e8ebf788a4f21ebe04c718064a" if model == LATEST else META)
    original = live.checkpoint_backend
    from desktop_worker import Report
    report = Report(Path(stack.enter_context(TemporaryDirectory(dir=OUT))),
                    dict(fields(model), session="policy", mode="joint", device="adb"))
    report.write("running", "offline")
    test, _, _ = sample()
    with alpha.bind(live, KIT, model, report):
        factory = live.checkpoint_backend
        with reject():
            factory(path.with_name(other))
        backend = factory(path)
        assert backend.probe_info()["backend"] == "Archettto/alpha-ark-" + model[5:]
        assert backend.checkpoint_ref() == path
        assert report.doc["alphaModelLoaded"] is False
        # A response without the corresponding sidecar call must not mark the model loaded.
        with reject():
            backend.policy.predict(NS(ms={}, request=lambda *a, **kw: {"ok": True}), test["state"], **test["kw"])
        assert report.doc["alphaModelLoaded"] is False
        for used in sessions:
            before = used.seq
            with reject():
                backend.policy.predict(used, test["state"], **test["kw"])
            assert used.seq == before and report.doc["alphaModelLoaded"] is False
        sc = DesktopSidecar(str(engine), version=NEWSIM_VERSION, **backend.engine_options)
        stack.callback(stop_sidecar, sc)
        assert sc.p.poll() is None and all(sc.p.pid != prev.p.pid for prev in sessions)
        sessions.append(sc)
        worker = make_worker(path, catalog, sc, backend_factory=factory)
        records = []
        for device in ("adb", "pc"):
            for name in CASES:
                for enabled in (False, True):
                    row = prediction(worker, sc, catalog, name, device, enabled, model, path)
                    assert report.doc["alphaModelLoaded"] is True
                    assert report.doc["alphaModel"] == model and report.doc["alphaModelSha256"] == HASH[model]
                    assert report.doc["model"] == alpha.label(model)
                    if enabled:
                        prev = records[-1]
                        assert prev["inputSha256"] == row["inputSha256"] and prev["value"] == row["value"]
                        assert prev["pairEvidence"] == row["pairEvidence"]
                        if name == "alliance":
                            assert prev["command"] == row["command"]
                    records.append(row)
        assert len(sc.ms["alphaArk"]) == len(records)
        layout = placement(backend, sc, engine, sample("adapted-leithanien-buy-yes")[0]["state"])
    assert live.checkpoint_backend is original
    before = sc.seq
    with reject():
        backend.policy.predict(sc, test["state"], **test["kw"])
    assert sc.seq == before
    with reject():
        factory(path)
    return dict(status=report.doc, layout=layout, records=records)


def replay():
    if not __debug__:
        raise RuntimeError("Assertions required")
    sys.argv = sys.argv[:1]
    os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    os.chdir(KIT)
    OUT.mkdir(parents=True, exist_ok=True)
    from harness import live
    from harness.catalog import load
    from test_desktop_squad import KIT as fixture_kit
    assert fixture_kit == KIT
    check_assets(live)
    for name in ("desktop_worker", "desktop_alpha", "desktop_candidates", "desktop_squad",
                 "harness.live", "harness.adapters.alpha"):
        base = KIT if name.startswith("harness.") else APP / "tools"
        assert Path(sys.modules[name].__file__).resolve().is_relative_to(base), name
    catalog = load()
    with ExitStack() as stack:
        sessions = []
        versions = {m:evaluate(m, catalog, sessions, stack) for m in (OLD, NEW, LATEST)}
    pairs = list(zip(versions[OLD]["records"], versions[NEW]["records"], strict=True))
    assert len(pairs) == len(CASES) * 4
    for a, b in pairs:
        assert all(a[k] == b[k] for k in ("case", "device", "enabled", "inputSha256", "count"))
        assert not math.isclose(a["value"], b["value"], abs_tol=1e-6)
        if a["case"] == "court-protect-yes" and a["enabled"]:
            assert (a["proposedCommand"]["name"], b["proposedCommand"]["name"]) == ("sell", "equip")
            assert (a["command"]["name"], b["command"]["name"]) == ("sell", "ready")
    current = list(zip(versions[NEW]["records"], versions[LATEST]["records"], strict=True))
    for a, b in current:
        assert all(a[k] == b[k] for k in ("case","device","enabled","inputSha256","count"))
        assert a["value"] != b["value"]
    for version in versions.values():
        rows = version["records"]
        half = len(rows)//2
        for a, b in zip(rows[:half], rows[half:], strict=True):
            assert a["device"] == "adb" and dict(a, device="pc") == b
    recorded = [r for r in versions[LATEST]["records"] if r["pairEvidence"]]
    overrides = sum(r["action"] != r["pairEvidence"]["first"]["action"] for r in recorded)
    assert len(recorded) == 16 and overrides == 4
    summary = dict(offline=True, verifiedLive=False, deviceInputs=0, default=alpha.DEFAULT,
                   shortlists=len(recorded), changedAfterScoring=overrides,
                   profile="source" if APP == ROOT else "package", previousReady="simulated",
                   independentSidecars=len(sessions), policyCalls=3*len(pairs), pairedRequests=len(pairs),
                   changedValues=sum(a["value"] != b["value"] for a,b in current),
                   changedCommands=sum(a["command"] != b["command"] for a,b in current),
                   rejectedSessionReuse=True, layouts=[v["layout"]["units"] for v in versions.values()])
    (OUT / "alpha-policy.json").write_text(
        json.dumps(dict(summary, versions=versions), ensure_ascii=False, indent=2, allow_nan=False)+"\n",
        encoding="utf8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--policy"]:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(AlphaPolicyTests)
        if not unittest.TextTestRunner().run(suite).wasSuccessful():
            raise SystemExit(1)
        replay()
    else:
        unittest.main()
