"""Support the two-row standard joint briefing and match-info panel via Maa."""
from functools import wraps
import sys

STANDARD = "mode_multi_funny"
_HEADINGS = (("核心盟约", 130, 120), ("附加盟约", 340, 120), ("本局禁用干员", 546, 162))


def _offset(frame, overlay):
    return frame.attach("Briefing.MultiRoster")["overlayDy"] if overlay else 0


def _grouped(frame, nav, *, overlay, top):
    # A Frame owns a single immutable capture. Never cache across recognition calls.
    if nav.MODE_BY_LABEL.get("标准模拟") != STANDARD:
        return False
    key = ("desktop_roster", STANDARD, overlay, top)
    if key not in frame.results:
        offset = _offset(frame, overlay)
        if overlay:
            scene = (frame.hit("Screen.MatchInfoPanel") and not frame.hit("Lifecycle.Briefing")
                     and nav.clean(frame.text("Briefing.MultiMode")) in ("", "标准模拟"))
        else:
            scene = (frame.hit("Lifecycle.Briefing")
                     and nav.clean(frame.text("Briefing.MultiMode", min_score=.85)) == "标准模拟")
        frame.results[key] = (
            frame.image.shape == (720, 1280, 3)
            and scene
            and "阵容不完整" in nav.clean(frame.text(
                "Briefing.MultiRoster", roi_offset=[0, offset + (0 if top else 210), 0, 0], min_score=.85))
            and all(nav.clean(frame.text("Briefing.MultiBondName",
                                        roi=[58, y + offset, w, 44], min_score=.85)) == heading
                    for heading, y, w in _HEADINGS)
        )
    return frame.results[key]


def _read_grouped(frame, reader, nav, *, overlay):
    grid = frame.attach("Briefing.MultiRoster")
    offset = _offset(frame, overlay)
    first, pitch = grid["column"]
    width, height = grid["label"]
    ex, ey, ew, eh = grid["emblem"]
    bx, by, bw, bh = grid["badge"]
    # This layout omits static exclusions entirely. Account for all 26 bonds
    # against the current mode data so a partly scrolled row can never pass.
    mode = reader.mode_records.get(STANDARD) or {}
    static = list(mode.get("inactiveBondIds") or ())
    catalog = {bid for items in reader.bonds.values() for bid, _ in items}
    seen = set(static)
    if len(catalog) != 26 or len(static) != 8 or len(seen) != 8 or not seen <= catalog:
        return None
    x, y, w, h = grid["leader"]
    leader = nav.clean(frame.text("Briefing.MultiLeader", roi=[x, y + offset, w, h], min_score=.85))
    bosses = [bid for bid, data in reader.bosses.get(leader, ()) if not data.get("hidden")]
    if len(bosses) != 1:
        return None

    full, incomplete = [], []
    for index, count in enumerate((8, 10)):
        label_y, icon_y, _ = grid["rows"][index]
        label_y += offset
        icon_y += offset
        labels = {}
        strip = [first - width // 2, label_y, round(10 * pitch), height]
        for row in frame.rows("Briefing.MultiBondRow", roi=strip):
            if row.score < nav.MIN_NAME_SCORE:
                continue
            left, _, w, _ = row.box
            column = round((left + w / 2 - first) / pitch)
            if not 0 <= column < count or column in labels or w > width:
                return None
            labels[column] = nav.clean(row.text)
        for column in range(count):
            x = round(first + pitch * column)
            label = labels.get(column)
            if label not in reader.bonds:
                label = nav.clean(frame.text("Briefing.MultiBondName", min_score=nav.MIN_NAME_SCORE,
                                             roi=[x - width // 2, label_y, width, height]))
            matches = [bid for bid, data in reader.bonds.get(label, ())
                       if data.get("isCore") == (index == 0)]
            if len(matches) != 1 or matches[0] in seen:
                return None
            enabled = frame.hit("Screen.EnabledBond", roi=[x + ex, icon_y + ey, ew, eh])
            badge = frame.hit("Briefing.MultiIncompleteBadge", roi=[x + bx, icon_y + by, bw, bh])
            if enabled == badge:
                return None
            seen.add(matches[0])
            (full if enabled else incomplete).append(matches[0])
    if seen != catalog:
        return None
    result = {"completeBonds": full, "incompleteBonds": incomplete,
              "staticInactiveBonds": static, "bossId": bosses[0]}
    if overlay:
        # There is no difficulty label on the panel. Only identify a mode if the
        # exact absent set from all 18 unique labels is unique among joint modes.
        missing = catalog - set(full + incomplete)
        candidates = [key for key, data in reader.mode_records.items()
                      if key.startswith("mode_multi_") and set(data.get("inactiveBondIds") or ()) == missing]
        if candidates != [STANDARD]:
            return None
        result["modeId"] = STANDARD
    return result


def _install(nav, flow=None):
    original_header = nav.is_multi_roster
    original_read = nav.read_multi_bonds
    if getattr(original_header, "_desktop_roster", False) is True:
        return

    def top_header(frame, overlay):
        key = ("desktop_roster", "top", overlay)
        if key not in frame.results:
            frame.results[key] = original_header(frame, overlay=overlay)
        return frame.results[key]

    @wraps(original_header)
    def header(frame, *, overlay=False):
        return top_header(frame, overlay) or _grouped(frame, nav, overlay=overlay, top=False)

    @wraps(original_read)
    def read(frame, reader, *, overlay=False, mode_id=None):
        top = top_header(frame, overlay)
        if top:
            native = original_read(frame, reader, overlay=overlay, mode_id=mode_id)
            if native is not None:
                return native
        if overlay:
            if mode_id not in (None, STANDARD) or getattr(reader, "mode_id_hint", None) not in (None, STANDARD):
                return None
        elif mode_id != STANDARD:
            return None
        if _grouped(frame, nav, overlay=overlay, top=top):
            return _read_grouped(frame, reader, nav, overlay=overlay)
        return None

    header._desktop_roster = True
    nav.is_multi_roster = header
    nav.read_multi_bonds = read
    # flow imports both symbols directly. Leave unrelated wrappers untouched.
    if getattr(flow, "is_multi_roster", None) is original_header:
        flow.is_multi_roster = header
    if getattr(flow, "read_multi_bonds", None) is original_read:
        flow.read_multi_bonds = read


def install():
    from harness.screen.navigation import briefing
    _install(briefing, sys.modules.get("harness.screen.flow"))
