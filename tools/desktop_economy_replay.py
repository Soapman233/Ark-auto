"""Local four-seat simulator layout adapter. No screenshot, network or input controller."""
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE/".runtime/ark-full/ArkHarness"
SOURCE = KIT/"engines/alpha-ark"
sys.path[:0] = [str(BUNDLE/"tools"), str(KIT), str(SOURCE/"training/train/gen")]
from harness.planning.layout import plan_layout, as_tile
from harness.core.track import Piece, Track
from harness.catalog import GameData
import desktop_clock as clocks

catalog = lru_cache(maxsize=1)(GameData)


def prepare(packet):
    """Rebuild only the current roster. Map legality comes from the simulator."""
    data = packet["state"]
    board = [p for p in data["pieces"] if p["at"]]
    if not board or any(p.get("kind") for p in board):
        raise ValueError("summon or empty board")
    track = Track(catalog())
    for i, uid in enumerate(packet["hand"]):
        if uid is not None:
            track.hand[i] = Piece(uid, "chess", "held")
    pieces = []
    for p in board:
        track.board[p["at"]] = Piece(p["uid"], "chess", p["id"], dir=p["d"])
        pieces.append(dict(id=p["id"], uid=p["uid"], key=p["at"], dir=p["d"],
                           placement=packet["classes"][str(p["uid"])]))
    tiles = dict(data["deployMap"])
    calibrated = set(map(as_tile, tiles))
    if len(track.board) != len(pieces) or len({p["uid"] for p in pieces}) != len(pieces):
        raise ValueError("duplicate pieces")
    state = dict(pieces=pieces, map=tiles, deployCap=data["cap"])
    return track, state, calibrated


def choose(packet, result):
    track, state, calibrated = prepare(packet)
    board = [dict(uid=uid, to=list(as_tile(key)), dir=direction) for uid,key,direction in result["plan"]]
    def steps(proposal):
        return plan_layout(track, state, proposal, calibrated)
    clock = clocks.PrepClock()
    # The simulator owns the virtual clock. Wall time is measured separately
    # and must not bias one arm due to CPU scheduling or response caching.
    previous = clocks.remaining_seconds
    clocks.remaining_seconds = lambda _: packet["seconds"]
    try:
        choice, info = clocks.timed_layout(clock, state, {"board":board}, dict(result,source="alpha-ark"),
                                          lambda proposal: len(steps(proposal)), 0, packet["state"]["boss"])
    finally:
        clocks.remaining_seconds = previous
    if choice is None:
        return dict(kind="skip", info=info)
    plan = [[p["uid"], ",".join(map(str,p["to"])), p["dir"]] for p in choice["board"]]
    moves = steps(choice)
    assert len(moves) == info["selectedSteps"]
    return dict(kind="full" if choice["board"] == board else "short", info=info,
                plan=plan, steps=[asdict(m) for m in moves])


def serve():
    import time
    from harness.adapters import alpha_layout as model
    import online_numpy as online
    model.online, model.C = online, online.C
    settings = model.ort.SessionOptions()
    settings.intra_op_num_threads = 2
    sessions = [model.ort.InferenceSession(str(KIT/"models/alpha-ark"/f), settings,
                                         providers=["CPUExecutionProvider"]) for f in ("placement.onnx","scorer.onnx")]
    for line in sys.stdin:
        try:
            packet = json.loads(line)
            state = packet["state"]
            started = time.perf_counter()
            result = model.generate(state, *sessions)
            clocks.score_short_layouts(model, sessions[1], state, result)
            try:
                reply = choose(packet, result)
            except ValueError as error:
                reply = dict(kind="infeasible", reason=str(error))
            reply["ms"] = round((time.perf_counter()-started)*1000, 2)
            print(json.dumps(reply, allow_nan=False), flush=True)
        except Exception as error:
            print(json.dumps(dict(error=repr(error))), flush=True)


if __name__ == "__main__":
    serve()
