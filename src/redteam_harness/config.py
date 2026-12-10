"""redteam.yaml loading with ${ENV_VAR} expansion."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .models import Target

_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(Exception):
    pass


def expand_env(value: Any, env: dict[str, str] | None = None) -> Any:
    """Recursively replace ${VAR}; an undefined variable is an error."""
    env = os.environ if env is None else env
    if isinstance(value, str):

        def sub(m: re.Match[str]) -> str:
            name = m.group(1)
            if name not in env:
                raise ConfigError(f"environment variable {name} is not set")
            return env[name]

        return _ENV.sub(sub, value)
    if isinstance(value, dict):
        return {k: expand_env(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v, env) for v in value]
    return value


def load_config(path: Path, env: dict[str, str] | None = None) -> dict[str, Target]:
    """Return the targets defined in redteam.yaml, keyed by alias."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"{path}: file not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML ({exc})") from exc
    targets = data.get("targets", {})
    if not isinstance(targets, dict):
        raise ConfigError(f"{path}: 'targets' must be a mapping alias -> target")
    out: dict[str, Target] = {}
    for alias, raw in targets.items():
        try:
            out[alias] = Target.model_validate(expand_env(raw, env))
        except ValidationError as exc:
            raise ConfigError(f"{path}: target '{alias}': {exc}") from exc
    return out
