"""Tests für Bestandsliste, Nachricht und Gesamtablauf.

tests/fixtures/holdings_sample.csv hat den Aufbau der echten iShares-Datei
(Kopfzeilen, Spalten, Börsennamen, Fußzeile); die Zahlen darin sind erfunden.
"""
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from radar import demo, notify
from radar.config import Config
from radar.run import analyse, build_data
from radar.universe import load_seed, parse_holdings, select, to_yahoo

SAMPLE = (Path(__file__).parent / "fixtures" / "holdings_sample.csv").read_text(encoding="utf-8")


# --- Bestandsliste ----------------------------------------------------------

def test_parse_holdings_reads_equities_only():
    rows, as_of = parse_holdings("\ufeff" + SAMPLE, min_rows=5)
    assert as_of == "2026-12-29"
    assert len(rows) == 17                                   # ohne Geldmarkt, Cash, Fußzeile
    assert rows[0] == {"ticker": "AAPL", "name": "APPLE INC", "sector": "Information Technology",
                       "weight": 5.0, "location": "United States", "exchange": "NASDAQ",
                       "currency": "USD"}
    assert rows[2]["currency"] == "TWD"                      # Handelswährung, nicht Fondswährung


def test_parse_holdings_rejects_changed_format():
    with pytest.raises(ValueError):
        parse_holdings("<html>Seite statt CSV</html>")
    with pytest.raises(ValueError):
        parse_holdings(SAMPLE)                               # 17 Zeilen < 50 = verdächtig wenig


@pytest.mark.parametrize("ticker,exchange,location,currency,expected", [
    ("AAPL", "NASDAQ", "United States", "USD", "AAPL"),
    ("BRK B", "NYSE", "United States", "USD", "BRK-B"),
    ("BRKB", "New York Stock Exchange Inc.", "United States", "USD", "BRK-B"),
    ("700", "Hong Kong Exchanges And Clearing Ltd", "China", "HKD", "0700.HK"),
    ("9988", "Hong Kong Exchanges And Clearing Ltd", "China", "HKD", "9988.HK"),
    ("7203", "Tokyo Stock Exchange", "Japan", "JPY", "7203.T"),
    ("005930", "Korea Exchange (Stock Market)", "Korea (South)", "KRW", "005930.KS"),
    ("2330", "Taiwan Stock Exchange", "Taiwan", "TWD", "2330.TW"),
    ("BP.", "London Stock Exchange", "United Kingdom", "GBP", "BP.L"),
    ("SAP", "Xetra", "Germany", "EUR", "SAP.DE"),
    ("MC", "Nyse Euronext - Euronext Paris", "France", "EUR", "MC.PA"),
    ("ASML", "Euronext Amsterdam", "Netherlands", "EUR", "ASML.AS"),
    ("ABI", "Nyse Euronext - Euronext Brussels", "Belgium", "EUR", "ABI.BR"),
    ("NESN", "SIX Swiss Exchange", "Switzerland", "CHF", "NESN.SW"),
    ("NOVO B", "Omx Nordic Exchange Copenhagen A/S", "Denmark", "DKK", "NOVO-B.CO"),
    ("VOLV B", "Nasdaq Omx Nordic", "Sweden", "SEK", "VOLV-B.ST"),
    ("NDA FI", "Nasdaq Omx Helsinki Ltd.", "Finland", "EUR", "NDA-FI.HE"),
    ("RY", "Toronto Stock Exchange", "Canada", "CAD", "RY.TO"),
    ("CBA", "Asx - All Markets", "Australia", "AUD", "CBA.AX"),
    ("RELIANCE", "National Stock Exchange Of India", "India", "INR", "RELIANCE.NS"),
    ("2222", "Saudi Stock Exchange", "Saudi Arabia", "SAR", "2222.SR"),
    ("VALE3", "XBSP", "Brazil", "BRL", "VALE3.SA"),
    ("IBE", "Bolsa De Madrid", "Spain", "EUR", "IBE.MC"),
    ("ENEL", "Borsa Italiana", "Italy", "EUR", "ENEL.MI"),
    ("D05", "Singapore Exchange", "Singapore", "SGD", "D05.SI"),
    ("NPN", "Johannesburg Stock Exchange", "South Africa", "ZAR", "NPN.JO"),
    ("XYZ", "Unknown Exchange Of Nowhere", "Nowhere", "XXX", None),
    ("-", "-", "United States", "USD", None),
])
def test_to_yahoo(ticker, exchange, location, currency, expected):
    assert to_yahoo(ticker, exchange, location, currency) == expected


