"""Throttle expensive solo battle recognition without sending device inputs.

This hook runs only after the stock Battle.Wave recognizer confirms combat.
MaaFramework still owns all actions, stop checks, timeouts, and exit receipts.
"""
from functools import wraps
import json
from pathlib import Path
import time


PROBE = "Ladder.IdleProbe"
EXIT = "Ladder.CheckedExit"
SETTLE = "Ladder.Settling"
WAVE = "Battle.Wave"
TIMING = "Battle.BossTiming"
WAIT = "Battle.WaitBattle"
HEARTBEAT = 5.0


def _custom(name):
    return dict(recognition='Custom', custom_recognition='ArkNavigation',
                custom_recognition_param=name, pre_delay=0, post_delay=0)


def overrides(pipeline, boss):
    wave = pipeline[WAVE]
    routes = list(wave['next'])
    if (routes != ['Live.StopRequested','Multi.Spectating','Battle.JointDefense',
                   'Scene.BattleExit',TIMING,'[JumpBack]Scene.CloseMatchInfo',
                   '[JumpBack]Scene.CloseEnemyPreview','[JumpBack]Scene.CloseOperator']
            or any(key in pipeline for key in (PROBE, EXIT, SETTLE))):
        # A changed pipeline may have acquired new recovery branches.
        return {}
    return {
        WAVE: dict(rate_limit=wave['rate_limit'] if boss else 1100,
                   next=['Live.StopRequested', TIMING, EXIT, SETTLE,
                         '[JumpBack]Scene.CloseMatchInfo','[JumpBack]Scene.CloseEnemyPreview']),
        PROBE: _custom('idleProbe'),
        # The nested exit must still contain a verified ArkNavigation snapshot.
        EXIT: dict(recognition='And',all_of=[PROBE,'Scene.BattleExit'],
                   pre_delay=0,post_delay=0),
        SETTLE: dict(**_custom('idleSettle'), next=routes, timeout=wave['timeout'],
                     on_error=list(wave['on_error']), rate_limit=wave['rate_limit']),
    }


def _probe(rec, frame, now):
    """Full checks on every non-combat frame and periodically even on a HUD hit."""
    active = ((frame.hit('Battle.BadgeTop') and frame.hit('Battle.BadgeBottom'))
              or frame.hit('Battle.LeaderHud'))
    ended = rec.boss_timing is not None and 'endedAt' in rec.boss_timing.data
    # A first check shortly after ready catches an early result or modal.
    due = now >= getattr(rec, '_idle_next', 0)
    if due:
        rec._idle_next = now + (HEARTBEAT if hasattr(rec, '_idle_next') else 1.8)
    rec._idle_wake = not active or ended
    rec._idle_due = rec._idle_wake or due
    return rec._idle_due


def install(flow, kit, private):
    """Call after install_battle_wait. Leave multiplayer and unrelated tasks intact."""
    if private or getattr(flow.run_task, '_idle_installed', False):
        return
    path = Path(kit)/'resource/pipeline/BATTLE.json'
    pipeline = json.loads(path.read_text(encoding='utf-8-sig'))
    changes = {boss:overrides(pipeline, boss) for boss in (False, True)}
    if not changes[False]:
        return
    run, analyze = flow.run_task, flow.NavigationRecognition.analyze

    @wraps(run)
    def timed(tasker, entry, override=None):
        opts = override or {}
        if entry == WAIT:
            plan = changes[bool(opts.get(TIMING, {}).get('enabled'))]
            if not opts.keys() & plan.keys():
                override = {**opts, **plan}
        return run(tasker, entry, override)

    @wraps(analyze)
    def recognize(rec, context, argv):
        if rec.action == 'wait-battle':
            kind = json.loads(argv.custom_recognition_param)
            if kind in ('idleProbe', 'idleSettle'):
                hit = (0,0,1,1)
                if argv.image.shape != (720,1280,3):
                    return hit  # immediately return to native recognition
                frame = flow.Frame(context, argv.image)
                if kind == 'idleProbe':
                    return hit if _probe(rec, frame, time.monotonic()) else None
                if getattr(rec, '_idle_wake', True):
                    return hit
                if getattr(rec, '_idle_due', True) and (
                    frame.hit('Battle.ResultText') or frame.hit('Scene.CloseOperator')
                ):
                    return hit
                return None
        return analyze(rec, context, argv)

    timed._idle_installed = True
    flow.run_task = timed
    flow.NavigationRecognition.analyze = recognize
