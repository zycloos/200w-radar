"""Kennzahlen, Zonen und Statuswechsel rund um den 200-Wochen-Durchschnitt.

Dieses Modul rechnet nur – es lädt nichts und verschickt nichts. Alle Abstände
sind Prozentwerte: (Kurs / 200W-Durchschnitt - 1) * 100.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from .config import Zones

# Zonen von unten nach oben; die Reihenfolge wird für Vergleiche benutzt.
ZONES = ("below", "touch", "near", "watch", "far")
ORDER = {zone: i for i, zone in enumerate(ZONES)}


def weekly_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Bringt Kursdaten auf genau eine Zeile je Kalenderwoche (Wochenende = Freitag).

    Yahoo liefert Wochenkerzen gelegentlich mit einer zusätzlichen Zeile für den
    laufenden Tag. Das erneute Zusammenfassen macht das Ergebnis unabhängig davon.
    """
    df = df[["Close", "High", "Low"]].dropna(subset=["Close"]).copy()
    index = pd.DatetimeIndex(df.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    df.index = index.normalize()
    df = df.sort_index()
    out = df.resample("W-FRI").agg({"Close": "last", "High": "max", "Low": "min"})
    return out.dropna(subset=["Close"])


@dataclass
class Metrics:
    week: str                  # Freitag der letzten Woche (ISO-Datum)
    price: float               # letzter Wochenschluss bzw. aktueller Kurs der laufenden Woche
    wma: float                 # 200-Wochen-Durchschnitt
    dist: float                # Abstand in %
    dist_4w: float | None      # Abstand vor 4 Wochen in %
    wma_slope: float | None    # Veränderung des 200W über 13 Wochen in %
    touched: bool              # Wochentief hat den 200W berührt oder unterschritten
    last_contact: str | None   # letzte frühere Woche am/unter dem 200W (ISO-Datum)
    lookback_weeks: int        # so viele Wochen reicht der Blick zurück (für "seit über N Jahren")
    chart_close: list[float]
    chart_wma: list[float | None]


def compute(bars: pd.DataFrame, weeks: int = 200, chart_weeks: int = 156) -> Metrics | None:
    """Berechnet alle Kennzahlen einer Aktie. None, wenn die Historie zu kurz ist."""
    if len(bars) < weeks:
        return None
    close, low = bars["Close"], bars["Low"]
    sma = close.rolling(weeks).mean()
    price, wma = float(close.iloc[-1]), float(sma.iloc[-1])
    if not wma > 0:
        return None
    dist_series = (close / sma - 1.0) * 100.0

    valid = sma.notna()
    contact = (low <= sma) & valid
    values = contact.to_numpy()
    i = len(values) - 1
    while i >= 0 and values[i]:      # aktuelle Kontakt-Phase überspringen
        i -= 1
    while i >= 0 and not values[i]:  # davor die letzte Woche mit Kontakt suchen
        i -= 1
    in_range = i >= 0 and bool(valid.iloc[i])
    last_contact = bars.index[i].date().isoformat() if in_range else None

    def at(series: pd.Series, back: int) -> float | None:
        if len(series) <= back:
            return None
        value = series.iloc[-1 - back]
        return None if pd.isna(value) else float(value)

    wma_13 = at(sma, 13)
    tail_close = close.iloc[-chart_weeks:]
    tail_wma = sma.iloc[-chart_weeks:]
    return Metrics(
        week=bars.index[-1].date().isoformat(),
        price=price,
        wma=wma,
        dist=float(dist_series.iloc[-1]),
        dist_4w=at(dist_series, 4),
        wma_slope=None if not wma_13 else (wma / wma_13 - 1.0) * 100.0,
        touched=bool(values[-1]),
        last_contact=last_contact,
        lookback_weeks=int(valid.sum()),
        chart_close=[round_sig(v) for v in tail_close],
        chart_wma=[None if pd.isna(v) else round_sig(v) for v in tail_wma],
    )


def round_sig(value: float) -> float:
    """Auf 5 signifikante Stellen runden – genug für Charts, hält die Datei klein."""
    return float(f"{float(value):.5g}")


def classify(dist: float, touched: bool, zones: Zones, prev: str | None = None) -> str:
    """Ordnet den Abstand einer Zone zu.

    below  Kurs mehr als `touch` % unter dem 200W
    touch  innerhalb ±`touch` % – oder das Wochentief hat den 200W berührt
    near   bis `near` % darüber
    watch  bis `watch` % darüber
    far    weiter weg

    `prev` ist die Zone des letzten Laufs. Liegt der Abstand nur knapp (weniger als
    `hysteresis` Prozentpunkte) hinter einer Grenze zur Nachbarzone, bleibt die alte
    Zone bestehen. Das verhindert Meldungen im Tagesrhythmus an einer Grenze.
    """
    bounds = (-zones.touch, zones.touch, zones.near, zones.watch)
    index = (dist >= bounds[0]) + sum(dist > b for b in bounds[1:])
    if prev in ORDER and abs(ORDER[prev] - index) == 1:
        boundary = bounds[min(ORDER[prev], index)]
        if abs(dist - boundary) < zones.hysteresis:
            index = ORDER[prev]
    if touched and dist >= 0 and index > ORDER["touch"]:
        index = ORDER["touch"]
    return ZONES[index]


def detect_event(prev: str | None, cur: str, was_below: bool) -> str | None:
    """Welche Meldung gehört zu einem Zonenwechsel?

    approach  von weiter weg in die Nah-Zone gelaufen
    touch     von oben am 200W angekommen
    break     unter den 200W gefallen
    retest    von unten zurück an den 200W gelaufen
    reclaim   nach einer Phase darunter wieder klar über dem 200W
    """
    if prev is None or prev == cur:
        return None
    p, c = ORDER[prev], ORDER[cur]
    if cur == "below":
        return "break"
    if cur == "touch":
        return "retest" if prev == "below" else ("touch" if not was_below else None)
    if c >= ORDER["near"] and (prev == "below" or (prev == "touch" and was_below)):
        return "reclaim"
    if cur == "near" and p > c:
        return "approach"
    return None


def step(
    entry: dict | None,
    dist: float,
    touched: bool,
    zones: Zones,
    today: date,
    cooldown_days: int,
    enabled: list[str],
) -> tuple[dict, str | None]:
    """Führt den gespeicherten Zustand einer Aktie um einen Lauf weiter.

    Gibt den neuen Zustand und – falls eine Meldung fällig ist – deren Typ zurück.
    Eine Aktie ohne bisherigen Zustand löst nie eine Meldung aus.
    """
    prev = entry.get("zone") if entry else None
    was_below = bool(entry.get("below")) if entry else False
    zone = classify(dist, touched, zones, prev)
    event = detect_event(prev, zone, was_below)

    new = {
        "zone": zone,
        "since": entry["since"] if entry and prev == zone else today.isoformat(),
        # merkt sich, dass die Aktie zuletzt unter dem 200W war, bis sie wieder klar darüber steht
        "below": zone == "below" or (zone == "touch" and (was_below or prev == "below")),
        "alerts": dict(entry.get("alerts", {})) if entry else {},
    }
    if event and event in enabled:
        last = new["alerts"].get(event)
        if last and (today - date.fromisoformat(last)).days < cooldown_days:
            event = None
        else:
            new["alerts"][event] = today.isoformat()
    else:
        event = None
    return new, event


def extras(bars: pd.DataFrame) -> dict:
    """Abstand zum Hoch und Kursentwicklung, alles in Prozent (None bei zu kurzer Historie).

    hi   Abstand zum höchsten Kurs der letzten 52 Wochen
    ath  Abstand zum höchsten Kurs im geladenen Zeitraum
    r6   Kursveränderung über 26 Wochen, r12 über 52 Wochen
    """
    close, high = bars["Close"], bars["High"]
    price = float(close.iloc[-1])

    def change(weeks: int) -> float | None:
        if len(close) <= weeks or not close.iloc[-1 - weeks] > 0:
            return None
        return round((price / float(close.iloc[-1 - weeks]) - 1) * 100, 1)

    top52, top = float(high.iloc[-52:].max()), float(high.max())
    return {
        "hi": round(min(price / top52 - 1, 0) * 100, 1) if top52 > 0 else None,
        "ath": round(min(price / top - 1, 0) * 100, 1) if top > 0 else None,
        "r6": change(26), "r12": change(52),
    }
