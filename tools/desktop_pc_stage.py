"""Frame-local landmarks for PC ultimate co-op maps with the shop open.

Bind to one Reader. A map supplement requires a complete set of native misses,
a confirmed HUD and one unambiguous view. No match request or previous map
serves as evidence. The controller still owns every clock and input check.
"""
from contextlib import contextmanager
from functools import wraps
import re
from weakref import ref

from desktop_terrain import M06, _matches, _visible

M02 = "act3autochess_m02"
MODE = "mode_multi_abyss"
MAPS = frozenset(f"act3autochess_m{n:02}" for n in (2,3,4,5,6,9,10,11,12))
BLOCKERS = ("Board.FacingCancelIcon", "Screen.MatchInfoPanel", "Panel.MatchInfoTitle",
            "Screen.OperatorDetailsVisible", "Recovery.Notice", "Screen.EnemyPanelIcon",
            "Scene.EquipmentFull", "Scene.DirectionPicker", "Screen.BondPanel",
            "Board.SellText", "Shop.ConfirmLevelText")

# Each row is a native landmark fragment plus independent 8x8 luminance
# fingerprints with red/blue contrast. The board is normalized to 1280x720.
# The paired side regions distinguish M02's open path and M06's rock and
# double crate. A number or operator can cover part of the original marker.
OPEN = (
    (M02, ("m02-expanded-pit", (0, 0, 64, 59), (717, 316, 64, 59)),
     ((408, 137, 88, 128), 0x00000f0f1f1fdf1f, 83, 28),
     ((838, 158, 80, 160), 0x007f7a3c3c3c3efe, 76, 39),
     (((440, 319, 128, 64), 0xe0c0ffffffffffbf, 81, 33),
      ((498, 296, 128, 48), 0xfffffff700006eff, 65, 41))),
    (M06, ("m06-expanded", (21, 3, 34, 12), (523, 195, 34, 12)),
     ((408, 137, 88, 128), 0x01c0c7c7c1dcddff, 80, 21),
     ((838, 158, 80, 160), 0x7bfbbfba909fddc0, 45, 25),
     (((428, 248, 64, 72), 0x71ffc1cf81c3ff00, 90, 19),
      ((708, 162, 64, 160), 0xff018f83019f8181, 20, 14))),
)

# The same stone inset can occur on the right boss field. This profile
# can only veto the normal view, never authorize a boss-round takeover.
RIGHT = (("m02-expanded-pit", (5, 6, 54, 48), (654, 206, 50, 43)),
         ((381, 159, 56, 152), 0x808083f3000ff61f, 23, 14),
         ((774, 146, 112, 128), 0x98b8c0809881ffff, -24, 41),
         ((726, 263, 144, 144), 0xeffeec00e1e1c301, 53, 28),
         ((652, 133, 64, 64), 0x7fef00240505bdfe, 50, 21))


def landmarks(image, boss, right):
    from desktop_pc_clock import _transition
    from desktop_pc_timer import _badge, _uncovered
    if (boss is not False or right is not False
            or not _badge(image) or not _uncovered(image) or _transition(image)):
        return None
    # A red warning above the rack means the extra units would be lost.
    # Do not newly qualify these frames for an unattended takeover.
    b, g, r = image[512:531, 429:853].astype("int16").transpose(2, 0, 1)
    if ((r-g > 36) & (r-b > 34) & (r > 82) & (g < 100)).sum() >= 4000:
        return None
    stages = [stage for stage, fragment, left, edge, other in OPEN
              if _visible(image, fragment) and _matches(image, left) and _matches(image, edge)
              and any(_matches(image, row) for row in other)]
    mirrored = _visible(image, RIGHT[0]) and all(_matches(image, row) for row in RIGHT[1:])
    return stages[0] if len(stages) == 1 and not mirrored else None


def _misses(frame, markers):
    if len(markers) != len(MAPS) or {stage for stage, _ in markers} != MAPS:
        return False
    for stage, name in markers:
        if name != "Screen.Stage" + stage[-3:].upper():
            return False
        detail = frame.node(name)
        if (detail is None or detail.name != name or detail.hit is not False
                or detail.box is not None or detail.reco_id <= 0):
            return False
    return True