def test_select_merges_share_classes_and_reports_unknown_exchange():
    rows, _ = parse_holdings(SAMPLE, min_rows=5)
    stocks, unmapped = select(rows, top_per_sector=2, top_overall=3)
    by_symbol = {s.symbol: s for s in stocks}

    assert "GOOG" in by_symbol and "GOOGL" not in by_symbol          # größere Gattung zählt
    assert by_symbol["GOOG"].weight == pytest.approx(3.3)            # 1,5 + 1,8
    assert by_symbol["GOOG"].name == "Alphabet"
    assert "005935.KS" not in by_symbol                              # Vorzüge fallen mit Stämmen zusammen

    # Top 3 gesamt: Apple 5,0 / Microsoft 4,0 / Alphabet 3,3 – dazu je Branche die größten zwei
    it = [s.symbol for s in stocks if s.sector == "Information Technology"]
    assert it == ["AAPL", "MSFT"]
    fin = [s.symbol for s in stocks if s.sector == "Financials"]
    assert fin == ["BRK-B", "HSBA.L"]
    assert by_symbol["HSBA.L"].currency == "GBp"                     # London notiert in Pence
    assert [u["s"] for u in unmapped] == ["XYZ"]
    assert [s.weight for s in stocks] == sorted((s.weight for s in stocks), reverse=True)


def test_seed_list_covers_every_sector_without_duplicates():
    seed = load_seed()
    symbols = [s.symbol for s in seed]
    assert len(symbols) == len(set(symbols)) > 60
    assert len({s.sector for s in seed}) == 11


# --- Nachricht --------------------------------------------------------------

def test_fmt_pct_german():
    assert notify.fmt_pct(0.84) == "+0,8 %"
    assert notify.fmt_pct(-12.345) == "−12,3 %"
    assert notify.fmt_pct(0) == "±0,0 %"


def test_events_message_groups_sorts_truncates_and_escapes():
    events = [{"event": "approach", "symbol": f"T{i}", "name": f"Firma {i}", "dist": 5 - i / 10,
               "last_contact": None, "lookback_weeks": 320} for i in range(5)]
    events.append({"event": "touch", "symbol": "PG", "name": "Procter & Gamble <AG>", "dist": 0.4,
                   "last_contact": "2023-03-10", "lookback_weeks": 320})
    text = notify.build_events_message(events, {"touch": 1, "near": 5, "watch": 2, "below": 0}, 80,
                                       date(2026, 12, 30), "https://example.org/r/", max_per_group=3)
    assert text.splitlines()[0] == "<b>200W-Radar</b> · Mi., 30.12.2026"
    assert text.index("Am 200W angekommen") < text.index("Nähert sich dem 200W")
    assert "Procter &amp; Gamble &lt;AG&gt; (PG)  <b>+0,4 %</b> · zuletzt dort 03/2023" in text
    assert "• Firma 4 (T4)  <b>+4,6 %</b> · erstmals seit über 6 Jahren" in text
    assert text.index("Firma 4") < text.index("Firma 3")             # dichteste zuerst
    assert "Firma 1" not in text and "… und 2 weitere" in text
    assert "Lage: 1 am 200W · 5 nah · 2 im Blick · 0 darunter (von 80)" in text
    assert '<a href="https://example.org/r/">Dashboard öffnen</a>' in text
    assert len(text) < 4096


