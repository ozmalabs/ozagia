"""Host file adapter for SDK inference profiles, including the original catalog ID."""
import os
import stat
from pathlib import Path

from ozagia.integrations.ozma._delta import inference_routing as routing

SCHEMA = 'ozagia.inference_profiles.v1'
MAX_BYTES = routing.MAX_BYTES
MODEL = routing.MODEL
MODEL_ROLES = routing.MODEL_ROLES
PROFILE_ID = routing.PROFILE_ID
validate_profile = routing.validate_profile


def load_profiles(path: Path):
    with path.open('rb') as handle:
        raw = handle.read(MAX_BYTES + 1)
    return routing.profiles(raw, legacy_schema=SCHEMA)


def load_setup(path: Path, root: Path):
    if not path.is_absolute() or path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Inference routes require an absolute operator path outside the workspace.')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError('Expected operator-owned inference routes.')
        return routing.load_setup(handle.read(MAX_BYTES + 1))
