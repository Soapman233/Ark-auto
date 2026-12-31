"""Read one frame for the desktop client. Never run a navigation or input pipeline."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"


def find_adb():
    """Use a fixed local installation, never an executable supplied by the UI."""
    maa = Path(os.environ.get("ARK_MAA", Path.home() / "Desktop/MAA-v6.9.2-win-x64"))
    for path in (maa / "adb/platform-tools/adb.exe", Path("C:/platform-tools/adb.exe"),
                 Path("C:/MuMu/nx_main/adb.exe")):
        if path.is_absolute() and path.is_file():
            return path.resolve()
    raise RuntimeError("找不到 ADB，请设置 ARK_MAA 为本机 MAA 安装目录。")


def local_token(token):
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{3,4})", token)
    return bool(match and 1024 <= int(match[1]) <= 65535 and int(match[1]) != 5037)


def existing_adb():
    """Query only an already running local server. Discovery never starts adb."""
    try:
        with socket.create_connection(("127.0.0.1", 5037), timeout=.65) as sock, sock.makefile("rb") as f:
            sock.sendall(b"000chost:devices")
            if f.read(4) != b"OKAY":
                return []
            length = int(f.read(4), 16)
            data = f.read(length) if 0 < length < 65536 else b""
    except (OSError, ValueError):
        return []
    return sorted({serial for line in data.decode("ascii", "ignore").splitlines()
                   for serial, _, state in [line.partition("\t")] if state == "device" and local_token(serial)})


def pc_windows():
    from harness.screen.device.win32 import windows, user
    user.SetProcessDPIAware()
    return windows()


def devices():
    found = [dict(device="pc", token=token, label=name) for name, token in pc_windows().items()]
    found.extend(dict(device="adb", token=token, label="ADB · " + token) for token in existing_adb())
    return {"ok": True, "devices": found}


def adb_screenshot(token):
    if not local_token(token):
        raise ValueError("仅支持本机模拟器的 127.0.0.1:端口。")
    adb = find_adb()
    env = {key: value for key, value in os.environ.items()
           if key not in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_PORT", "ANDROID_ADB_SERVER_ADDRESS")}

    def read(*args):
        job = subprocess.run([str(adb), *args], timeout=6, env=env, capture_output=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if job.returncode:
            raise RuntimeError("ADB 读取失败，请核对模拟器端口和调试授权。")
        return job.stdout

    if token not in existing_adb():
        read("connect", token)
        if token not in existing_adb():
            raise RuntimeError("未连上该端口，请确认模拟器已启动并开启 ADB。")
    state = read("-s", token, "shell", "dumpsys", "activity", "activities")
    top = [s for s in state.splitlines() if b"topResumedActivity=" in s]
    if len(top) != 1 or b" com.hypergryph.arknights/" not in top[0]:
        raise RuntimeError("请先将模拟器里的明日方舟官服切到前台。")
    data = read("-s", token, "exec-out", "screencap", "-p")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("ADB 截图失败。")
    return io.BytesIO(data)


def pc_screenshot(token):
    from harness.screen.device.win32 import TARGET, connect_window, normalize_frame
    if list(pc_windows().values()) != [token]:
        raise RuntimeError("请仅保留一个明日方舟 PC 窗口，刷新后重新选择。")
    os.environ[TARGET] = token
    # FramePool with Null mouse + Null keyboard. Never bring a window to the front.
    capture = connect_window("observe")
    frame = capture.post_screencap().wait()
    if not frame.succeeded or list(pc_windows().values()) != [token]:
        raise RuntimeError("读取期间 PC 窗口已变化，请重新检测。")
    return normalize_frame(frame.get()).copy()


def decode_frame(source, pc=False):
    import numpy as np
    from PIL import Image
    from harness.screen.device.win32 import near_widescreen
    with Image.open(source) as image:
        w, h = image.size
        if not (near_widescreen(w, h) if pc else w * 9 == h * 16):
            raise ValueError(f"画面为 {w} × {h}，请使用 16:9 横屏。")
        rgb = image.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
        return np.array(rgb)[:, :, ::-1].copy()


def read_pool(frame, reader, scene, mode):
    """Inspect only what is already visible. The solo briefing normally needs two views."""
    from harness.screen.navigation.briefing import is_multi_roster, read_multi_bonds, read_addon_grid
    from harness.screen.read import clean
    from harness.core.modes import MODE_BY_LABEL
    overlay = scene == "matchInfo"
    if is_multi_roster(frame, overlay=overlay):
        label = clean(frame.text("Briefing.MultiMode"))
        mode = reader.mode_records.get(MODE_BY_LABEL.get(label), mode)
        roster = read_multi_bonds(frame, reader, overlay=overlay, mode_id=mode.get("modeId"))
        if overlay and roster and not mode.get("modeId") and roster.get("modeId"):
            mode = reader.mode_records.get(roster["modeId"], mode)
        if roster and mode.get("modeId") in MODE_BY_LABEL.values():
            return mode, "full", roster["incompleteBonds"]
        return mode, "none", []
    match = {}
    reader.read_panels(frame, match, set(), mode)
    core = match.get("disabledBonds")
    # Unlike Briefing.InspectSolo, read_addon_grid is a pure frame recognition helper.
    # Do not swipe to expose the second row of add-ons.
    extra = None
    if not overlay and core is None and mode.get("modeId", "").startswith("mode_single_"):
        inactive = set(mode.get("inactiveBondIds", []))
        ids = [key for rows in reader.bonds.values() for key, row in rows
               if not row["isCore"] and key not in inactive]
        extra = read_addon_grid(frame, ids) if ids else None
    if core is not None:
        return mode, "core", core
    if extra is not None:
        return mode, "addon", extra["disabledAddonBonds"]
    return mode, "none", []


def visible_pieces(frame, reader, stage, boss, right):
    """High confidence chess on the board and bench only. Never count shop offers."""
    from harness.screen.board.field import recognizer, confident_operator, deployment_rows
    from harness.screen.board_read import board_points
    from harness.screen.deploy import deployment_tiles, read_board
    model = recognizer()
    if model is None:
        return []
    view = "shopExpanded" if frame.hit("Shop.Expanded") else "normal"
    rows = list(model.recognize_bench(frame.image[:, :, ::-1], view=view))
    if stage in reader.stages:
        suffix = (".bossRight" if right else ".bossLeft") if boss else ""
        path = KIT / "calib" / f"board.{stage.rsplit('_', 1)[-1]}{suffix}.json"
        board = read_board(path) if path.is_file() else {}
        if board.get("stageId") == stage and view in board["views"]:
            field = board.get("deployField", "normal")
            points = board_points(board, deployment_tiles(reader.stages[stage], field), view=view)
            params = frame.data("BoardRead.Anchor")["recognition"]["param"]["custom_recognition_param"]
            rows.extend(deployment_rows(model, reader, frame.image, stage, points, params, field=field, view=view))
    return sorted({r["operator"] for r in rows if r.get("occupied", True) and confident_operator(r, .92)
                   and r["operator"] in reader.shop_base_names["chess"]})


def readiness(scene, mode, rnd, stage):
    if scene != "preparation":
        return False, "请进入当前对局的整备页后重新读取。"
    if not mode.get("modeId", "").startswith(("mode_single_", "mode_multi_")):
        return False, "未确认模拟模式，请检查左上角的规程或难度。"
    if type(rnd) is not int or str(rnd) not in mode.get("rounds", {}):
        return False, "未确认当前回合，请等待整备画面稳定。"
    if stage not in mode.get("stages", []):
        return False, "地图未识别，尝试收起商店或遮挡面板后重读。"
    return True, "已识别整备页。需查看禁用盟约时，请手动打开本局信息再读取。"


def pc_clock_reading(frame, mode, rnd):
    """One clock sample for admission. The live worker still verifies its own clock."""
    rounds = mode.get("rounds")
    spec = rounds.get(str(rnd)) if isinstance(rounds,dict) else None
    limit = spec.get("prepTime") if isinstance(spec,dict) else None
    text = frame.text("Screen.PrepSeconds",min_score=.95)
    if (type(rnd) is not int or not 1 <= rnd <= 15 or type(limit) is not int
            or not 0 < limit <= 215 or not isinstance(text,str)
            or not re.fullmatch("[0-9]{1,3}",text) or int(text)>limit):
        return dict(clockWarning="unreadable")
    seconds = int(text)
    if seconds <= 5:
        return dict(clockSeconds=seconds, clockWarning="short")
    return dict(clockSeconds=seconds)


def inspect_frame(frame, reader, *, pc=False, pc_clock=False):
    import desktop_spectator
    from desktop_training import read_frame, TRAINING
    from harness.screen.state import screen_snapshot
    from harness.screen.read import screen_integer
    guidance = read_frame(frame)
    if guidance is not None:
        return guidance
    snapshot = screen_snapshot(frame)
    scene = snapshot["screen"]
    if scene == "equipmentSelection":
        # Diagnostics are intentionally disjoint from the control path.
        from desktop_mumu_supply_view import observe
        peer = observe(frame, reader)
        if peer:
            taken = [c["idx"]+1 for c in peer["cards"] if c["soldOut"]]
            slots = "、".join(map(str, taken))
            desc = f"第 {slots} 格已占用" if taken else "暂无已占用格"
            return dict(ok=True, scene=scene, ready=False, mode="joint", modeId=None, round=None,
                        stageId=None, commander=None, disabled=[], static=[], scope="none", known=False,
                        owned=[], supply=peer,
                        message=f"道具补给 · 队友决策中，余 {peer['seconds']} 秒。{desc}。请等轮到本人再手动选择。")
    mode = reader.read_mode(frame)
    if (scene in desktop_spectator.PANELS
            and (not mode.get("modeId") or mode["modeId"].startswith("mode_multi_"))
            and desktop_spectator.is_spectator(frame)):
        return dict(ok=True, scene="spectator", ready=False, mode="joint", modeId=None,
                    round=None, stageId=None, commander=None, disabled=[], static=[], scope="none",
                    known=False, owned=[], message=desktop_spectator.MESSAGE)
    if mode.get("modeId") == TRAINING:
        # read_mode can return a fuzzy match. Do not invent a guide or run
        # the ordinary joint recommendation on partial training evidence.
        return dict(ok=True, ready=False, scene="unknown", mode=None, modeId=None,
                    guidance=dict(phase="unknown", label="待复核", guide=None),
                    round=None, stageId=None, commander=None, static=[], disabled=[], scope="none",
                    known=False, owned=[], message="训练标识未核实，请等画面稳定后再读取。")
    rnd = snapshot.get("round")
    from desktop_round_read import SHORT_ROUNDS, pc_joint
    check_label = ((pc or pc_clock) and rnd in SHORT_ROUNDS
                   and (mode.get("modeId") or "").startswith("mode_multi_"))
    if check_label:
        # Probe runs in a separate process and learns the mode only after
        # the first snapshot. Check that very frame under the worker policy.
        from harness.screen.read import integer
        with pc_joint(enabled=True):
            rnd = integer(frame.text("Round.Number"), r"回合([0-9]+)")
            if scene == "preparation" and rnd != screen_integer(frame, "Round.Number", r"回合([0-9]+)"):
                rnd = None
    stage, scope, disabled, owned = None, "none", [], []
    if scene in ("briefing", "matchInfo"):
        mode, scope, disabled = read_pool(frame, reader, scene, mode)
    elif scene == "preparation":
        # Use the same round score and stage constraints as the live attach reader.
        if not check_label:
            checked = screen_integer(frame, "Round.Number", r"回合([0-9]+)")
            rnd = checked if checked == rnd else None
        stage = reader.resolve_stage(frame, mode)
        if rnd and stage in mode.get("stages", []):
            boss = rnd in (mode.get("bossRound"), mode.get("hiddenRound"))
            owned = visible_pieces(frame, reader, stage, boss, snapshot.get("bossRight", False))
    ready, message = readiness(scene, mode, rnd, stage)
    if scene in ("briefing", "matchInfo"):
        message = {"full": "已读取联合模拟的盟约阵容。", "core": "只读到核心盟约，附加盟约请手动核对。",
                   "addon": "只读到附加盟约，核心盟约请手动核对。",
                   "none": "未能确认禁用信息，请核对画面或手动填写。"}[scope] + message
    mode_id = mode.get("modeId")
    kind = ("joint" if mode_id and mode_id.startswith("mode_multi_") else
            "solo" if mode_id and mode_id.startswith("mode_single_") else None)
    result = dict(ok=True, scene=scene, ready=ready, mode=kind, modeId=mode_id, round=rnd, stageId=stage,
                commander=None, disabled=sorted(set(disabled)), static=mode.get("inactiveBondIds") or [],
                scope=scope, known=scope == "full", owned=owned, message=message)
    if pc_clock and ready and kind=="joint" and scene=="preparation":
        with pc_joint(enabled=True):
            result.update(pc_clock_reading(frame,mode,rnd))
    return result


def check_portrait(result, commander):
    """Attach always needs a HUD match, including when no commander was requested."""
    result["commander"] = commander
    if result["ready"] and not commander:
        result["ready"] = False
        result["message"] = "未识别到指挥官头像。请收起遮挡面板后重读，当前识别库未覆盖全部指挥官。"


def recognize(image, pc, *, check_clock=False):
    """Bind OCR to a single offline frame, never to a device with input support."""
    from maa.custom_recognition import CustomRecognition
    from maa.resource import Resource
    from maa.tasker import Tasker
    from desktop_portrait import identify_commander
    import desktop_terrain
    import desktop_roster
    desktop_terrain.install()
    desktop_roster.install()
    from harness.screen.device.hud import merge, read_json
    from harness.screen.native import Frame, OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers, run, task_recognition
    if image.max() < 5:
        raise ValueError("截图为黑屏，请确认窗口可见并且没有最小化。")
    controller = OfflineController(image)
    if not controller.set_screenshot_use_raw_size(True) or not controller.post_connection().wait().succeeded:
        raise RuntimeError("无法初始化本地画面识别。")
    resource = Resource()
    resource.use_cpu()
    slots = read_json(KIT / "calib/slots.json")
    if pc:
        slots = merge(slots, read_json(KIT / "calib/pc/slots.json"))
    for bundle in (["resource", "resource_pc"] if pc else ["resource"]):
        if not resource.post_bundle(KIT / bundle).wait().succeeded:
            raise RuntimeError("无法加载 ArkHarness 识别资源。")
    tasker = Tasker()
    if not tasker.bind(resource, controller):
        raise RuntimeError("无法绑定本地画面。")
    tasker.screen_recognizers = SessionRecognizers(resource)
    # The WPF probe has its own short-lived process. Limit the native OCR
    # session here as well, without capturing another image or warming the shop.
    from desktop_text import probe_ocr
    with probe_ocr(tasker):
        reader = Reader(CATALOG, slots)
    if pc:
        import desktop_pc_stage
        desktop_pc_stage.install(reader)

    class Inspect(CustomRecognition):
        result, error = None, None

        def analyze(self, context, argv):
            try:
                self.result = inspect_frame(Frame(context, argv.image), reader, pc=pc, pc_clock=pc and check_clock)
            except Exception as exc:
                self.error = exc
            return self.AnalyzeResult((0, 0, 1, 1), {})

    probe = Inspect()
    with task_recognition(tasker, "ArkReadScreen", probe):
        run(tasker, "ReadScreen")
    if probe.error:
        raise probe.error
    if not probe.result:
        raise RuntimeError("画面识别没有返回结果。")
    if probe.result["scene"] == "preparation":
        check_portrait(probe.result, identify_commander(tasker, pc))
    return probe.result


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--list", action="store_true")
    source.add_argument("--image", type=Path)
    source.add_argument("--device", choices=("pc", "adb"))
    parser.add_argument("--token")
    parser.add_argument("--pc-image", action="store_true")
    args = parser.parse_args()
    if bool(args.token) != bool(args.device) or args.pc_image and not args.image:
        raise ValueError("设备参数不完整。")
    sys.path[:0] = [str(ROOT / "tools"), str(KIT)]
    os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    if args.list:
        return devices()
    from ladder_performance import install_field_budget
    install_field_budget(2)
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    pc = args.device == "pc" or args.pc_image
    if args.image:
        image = decode_frame(args.image, pc)
    elif pc:
        image = pc_screenshot(args.token)
    else:
        image = decode_frame(adb_screenshot(args.token))
    result = recognize(image, pc,check_clock=args.device=="pc")
    if args.image:
        result["ready"] = False
        result["message"] = "离线截图仅供复盘。" + result["message"]
    return dict(result, source=args.device or "image")


if __name__ == "__main__":
    try:
        payload = main()
    except subprocess.TimeoutExpired:
        payload = dict(ok=False, ready=False, message="ADB 连接超时，请检查设备和端口。")
    except Exception as exc:
        payload = dict(ok=False, ready=False, message=str(exc) or type(exc).__name__)
    print(json.dumps(payload, ensure_ascii=False), flush=True)
