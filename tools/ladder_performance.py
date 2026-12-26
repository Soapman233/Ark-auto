"""Budget optional screen work without changing MaaFW's input or outcome checks."""
from dataclasses import dataclass
from functools import wraps
import json
from pathlib import Path


@dataclass(frozen=True)
class Profile:
    name: str = 'lean'
    threads: int | None = None

    def __post_init__(self):
        if self.name not in ('lean', 'capture', 'baseline') or self.threads not in (None, 1, 2, 4):
            raise ValueError('无效的性能配置')

    @property
    def optimized(self):
        return self.name != 'baseline'

    def training_images(self, private):
        return self.name == 'capture' or (not self.optimized and not private)

    @property
    def model_threads(self):
        return self.threads or (2 if self.optimized else 4)

    def environment(self):
        env = {'ARK_PROFILE': self.name, 'ARK_THREADS': str(self.model_threads)}
        if self.optimized:
            # Limit nested pools only in the child. The sidecar inherits this env.
            env.update(OMP_NUM_THREADS=str(self.model_threads), MKL_NUM_THREADS=str(self.model_threads),
                       OPENBLAS_NUM_THREADS='1', OMP_WAIT_POLICY='PASSIVE', KMP_BLOCKTIME='0',
                       OPENCV_FOR_THREADS_NUM='1')
        return env


def install_field_budget(threads):
    """Share one bounded board detector across all readers in this worker."""
    import importlib.util
    from functools import lru_cache
    from harness.screen import board_read, hand, holdings
    from harness.screen.board import field
    folder = field.ROOT / 'integrations' / 'field-recognition'
    model = folder / 'field_model.onnx'
    original = field.recognizer

    @lru_cache(maxsize=1)
    def limited():
        if not all((folder / name).is_file() for name in
                   ('field_model.onnx','field_infer.py','field_geom.json','field_meta.json')):
            return original()
        spec = importlib.util.spec_from_file_location('field_infer', folder / 'field_infer.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.FieldRecognizer(str(model), str(folder / 'field_geom.json'), threads=threads)

    for mod in (field, board_read, hand, holdings):
        if mod.recognizer is original:
            mod.recognizer = limited


def set_model_threads(backend, profile):
    # The Strong constructor forces four threads. Set the budget *after*
    # loading weights, before any prediction. AlphaArk does not require torch.
    if backend.capabilities.adapter != 'strong':
        return None
    import torch
    if profile.optimized and torch.get_num_interop_threads() != 1:
        try:
            torch.set_num_interop_threads(1)
        except RuntimeError:
            # Some versions initialize the pool during startup.
            pass
    torch.set_num_threads(profile.model_threads)
    return {'intra': torch.get_num_threads(), 'inter': torch.get_num_interop_threads()}


def battle_override(pipeline, private):
    """Enter slower polling only on a confirmed ordinary combat wave.

    Keep the original native stop/exit/recovery branches. The first settlement
    banner returns to a fast wait. Boss timing and teammate waits stay native.
    """
    wave = pipeline['Battle.Wave']
    routes = list(wave['next'])
    if (routes[0] != 'Live.StopRequested' or 'Scene.BattleExit' not in routes
            or 'Battle.ResultText' not in pipeline or 'Ladder.Settling' in pipeline):
        raise ValueError('不兼容的战斗监测流程')
    pos = routes.index('Scene.BattleExit') + 1
    return {
        'Battle.Wave': {'rate_limit': 900 if private else 1100,
                        'next': routes[:pos] + ['Ladder.Settling'] + routes[pos:]},
        'Ladder.Settling': {'recognition': 'Or', 'any_of': ['Battle.ResultText'],
                            'pre_delay': 0, 'post_delay': 0, 'rate_limit': 450,
                            'timeout': wave['timeout'], 'on_error': list(wave['on_error']),
                            'next': routes},
    }


def install_battle_wait(flow, kit, private):
    pipeline = json.loads((Path(kit)/'resource/pipeline/BATTLE.json').read_text(encoding='utf-8-sig'))
    changes = battle_override(pipeline, private)
    original = flow.run_task

    @wraps(original)
    def run(tasker, entry, override=None):
        opts = override or {}
        if entry in ('Panel.InspectEnemies','Panel.InspectEnemiesScrolled'):
            # JumpBack resets the native timeout after each hit. Bound the
            # number of preview touches even if the client stops rendering.
            node='Panel.OpenEnemyPreview'
            old=opts.get(node,{})
            override={**opts,node:{**old,'max_hit':min(2,old.get('max_hit',2))}}
        if (entry == 'Battle.WaitBattle' and not opts.get('Battle.BossTiming', {}).get('enabled')
                and not any(k in opts for k in changes)):
            override = {**opts, **changes}
        return original(tasker, entry, override)
    flow.run_task = run
    return original


class PerformanceMixin:
    _keyframe = None
    _suppressed = 0
    _saved = 0
    _vision_hits = 0
    _scene_skips = 0
    _threads = None

    def configure_encoder(self):
        result = super().configure_encoder()
        if self._threads is None:
            self._threads = set_model_threads(self.backend, self.profile)
        return result

    def log_placement(self, receipt):
        if self.profile.name != 'lean':
            return super().log_placement(receipt)
        # Keep deployment receipts even when the costly PNG/annotation pair
        # is omitted. Terminal and failure screenshots use separate paths.
        rnd = self.state.round
        key = self.state.game, rnd
        layout = {'stageId': receipt['stageId'], 'board': self.track.to_screen()['self']['board']}
        row = {'screen':'preparation', 'round':rnd, 'decision':'deployment',
               'placement':receipt, 'battleLayout':layout}
        left = self.remaining_seconds()
        if (not self.a.multi and rnd in (1, self.gd.boss_round, self.gd.hidden_round)
                and key != self._keyframe and (left is None or left > 20)):
            self._keyframe = key
            path = self.screenshot(f'battle-layout-g{key[0]:02d}-r{rnd:02d}')
            if path:
                row['screenshot'] = layout['screenshot'] = path
                self._saved += 1
        if not row.get('screenshot'):
            self._suppressed += 1
        self.log(row)

    def round_telemetry(self):
        readings = self.vision.stats() if self.vision is not None else {}
        hits, skips = readings.get('hits', 0), readings.get('sceneBranchSkips', 0)
        counts = dict(profile=self.profile.name, modelThreads=self._threads,
                      sameFrameHits=hits-self._vision_hits, sceneBranchSkips=skips-self._scene_skips)
        if self.profile.name == 'lean':
            counts.update(skippedLayoutPng=self._suppressed, savedLayoutPng=self._saved)
        self._vision_hits = hits
        self._scene_skips = skips
        self._suppressed = self._saved = 0
        return counts
