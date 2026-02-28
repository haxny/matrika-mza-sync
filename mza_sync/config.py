"""YAML config loading and defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict

import yaml


@dataclass
class MunicipalityConfig:
    obec_id: int
    name: str


@dataclass
class Config:
    base_url: str = "https://www.mza.cz/actapublica"
    data_dir: str = "mza_data"
    delay_discovery: float = 1.5
    delay_download: float = 0.5
    delay_per_page: float = 8.0  # seconds between pages (+ random jitter)
    delay_jitter: float = 4.0  # random 0..jitter added to per-page delay
    daily_page_cap: int = 300  # max pages per calendar day
    consecutive_error_threshold: int = 3  # consecutive failures → block detected
    backoff_hours: float = 4.0  # hours to pause after block detected
    max_retries: int = 3
    timeout: int = 30
    municipalities: Dict[int, MunicipalityConfig] = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return Path(self.data_dir) / "mza.db"

    @property
    def log_path(self) -> Path:
        return Path(self.data_dir) / "mza_sync.log"

    @property
    def images_dir(self) -> Path:
        return Path(self.data_dir) / "images"


def load_config(config_path: str | Path) -> Config:
    """Load config from YAML file."""
    config_path = Path(config_path)
    if not config_path.exists():
        return Config()

    with open(config_path) as f:
        raw = yaml.safe_load(f) or {}

    municipalities = {}
    for obec_id, info in raw.get("municipalities", {}).items():
        obec_id = int(obec_id)
        municipalities[obec_id] = MunicipalityConfig(
            obec_id=obec_id,
            name=info.get("name", str(obec_id)),
        )

    # Resolve data_dir relative to config file location
    data_dir = raw.get("data_dir", "mza_data")
    if not os.path.isabs(data_dir):
        data_dir = str(config_path.parent / data_dir)

    return Config(
        base_url=raw.get("base_url", Config.base_url),
        data_dir=data_dir,
        delay_discovery=raw.get("delay_discovery", Config.delay_discovery),
        delay_download=raw.get("delay_download", Config.delay_download),
        delay_per_page=raw.get("delay_per_page", Config.delay_per_page),
        delay_jitter=raw.get("delay_jitter", Config.delay_jitter),
        daily_page_cap=raw.get("daily_page_cap", Config.daily_page_cap),
        consecutive_error_threshold=raw.get("consecutive_error_threshold", Config.consecutive_error_threshold),
        backoff_hours=raw.get("backoff_hours", Config.backoff_hours),
        max_retries=raw.get("max_retries", Config.max_retries),
        timeout=raw.get("timeout", Config.timeout),
        municipalities=municipalities,
    )


def save_config(config: Config, config_path: str | Path) -> None:
    """Save config to YAML file."""
    config_path = Path(config_path)
    raw = {
        "base_url": config.base_url,
        "data_dir": os.path.relpath(config.data_dir, config_path.parent)
        if os.path.isabs(config.data_dir)
        else config.data_dir,
        "delay_discovery": config.delay_discovery,
        "delay_download": config.delay_download,
        "delay_per_page": config.delay_per_page,
        "delay_jitter": config.delay_jitter,
        "daily_page_cap": config.daily_page_cap,
        "consecutive_error_threshold": config.consecutive_error_threshold,
        "backoff_hours": config.backoff_hours,
        "max_retries": config.max_retries,
        "timeout": config.timeout,
        "municipalities": {},
    }
    for obec_id, muni in config.municipalities.items():
        raw["municipalities"][obec_id] = {"name": muni.name}

    with open(config_path, "w") as f:
        yaml.dump(raw, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