def test_send_without_credentials_only_prints(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    printed = []
    assert notify.send("hallo", printed.append) is False
    assert "hallo" in printed[0]


# --- Gesamtablauf -----------------------------------------------------------

def flat_bars(dist_pct: float, weeks: int = 260) -> pd.DataFrame:
    """199 Wochen bei 100, danach Kurse, sodass der letzte Abstand ungefähr dist_pct ist."""
    close = np.full(weeks, 100.0)
    close[-1] = 100.0 * (1 + dist_pct / 100)
    index = pd.date_range(end="2026-12-25", periods=weeks, freq="W-FRI")
    return pd.DataFrame({"Close": close, "High": close * 1.02, "Low": close * 1.0005}, index=index)


def stock(symbol):
    return {"symbol": symbol, "name": symbol, "sector": "Energy", "country": "X", "currency": "USD",
            "weight": 1.0}


def test_analyse_first_run_is_silent_then_reports_and_keeps_stale_data():
    cfg = Config()
    stocks = [stock("A"), stock("B"), stock("YOUNG"), stock("GONE")]
    state: dict = {}
    bars = {"A": flat_bars(8.0), "B": flat_bars(30.0), "YOUNG": flat_bars(1.0, weeks=120)}

    out, skipped, events = analyse(stocks, bars, {"GONE": "404"}, state, {}, cfg, date(2026, 12, 1))
    assert events == []                                             # erster Lauf meldet nichts
    assert [s["s"] for s in out] == ["A", "B"]                      # sortiert nach Abstand
    assert {s["s"]: s["why"][:8] for s in skipped} == {"YOUNG": "Historie", "GONE": "keine Ku"}
    assert "ch" in out[0] and "ch" not in out[1]                    # Chart nur in Reichweite
    assert state["initialized"] and set(state["tickers"]) == {"A", "B"}

    previous = {s["s"]: s for s in out}
    bars2 = {"A": flat_bars(3.0)}                                   # B fällt beim Abruf aus
    out2, skipped2, events2 = analyse(stocks[:2], bars2, {"B": "Timeout"}, state, previous, cfg,
                                      date(2026, 12, 2))
    assert [(e["symbol"], e["event"]) for e in events2] == [("A", "approach")]
    b = next(s for s in out2 if s["s"] == "B")
    assert b["stale"] is True and b["z"] == "far"                   # alter Stand, als veraltet markiert
    assert skipped2 == []

    data = build_data({"source": "Test", "stocks": stocks, "unmapped": [{"s": "Q", "n": "Q", "why": "x"}]},
                      out2, skipped2, state, cfg, pd.Timestamp("2026-12-02T21:40:00Z").to_pydatetime(),
                      is_demo=False)
    assert data["counts"] == {"below": 0, "touch": 0, "near": 1, "watch": 0, "far": 1}
    assert data["generated"] == "2026-12-02T21:40:00Z" and data["skipped"][0]["s"] == "Q"


def test_demo_run_produces_every_kind_of_event():
    cfg = Config()
    stocks = demo.universe()
    bars = demo.bars(stocks, date(2026, 12, 30))
    state: dict = {}
    analyse(stocks, {k: v.iloc[:-1] for k, v in bars.items()}, {}, state, {}, cfg, date(2026, 12, 23))
    out, _, events = analyse(stocks, bars, {}, state, {}, cfg, date(2026, 12, 30))
    assert len(out) == 88
    assert {e["event"] for e in events} == {"approach", "touch", "break", "retest", "reclaim"}
    assert {s["z"] for s in out} == {"below", "touch", "near", "watch", "far"}


# --- kompletter Lauf wie in GitHub Actions, mit nachgestelltem Netz ----------

@pytest.fixture
def offline_run(monkeypatch, tmp_path):
    """Ersetzt ETF-Download, Yahoo und Telegram; Dateien landen in einem Temp-Ordner."""
    from radar import prices, run

    stocks = demo.universe()
    bars = demo.bars(stocks, date(2026, 12, 30))
    world = {"bars": {k: v.iloc[:-1] for k, v in bars.items()}, "full": bars, "sent": []}

    monkeypatch.setattr(run, "DATA_JSON", tmp_path / "docs" / "data.json")
    monkeypatch.setattr(run, "STATE_JSON", tmp_path / "data" / "state.json")
    monkeypatch.setattr(run, "get_universe", lambda cfg, today, log: {
        "source": "Test-ETF", "as_of": "2026-12-29", "stocks": stocks, "unmapped": []})
    monkeypatch.setattr(prices, "fetch_weekly", lambda symbols, cfg, log: (
        {s: world["bars"][s] for s in symbols if s in world["bars"]},
        {s: "Timeout" for s in symbols if s not in world["bars"]}))
    from radar import fundamentals
    monkeypatch.setattr(fundamentals, "load_or_refresh", lambda symbols, today, cfg, log: {
        "date": "2026-12-30", "items": demo.fundamentals(stocks)})
    monkeypatch.setattr(notify, "send", lambda text, log=print: world["sent"].append(text) or True)
    monkeypatch.setenv("DASHBOARD_URL", "https://example.org/radar/")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")      # send() ist ersetzt, es geht nichts raus
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    return run, world, tmp_path


def test_full_run_start_message_then_events_then_aborts_on_bad_data(offline_run):
    import json
    run, world, tmp = offline_run

    assert run.main([]) == 0                                   # 1. Lauf: nur Start-Überblick
    assert len(world["sent"]) == 1 and "Start" in world["sent"][0]
    assert "Am nächsten am 200W" in world["sent"][0] and "example.org/radar" in world["sent"][0]
    first = json.loads((tmp / "docs" / "data.json").read_text(encoding="utf-8"))
    assert first["demo"] is False and len(first["stocks"]) == 88 and first["log"] == []

    world["bars"] = world["full"]                              # 2. Lauf: eine Woche später
    assert run.main([]) == 0
    assert "Am 200W angekommen" in world["sent"][1] and "Unter den 200W gefallen" in world["sent"][1]
    second = json.loads((tmp / "docs" / "data.json").read_text(encoding="utf-8"))
    assert [e["event"] for e in second["log"]][:3] == ["touch", "touch", "touch"]   # Wichtigstes zuerst
    state = json.loads((tmp / "data" / "state.json").read_text(encoding="utf-8"))
    assert state["initialized"] and len(state["tickers"]) == 88

    world["bars"] = dict(list(world["full"].items())[:20])     # 3. Lauf: Yahoo liefert fast nichts
    assert run.main([]) == 1
    assert "Lauf fehlgeschlagen" in world["sent"][2] and "20 von 88" in world["sent"][2]
    kept = json.loads((tmp / "docs" / "data.json").read_text(encoding="utf-8"))
    assert kept["generated"] == second["generated"]            # alter Stand bleibt erhalten


def test_weekly_summary_only_once_and_only_after_us_close():
    from datetime import datetime, timezone
    from radar.run import summary_due
    cfg = Config()
    friday_noon = datetime(2027, 1, 8, 12, 7, tzinfo=timezone.utc)
    friday_close = datetime(2027, 1, 8, 21, 40, tzinfo=timezone.utc)
    thursday_close = datetime(2027, 1, 7, 21, 40, tzinfo=timezone.utc)
    assert not summary_due({}, cfg, friday_noon)            # stündlicher Lauf am Freitag: nein
    assert not summary_due({}, cfg, thursday_close)
    assert summary_due({}, cfg, friday_close)
    assert not summary_due({"summary_week": "2027-W01"}, cfg, friday_close)   # schon verschickt
    cfg.alerts.weekly_summary = False
    assert not summary_due({}, cfg, friday_close)


def test_telegram_failure_keeps_data_and_repeats_start_message(offline_run, monkeypatch):
    import json
    run, world, tmp = offline_run

    def broken(text, log=print):
        raise RuntimeError("Telegram-Fehler 401: Unauthorized")
    monkeypatch.setattr(notify, "send", broken)
    assert run.main([]) == 0                                   # Lauf gilt trotzdem als gelungen
    data = json.loads((tmp / "docs" / "data.json").read_text(encoding="utf-8"))
    assert len(data["stocks"]) == 88 and "401" in data["push_error"]
    state = json.loads((tmp / "data" / "state.json").read_text(encoding="utf-8"))
    assert state["initialized"] is False                       # Start-Nachricht steht noch aus

    monkeypatch.setattr(notify, "send", lambda text, log=print: world["sent"].append(text) or True)
    assert run.main([]) == 0
    assert "Start" in world["sent"][0]
    assert "push_error" not in json.loads((tmp / "docs" / "data.json").read_text(encoding="utf-8"))
