"""Arms the Skill 75 test isolation in a CHILD Python process.

``s75_isolation.arm_process()`` puts this folder first on ``PYTHONPATH``, so a
helper a test starts (Skill 74's ``kie_live_adapter.py``, ``agnes_access.py``,
any ``sys.executable`` child) imports this file on start and arms the same
guard: no non-loopback connect, no DNS lookup of a real name, no real key file,
no credential variable. It only does anything when the parent armed first
(``S75_ISOLATION_CHILD``); a plain ``python3`` that merely finds this folder on
its path is untouched.
"""
import os
import sys

if os.environ.get("S75_ISOLATION_CHILD"):
    # 1. any sitecustomize this one shadows runs FIRST (a network sentinel a test
    #    harness put on PYTHONPATH registers its hook before ours and so sees
    #    every attempt, blocked or not)
    try:
        import importlib.util
        _here = os.path.dirname(os.path.abspath(__file__))
        for _p in sys.path:
            _f = os.path.join(_p, "sitecustomize.py")
            if os.path.isfile(_f) and os.path.dirname(os.path.abspath(_f)) != _here:
                _spec = importlib.util.spec_from_file_location("_s75_next_sitecustomize", _f)
                _mod = importlib.util.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                break
    except Exception:                                  # noqa: BLE001
        pass
    # 2. then arm
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:
            import s75_isolation
            s75_isolation.arm_process()
        finally:
            sys.path.pop(0)
    except Exception as _exc:                          # noqa: BLE001
        # never fail open: a child that cannot arm must not run unguarded
        sys.stderr.write("s75 isolation: child guard failed to arm (%s)\n" % _exc)
        os._exit(97)
