"""Wochenkurse von Yahoo Finance laden (über yfinance), schonend und mit Wiederholungen."""
from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from .config import Data
from .signals import weekly_bars

MAX_TRIES = 3
BACKOFF = 45.0     # Sekunden Pause nach einem Limit-Fehler (wird je Versuch vervielfacht)
RETRY_WAIT = 2.0   # Sekunden vor einem neuen Versuch nach sonstigen Fehlern


class _Throttle:
    """Gemeinsame Bremse für alle Abruf-Threads: nach einem Limit-Fehler pausieren alle."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._resume_at = 0.0
        self.limit_hits = 0

    def wait(self) -> None:
        while True:
            with self._lock:
                delay = self._resume_at - time.monotonic()
            if delay <= 0:
                return
            time.sleep(delay)

    def back_off(self, seconds: float) -> None:
        with self._lock:
            self.limit_hits += 1
            self._resume_at = max(self._resume_at, time.monotonic() + seconds)


def _fetch_one(symbol: str, cfg: Data, throttle: _Throttle) -> pd.DataFrame:
    import yfinance as yf
    from yfinance.exceptions import YFRateLimitError

    last_error: Exception | None = None
    for attempt in range(1, MAX_TRIES + 1):
        throttle.wait()
        time.sleep(cfg.pause * random.uniform(0.6, 1.4))
        try:
            frame = yf.Ticker(symbol).history(
                period=cfg.history, interval="1wk", auto_adjust=False,
                actions=False, raise_errors=True, timeout=20,
            )
            if frame is None or frame.empty:
                raise ValueError("keine Daten")
            return weekly_bars(frame)
        except YFRateLimitError as exc:
            last_error = exc
            throttle.back_off(BACKOFF * attempt)  # Yahoo drosselt: alle Threads warten 45/90/135 s
        except Exception as exc:  # unbekannter Ticker, Zeitüberschreitung, Yahoo-Störung
            last_error = exc
            time.sleep(RETRY_WAIT * attempt)
    raise RuntimeError(f"{type(last_error).__name__}: {last_error}")


def fetch_weekly(symbols: list[str], cfg: Data, log=print) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """Lädt Wochenkurse für alle Ticker. Gibt (Kurse je Ticker, Fehler je Ticker) zurück.

    Verwendet wird der normale, um Splits bereinigte Schlusskurs (nicht der um
    Dividenden bereinigte) – so wie ihn Chart-Programme standardmäßig zeigen.
    """
    throttle = _Throttle()
    bars: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}

    def work(symbol: str) -> None:
        try:
            bars[symbol] = _fetch_one(symbol, cfg, throttle)
        except Exception as exc:
            errors[symbol] = str(exc)

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, cfg.workers)) as pool:
        list(pool.map(work, symbols))
    log(f"Kurse geladen: {len(bars)} ok, {len(errors)} Fehler, "
        f"{throttle.limit_hits}x Yahoo-Limit, {time.monotonic() - started:.0f} s")
    return bars, errors
