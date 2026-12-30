"""Die Ampel: drei Fakten je Aktie, jeweils grün / gelb / rot oder ohne Angabe.

  v  Bewertung   erwartetes KGV im Vergleich zum Median der eigenen Branche
  q  Geschäft    Umsatz- und Gewinnentwicklung, Marge, Verschuldung
  u  Umfeld      Kursentwicklung über 6 Monate im Vergleich zur eigenen Branche

Die Ampel stellt Zahlen nebeneinander. Sie ist keine Kauf- oder Verkaufsempfehlung.
"""
from __future__ import annotations

from statistics import median

GOOD, MID, BAD = "g", "y", "r"


def de(value: float, digits: int = 1, sign: bool = False) -> str:
    rounded = round(value, digits) + 0.0          # -0.0 wird zu 0.0, damit nie "−0" erscheint
    text = f"{abs(rounded):.{digits}f}".replace(".", ",")
    if sign:
        return ("+" if rounded > 0 else "−" if rounded < 0 else "±") + text
    return ("−" if rounded < 0 else "") + text


def sector_medians(stocks: list[dict], key, minimum: int = 5) -> dict[str, float]:
    """Median je Branche; Branchen mit zu wenigen Werten bleiben ohne Vergleich."""
    groups: dict[str, list[float]] = {}
    for s in stocks:
        value = key(s)
        if value is not None:
            groups.setdefault(s["sec"], []).append(value)
    return {sec: median(vals) for sec, vals in groups.items() if len(vals) >= minimum}


def valuation(f: dict | None, sector_pe: float | None) -> list:
    pe = (f or {}).get("pe")
    if pe is None:
        return [None, "keine Gewinnschätzung verfügbar"]
    if pe <= 0:
        return [BAD, "Verlust erwartet"]
    if sector_pe is None:
        return [None, f"KGV {de(pe)}, kein Branchenvergleich"]
    ratio = pe / sector_pe
    code = GOOD if ratio < 0.85 else MID if ratio <= 1.15 else BAD
    word = {GOOD: "unter", MID: "nahe", BAD: "über"}[code]
    return [code, f"KGV {de(pe)}, {word} Branchenschnitt ({de(sector_pe)})"]


def business(f: dict | None) -> list:
    f = f or {}
    facts = [(f.get("rg"), "Umsatz"), (f.get("eg"), "Gewinn"), (f.get("mg"), "Marge")]
    known = [(v, name) for v, name in facts if v is not None]
    if len(known) < 2:
        return [None, "zu wenige Geschäftszahlen verfügbar"]
    negatives = sum(1 for v, _ in known if v < 0)
    level = min(negatives, 2)
    debt = f.get("debt")
    if debt is not None and debt > 4:
        level = min(level + 1, 2)
    parts = [f"{name} {de(v, 0, sign=name != 'Marge')} %" for v, name in known]
    if debt is not None:
        parts.append(f"Schulden {de(debt)}× EBITDA")
    return [(GOOD, MID, BAD)[level], ", ".join(parts)]


def context(stock: dict) -> list:
    own, rel = stock.get("r6"), stock.get("rs6")
    if own is None or rel is None:
        return [None, "kein Branchenvergleich verfügbar"]
    code = GOOD if rel >= -5 else MID if rel >= -15 else BAD
    word = {GOOD: "läuft wie die Branche oder besser", MID: "schwächer als die Branche",
            BAD: "deutlich schwächer als die Branche"}[code]
    return [code, f"6 Monate {de(own, 0, True)} %, Branche {de(own - rel, 0, True)} %: {word}"]


def apply(stocks: list[dict], fundamentals: dict[str, dict]) -> None:
    """Ergänzt jede Aktie um Vergleichswerte, Kennzahlen ('f') und Ampel ('amp')."""
    for horizon in ("r6", "r12"):
        by_sector = sector_medians(stocks, lambda s, h=horizon: s.get(h))
        values = [s[horizon] for s in stocks if s.get(horizon) is not None]
        market = median(values) if values else None
        for s in stocks:
            own = s.get(horizon)
            sec = by_sector.get(s["sec"])
            s["rs" + horizon[1:]] = None if own is None or sec is None else round(own - sec, 1)
            s["rm" + horizon[1:]] = None if own is None or market is None else round(own - market, 1)

    for s in stocks:
        s["f"] = fundamentals.get(s["s"])
    pe_median = sector_medians(stocks, lambda s: (s["f"] or {}).get("pe") if (s["f"] or {}).get("pe", 0) and s["f"]["pe"] > 0 else None)
    for s in stocks:
        s["amp"] = {"v": valuation(s["f"], pe_median.get(s["sec"])), "q": business(s["f"]), "u": context(s)}
