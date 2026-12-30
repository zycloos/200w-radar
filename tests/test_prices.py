"""Abruf-Logik mit nachgestelltem yfinance (kein Internet nötig)."""
import pandas as pd
import pytest
import yfinance
from yfinance.exceptions import YFRateLimitError

from radar import prices
from radar.config import Data


def frame():
    index = pd.date_range(end="2026-12-21", periods=210, freq="W-MON", tz="Europe/Berlin")
    return pd.DataFrame({"Open": 1.0, "High": 11.0, "Low": 9.0, "Close": 10.0, "Adj Close": 8.0,
                         "Volume": 5}, index=index)


@pytest.fixture
def fake_yahoo(monkeypatch):
    calls: dict[str, int] = {}
    kwargs_seen: list[dict] = []

    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, **kwargs):
            kwargs_seen.append(kwargs)
            n = calls[self.symbol] = calls.get(self.symbol, 0) + 1
            if self.symbol == "LIMIT" and n < 3:
                raise YFRateLimitError()
            if self.symbol == "FLAKY" and n == 1:
                raise TimeoutError("zu langsam")
            if self.symbol == "DEAD":
                return pd.DataFrame()
            return frame()

    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    monkeypatch.setattr(prices, "BACKOFF", 0.01)
    monkeypatch.setattr(prices, "RETRY_WAIT", 0.0)
    return calls, kwargs_seen


def test_fetch_weekly_retries_and_reports_failures(fake_yahoo):
    calls, kwargs_seen = fake_yahoo
    logs = []
    bars, errors = prices.fetch_weekly(["OK", "LIMIT", "FLAKY", "DEAD"],
                                       Data(workers=2, pause=0.0), logs.append)

    assert set(bars) == {"OK", "LIMIT", "FLAKY"}
    assert calls == {"OK": 1, "LIMIT": 3, "FLAKY": 2, "DEAD": 3}
    assert "keine Daten" in errors["DEAD"]
    assert "3 ok, 1 Fehler, 2x Yahoo-Limit" in logs[0]

    weekly = bars["OK"]
    assert list(weekly.columns) == ["Close", "High", "Low"] and len(weekly) == 210
    assert weekly.index.tz is None and weekly.index[-1].strftime("%Y-%m-%d") == "2026-12-25"
    assert weekly["Close"].iloc[-1] == 10.0                      # nicht der dividendenbereinigte Kurs
    assert kwargs_seen[0] == {"period": "10y", "interval": "1wk", "auto_adjust": False,
                              "actions": False, "raise_errors": True, "timeout": 20}
