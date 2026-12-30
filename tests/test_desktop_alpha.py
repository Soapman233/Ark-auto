"""Desktop AlphaArk request, private config and adapter tests. No device I/O."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
PYTHON = KIT/"runtime/python.exe"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_alpha as alpha

LATEST = "econ-v0.4.0"
OLD, NEW = "econ-v0.3.0", "econ-v0.3.2"


def request(name):
    return dict(clientVersion="v0.7.4", session="offline", mode="joint", device="adb",
                start="jointBriefing", token="127.0.0.1:16384", style="leithanien",
                alphaModel=name, alphaModelSha256=alpha.HASHES[name])


class Selection(unittest.TestCase):
    def test_040_receipt_is_mode_specific(self):
        from desktop_alpha040 import receipt
        ok = dict(model=LATEST, mode="coop", team=False, us=3300)
        receipt({"native040":ok}, "coop")
        for change in (dict(mode="solo"), dict(model=NEW), dict(team=True), dict(us=True), dict(us=-1)):
            with self.assertRaises(ValueError):
                receipt({"native040":dict(ok, **change)}, "coop")

    def test_040_swaps_are_atomic_and_checked(self):
        from desktop_alpha040 import project
        own = dict(board=[dict(kind="chess", uid=1, id="a")], hand=[dict(kind="chess", uid=2, id="b")],
                   deployCap=1, deployTiles={"9,2":"melee"})
        target = [2, "9,2", "UP", "chess", "b", None]
        ok = dict(check=dict(cap=0, bonds=[]), swaps=[[2,1]], board=[target], links=[])
        self.assertEqual(project(own, ok, [(9,2)]), [dict(own["hand"][0], row=9, col=2, dir="UP")])
        for change in (dict(check=dict(cap=1,bonds=[])), dict(check=dict(cap=0,bonds=["conflict"])),
                       dict(board=[target,target]), dict(links=[[2,1]]), dict(swaps=[[1,2]]),
                       dict(board=[[2,"9,4","RIGHT","chess","b",None]]), dict(swaps=[])):
            with self.assertRaises(ValueError):
                project(own, dict(ok, **change))
        with self.assertRaises(ValueError):
            project(own, ok, [(9,3)])

    def test_legacy_explicit_and_new_default(self):
        self.assertEqual(set(alpha.HASHES), {OLD, NEW, LATEST})
        self.assertEqual(alpha.DEFAULT, LATEST)
        self.assertEqual(alpha.select({}), LATEST)
        with self.assertRaises(ValueError):
            alpha.select(dict(request(LATEST), clientVersion="v0.9.6"))
        self.assertEqual(alpha.select(dict(request(LATEST), clientVersion="v0.9.7")), LATEST)
        for version in ("0.5.4", "v0.7.3"):
            self.assertEqual(alpha.select(dict(clientVersion=version)), OLD)
        for name in (OLD, NEW):
            for args in ({}, dict(mode="solo",start="attach"), dict(start="attach",device="pc"),
                         dict(start="attach", squad10=True), dict(start="attach", alliance13=True)):
                self.assertEqual(alpha.select(dict(request(name), **args)), name)
            self.assertEqual(alpha.label(name), "AlphaArk "+name[6:])

    def test_request_requires_both_exact_fields(self):
        for edits in (dict(alphaModel="Econ-v0.3.2"),dict(alphaModel="../"+NEW),dict(alphaModel=OLD),
                      dict(alphaModel=[]),dict(alphaModel=None),dict(alphaModelSha256=None),
                      dict(alphaModelSha256=alpha.HASHES[NEW].upper()),dict(clientVersion="invalid"),
                      dict(clientVersion=None),dict(clientVersion="0.7.3")):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                alpha.select(dict(request(NEW), **edits))
        for version in ("v0.7.4", "0.7.5", "v1.0.0"):
            for extra in ({},dict(alphaModel=NEW),dict(alphaModelSha256=alpha.HASHES[NEW])):
                with self.subTest(version=version,extra=extra), self.assertRaises(ValueError):
                    alpha.select(dict(clientVersion=version, **extra))

    def test_lesson_does_not_bind_alpha(self):
        for args in (dict(mode="training"),dict(start="trainingLesson")):
            self.assertIsNone(alpha.select(dict(clientVersion="v0.7.4", **args)))
            with self.assertRaises(ValueError):
                alpha.select(dict(request(OLD), **args))


@unittest.skipUnless(PYTHON.is_file(), "Requires the portable desktop engine")
class Adapter(unittest.TestCase):
    def test_first_prediction_persists_only_after_decode_and_before_return(self):
        from desktop_worker import Report
        from harness.core.errors import Stop
        from harness.adapters.alpha import AlphaBackend

        for model in (OLD, NEW):
            module = SimpleNamespace(checkpoint_backend=None)
            with self.subTest(model=model), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                report = Report(folder, request(model))
                report.write("running", "offline")
                status = folder/"status.json"
                response = dict(ok=True, action={"kind":"unknown"}, count=1, probability=1., value=0.)
                sc = SimpleNamespace(ms={"alphaArk":[]})

                def reply(*args, **kwargs):
                    sc.ms["alphaArk"].append(1.)
                    return response

                sc.request = reply
                with alpha.bind(module, KIT, model, report), patch.object(report,"write",wraps=report.write) as write:
                    backend = module.checkpoint_backend(KIT/"models/alpha-ark"/model)
                    self.assertIs(type(backend), AlphaBackend)
                    def decide():
                        return backend.decide({"match":{"round":1},"self":{}}, "prep", sc=sc,
                                              state=SimpleNamespace(game=0), ctx=SimpleNamespace(actions=0,freezes=0))

                    with self.assertRaises(Stop):
                        decide()
                    for value in (True, None, float("nan"), float("inf")):
                        response["value"] = value
                        with self.assertRaises(ValueError):
                            backend.policy.predict(sc, {}, "diy")
                    write.assert_not_called()
                    self.assertFalse(report.doc["alphaModelLoaded"])
                    self.assertFalse(json.loads(status.read_bytes())["alphaModelLoaded"])
                    response.update(action={"kind":"refresh"}, value=0.)
                    if model == OLD:
                        backend.policy.predict(sc, {}, "diy")
                    else:
                        self.assertEqual(decide().command, {"name":"refresh"})
                    receipt = json.loads(status.read_bytes())
                    self.assertTrue(receipt["alphaModelLoaded"])
                    self.assertEqual(receipt["alphaModelSha256"],alpha.HASHES[model])
                    self.assertEqual(receipt["state"], "running")
                    decide()
                    write.assert_called_once()

    def test_failed_status_commit_does_not_return_or_retry_the_action(self):
        from desktop_worker import Report
        module = SimpleNamespace(checkpoint_backend=None)
        with TemporaryDirectory() as tmp:
            report = Report(Path(tmp), request(NEW))
            report.write("running", "offline")
            sc = SimpleNamespace(ms={"alphaArk":[]})

            def reply(*args, **kwargs):
                sc.ms["alphaArk"].append(.5)
                return dict(ok=True, action={"kind":"refresh"}, count=1, probability=1., value=.2)

            sc.request = reply
            with alpha.bind(module, KIT, NEW, report):
                backend = module.checkpoint_backend(KIT/"models/alpha-ark"/NEW)
                def dispatch():
                    return backend.decide({"match":{"round":1},"self":{}}, "prep", sc=sc,
                                          state=SimpleNamespace(game=0), ctx=SimpleNamespace(actions=0,freezes=0))
                with patch.object(Path,"replace",side_effect=OSError), self.assertRaises(OSError):
                    dispatch()
                with self.assertRaises(ValueError):
                    dispatch()
                self.assertEqual(sc.ms["alphaArk"], [.5])
                report.write("error", "offline")
                self.assertFalse(json.loads((Path(tmp)/"status.json").read_bytes())["alphaModelLoaded"])

    def test_malformed_economy_responses_never_reach_decision(self):
        from desktop_worker import Report
        module = SimpleNamespace(checkpoint_backend=None)
        with TemporaryDirectory() as tmp:
            report = Report(Path(tmp), request(NEW))
            report.write("running", "offline")
            sc = SimpleNamespace(ms={"alphaArk":[]})

            def reply(*args, **kwargs):
                sc.ms["alphaArk"].append(1.)
                return response

            sc.request = reply
            with alpha.bind(module, KIT, NEW, report):
                backend = module.checkpoint_backend(KIT/"models/alpha-ark"/NEW)
                for field, bad in (("probability", [None, False, 1.1, -.1, float("nan")]),
                                   ("value", [True, float("inf")]), ("count", [0, False, 1.2]),
                                   ("action", [None, []])):
                    for value in ["missing", *bad]:
                        response = dict(ok=True, action={"kind":"refresh"}, count=1, probability=1., value=.2)
                        if value == "missing":
                            response.pop(field)
                        else:
                            response[field] = value
                        for telemetry in (None, {}):
                            with self.subTest(field=field,value=value,telemetry=telemetry), self.assertRaises(ValueError):
                                backend.decide({"match":{"round":1},"self":{}}, "prep", sc=sc, telemetry=telemetry,
                                               state=SimpleNamespace(game=0), ctx=SimpleNamespace(actions=0,freezes=0))
                self.assertEqual(backend.counts["refreshes"],0)
                self.assertFalse(report.doc["alphaModelLoaded"])

    def test_private_config_and_real_live_factory(self):
        original = (KIT/"config.yaml").read_bytes()
        for name in (NEW, OLD):
            with self.subTest(name=name), TemporaryDirectory() as folder:
                result = subprocess.run([str(PYTHON), "-B", "-X", "utf8", str(Path(__file__).resolve()),
                                         "--construct", name, folder],
                                        cwd=KIT, text=True, encoding="utf8", capture_output=True, timeout=45)
                self.assertEqual(result.returncode, 0, result.stderr)
                proof = json.loads(result.stdout.strip().splitlines()[-1])
                self.assertEqual(proof, dict(model=name, checked=True, loaded=False,
                                             adapter="alpha-ark", inputs=0))
                self.assertEqual(original, (KIT/"config.yaml").read_bytes())

    def test_digest_rejection_and_restoration(self):
        from harness.adapters.alpha import DIGESTS
        from harness.core.errors import Stop
        native = dict(DIGESTS)
        module = SimpleNamespace(checkpoint_backend=object())
        original, read = module.checkpoint_backend, Path.read_bytes
        path = KIT/"models/alpha-ark"/NEW
        for bad in (NEW, NEW+".json", OLD, OLD+".json", "placement.onnx", "scorer.onnx"):
            with self.subTest(bad=bad):
                report = SimpleNamespace(doc={})
                def changed(p):
                    return b"damaged" if p == path.parent/bad else read(p)
                with patch.object(Path,"read_bytes",changed), self.assertRaises((Stop,ValueError)):
                    with alpha.bind(module,KIT,NEW,report):
                        module.checkpoint_backend(path)
                self.assertIs(module.checkpoint_backend, original)
                self.assertFalse(report.doc["alphaModelLoaded"])
                self.assertEqual(DIGESTS,native)

    def test_wrong_path_reused_sidecar_and_unconfirmed_request(self):
        module = SimpleNamespace(checkpoint_backend=object())
        report = SimpleNamespace(doc={})
        original = module.checkpoint_backend
        path = KIT/"models/alpha-ark"/NEW
        with self.assertRaises(ValueError), alpha.bind(module, KIT, NEW, SimpleNamespace(doc={"alphaModel":OLD})):
            self.fail("request mismatch")
        with alpha.bind(module,KIT,NEW,report):
            for wrong in (None, path.with_name(OLD), KIT/NEW):
                with self.assertRaises(ValueError):
                    module.checkpoint_backend(wrong)
            with self.assertRaises(ValueError), alpha.bind(module,KIT,OLD,report):
                self.fail("nested binding")
            policy = module.checkpoint_backend(path).policy
            with self.assertRaises(ValueError):
                policy.predict(SimpleNamespace(ms={"alphaArk":[1.0]}), {}, "econ")
            invalid = SimpleNamespace(ms={},request=lambda *args,**kwargs:dict(ok=True))
            with self.assertRaises(ValueError):
                policy.predict(invalid, {}, "econ")
            self.assertFalse(report.doc["alphaModelLoaded"])
        self.assertIs(module.checkpoint_backend, original)
        with self.assertRaises(ValueError):
            policy.predict(invalid, {}, "econ")


def construct(name, folder):
    """Use the real session constructor and sidecar, replacing only device connection."""
    import desktop_worker as worker
    req = request(name)
    if name == OLD:
        req.update(start="attach",mode="solo",device="pc",token="123:456")
    report = worker.Report(folder, req)
    assert not report.doc["alphaModelLoaded"] and report.doc["model"] == "AlphaArk 待加载"
    assert report.doc["alphaModel"] == name and report.doc["alphaModelSha256"] == alpha.HASHES[name]
    config = worker.prepare_config(req, folder, Path("C:/offline/adb.exe"))
    sys.argv = [sys.argv[0],"--attach","--config",str(config)]
    from harness.launch import parse_launch
    launch = parse_launch(live=True)
    from harness.config import settings, CONFIG
    from harness import live
    from harness.adapters.alpha import AlphaBackend, AlphaPolicy
    from desktop_candidates import DesktopSidecar
    expected = KIT/"models/alpha-ark"/name
    assert launch.start == "attach" and CONFIG == config
    args = settings("live")
    args.start = launch.start
    assert args.policy == settings("paths").fallback_policy == expected
    assert args.multi == (name == NEW)
    assert sha256(expected.read_bytes()).hexdigest() == req["alphaModelSha256"]
    saved = live.checkpoint_backend
    live.LOGS = folder/"live"
    if args.multi:
        live.Sidecar = DesktopSidecar
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]

    class Offline(live.Live):
        def _connect(self):
            self.offline = True

    with alpha.bind(live, KIT, name, report):
        session = Offline(args)
        try:
            backend = session.backend
            assert session.offline and type(backend) is AlphaBackend
            assert isinstance(backend.policy,AlphaPolicy)
            assert backend.checkpoint_ref() == expected
            assert backend.probe_info()["backend"] == "Archettto/alpha-ark-"+name[5:]
            assert "alphaArk" not in session.sc.ms
        finally:
            session.sc.close()
            backend.close()
    assert live.checkpoint_backend is saved
    print(json.dumps(dict(model=name,checked=True,loaded=report.doc["alphaModelLoaded"],
                          adapter=backend.capabilities.adapter,inputs=0)))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--construct"]:
        if not __debug__:
            raise RuntimeError("Assertions required")
        construct(sys.argv[2],Path(sys.argv[3]))
    elif sys.argv[1:2] == ["--offline"]:
        unittest.main(argv=[sys.argv[0], "Selection", *sys.argv[2:]])
    else:
        unittest.main()
