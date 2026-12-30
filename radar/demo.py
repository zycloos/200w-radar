"""Erfundene Beispieldaten für den Probelauf ohne Internet (python -m radar.run --demo).

Alle Firmen und Kurse hier sind ausgedacht. Sie dienen nur dazu, Rechenweg,
Nachricht und Dashboard auszuprobieren.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from .universe import SECTORS

FIRST = ["Nordlicht", "Alpenblick", "Kranich", "Silberbach", "Morgenrot", "Lindenhof",
         "Falkenstein", "Seewind"]
SECOND = {
    "Information Technology": "Software", "Communication": "Medien",
    "Consumer Discretionary": "Mode", "Consumer Staples": "Lebensmittel",
    "Health Care": "Pharma", "Financials": "Bank", "Industrials": "Maschinenbau",
    "Energy": "Energie", "Materials": "Chemie", "Utilities": "Stadtwerke",
    "Real Estate": "Immobilien",
}
COUNTRIES = ["Beispielland"]

# Ziel-Abstand zum 200W in % (letzte Woche -> diese Woche), damit jede Zone und
# jede Art von Meldung im Probelauf vorkommt. Der Rest landet zufällig weiter oben.
SCRIPTED = [
    (7.5, 3.8), (6.5, 4.4), (3.2, 0.6), (2.6, -0.4), (0.4, -3.1), (-4.0, 0.3),
    (-2.5, 3.0), (2.1, 2.4), (4.6, 4.1), (-6.5, -7.2), (-12.0, -11.0), (8.5, 7.9),
    (6.0, 6.3), (9.2, 8.8), (1.0, 0.9), (-1.0, -0.8), (3.9, 3.3), (-18.0, -16.5),
]


def universe() -> list[dict]:
    stocks = []
    for si, sector in enumerate(SECTORS):
        for fi, first in enumerate(FIRST):
            n = si * len(FIRST) + fi + 1
            stocks.append({
                "symbol": f"DEMO{n:02d}", "name": f"{first} {SECOND[sector]}", "sector": sector,
                "country": COUNTRIES[0], "currency": "EUR", "weight": round(5.0 / n, 3),
            })
    return stocks


def last_friday(today: date) -> date:
    return today - timedelta(days=(today.weekday() - 4) % 7)


def _path(rng: np.random.Generator, weeks: int, target_prev: float, target_now: float) -> np.ndarray:
    """Zufallskurs, dessen Abstand zum 200W in der Vorwoche/aktuellen Woche den Zielwerten entspricht."""
    returns = rng.normal(0.0025, 0.028, weeks)
    close = 40.0 * rng.uniform(0.5, 6.0) * np.exp(np.cumsum(returns))
    ramp = 45
    for end, target in ((weeks - 1, target_prev), (weeks, target_now)):
        for _ in range(6):   # die Rampe verschiebt auch den Durchschnitt -> ein paar Mal nachziehen
            sma = close[end - 200:end].mean()
            factor = (1 + target / 100) / (close[end - 1] / sma)
            if end == weeks:
                close[end - 1] *= factor
            else:
                close[end - ramp:end] *= np.linspace(1.0, factor, ramp)
    return close


def bars(stocks: list[dict], today: date, weeks: int = 520) -> dict[str, pd.DataFrame]:
    """Wochenkurse für alle Beispiel-Aktien, letzte Zeile = laufende Woche."""
    index = pd.date_range(end=pd.Timestamp(last_friday(today)), periods=weeks, freq="W-FRI")
    rng = np.random.default_rng(200)
    order = rng.permutation(len(stocks))
    out = {}
    for rank, i in enumerate(order):
        if rank < len(SCRIPTED):
            prev, now = SCRIPTED[rank]
        else:
            prev = float(rng.choice([rng.uniform(10, 16), rng.uniform(16, 60), rng.uniform(60, 140)],
                                    p=[0.2, 0.5, 0.3]))
            now = prev + rng.normal(0, 1.2)
        close = _path(rng, weeks, prev, now)
        spread = np.abs(rng.normal(0, 0.012, weeks)) + 0.004
        out[stocks[i]["symbol"]] = pd.DataFrame(
            {"Close": close, "High": close * (1 + spread), "Low": close * (1 - spread)}, index=index)
    return out


def fundamentals(stocks: list[dict]) -> dict[str, dict]:
    """Erfundene Kennzahlen, damit die Ampel im Probelauf alle Farben zeigt."""
    rng = np.random.default_rng(7)
    out = {}
    for i, stock in enumerate(stocks):
        if i % 11 == 10:
            continue                                 # manche Aktien ohne Angaben
        pe = float(rng.uniform(8, 34))
        out[stock["symbol"]] = {
            "pe": -4.0 if i % 23 == 5 else round(pe, 1), "pet": round(pe * 1.1, 1),
            "fcf": round(float(rng.uniform(0.5, 8)), 1), "div": round(float(rng.uniform(0, 4)), 1),
            "rg": round(float(rng.normal(5, 9)), 1), "eg": round(float(rng.normal(6, 18)), 1),
            "mg": round(float(rng.normal(14, 9)), 1), "debt": round(float(rng.uniform(0.2, 5.5)), 1),
            "pb": round(float(rng.uniform(0.6, 4)), 1), "roe": round(float(rng.normal(12, 6)), 1),
            "de": round(float(rng.uniform(20, 220))), "payout": round(float(rng.uniform(30, 120)), 1),
        }
    return out
