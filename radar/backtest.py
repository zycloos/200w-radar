"""Rückblick: Wie verlief die Kaufregel in der Vergangenheit?

    python -m radar.backtest          lädt lange Kurshistorien und schreibt docs/backtest.json
    python -m radar.backtest --demo   dasselbe mit erfundenen Kursen, ohne Internet

Die geprüfte Regel:
  1. Kauf, wenn die Aktie von oben am 200-Wochen-Durchschnitt ankommt (Wochentief berührt ihn,
     nachdem sie mindestens 13 Wochen darüber lag). Kaufkurs = Wochenschluss dieser Woche.
  2. Danach kein weiterer Kauf, bis die Aktie ein neues Hoch über dem alten markiert hat.
     Erst die nächste Ankunft am 200W nach diesem neuen Hoch ist wieder ein Kauf.

Grenzen des Rückblicks – sie stehen auch in der Ausgabe:
  - Die Ampel gab es früher nicht; geprüft wird nur das Kurssignal.
  - Die Aktienliste ist die heutige. Firmen, die abgestürzt oder verschwunden sind, fehlen.
    Das lässt die Vergangenheit besser aussehen, als sie für einen damaligen Anleger war.
  - Dividenden sind nicht eingerechnet.
"""
from __future__ import annotations

import dataclasses
import json
import sys
from datetime import date, datetime, timezone
from statistics import median

import numpy as np
import pandas as pd

from .config import ROOT, load

OUT = ROOT / "docs" / "backtest.json"
CALM = 13            # Wochen über dem Durchschnitt, bevor eine Berührung als neue Ankunft zählt
TROUGH = 104         # Wochen nach dem Kauf, in denen der Tiefpunkt gesucht wird
RECENT = 1040        # Wochen (20 Jahre), auf die sich die Kennzahlen je Aktie beziehen
HORIZONS = {"1": 52, "3": 156, "5": 260}
BINS = [(0, 5), (5, 10), (10, 20), (20, 30), (30, 50), (50, 101)]


def analyse_stock(bars: pd.DataFrame, weeks: int = 200) -> dict | None:
    """Käufe nach der Regel und Kennzahlen einer Aktie. None bei zu kurzer Historie."""
    close = bars["Close"].to_numpy(dtype=float)
    low = bars["Low"].to_numpy(dtype=float)
    n = len(close)
    if n < weeks + CALM + 1:
        return None
    sma = pd.Series(close).rolling(weeks).mean().to_numpy()
    dates = [d.date().isoformat() for d in bars.index]
    start = weeks - 1 + CALM

    entries, ignored, arrivals = [], 0, 0
    armed, old_high = True, None
    for t in range(start, n):
        if not armed and close[t] > old_high:
            armed = True                                   # neues Hoch: nächster Kauf wieder erlaubt
        arrival = low[t] <= sma[t] and bool(np.all(low[t - CALM:t] > sma[t - CALM:t]))
        if not arrival:
            continue
        arrivals += 1
        if not armed:
            ignored += 1
            continue
        armed, old_high = False, float(close[:t + 1].max())
        entry = float(close[t])
        after = close[t + 1:t + 1 + TROUGH]
        item = {"date": dates[t], "trough": None, "trough_weeks": None, "ath_weeks": None}
        if len(after) == TROUGH:                           # nur volle zwei Jahre sind vergleichbar
            item["trough"] = round(min(float(after.min()) / entry - 1, 0) * 100, 1)
            item["trough_weeks"] = int(after.argmin()) + 1
        for key, span in HORIZONS.items():
            item["r" + key] = round((close[t + span] / entry - 1) * 100, 1) if t + span < n else None
        higher = np.nonzero(close[t + 1:] > old_high)[0]
        if len(higher):
            item["ath_weeks"] = int(higher[0]) + 1
        item["open"] = n - 1 - t                           # Wochen seit dem Kauf bis heute
        entries.append(item)

    valid = ~np.isnan(sma)
    # "Wie tief früher" nur aus den letzten 20 Jahren: ältere Einbrüche sagen wenig über die heutige Firma
    recent_close, recent_sma = close[valid][-RECENT:], sma[valid][-RECENT:]
    dist = (recent_close / recent_sma - 1) * 100
    under = recent_close < recent_sma
    longest = run = 0
    for flag in under:
        run = run + 1 if flag else 0
        longest = max(longest, run)
    base = {}
    for key, span in HORIZONS.items():
        idx = np.nonzero(valid[:n - span])[0] if n > span else np.array([], dtype=int)
        base[key] = ((close[idx + span] / close[idx] - 1) * 100).tolist() if len(idx) else []
    return {"entries": entries, "ignored": ignored, "arrivals": arrivals,
            "deep": round(float(dist.min()), 1), "longest": int(longest),
            "years": round(int(valid.sum()) / 52, 1), "deep_years": round(len(dist) / 52, 1),
            "first": dates[weeks - 1], "base": base}


