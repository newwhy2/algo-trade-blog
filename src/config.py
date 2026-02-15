from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path("configs/default.yaml")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open("r", encoding="utf-8") as f:
        user_cfg = yaml.safe_load(f) or {}

    with DEFAULT_CONFIG_PATH.open("r", encoding="utf-8") as f:
        base_cfg = yaml.safe_load(f) or {}

    cfg = _deep_merge(base_cfg, user_cfg)
    validate_config(cfg)
    return cfg


def validate_config(cfg: dict[str, Any]) -> None:
    for key in ["markets", "portfolio_size", "weights", "portfolio", "costs", "paths"]:
        if key not in cfg:
            raise ValueError(f"Missing config key: {key}")

    weights = cfg["weights"]
    required_weights = ["momentum", "trend", "quality", "risk"]
    for w in required_weights:
        if w not in weights:
            raise ValueError(f"Missing weight key: {w}")

    total = sum(float(weights[w]) for w in required_weights)
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"weights sum must be 1.0, got {total:.6f}")

    if int(cfg["portfolio_size"]) <= 0:
        raise ValueError("portfolio_size must be > 0")


def get_env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def ensure_dirs(cfg: dict[str, Any], root_dir: Path) -> dict[str, Path]:
    paths = cfg.get("paths", {})
    output_dir = root_dir / paths.get("output_dir", "output")
    data_dir = root_dir / paths.get("data_dir", "data")
    output_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    return {"output_dir": output_dir, "data_dir": data_dir}
