"""Resolve branded settings while accepting legacy environment names."""

import os

_CONTAINER_DEFAULTS = {
    "GLINER_HF_HOME": "/opt/gliner-cache",
    "JOB_DISCOVERY_LIVE": "false",
    "JOB_MATCHING_LIVE": "false",
    "JOB_ROADMAP_LIVE": "false",
    "JOB_RECOMMENDATIONS_LIVE": "false",
}


def setting(name, default=None):
    preferred = f"NOVINITY_{name}"
    legacy = f"CAREERFORGE_{name}"
    if preferred in os.environ:
        return os.environ[preferred]
    if legacy in os.environ:
        return os.environ[legacy]
    if os.environ.get("NOVINITY_CONTAINER") == "true":
        return _CONTAINER_DEFAULTS.get(name, default)
    return default


def required_setting(name):
    value = setting(name)
    if value is None:
        raise KeyError(f"NOVINITY_{name}")
    return value
