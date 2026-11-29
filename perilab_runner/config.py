"""User config (backends.toml) and project config (perilab-run.toml + perilab-run.local.toml)."""

import os
import re
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

PROJECT_FILE = "perilab-run.toml"
LOCAL_FILE = "perilab-run.local.toml"
EXAMPLE = "examples/backends.example.toml"
DEFAULT_PULL = ["*.csv", "*.log", "*.txt"]


class ConfigError(Exception):
    pass


def user_config_path():
    if os.environ.get("PERILAB_RUNNER_CONFIG"):
        return Path(os.environ["PERILAB_RUNNER_CONFIG"]).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "perilab-runner" / "backends.toml"


_VAR = re.compile(r"\$(\w+)|\$\{(\w+)\}")


def expand(value):
    """Expand $VAR / ${VAR} from the local environment, recursively. $HOME stays literal (expanded remotely),
    unknown variables stay as they are."""
    if isinstance(value, str):
        def sub(m):
            name = m.group(1) or m.group(2)
            return m.group(0) if name == "HOME" else os.environ.get(name, m.group(0))
        return _VAR.sub(sub, value)
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v) for v in value]
    return value


def merge(base, over):
    """Deep merge: tables merge key by key, everything else in `over` replaces `base`."""
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _read(path):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None


def load_user():
    path = user_config_path()
    if not path.is_file():
        raise ConfigError(f"no user config at {path}: copy {EXAMPLE} there and fill in your backends "
                          "(or set PERILAB_RUNNER_CONFIG)")
    return expand(_read(path))


def find_project(start="."):
    """Directory containing perilab-run.toml, searching upwards from `start`; None if there is none."""
    start = Path(start).resolve()
    for d in (start, *start.parents):
        if (d / PROJECT_FILE).is_file():
            return d
    return None


def load_project(start="."):
    """Project config merged with perilab-run.local.toml. Adds `root` (project dir or None) and resolves `cases`
    to an absolute path. Without a project file, returns the defaults."""
    root = find_project(start)
    cfg = {"pull": DEFAULT_PULL}
    if root:
        cfg = merge(cfg, _read(root / PROJECT_FILE))
        if (root / LOCAL_FILE).is_file():
            cfg = merge(cfg, _read(root / LOCAL_FILE))
        cfg = expand(cfg)
        cfg["cases"] = str(root / cfg.get("cases", "."))
    cfg["root"] = str(root) if root else None
    return cfg


def backend(name=None, user=None, project=None):
    """Backend settings by name (default: the project's `backend`), with `name` added."""
    user = load_user() if user is None else user
    project = load_project() if project is None else project
    backends = user.get("backends", {})
    name = name or project.get("backend")
    if not name:
        raise ConfigError(f"no backend selected: pass --backend or set `backend` in {PROJECT_FILE} "
                          f"(configured: {', '.join(backends) or 'none'})")
    if name not in backends:
        raise ConfigError(f"unknown backend {name!r} (configured in {user_config_path()}: "
                          f"{', '.join(backends) or 'none'}; see {EXAMPLE})")
    from .backends import TYPES

    b = dict(backends[name], name=name)
    if b.get("type") not in TYPES:
        raise ConfigError(f"backend {name!r}: type must be one of {', '.join(TYPES)}, got {b.get('type')!r}")
    return b
