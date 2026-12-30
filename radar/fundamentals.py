"""Bewertungs- und Geschäftszahlen von Yahoo Finance – höchstens einmal am Tag geladen.

Diese Zahlen ändern sich selten und ihr Abruf wird von Yahoo eher gedrosselt als
Kursabrufe. Deshalb liegt das Ergebnis in data/fundamentals.json; die stündlichen
Läufe lesen nur diese Datei. Schlägt der Abruf fehl, bleiben die alten Werte stehen
und der Lauf geht normal weiter.
"""
from __future__ import annotations

import json
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import prices
from .config import ROOT, Data

CACHE = ROOT / "data" / "fundamentals.json"
MINOR = {"GBp": "GBP", "GBX": "GBP", "ILA": "ILS", "ZAc": "ZAR", "ZAC": "ZAR"}
GIVE_UP_AFTER_LIMITS = 4      # so viele Limit-Fehler, dann ist für heute Schluss


def _num(value, low=-math.inf, high=math.inf) -> float | None:
    """Zahl oder None; alles Unplausible (Text, NaN, außerhalb der Grenzen) wird verworfen."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and low <= number <= high else None


def extract(info: dict) -> dict:
    """Zieht die Kennzahlen aus Yahoos 'info'-Angaben. Fehlendes bleibt None."""
    pct = lambda key, low=-1000, high=1000: (  # noqa: E731 – Anteile (0,12) in Prozent (12,0)
        None if _num(info.get(key)) is None else _num(round(float(info[key]) * 100, 1), low, high))
    cap, fcf = _num(info.get("marketCap"), 1), _num(info.get("freeCashflow"))
    same_currency = (MINOR.get(info.get("currency"), info.get("currency"))
                     == MINOR.get(info.get("financialCurrency"), info.get("financialCurrency")))
    debt, ebitda = _num(info.get("totalDebt"), 0), _num(info.get("ebitda"), 1)
    out = {
        "pe": _num(info.get("forwardPE"), -1000, 1000),          # KGV auf erwartete Gewinne
        "pet": _num(info.get("trailingPE"), 0, 1000),            # KGV auf die letzten 12 Monate
        # Free-Cashflow-Rendite nur, wenn Bilanz- und Kurswährung übereinstimmen
        "fcf": None if not (cap and fcf is not None and same_currency) else _num(round(fcf / cap * 100, 1), -100, 100),
        "div": pct("trailingAnnualDividendYield", 0, 50),
        "rg": pct("revenueGrowth"),                              # Umsatz ggü. Vorjahresquartal
        "eg": pct("earningsGrowth"),                             # Gewinn ggü. Vorjahresquartal
        "mg": pct("profitMargins", -500, 100),                   # Nettomarge
        "debt": None if not (ebitda and debt is not None) else round(debt / ebitda, 1),
        # für Banken, Immobilien, Versorger:
        "pb": _num(info.get("priceToBook"), 0.01, 500),         # Kurs zu Buchwert
        "roe": pct("returnOnEquity", -500, 500),                # Eigenkapitalrendite
        "de": _num(info.get("debtToEquity"), 0, 5000),          # Schulden in % des Eigenkapitals
        "payout": pct("payoutRatio", 0, 1000),                  # Ausschüttung in % des Gewinns
    }
    for key in ("pb", "de"):
        if out[key] is not None:
            out[key] = round(out[key], 1 if key == "pb" else 0)
    if out["pe"] is not None:
        out["pe"] = round(out["pe"], 1)
    if out["pet"] is not None:
        out["pet"] = round(out["pet"], 1)
    return out


def _fetch_one(symbol: str, cfg: Data, throttle: prices._Throttle) -> dict:
    import yfinance as yf
    from yfinance.exceptions import YFRateLimitError

    last_error: Exception | None = None
    for attempt in range(1, 3):
        throttle.wait()
        time.sleep(cfg.pause * random.uniform(0.6, 1.4))
        try:
            info = yf.Ticker(symbol).info
            if not isinstance(info, dict) or len(info) < 5:
                raise ValueError("keine Angaben")
            return extract(info)
        except YFRateLimitError as exc:
            last_error = exc
            throttle.back_off(prices.BACKOFF * attempt)
        except Exception as exc:
            last_error = exc
            time.sleep(prices.RETRY_WAIT * attempt)
    raise RuntimeError(f"{type(last_error).__name__}: {last_error}")


def fetch(symbols: list[str], cfg: Data, log=print) -> dict[str, dict]:
    throttle = prices._Throttle()
    found: dict[str, dict] = {}
    failed = 0

    def work(symbol: str) -> None:
        nonlocal failed
        if throttle.limit_hits >= GIVE_UP_AFTER_LIMITS or (failed >= 25 and not found):
            return                                   # Yahoo sperrt gerade – morgen wieder
        try:
            found[symbol] = _fetch_one(symbol, cfg, throttle)
        except Exception:
            failed += 1

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, min(cfg.workers, 3))) as pool:
        list(pool.map(work, symbols))
    log(f"Kennzahlen geladen: {len(found)} von {len(symbols)}, {throttle.limit_hits}x Yahoo-Limit, "
        f"{time.monotonic() - started:.0f} s")
    return found


def load_or_refresh(symbols: list[str], today: date, cfg: Data, log=print) -> dict:
    """Gibt {"date": ..., "items": {Symbol: Kennzahlen}} zurück; lädt höchstens einmal je Tag neu."""
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"date": "", "items": {}}
    items = cache.get("items", {})
    complete = all("pb" in item for item in items.values())      # ältere Dateien kennen neue Felder nicht
    if cache.get("tried") == today.isoformat() and complete:
        return cache
    try:
        fresh = fetch(symbols, cfg, log)
    except Exception as exc:                         # darf den Kurs-Lauf nie stören
        log(f"WARNUNG: Kennzahlen nicht ladbar ({exc})")
        fresh = {}
    items = {s: v for s, v in cache.get("items", {}).items() if s in set(symbols)}
    items.update(fresh)
    cache = {"tried": today.isoformat(),
             "date": today.isoformat() if fresh else cache.get("date", ""), "items": items}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return cache