def share(values: list[float], test) -> float | None:
    return round(sum(1 for v in values if test(v)) / len(values) * 100) if values else None


def summarise(results: dict[str, dict], names: dict[str, str]) -> dict:
    entries = [e for r in results.values() for e in r["entries"]]
    troughs = [e["trough"] for e in entries if e["trough"] is not None]
    returns = {}
    for key in HORIZONS:
        own = [e["r" + key] for e in entries if e["r" + key] is not None]
        base = [v for r in results.values() for v in r["base"][key]]
        returns[key] = {
            "n": len(own), "median": round(median(own), 1) if own else None,
            "positive": share(own, lambda v: v > 0),
            "base_median": round(float(np.median(base)), 1) if base else None,
            "base_positive": share(base, lambda v: v > 0),
        }
    settled = [e for e in entries if e["open"] >= HORIZONS["5"] or e["ath_weeks"] is not None]
    ath_weeks = [e["ath_weeks"] for e in settled if e["ath_weeks"] is not None]
    quart = (lambda q: round(float(np.percentile(troughs, q)), 1)) if troughs else (lambda q: None)
    return {
        "stocks": len(results),
        "years": round(median(r["years"] for r in results.values()), 1) if results else None,
        "first": min((r["first"] for r in results.values()), default=None),
        "entries": len(entries),
        "per_stock": round(len(entries) / len(results), 1) if results else None,
        "ignored": sum(r["ignored"] for r in results.values()),
        "trough": {
            "n": len(troughs), "median": quart(50), "mild": quart(75), "severe": quart(25),
            "share10": share(troughs, lambda v: v <= -10), "share20": share(troughs, lambda v: v <= -20),
            "share30": share(troughs, lambda v: v <= -30),
            "weeks": round(median(e["trough_weeks"] for e in entries if e["trough_weeks"])) if troughs else None,
            "hist": [sum(1 for v in troughs if lo <= -v < hi) for lo, hi in BINS],
            "bins": [f"{lo}–{hi} %" if hi <= 50 else "über 50 %" for lo, hi in BINS],
        },
        "returns": returns,
        "new_high": {
            "n": len(settled), "share": share(settled, lambda e: e["ath_weeks"] is not None),
            "weeks": round(median(ath_weeks)) if ath_weeks else None,
        },
        "by_stock": {
            symbol: {"n": names.get(symbol, symbol), "deep": r["deep"], "longest": r["longest"],
                     "arrivals": r["arrivals"], "years": r["years"], "deep_years": r["deep_years"],
                     "buys": [{k: e[k] for k in ("date", "trough", "r1", "r3", "ath_weeks")} for e in r["entries"]]}
            for symbol, r in results.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cfg = load()
    today = datetime.now(timezone.utc).date()
    if "--demo" in argv:
        from . import demo
        stocks = demo.universe()
        bars, source, is_demo = demo.bars(stocks, today, weeks=900), "Beispieldaten (erfunden)", True
    else:
        from .prices import fetch_weekly
        from .universe import get_universe
        universe = get_universe(cfg.universe, today, print)
        stocks, source, is_demo = universe["stocks"], universe["source"], False
        bars, _ = fetch_weekly([s["symbol"] for s in stocks], dataclasses.replace(cfg.data, history="max"), print)
        if len(bars) < 0.6 * len(stocks):
            print(f"FEHLER: nur {len(bars)} von {len(stocks)} Kurshistorien – Rückblick nicht erstellt.")
            return 1

    results = {}
    for symbol, frame in bars.items():
        result = analyse_stock(frame, cfg.data.weeks)
        if result is not None:
            results[symbol] = result
    data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "demo": is_demo,
            "source": source, "weeks": cfg.data.weeks, "calm": CALM, "trough_weeks": TROUGH,
            **summarise(results, {s["symbol"]: s["name"] for s in stocks})}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    t, r = data["trough"], data["returns"]
    print(f"Rückblick: {data['stocks']} Aktien, {data['entries']} Käufe. Tiefpunkt danach im Median {t['median']} %, "
          f"{t['share20']} % fielen 20 % oder mehr. 3 Jahre: {r['3']['median']} % (alle Wochen: {r['3']['base_median']} %).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
