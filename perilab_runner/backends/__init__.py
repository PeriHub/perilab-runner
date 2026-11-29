"""Backends: where a case runs (api, slurm, local)."""

from .api import Api
from .local import Local
from .slurm import Slurm

TYPES = {"api": Api, "slurm": Slurm, "local": Local}


def get(cfg, project=None):
    """Backend instance from a config dict as returned by config.backend()."""
    return TYPES[cfg["type"]](cfg, project)
