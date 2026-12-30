from datetime import date

import numpy as np
import pandas as pd
import pytest

from radar.config import Zones
from radar.signals import classify, compute, detect_event, step, weekly_bars

Z = Zones()  # touch 1.5, near 5, watch 10, hysteresis 0.5
ALL = ["approach", "touch", "break", "retest", "reclaim"]


def bars(close, low=None):
    close = np.asarray(close, dtype=float)
    index = pd.date_range(end="2026-12-25", periods=len(close), freq="W-FRI")
    low = close if low is None else np.asarray(low, dtype=float)
    return pd.DataFrame({"Close": close, "High": close, "Low": low}, index=index)


# --- Wochenkerzen -----------------------------------------------------------

def test_weekly_bars_merges_extra_row_for_current_day():
    index = pd.DatetimeIndex(["2026-12-14", "2026-12-21", "2026-12-23"], tz="America/New_York")
    raw = pd.DataFrame({"Close": [10, 11, 12], "High": [10.5, 11.5, 12.5], "Low": [9, 10, 11.8],
                        "Open": [1, 1, 1]}, index=index)
    out = weekly_bars(raw)
    assert list(out.index.strftime("%Y-%m-%d")) == ["2026-12-18", "2026-12-25"]
    assert out["Close"].tolist() == [10, 12]          # letzter Kurs der Woche
    assert out["Low"].tolist() == [9, 10]             # Wochentief über beide Zeilen
    assert out["High"].tolist() == [10.5, 12.5]


# --- Kennzahlen -------------------------------------------------------------

def test_compute_needs_200_weeks():
    assert compute(bars([100.0] * 199)) is None
    assert compute(bars([100.0] * 200)) is not None


def test_compute_average_and_distance_by_hand():
    # 199 Wochen bei 100, letzte Woche 120 -> Durchschnitt (199*100 + 120) / 200 = 100,1
    m = compute(bars([100.0] * 199 + [120.0]))
    assert m.wma == pytest.approx(100.1)
    assert m.dist == pytest.approx((120 / 100.1 - 1) * 100)
    assert m.price == 120.0 and m.week == "2026-12-25"


def test_compute_uses_only_last_200_weeks():
    m = compute(bars([1000.0] * 50 + [100.0] * 200))
    assert m.wma == pytest.approx(100.0) and m.dist == pytest.approx(0.0)


def test_compute_distance_four_weeks_ago_and_slope():
    close = [100.0] * 250 + [110.0, 110.0, 110.0, 110.0, 105.0]
    m = compute(bars(close))
    sma_now = (195 * 100 + 4 * 110 + 105) / 200
    assert m.dist == pytest.approx((105 / sma_now - 1) * 100)
    assert m.dist_4w == pytest.approx((110 / ((199 * 100 + 110) / 200) - 1) * 100)
    assert m.wma_slope == pytest.approx((sma_now / 100.0 - 1) * 100)


def test_compute_last_contact_skips_current_streak():
    close = [100.0] * 300
    low = list(close)
    for i in range(300):
        low[i] = 101.0                       # Tief über dem Durchschnitt = kein Kontakt
    low[250] = 99.0                          # früherer Kontakt
    low[298] = low[299] = 99.5               # aktuelle Kontakt-Phase (2 Wochen)
    frame = bars(close, low)
    m = compute(frame)
    assert m.touched is True
    assert m.last_contact == frame.index[250].date().isoformat()
    assert m.lookback_weeks == 101           # 300 Wochen - 199 ohne Durchschnitt


def test_compute_no_contact_in_history():
    m = compute(bars([100.0] * 260, [101.0] * 260))
    assert m.touched is False and m.last_contact is None


def test_chart_series_length_and_gaps():
    m = compute(bars([100.0] * 210), chart_weeks=156)
    assert len(m.chart_close) == len(m.chart_wma) == 156
    assert m.chart_wma[0] is None and m.chart_wma[-1] == 100.0


# --- Zonen ------------------------------------------------------------------

@pytest.mark.parametrize("dist,zone", [
    (-1.51, "below"), (-1.5, "touch"), (0.0, "touch"), (1.5, "touch"), (1.51, "near"),
    (5.0, "near"), (5.01, "watch"), (10.0, "watch"), (10.01, "far"), (80.0, "far"),
])
def test_classify_boundaries(dist, zone):
    assert classify(dist, False, Z) == zone


def test_classify_weekly_low_counts_as_touch_only_from_above():
    assert classify(4.0, True, Z) == "touch"
    assert classify(12.0, True, Z) == "touch"
    assert classify(-6.0, True, Z) == "below"      # darunter bleibt darunter


def test_classify_hysteresis_keeps_previous_zone_near_boundary():
    assert classify(4.8, False, Z, prev="watch") == "watch"    # 0,2 hinter der Grenze 5,0
    assert classify(4.4, False, Z, prev="watch") == "near"     # 0,6 dahinter -> Wechsel
    assert classify(5.3, False, Z, prev="near") == "near"
    assert classify(5.6, False, Z, prev="near") == "watch"
    assert classify(4.8, False, Z, prev="far") == "near"       # nicht benachbart -> kein Puffer
    assert classify(4.8, False, Z) == "near"


# --- Meldungen --------------------------------------------------------------

@pytest.mark.parametrize("prev,cur,was_below,event", [
    ("far", "near", False, "approach"), ("watch", "near", False, "approach"),
    ("near", "touch", False, "touch"), ("far", "touch", False, "touch"),
    ("touch", "below", False, "break"), ("near", "below", False, "break"),
    ("below", "touch", True, "retest"), ("below", "near", True, "reclaim"),
    ("touch", "near", True, "reclaim"), ("touch", "watch", True, "reclaim"),
    ("touch", "near", False, None),       # von oben gekommen, wieder nach oben: keine Meldung
    ("near", "watch", False, None), ("watch", "far", False, None), ("far", "watch", False, None),
    ("near", "near", False, None), (None, "touch", False, None),
])
def test_detect_event(prev, cur, was_below, event):
    assert detect_event(prev, cur, was_below) == event


def run(sequence, cooldown=14):
    """Spielt (Tag, Abstand) nacheinander durch und sammelt die Meldungen."""
    entry, events = None, []
    for day, dist in sequence:
        entry, event = step(entry, dist, False, Z, date(2026, 1, 1).replace(day=day), cooldown, ALL)
        events.append(event)
    return entry, events


def test_step_first_sighting_is_silent_then_reports_changes():
    entry, events = run([(1, 3.0), (2, 0.5), (3, -4.0)])
    assert events == [None, "touch", "break"]
    assert entry["zone"] == "below" and entry["below"] is True and entry["since"] == "2026-01-03"


def test_step_reclaim_after_retest():
    _, events = run([(1, -5.0), (2, 0.2), (3, 3.0), (4, 0.3)])
    assert events == [None, "retest", "reclaim", "touch"]


def test_step_cooldown_suppresses_repeat_but_not_other_events():
    _, events = run([(1, 8.0), (2, 4.0), (3, 8.0), (4, 4.0), (5, 0.5), (20, 8.0), (21, 4.0)])
    #                 neu      approach  -        (Sperre)  touch     -         approach (nach 19 Tagen)
    assert events == [None, "approach", None, None, "touch", None, "approach"]


def test_step_respects_disabled_events():
    entry, _ = step(None, 8.0, False, Z, date(2026, 1, 1), 14, ALL)
    entry, event = step(entry, 4.0, False, Z, date(2026, 1, 2), 14, ["touch", "break"])
    assert event is None and entry["zone"] == "near"
