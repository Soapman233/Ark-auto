"""Per-game selection of the desktop AlphaArk economy checkpoint."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from math import isfinite
from pathlib import Path
import re
from threading import Lock


DEFAULT = "econ-v0.4.0"
_LEGACY = "econ-v0.3.0"
HASHES = {
    DEFAULT: "fff9ab4cd64867fc10311d0bebe95e0bcd771b8488c649d2595e3241e853af3f",
    "econ-v0.3.2": "2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c",
    _LEGACY: "ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131",
}
_META = "b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6"
_binding = Lock()


def select(req):
    """New desktop requests must bind both fields. Do not upgrade old requests."""
    supplied = "alphaModel" in req or "alphaModelSha256" in req
    if req.get("mode") == "training" or req.get("start") == "trainingLesson":
        if supplied:
            raise ValueError("入门协议不使用 AlphaArk 模型")
        return None
    version = req.get("clientVersion")
    legacy = False
    if "clientVersion" in req:
        if not isinstance(version, str) or not re.fullmatch(r"v?[0-9]{1,6}(\.[0-9]{1,6}){2}", version):
            raise ValueError("客户端版本无效，无法核对 AlphaArk 模型")
        legacy = tuple(map(int, version.removeprefix("v").split("."))) < (0, 7, 4)
    if not supplied and (legacy or version is None):
        return _LEGACY if legacy else DEFAULT
    model = req.get("alphaModel")
    if (not isinstance(model, str) or model not in HASHES or legacy and model != _LEGACY
            or model == DEFAULT and version and tuple(map(int, version.removeprefix("v").split("."))) < (0, 9, 7)
            or req.get("alphaModelSha256") != HASHES[model]):
        raise ValueError("AlphaArk 模型版本和摘要不匹配，请重新选择模型")
    return model


def label(model):
    if not isinstance(model, str) or model not in HASHES:
        raise ValueError("不支持此 AlphaArk 模型")
    return "AlphaArk " + model.removeprefix("econ-v")


def pending(report, model):
    """Expose the verified request separately from a successful inference."""
    report.doc.update(model="AlphaArk 待加载", alphaModel=model,
                      alphaModelSha256=HASHES[model], alphaModelLoaded=False)


def _assets(stack, kit, model, native):
    # The upstream policy checks its original economy checkpoint and both ONNX
    # files. Keep that validation intact and add the selected checkpoint pair.
    from desktop_supply_review import pin
    root = Path(kit).resolve(strict=True)
    folder = root / "models" / "alpha-ark"
    try:
        for directory in (root, folder.parent, folder):
            pin(stack, directory, True)
        chosen = {model: HASHES[model], model + ".json": _META}
        if model == DEFAULT:
            from desktop_alpha040 import FILES, verify
            chosen.update(FILES)
            verify(stack, root, pin)
        for name in native.keys() | chosen.keys():
            pin(stack, folder/name, False)
        for name, digest in chosen.items():
            file = folder/name
            if file.stat().st_size > 10*1024**2 or sha256(file.read_bytes()).hexdigest() != digest:
                raise ValueError(name)
    except (OSError, ValueError) as error:
        raise ValueError(f"{label(model)} 模型文件缺失、已变化或校验失败") from error
    return folder / model


@contextmanager
def bind(live, kit, model, report):
    """Bind only harness.live's local factory, after parsing the private config."""
    from harness.adapters.alpha import AlphaBackend, AlphaPolicy, DIGESTS
    title = label(model)
    if not _binding.acquire(blocking=False):
        raise ValueError("本进程已有 AlphaArk 模型会话")
    with ExitStack() as stack:
        stack.callback(_binding.release)
        if (report.doc.get("alphaModel", model) != model
                or report.doc.get("alphaModelSha256", HASHES[model]) != HASHES[model]):
            raise ValueError("AlphaArk 模型与单局请求不一致")
        pending(report, model)
        path = _assets(stack, kit, model, DIGESTS)
        session = object()
        active = True
        write_failed = False

        def confirm():
            nonlocal write_failed
            if report.doc["alphaModelLoaded"]:
                return
            try:
                report.write(report.doc["state"], report.doc["message"], model=title,
                             alphaModel=model, alphaModelSha256=HASHES[model], alphaModelLoaded=True)
            except Exception:
                # Report.write updates the memory copy before the file swap.
                # Do not let a later error report turn a failed write into success.
                write_failed = True
                pending(report, model)
                raise

        class Policy(AlphaPolicy):
            def __init__(self, path):
                super().__init__(path)
                if model == DEFAULT:
                    from desktop_alpha040 import Preparation
                    self.preparation = Preparation(report)

            def predict(self, sc, st, phase, **kwargs):
                # The Node bridge caches the first model for its entire life.
                # A reused sidecar must never attest to a different checkpoint.
                owner = getattr(sc, "_desktop_alpha_session", None)
                calls = len(sc.ms.get("alphaArk", ()))
                if (not active or write_failed or self.checkpoint != path or owner is not None and owner is not session
                        or owner is None and calls):
                    raise ValueError("AlphaArk 推理进程或模型与本局不一致")
                sc._desktop_alpha_session = session
                if model == DEFAULT:
                    self.preparation.before(st, kwargs)
                result = super().predict(sc, st, phase, **kwargs)
                if (not isinstance(result, dict) or result.get("ok") is not True
                        or len(sc.ms.get("alphaArk", ())) != calls + 1):
                    raise ValueError("AlphaArk 推理回执缺失")
                if model == DEFAULT:
                    from desktop_alpha040 import receipt
                    receipt(result, self.preparation.mode)
                value = result.get("value")
                if type(value) not in (int, float) or not isfinite(value):
                    raise ValueError("AlphaArk 评分无效")
                if phase == "diy":
                    # Opening bond choices consume a value, never an action.
                    confirm()
                else:
                    # A telemetry subscriber is optional. Its presence must
                    # not decide whether a missing probability is accepted.
                    count, probability = result.get("count"), result.get("probability")
                    if (type(count) is not int or count < 1 or not isinstance(result.get("action"), dict)
                            or type(probability) not in (int, float) or not 0 <= probability <= 1):
                        raise ValueError("AlphaArk 候选数量、动作或概率无效")
                return result

        def factory(requested):
            if not active or requested != path:
                raise ValueError("本局配置与选定的 AlphaArk 模型不一致")
            # desktop_economy checks exact adapter identity. Wrap only this
            # instance and wait for the native decoder to produce a command.
            backend = AlphaBackend(Policy(path))
            if model == DEFAULT:
                def finish(sc, st, **options):
                    if (not active or write_failed or backend.policy.checkpoint != path
                            or getattr(sc, "_desktop_alpha_session", None) is not session):
                        raise ValueError("整备收尾与当前 AlphaArk 会话不一致")
                    return backend.policy.preparation.finish(backend, sc, st, **options)
                backend.plan_end = finish
            decide = backend.decide

            def checked_decide(*args, **kwargs):
                prediction = decide(*args, **kwargs)
                confirm()
                return prediction

            backend.decide = checked_decide
            probe = backend.probe_info
            backend.probe_info = lambda: dict(probe(), backend="Archettto/alpha-ark-" + model.removeprefix("econ-"))
            return backend

        previous = live.checkpoint_backend
        live.checkpoint_backend = factory
        try:
            yield
        finally:
            active = False
            live.checkpoint_backend = previous
