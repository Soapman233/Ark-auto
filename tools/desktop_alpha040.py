"""Versioned desktop bridge for the v0.4.0 CPU model and native prepfin."""
from hashlib import sha256
import json
from pathlib import PurePosixPath

FILES = {
    "econ-v0.4.0.json": "38fc2d6619bb91cce96203ab951a26ac0dee55e8ebf788a4f21ebe04c718064a",
    "placement-v0.3.0.genrs": "b3a5b983090815574388e5d53534c6b194c93095cae14b90e76d66c655e1fca6",
    "layer-table-solo-v0.4.0.json": "9e9f966c00b864904a034e309aeae354ea1d2319c762d2eebbfe169f7aaca17f",
    "layer-table-coop-v0.4.0.json": "cdf89a7395c4b94a81dde5e4c9d543aff952c3bfc50193d8f436bc100aa7f596",
}
MANIFEST = "de7ae887f67b116dce285e2232d7048c25cc81a2d2675a6389bd8e882c4495b9"


def verify(stack, root, pin):
    engine = root / "engines/alpha040"
    pin(stack, engine.parent, True)
    pin(stack, engine, True)
    pin(stack, engine / "assets.json", False)
    raw = (engine / "assets.json").read_bytes()
    if sha256(raw).hexdigest() != MANIFEST:
        raise ValueError("AlphaArk 0.4.0 引擎清单不匹配")
    seen = {engine}
    for name, expected in json.loads(raw).items():
        p = engine
        for part in PurePosixPath(name).parts[:-1]:
            p /= part
            if p not in seen:
                pin(stack, p, True)
                seen.add(p)
        pin(stack, engine / name, False)
        if sha256((engine / name).read_bytes()).hexdigest() != expected:
            raise ValueError("AlphaArk 0.4.0 引擎或数据不匹配")


def receipt(response, mode):
    native = response.get("native040") or {}
    if (native.get("model") != "econ-v0.4.0" or native.get("mode") != mode
            or type(native.get("us")) is not int or native["us"] < 0
            or native.get("team") is not False):
        raise ValueError("AlphaArk 0.4.0 引擎回执或模式不匹配")


def project(own, result, calibrated=None):
    """Validate the complete plan before giving it to the existing move preflight."""
    check = result["check"]
    if check["bonds"] != [] or check["cap"] != 0:
        raise ValueError("重建的盟约或部署上限与画面不一致")
    current = {p["uid"]: p for p in own["board"] if p and p["kind"] == "chess"}
    bench = {p["uid"]: p for p in own["hand"] if p and p["kind"] == "chess"}
    expected = set(current)
    holding = set(bench)
    for entering, leaving in result["swaps"]:
        if entering not in holding or leaving not in expected:
            raise ValueError("换人清单与当前手牌不一致")
        expected.remove(leaving)
        expected.add(entering)
        holding.remove(entering)
        holding.add(leaving)
    placed, tiles, board = set(), set(), []
    for uid, key, direction, kind, name, _ in result["board"]:
        if kind != "chess":
            continue
        piece = current.get(uid) or bench.get(uid)
        row, col = map(int, key.split(","))
        if (not piece or piece["id"] != name or uid in placed or key in tiles
                or key not in own["deployTiles"] or not own["deployTiles"][key]
                or direction not in ("UP","DOWN","LEFT","RIGHT")
                or calibrated is not None and (row, col) not in calibrated):
            raise ValueError("站位与当前棋子或地图不一致")
        board.append(dict(piece, row=row, col=col, dir=direction))
        placed.add(uid)
        tiles.add(key)
    if placed != expected or not placed or len(placed) > own["deployCap"]:
        raise ValueError("站位人数与换人结果不一致")
    links = result["links"]
    if not isinstance(links, list) or any(a not in placed or b not in placed for a, b in links):
        raise ValueError("朝向关系与棋子不一致")
    return board


class Preparation:
    def __init__(self, report):
        self.mode = {"joint":"coop", "solo":"solo"}[report.doc["mode"]]
        self.links = []
        self.steps = self.round = 0

    def before(self, st, kwargs):
        rnd = st["match"]["round"]
        if rnd < self.round:
            self.links = []
        self.round = rnd
        self.steps = kwargs.get("stats", {}).get("steps", 0)
        kwargs.update(alphaMode=self.mode, econLinks=self.links)

    def finish(self, backend, sc, st, **options):
        own = st["self"]
        current = [p for p in own["board"] if p and p["kind"] == "chess"]
        meta = dict(source="alpha-ark", placement="placement-v0.3.0", mode=self.mode)
        plan = dict(board=current, ops=[], adapterLayout=meta)
        if not current:
            self.links = []
            return plan
        stats = dict(getattr(backend, "counts", {}), steps=self.steps + 1)
        result = sc.request("alphaArk", st, path=str(backend.checkpoint_ref()), phase="finish",
                            stats=stats, alphaMode=self.mode, econLinks=self.links)
        receipt(result, self.mode)
        meta.update(native040=result["native040"], check=result.get("check"))
        try:
            board = project(own, result, options.get("normalLayout", {}).get("calibratedTiles"))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            self.links = []
            meta.update(retained=True, reason=str(exc))
            return plan
        self.links = result["links"]
        meta.update(swaps=result["swaps"], links=self.links, retained=False)
        plan["board"] = board
        return plan
