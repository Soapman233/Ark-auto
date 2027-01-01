"""Check the desktop stop guard before each new ArkHarness screen task."""
from functools import wraps


def _install(session, guard):
    run = session._run
    if getattr(run, "_desktop_task_stop", False) is True:
        previous = run._desktop_task_guard
        if previous is guard:
            return
        if getattr(previous, "event", None) is None or previous.event.is_set() is not True:
            raise RuntimeError("前一桌面会话尚未停止，不能更换任务守卫")
        run = run.__wrapped__

    owner = object()

    @wraps(run)
    def checked(tasker, entry, override):
        # Nested tasks share the device's recognizers. The separate Live
        # router has none. A retired session must not borrow a fresh guard.
        callbacks = getattr(tasker, "screen_recognizers", None)
        target = callbacks if callbacks is not None else tasker
        if vars(target).setdefault("_desktop_task_owner", owner) is not owner:
            raise RuntimeError("原桌面会话已停止，未派发新任务")
        # session.run has already bound any pending facing. Its finally still
        # unbinds on refusal. In-flight native TouchUp, post_stop and passive
        # controller captures never enter this new-task boundary.
        guard.check()
        if getattr(callbacks, "desktop_rack_owner", None) is not None:
            from desktop_rack_layout import options
            from desktop_rack_receipt import verify
            override = options(callbacks, entry, override)
            job = run(tasker, entry, override)
            verify(callbacks, run, tasker, entry, job)
            return job
        return run(tasker, entry, override)

    checked._desktop_task_stop = True
    checked._desktop_task_guard = guard
    session._run = checked


def install(guard):
    from harness.screen import session
    _install(session, guard)
