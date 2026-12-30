"""Einstellungen aus config.toml laden (mit Standardwerten)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Universe:
    name: str = "iShares MSCI ACWI ETF"
    holdings_url: str = (
        "https://www.ishares.com/us/products/239600/ishares-msci-acwi-etf/latest-holdings.csv"
    )
    top_per_sector: int = 25
    top_overall: int = 100
    refresh_days: int = 7
    extra: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)


@dataclass
class Zones:
    touch: float = 1.5
    near: float = 5.0
    watch: float = 10.0
    hysteresis: float = 0.5


@dataclass
class Alerts:
    events: list[str] = field(
        default_factory=lambda: ["approach", "touch", "break", "retest", "reclaim"]
    )
    cooldown_days: int = 14
    max_per_group: int = 12
    weekly_summary: bool = True


@dataclass
class Data:
    weeks: int = 200
    history: str = "10y"
    chart_weeks: int = 156
    workers: int = 4
    pause: float = 0.35
    fundamentals: bool = True


@dataclass
class Config:
    universe: Universe = field(default_factory=Universe)
    zones: Zones = field(default_factory=Zones)
    alerts: Alerts = field(default_factory=Alerts)
    data: Data = field(default_factory=Data)


def load(path: Path | None = None) -> Config:
    path = path or ROOT / "config.toml"
    raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = Config()
    for section in ("universe", "zones", "alerts", "data"):
        target = getattr(cfg, section)
        for key, value in raw.get(section, {}).items():
            if not hasattr(target, key):
                raise ValueError(f"config.toml: unbekannte Einstellung [{section}] {key}")
            setattr(target, key, value)
    z = cfg.zones
    if not 0 < z.touch < z.near < z.watch:
        raise ValueError("config.toml: es muss gelten 0 < touch < near < watch")
    return cfg
