from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd


def save_dataframe(df: pd.DataFrame, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(p, index=False, encoding="utf-8")
    return p


def save_json(payload: dict | list, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return p


def save_html(title: str, html_body: str, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        f.write(f"<!-- TITLE: {title} -->\n")
        f.write(html_body)
    return p


def list_html_files(pattern: str) -> list[Path]:
    return sorted(Path().glob(pattern))


def read_title_from_html(path: str | Path) -> str:
    p = Path(path)
    if not p.exists():
        return p.stem
    first_line = ""
    with p.open("r", encoding="utf-8") as f:
        first_line = f.readline().strip()
    marker = "<!-- TITLE:"
    if first_line.startswith(marker) and first_line.endswith("-->"):
        return first_line[len(marker):-3].strip()
    return p.stem


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}
