import numpy as np
import pandas as pd

from radar.backtest import analyse_stock, summarise


def bars(close):
    close = np.asarray(close, dtype=float)
    index = pd.date_range(end="2026-12-25", periods=len(close), freq="W-FRI")
    return pd.DataFrame({"Close": close, "High": close, "Low": close}, index=index)


def path():
    """300 Wochen Anstieg, Rutsch an den Durchschnitt, tieferer Rutsch, Erholung über das alte Hoch,
    erneuter Rutsch an den Durchschnitt."""
    up = np.linspace(100, 200, 300)                # Durchschnitt liegt klar darunter
    drop = np.linspace(200, 150, 10)               # kommt am Durchschnitt an
    deeper = np.linspace(148, 120, 20)             # fällt weiter
    recover = np.linspace(122, 260, 150)           # neues Hoch über 200
    again = np.linspace(258, 180, 12)              # wieder am Durchschnitt
    tail = np.full(120, 185.0)
    return np.concatenate([up, drop, deeper, recover, again, tail])


def test_rule_buys_once_then_again_only_after_new_high():
    result = analyse_stock(bars(path()))
    buys = result["entries"]
    assert len(buys) == 2
    first, second = buys
    assert first["trough"] < -15                     # nach dem ersten Kauf ging es noch deutlich tiefer
    assert first["ath_weeks"] is not None and first["r3"] > 0
    assert second["ath_weeks"] is None               # nach dem zweiten Kauf kein neues Hoch mehr
    assert result["deep"] < 0 and result["longest"] > 10 and result["arrivals"] >= 2


def test_touch_without_new_high_is_ignored():
    close = np.concatenate([np.linspace(100, 200, 300), np.linspace(200, 150, 10), np.linspace(152, 190, 40),
                            np.linspace(188, 160, 8), np.full(150, 170.0)])
    result = analyse_stock(bars(close))
    assert len(result["entries"]) == 1 and result["ignored"] >= 1


def test_short_history_and_summary_shape():
    assert analyse_stock(bars([100.0] * 150)) is None
    results = {"A": analyse_stock(bars(path()))}
    s = summarise(results, {"A": "Alpha"})
    assert s["stocks"] == 1 and s["entries"] == 2 and s["by_stock"]["A"]["n"] == "Alpha"
    assert sum(s["trough"]["hist"]) == s["trough"]["n"] and len(s["trough"]["bins"]) == 6
    assert set(s["returns"]) == {"1", "3", "5"} and s["returns"]["1"]["base_median"] is not None


def test_depth_uses_only_last_twenty_years():
    old_crash = np.concatenate([np.linspace(100, 200, 300), np.full(60, 60.0), np.linspace(60, 200, 100)])
    calm = np.linspace(200, 600, 1100) * (1 + 0.02 * np.sin(np.arange(1100) / 9))
    result = analyse_stock(bars(np.concatenate([old_crash, calm])))
    assert result["deep_years"] == 20.0 and result["deep"] > -20      # der alte Absturz zählt nicht mehr
