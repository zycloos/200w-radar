"""Ampel, Marktvergleich und Kennzahlen-Abruf (mit nachgestelltem Yahoo)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest
import yfinance

from radar import fundamentals, prices, rating
from radar.config import Data
from radar.signals import extras


def bars(close):
    close = np.asarray(close, dtype=float)
    index = pd.date_range(end="2026-12-25", periods=len(close), freq="W-FRI")
    return pd.DataFrame({"Close": close, "High": close, "Low": close}, index=index)


def test_extras_by_hand():
    # 200 Wochen bei 100, Hoch 200 vor 60 Wochen, vor 52 Wochen 160, vor 26 Wochen 125, jetzt 100
    close = [100.0] * 200
    close[-61] = 200.0
    close[-53] = 160.0
    close[-27] = 125.0
    close[-10] = 150.0
    e = extras(bars(close))
    assert e == {"hi": pytest.approx(-33.3), "ath": -50.0, "r6": -20.0, "r12": -37.5}
    assert extras(bars([10.0] * 20)) == {"hi": 0.0, "ath": 0.0, "r6": None, "r12": None}


def test_extract_handles_units_currency_and_garbage():
    info = {"forwardPE": 18.456, "trailingPE": 22.0, "marketCap": 2_000_000, "freeCashflow": 100_000,
            "currency": "GBp", "financialCurrency": "GBP", "trailingAnnualDividendYield": 0.0312,
            "revenueGrowth": 0.084, "earningsGrowth": -0.2, "profitMargins": 0.25,
            "totalDebt": 300.0, "ebitda": 100.0}
    assert fundamentals.extract(info) == {"pe": 18.5, "pet": 22.0, "fcf": 5.0, "div": 3.1, "rg": 8.4,
                                          "eg": -20.0, "mg": 25.0, "debt": 3.0, "pb": None, "roe": None, "de": None, "payout": None}
    # andere Bilanzwährung -> keine Cashflow-Rendite; Unsinn und fehlende Werte -> None
    odd = fundamentals.extract({"forwardPE": "n/a", "trailingPE": float("nan"), "marketCap": 5,
                                "freeCashflow": 1, "currency": "GBp", "financialCurrency": "USD",
                                "ebitda": -3, "totalDebt": 10, "profitMargins": None})
    assert odd == {"pe": None, "pet": None, "fcf": None, "div": None, "rg": None, "eg": None,
                   "mg": None, "debt": None, "pb": None, "roe": None, "de": None, "payout": None}


@pytest.mark.parametrize("f,sector,code,text", [
    ({"pe": 12.0}, 20.0, "g", "KGV 12,0, unter Branchenschnitt (20,0)"),
    ({"pe": 21.0}, 20.0, "y", "KGV 21,0, nahe Branchenschnitt (20,0)"),
    ({"pe": 30.0}, 20.0, "r", "KGV 30,0, über Branchenschnitt (20,0)"),
    ({"pe": -5.0}, 20.0, "r", "Verlust erwartet"),
    ({"pe": 12.0}, None, None, "KGV 12,0, kein Branchenvergleich"),
    ({}, 20.0, None, "keine Gewinnschätzung verfügbar"), (None, 20.0, None, "keine Gewinnschätzung verfügbar"),
])
def test_valuation_light(f, sector, code, text):
    assert rating.valuation(f, sector)[:2] == [code, text]


@pytest.mark.parametrize("f,code", [
    ({"rg": 5, "eg": 9, "mg": 20, "debt": 1.0}, "g"),
    ({"rg": 5, "eg": -9, "mg": 20}, "y"),
    ({"rg": -5, "eg": -9, "mg": 20}, "r"),
    ({"rg": 5, "eg": 9, "mg": 20, "debt": 4.5}, "y"),      # hohe Schulden stufen herab
    ({"rg": 5, "eg": -9, "mg": 20, "debt": 6.0}, "r"),
    ({"rg": 5}, None), ({}, None), (None, None),
])
def test_business_light(f, code):
    assert rating.business(f)[0] == code


def test_business_text():
    assert rating.business({"rg": 4.5, "eg": -12.8, "mg": 19.5, "debt": 0.9})[1] == \
        "Umsatz +4 %, Gewinn −13 %, Marge 20 %, Schulden 0,9× EBITDA"


@pytest.mark.parametrize("own,rel,code", [(-10, 2, "g"), (-10, -5, "g"), (-10, -9, "y"), (-30, -20, "r"),
                                         (None, None, None)])
def test_context_light(own, rel, code):
    assert rating.context({"r6": own, "rs6": rel})[0] == code


def test_apply_compares_with_sector_and_market():
    stocks = [{"s": f"A{i}", "sec": "Energy", "r6": float(i * 10), "r12": 0.0} for i in range(5)]
    stocks.append({"s": "B", "sec": "Utilities", "r6": -30.0, "r12": None})
    rating.apply(stocks, {"A0": {"pe": 10.0}, "A1": {"pe": 20.0}, "A2": {"pe": 20.0}, "A3": {"pe": 20.0},
                          "A4": {"pe": 40.0}, "B": {"pe": 10.0}})
    a0, a4, b = stocks[0], stocks[4], stocks[5]
    assert (a0["rs6"], a4["rs6"]) == (-20.0, 20.0)            # Branchen-Median der fünf ist 20
    assert a0["rm6"] == -15.0                                 # Median aller sechs: 15
    assert b["rs6"] is None and b["rm6"] == -45.0             # Branche mit nur einem Titel
    assert a0["amp"]["v"][0] == "g" and a4["amp"]["v"][0] == "r" and b["amp"]["v"][0] is None
    assert a0["amp"]["u"][0] == "r" and a4["amp"]["u"][0] == "g"
    assert a0["f"] == {"pe": 10.0}


def test_fundamentals_once_per_day_and_keep_old_values(monkeypatch, tmp_path):
    calls = []

    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def info(self):
            calls.append(self.symbol)
            if self.symbol == "BAD":
                raise TimeoutError("zu langsam")
            return {"forwardPE": 15.0, "trailingPE": 16.0, "marketCap": 100, "currency": "USD",
                    "financialCurrency": "USD", "shortName": "x"}

    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    monkeypatch.setattr(prices, "RETRY_WAIT", 0.0)
    monkeypatch.setattr(fundamentals, "CACHE", tmp_path / "fundamentals.json")
    cfg, logs = Data(pause=0.0, workers=2), []

    first = fundamentals.load_or_refresh(["OK", "BAD"], date(2026, 12, 30), cfg, logs.append)
    assert first["items"] == {"OK": {"pe": 15.0, "pet": 16.0, "fcf": None, "div": None, "rg": None,
                                     "eg": None, "mg": None, "debt": None, "pb": None, "roe": None, "de": None, "payout": None}}
    assert first["date"] == "2026-12-30" and "1 von 2" in logs[0]
    n = len(calls)
    assert fundamentals.load_or_refresh(["OK", "BAD"], date(2026, 12, 30), cfg, logs.append) == first
    assert len(calls) == n                                    # am selben Tag kein zweiter Abruf

    monkeypatch.setattr(FakeTicker, "info", property(lambda self: (_ for _ in ()).throw(TimeoutError())))
    later = fundamentals.load_or_refresh(["OK", "BAD"], date(2026, 12, 31), cfg, logs.append)
    assert later["items"] == first["items"] and later["date"] == "2026-12-30"   # alte Werte bleiben


def test_no_minus_zero_in_texts():
    assert rating.de(-0.04, 0, sign=True) == "±0" and rating.de(-0.04, 0) == "0"
    assert rating.de(-0.6, 0, sign=True) == "−1" and rating.de(2.44, 1) == "2,4"
    assert "Branche ±0 %" in rating.context({"r6": 3.0, "rs6": 3.2})[1]


def test_sector_specific_rules():
    # Immobilien: Buchwert statt KGV, Verschuldung statt Wachstum (Neubewertungen zählen nicht)
    re = {"pe": 18.0, "pb": 1.0, "rg": 66.0, "eg": 115.0, "mg": 68.0, "de": 180.0}
    assert rating.valuation(re, 30.0, "Real Estate", 1.5) == ["g", "Kurs zu Buchwert 1,0, unter Branchenschnitt (1,5)", "günstig"]
    assert rating.business(re, "Real Estate") == ["r", "Schulden 180 % des Eigenkapitals", "verschuldet"]
    assert rating.business({"de": 60.0}, "Real Estate")[0] == "g"
    assert rating.business({"rg": 66.0, "eg": 115.0}, "Real Estate")[0] is None
    assert rating.valuation({"pe": 18.0}, 30.0, "Real Estate", 1.5)[0] is None
    # Finanzwerte: Eigenkapitalrendite
    assert rating.business({"roe": 14.2, "debt": 30.0}, "Financials") == ["g", "Eigenkapitalrendite 14 %", "rentabel"]
    assert rating.business({"roe": 9.0}, "Financials")[0] == "y" and rating.business({"roe": 3.0}, "Financials")[0] == "r"
    # Versorger: höhere Schuldengrenze, ungedeckte Dividende stuft herab
    util = {"rg": 3.0, "eg": 5.0, "mg": 12.0, "debt": 5.5, "payout": 70.0}
    assert rating.business(util, "Utilities")[0] == "g" and rating.business(util, "Energy")[0] == "y"
    assert rating.business({**util, "payout": 130.0}, "Utilities")[0] == "y"
    assert rating.business(util, "Energy")[2] == "gemischt"
