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


BOOK_SECTORS = {"Real Estate", "Financials"}     # hier zählt der Buchwert mehr als der Gewinn
WORDS_VALUE = {GOOD: "günstig", MID: "fair", BAD: "teuer"}


def _against_sector(value: float, sector_value: float | None, label: str) -> list:
    if sector_value is None:
        return [None, f"{label} {de(value)}, kein Branchenvergleich", None]
    ratio = value / sector_value
    code = GOOD if ratio < 0.85 else MID if ratio <= 1.15 else BAD
    word = {GOOD: "unter", MID: "nahe", BAD: "über"}[code]
    return [code, f"{label} {de(value)}, {word} Branchenschnitt ({de(sector_value)})", WORDS_VALUE[code]]


def valuation(f: dict | None, sector_pe: float | None, sector: str = "", sector_pb: float | None = None) -> list:
    """Bewertung: KGV gegen die Branche – bei Immobilien und Finanzwerten Kurs zu Buchwert."""
    f = f or {}
    if sector in BOOK_SECTORS:
        if f.get("pb") is None:
            return [None, "kein Buchwert verfügbar", None]
        return _against_sector(f["pb"], sector_pb, "Kurs zu Buchwert")
    pe = f.get("pe")
    if pe is None:
        return [None, "keine Gewinnschätzung verfügbar", None]
    if pe <= 0:
        return [BAD, "Verlust erwartet", "Verlust"]
    return _against_sector(pe, sector_pe, "KGV")


def business(f: dict | None, sector: str = "") -> list:
    """Geschäft: je Branche das, woran man ihren Zustand erkennt."""
    f = f or {}
    if sector == "Real Estate":
        # Neubewertungen blähen Umsatz und Gewinn auf – entscheidend ist die Verschuldung.
        if f.get("de") is None:
            return [None, "keine Angabe zur Verschuldung", None]
        code = GOOD if f["de"] < 80 else MID if f["de"] <= 150 else BAD
        return [code, f"Schulden {de(f['de'], 0)} % des Eigenkapitals",
                {GOOD: "solide", MID: "mittel", BAD: "verschuldet"}[code]]
    if sector == "Financials":
        # Schulden sind hier das Geschäft – entscheidend ist der Ertrag aufs Eigenkapital.
        if f.get("roe") is None:
            return [None, "keine Eigenkapitalrendite verfügbar", None]
        code = GOOD if f["roe"] >= 12 else MID if f["roe"] >= 8 else BAD
        return [code, f"Eigenkapitalrendite {de(f['roe'], 0)} %",
                {GOOD: "rentabel", MID: "mäßig", BAD: "schwach"}[code]]

    facts = [(f.get("rg"), "Umsatz"), (f.get("eg"), "Gewinn"), (f.get("mg"), "Marge")]
    known = [(v, name) for v, name in facts if v is not None]
    if len(known) < 2:
        return [None, "zu wenige Geschäftszahlen verfügbar", None]
    level = min(sum(1 for v, _ in known if v < 0), 2)
    parts = [f"{name} {de(v, 0, sign=name != 'Marge')} %" for v, name in known]
    debt, limit = f.get("debt"), 6 if sector == "Utilities" else 4     # Versorger tragen üblicherweise mehr
    if debt is not None:
        parts.append(f"Schulden {de(debt)}× EBITDA")
        if debt > limit:
            level = min(level + 1, 2)
    if sector == "Utilities" and f.get("payout") is not None:
        parts.append(f"Ausschüttung {de(f['payout'], 0)} % des Gewinns")
        if f["payout"] > 100:                                          # Dividende nicht verdient
            level = min(level + 1, 2)
    code = (GOOD, MID, BAD)[level]
    return [code, ", ".join(parts), {GOOD: "wächst", MID: "gemischt", BAD: "schwach"}[code]]


def context(stock: dict) -> list:
    own, rel = stock.get("r6"), stock.get("rs6")
    if own is None or rel is None:
        return [None, "kein Branchenvergleich verfügbar", None]
    code = GOOD if rel >= -5 else MID if rel >= -15 else BAD
    word = {GOOD: "läuft wie die Branche oder besser", MID: "schwächer als die Branche",
            BAD: "deutlich schwächer als die Branche"}[code]
    return [code, f"6 Monate {de(own, 0, True)} %, Branche {de(own - rel, 0, True)} %: {word}",
            {GOOD: "hält mit", MID: "schwächer", BAD: "fällt allein"}[code]]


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
    positive = lambda key: (lambda s: (s["f"] or {}).get(key) if ((s["f"] or {}).get(key) or 0) > 0 else None)  # noqa: E731
    pe_median, pb_median = sector_medians(stocks, positive("pe")), sector_medians(stocks, positive("pb"))
    for s in stocks:
        sec = s["sec"]
        s["amp"] = {"v": valuation(s["f"], pe_median.get(sec), sec, pb_median.get(sec)),
                    "q": business(s["f"], sec), "u": context(s)}