def supplement(frame, mode):
    from harness.screen.native import STAGE_MARKERS
    from desktop_pc_timer import _label, _clear
    from desktop_round_read import pc_joint
    from desktop_spectator import is_spectator

    if (mode.get("modeId") != MODE or mode.get("name") != "终极模拟"
            or mode.get("bossRound") != 14 or mode.get("hiddenRound") != 15
            or frozenset(mode["stages"]) != MAPS or not _misses(frame, STAGE_MARKERS)
            or frame.scene() != "preparation" or frame.node("Shop.Expanded").hit is not True
            or not _label(frame, "Screen.Mode", "终极模拟")):
        return None
    with pc_joint(enabled=True):
        label = frame.text("Round.Number", min_score=.90)
    match = re.fullmatch(r"回合\s*([1-9]|1[0-5])", label)
    if not match or match[1] not in mode["rounds"]:
        return None
    right = frame.node("Screen.BossRight").hit
    stage = landmarks(frame.image, int(match[1]) >= 14, right)
    if (stage is None or is_spectator(frame) or not _label(frame, "Rest.Text", "休息一下")
            or not _label(frame, "Prep.ReadyText", "准备就绪")
            or frame.node("Shop.CollapseText").hit is not True
            or any(frame.node(key).hit is not False for key in BLOCKERS)
            or not _clear(frame)):
        return None
    return stage


def install(reader):
    """Dispatch only for the bound instance. Recovery uses unhinted shallow copies."""
    if _bound(reader):
        return False
    if ("resolve_stage" in vars(reader)
            or reader.slots.get("buttons", {}).get("refresh", {}).get("roi") != [1135, 463, 130, 44]):
        return False
    cls = type(reader)
    original = cls.resolve_stage
    reader._desktop_pc_stage_owner = ref(reader)
    if getattr(original, "_desktop_pc_stage", False) is True:
        return True

    @wraps(original)
    def resolve(self, frame, mode=None):
        if not _bound(self):
            return original(self, frame, mode)
        check = getattr(self, "_desktop_pc_stage_check", None)
        if check is not None:
            return check(frame, mode)
        result = original(self, frame, mode)
        if (result is not None or self.stage_hint is not None
                or self.mode_id_hint is not None or not isinstance(mode, dict)):
            return result
        try:
            return supplement(frame, mode)
        except (AttributeError, ImportError, IndexError, KeyError, OSError, OverflowError,
                RuntimeError, TypeError, ValueError):
            return None

    resolve._desktop_pc_stage = True
    cls.resolve_stage = resolve
    return True


def _bound(reader):
    owner = getattr(reader, "_desktop_pc_stage_owner", None)
    return isinstance(owner, ref) and owner() is reader


def commander(frame):
    """Check every native HUD template on the frame used to read this roster."""
    from desktop_portrait import ENTRY, _pipeline
    names = _pipeline()[ENTRY]["next"]
    if len(names) != 54 or len(set(names)) != len(names):
        return None
    found = None
    for name in names:
        if not re.fullmatch(r"Command\.Hud\.band_[a-z0-9_]+", name):
            return None
        detail = frame.node(name)
        if (not detail or detail.name != name or str(detail.algorithm) != "TemplateMatch"
                or detail.reco_id <= 0 or type(detail.hit) is not bool):
            return None
        if detail.hit:
            if found is not None or detail.box is None:
                return None
            found = name.removeprefix("Command.Hud.")
    return found


@contextmanager
def verify_identity(reader, request):
    """Require a new portrait and map read before navigation can resume.

    A live Reader normally carries a persistent stage hint after Attach.State.
    The first shop must supply its own evidence even with that hint present.
    """
    if not _bound(reader) or getattr(reader, "_desktop_pc_stage_check", None) is not None:
        raise ValueError("PC 接管无法绑定当前读取器，已停止接管")
    verified = False
    attempted = False

    def verify(frame, mode=None):
        nonlocal attempted, verified
        from desktop_pc_timer import _label
        if attempted:
            verified = False
            raise ValueError("PC 接管出现多次不同的读取，请重新检测")
        attempted = True
        try:
            if (frame.scene() != "preparation" or not isinstance(mode, dict) or not mode.get("name")
                    or mode.get("modeId") != request.get("modeId")
                    or not _label(frame, "Screen.Mode", mode["name"])):
                raise ValueError("PC 接管画面的模式无法复核，请重新检测")
            stage = frame.stage_id()
            if stage is None:
                stage = supplement(frame, mode)
            if (not stage or stage != request.get("stageId") or stage not in mode["stages"]
                    or reader.stage_hint not in (None, stage)):
                raise ValueError("PC 当前画面的地图与接管时不符或不可见，请重新检测")
            band = commander(frame)
            if not band or band != request.get("commander"):
                raise ValueError("PC 当前画面的指挥官已变化或不可见，请重新检测")
            verified = True
            return stage
        except (AttributeError, ImportError, IndexError, KeyError, OSError, OverflowError,
                RuntimeError, TypeError) as exc:
            raise ValueError("PC 接管画面复核失败，请重新检测") from exc

    reader._desktop_pc_stage_check = verify
    try:
        yield
        if not verified or reader._desktop_pc_stage_check is not verify:
            raise ValueError("PC 接管缺少同帧地图与指挥官证据，请重新检测")
    finally:
        del reader._desktop_pc_stage_check
