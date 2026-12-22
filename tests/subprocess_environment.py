"""Minimal platform environment for local Python test children."""
import os


def child_environment(*, platform=None, **overrides):
    # Python on Windows needs SystemRoot for components such as Winsock.
    # HOME/USERPROFILE and PYTHONUSERBASE permit user-site validation deps.
    target_platform = os.name if platform is None else platform
    names = (("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "PYTHONUSERBASE")
             if target_platform == "nt" else ("HOME", "TMPDIR", "PYTHONUSERBASE"))
    allowed_overrides = {
        "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONHASHSEED", "TZ", "LC_ALL",
        "CATALOG_FIXTURE_STARTUPS",
    }
    if overrides.keys() - allowed_overrides:
        raise ValueError("Unsupported child environment override")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(overrides)
    return env
