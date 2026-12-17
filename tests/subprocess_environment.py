"""Minimal platform environment for local Python test children."""
import os


def child_environment(**overrides):
    # Python on Windows needs SystemRoot for components such as Winsock.
    # HOME/USERPROFILE permits dependencies installed in the user's site.
    names = (("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA")
             if os.name == "nt" else ("HOME", "TMPDIR"))
    allowed_overrides = {"PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONHASHSEED", "TZ", "LC_ALL"}
    if overrides.keys() - allowed_overrides:
        raise ValueError("Unsupported child environment override")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(overrides)
    return env
