"""Täglicher Lauf: Universum laden, Kurse holen, 200W-Abstände berechnen, melden.

    python -m radar.run              normaler Lauf (schreibt docs/data.json und data/state.json)
    python -m radar.run --no-push    wie oben, aber ohne Telegram-Nachricht
    python -m radar.run --demo       Probelauf mit erfundenen Daten, ohne Internet
    python -m radar.run --test-push  schickt eine Testnachricht an Telegram
    python -m radar.run --chat-id    zeigt die Chat-ID(s), die dem Bot geschrieben haben
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

from . import demo, notify, rating, signals
from .config import ROOT, Config, load
from .universe import SECTORS, get_universe

DATA_JSON = ROOT / "docs" / "data.json"
STATE_JSON = ROOT / "data" / "state.json"
MIN_COVERAGE = 0.6      # unter 60 % Aktien mit Kursdaten wird der Lauf verworfen
LOG_LENGTH = 40         # so viele Meldungen behält das Dashboard


def log(message: str) -> None:
    print(message, flush=True)


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path, payload, indent=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":"))
    path.write_text(text + "\n", encoding="utf-8")


def analyse(stocks: list[dict], bars: dict, errors: dict, state: dict, previous: dict,
            cfg: Config, today: date, fundamentals: dict | None = None,
            ) -> tuple[list[dict], list[dict], list[dict]]:
    """Rechnet alle Aktien durch. Gibt (Aktien fürs Dashboard, Ausgelassene, Meldungen) zurück.

    `state["tickers"]` wird dabei fortgeschrieben.
    """
    tickers = state.setdefault("tickers", {})
    first_run = not state.get("initialized")
    out, skipped, events = [], [], []

    for stock in stocks:
        symbol = stock["symbol"]
        base = {"s": symbol, "n": stock["name"], "sec": stock["sector"], "c": stock["country"],
                "cur": stock["currency"], "w": stock["weight"]}
        if symbol not in bars:
            old = previous.get(symbol)
            if old:                                  # letzter bekannter Stand, als veraltet markiert
                out.append({**old, **base, "stale": True})
            else:
                skipped.append({"s": symbol, "n": stock["name"],
                                "why": "keine Kursdaten: " + errors.get(symbol, "unbekannt")[:80]})
            continue

        m = signals.compute(bars[symbol], cfg.data.weeks, cfg.data.chart_weeks)
        if m is None:
            skipped.append({"s": symbol, "n": stock["name"],
                            "why": f"Historie kürzer als {cfg.data.weeks} Wochen"})
            continue

        entry, event = signals.step(tickers.get(symbol), m.dist, m.touched, cfg.zones, today,
                                    cfg.alerts.cooldown_days, cfg.alerts.events)
        tickers[symbol] = entry
        if event and not first_run:
            events.append({"date": today.isoformat(), "event": event, "symbol": symbol,
                           "name": stock["name"], "dist": round(m.dist, 2),
                           "last_contact": m.last_contact, "lookback_weeks": m.lookback_weeks,
                           "via_low": m.touched and m.dist > cfg.zones.touch})

        item = {**base, "p": signals.round_sig(m.price), "m": signals.round_sig(m.wma),
                "d": round(m.dist, 2), "d4": None if m.dist_4w is None else round(m.dist_4w, 2),
                "sl": None if m.wma_slope is None else round(m.wma_slope, 2),
                "z": entry["zone"], "t": m.touched, "lc": m.last_contact, "lb": m.lookback_weeks,
                "since": entry["since"], "wk": m.week, "stale": False,
                **signals.extras(bars[symbol])}
        if entry["zone"] != "far":                   # Charts nur für Aktien in Reichweite
            item["ch"] = {"c": m.chart_close, "m": m.chart_wma}
        out.append(item)

    for symbol in set(tickers) - {s["symbol"] for s in stocks}:
        del tickers[symbol]                          # aus dem Universum gefallen
    state["initialized"] = True
    rating.apply(out, fundamentals or {})
    out.sort(key=lambda s: abs(s["d"]))
    rank = {kind: i for i, kind in enumerate(notify.GROUPS)}
    events.sort(key=lambda e: (rank[e["event"]], abs(e["dist"])))
    return out, skipped, events


def build_data(universe: dict, stocks: list[dict], skipped: list[dict], state: dict,
               cfg: Config, now: datetime, is_demo: bool, fundamentals_date: str = "") -> dict:
    counts = {zone: 0 for zone in signals.ZONES}
    for s in stocks:
        counts[s["z"]] += 1
    u = cfg.universe
    return {
        "generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "demo": is_demo,
        "universe": {
            "name": universe["source"], "as_of": universe.get("as_of", ""),
            "fallback": universe.get("fallback", False),
            "rule": f"Top {u.top_per_sector} je Branche + Top {u.top_overall} gesamt",
        },
        "weeks": cfg.data.weeks,
        "fundamentals_date": fundamentals_date,
        "zones": {"touch": cfg.zones.touch, "near": cfg.zones.near, "watch": cfg.zones.watch},
        "sectors": SECTORS,
        "counts": counts,
        "stocks": stocks,
        "skipped": skipped + universe.get("unmapped", []),
        "log": state.get("log", []),
    }


def summary_due(state: dict, cfg: Config, now: datetime) -> bool:
    """Wochenüberblick: einmal pro Woche, beim Freitagslauf nach US-Börsenschluss."""
    week = "{}-W{:02d}".format(*now.isocalendar()[:2])
    return (cfg.alerts.weekly_summary and now.weekday() == 4 and now.hour >= 21
            and state.get("summary_week") != week)


def push(events: list[dict], data: dict, first_run: bool, cfg: Config, today: date,
         weekly: bool = False) -> None:
    counts, total = data["counts"], len(data["stocks"])
    url = os.environ.get("DASHBOARD_URL", "").strip() or None
    closest = [{"name": s["n"], "symbol": s["s"], "dist": s["d"]} for s in data["stocks"][:8]]
    if first_run:
        text = notify.build_overview_message("Start", closest, counts, total, today, url)
    elif events:
        text = notify.build_events_message(events, counts, total, today, url, cfg.alerts.max_per_group)
    elif weekly:
        text = notify.build_overview_message("Wochenüberblick", closest[:5], counts, total, today, url)
    else:
        log("Keine Statuswechsel – keine Nachricht.")
        return
    notify.send(text, log)


def run_real(cfg: Config, send_push: bool) -> None:
    from .prices import fetch_weekly

    now = datetime.now(timezone.utc)
    today = now.date()
    state = read_json(STATE_JSON, {})
    old = read_json(DATA_JSON, {})
    previous = {} if old.get("demo") else {s["s"]: s for s in old.get("stocks", [])}
    first_run = not state.get("initialized")

    universe = get_universe(cfg.universe, today, log)
    stocks = universe["stocks"]
    bars, errors = fetch_weekly([s["symbol"] for s in stocks], cfg.data, log)
    if len(bars) < MIN_COVERAGE * len(stocks):
        raise RuntimeError(f"Nur {len(bars)} von {len(stocks)} Aktien mit Kursdaten – Lauf verworfen, "
                           "alter Stand bleibt erhalten.")

    fund = {"date": "", "items": {}}
    if cfg.data.fundamentals:
        from .fundamentals import load_or_refresh
        fund = load_or_refresh([s["symbol"] for s in stocks if s["symbol"] in bars], today, cfg.data, log)

    out, skipped, events = analyse(stocks, bars, errors, state, previous, cfg, today, fund["items"])
    state["log"] = (events + state.get("log", []))[:LOG_LENGTH]
    data = build_data(universe, out, skipped, state, cfg, now, is_demo=False,
                      fundamentals_date=fund.get("date", ""))
    write_json(DATA_JSON, data)
    write_json(STATE_JSON, state, indent=1)
    log(f"{len(out)} Aktien ausgewertet, {len(skipped)} ausgelassen, {len(events)} Meldungen. "
        f"Zonen: {data['counts']}")
    if send_push:
        weekly = not first_run and not events and summary_due(state, cfg, now)
        try:
            push(events, data, first_run, cfg, today, weekly)
        except Exception as exc:
            # Ein Telegram-Problem darf die frischen Daten nicht verwerfen: Dashboard und Zustand
            # bleiben gespeichert, der Fehler steht im Log und im Dashboard.
            log(f"::error title=Telegram::{exc}")
            data["push_error"] = str(exc)[:200]
            write_json(DATA_JSON, data)
            if first_run:                       # Start-Nachricht beim nächsten Lauf nachholen
                state["initialized"] = False
                write_json(STATE_JSON, state, indent=1)
            return
        if weekly:      # erst nach dem Versand merken, damit ein Fehlschlag nachgeholt wird
            state["summary_week"] = "{}-W{:02d}".format(*now.isocalendar()[:2])
            write_json(STATE_JSON, state, indent=1)


def run_demo(cfg: Config) -> None:
    """Zwei Läufe hintereinander (Vorwoche, dann aktuelle Woche), damit Statuswechsel entstehen."""
    now = datetime.now(timezone.utc)
    today = now.date()
    stocks = demo.universe()
    bars = demo.bars(stocks, today)
    universe = {"source": "Beispieldaten (erfunden)", "as_of": "", "stocks": stocks}
    state: dict = {}
    analyse(stocks, {k: v.iloc[:-1] for k, v in bars.items()}, {}, state, {}, cfg,
            today - timedelta(days=7))
    out, skipped, events = analyse(stocks, bars, {}, state, {}, cfg, today, demo.fundamentals(stocks))
    state["log"] = events
    data = build_data(universe, out, skipped, state, cfg, now, is_demo=True,
                      fundamentals_date=today.isoformat())
    write_json(DATA_JSON, data)
    log(f"Probelauf: {len(out)} Beispiel-Aktien, {len(events)} Meldungen. Zonen: {data['counts']}")
    log(notify.build_events_message(events, data["counts"], len(out), today,
                                    max_per_group=cfg.alerts.max_per_group))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m radar.run", description="200W-Radar")
    parser.add_argument("--demo", action="store_true", help="Probelauf mit erfundenen Daten")
    parser.add_argument("--no-push", action="store_true", help="keine Telegram-Nachricht senden")
    parser.add_argument("--test-push", action="store_true", help="Testnachricht an Telegram senden")
    parser.add_argument("--chat-id", action="store_true", help="Chat-ID(s) des Bots anzeigen")
    args = parser.parse_args(argv)

    if args.chat_id:
        chats = notify.find_chat_id()
        if not chats:
            log("Keine Chats gefunden. Schreib deinem Bot zuerst eine Nachricht (z. B. /start).")
        for chat_id, name in chats:
            log(f"TELEGRAM_CHAT_ID = {chat_id}   ({name})")
        return 0
    if args.test_push:
        ok = notify.send("<b>200W-Radar</b> · Testnachricht ✅\nDie Verbindung steht.", log)
        return 0 if ok else 1

    cfg = load()
    if args.demo:
        run_demo(cfg)
        return 0
    try:
        run_real(cfg, send_push=not args.no_push)
    except Exception as exc:
        log(f"FEHLER: {exc}")
        if not args.no_push and notify.credentials():
            try:
                notify.send(f"⚠️ <b>200W-Radar</b>: Lauf fehlgeschlagen\n{html.escape(str(exc))[:500]}", log)
            except Exception as push_error:
                log(f"Warnung konnte nicht gesendet werden: {push_error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
