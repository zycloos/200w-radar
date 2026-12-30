"""Aktien-Universum: die größten Titel je Branche aus einem weltweiten ETF.

Quelle ist die öffentliche Bestandsliste (CSV) des ETFs. Die Liste nennt Börse
und lokales Kürzel; daraus wird der Yahoo-Finance-Ticker gebildet.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

import requests

from .config import ROOT, Universe

CACHE = ROOT / "data" / "universe.json"
SEED = Path(__file__).with_name("seed_universe.csv")

SECTORS = {
    "Information Technology": "IT",
    "Communication": "Kommunikation",
    "Consumer Discretionary": "Zykl. Konsum",
    "Consumer Staples": "Basiskonsum",
    "Health Care": "Gesundheit",
    "Financials": "Finanzen",
    "Industrials": "Industrie",
    "Energy": "Energie",
    "Materials": "Grundstoffe",
    "Utilities": "Versorger",
    "Real Estate": "Immobilien",
}

# Börsenname (Kleinbuchstaben, Teilstring) -> Yahoo-Suffix. Reihenfolge zählt:
# "Nyse Euronext - Euronext Paris" und "Nasdaq Omx Nordic" enthalten "nyse"/"nasdaq"
# und müssen deshalb vor den US-Börsen stehen.
EXCHANGE_RULES: list[tuple[str, str]] = [
    ("euronext paris", ".PA"), ("euronext amsterdam", ".AS"), ("euronext brussels", ".BR"),
    ("euronext lisbon", ".LS"), ("euronext dublin", ".IR"), ("irish", ".IR"),
    ("copenhagen", ".CO"), ("helsinki", ".HE"), ("stockholm", ".ST"), ("oslo", ".OL"),
    ("omx nordic", "NORDIC"),
    ("xetra", ".DE"), ("deutsche boerse", ".DE"), ("london", ".L"), ("six swiss", ".SW"),
    ("borsa italiana", ".MI"), ("madrid", ".MC"), ("mercado continuo", ".MC"),
    ("wiener", ".VI"), ("vienna", ".VI"), ("warsaw", ".WA"), ("athens", ".AT"),
    ("istanbul", ".IS"), ("budapest", ".BD"), ("prague", ".PR"), ("tel aviv", ".TA"),
    ("tokyo", ".T"), ("hong kong", ".HK"), ("kosdaq", ".KQ"), ("korea", ".KS"),
    ("taipei exchange", ".TWO"), ("gretai", ".TWO"), ("taiwan", ".TW"),
    ("shanghai", ".SS"), ("shenzhen", ".SZ"),
    ("national stock exchange of india", ".NS"), ("bombay", ".BO"),
    ("asx", ".AX"), ("australian", ".AX"), ("new zealand", ".NZ"), ("singapore", ".SI"),
    ("indonesia", ".JK"), ("thailand", ".BK"), ("malaysia", ".KL"), ("philippine", ".PS"),
    ("toronto", ".TO"), ("mexicana", ".MX"), ("xbsp", ".SA"), ("bovespa", ".SA"),
    ("sao paulo", ".SA"), ("santiago", ".SN"), ("colombia", ".CL"),
    ("johannesburg", ".JO"), ("saudi", ".SR"), ("qatar", ".QA"), ("kuwait", ".KW"),
    ("abu dhabi", ".AD"), ("dubai", ".AE"), ("egypt", ".CA"),
    ("nasdaq", ""), ("nyse", ""), ("new york", ""), ("cboe", ""),
]
NORDIC = {"SEK": ".ST", "DKK": ".CO", "NOK": ".OL", "EUR": ".HE",
          "Sweden": ".ST", "Denmark": ".CO", "Norway": ".OL", "Finland": ".HE"}
US_ALIASES = {"BRKB": "BRK-B", "BFB": "BF-B", "BFA": "BF-A"}
# Yahoo notiert diese Börsen in Hundertstel-Einheiten (Pence, Agorot, Cent).
MINOR_UNITS = {".L": "GBp", ".TA": "ILA", ".JO": "ZAc"}

CORPORATE = {"INC", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "AG",
             "SA", "SE", "NV", "AB", "ASA", "AS", "OYJ", "SPA", "KGAA", "TBK", "BHD", "PT", "REIT", "COM", "N", "PAR", "PS", "HOLDINGS", "HOLDING"}
SHARE_CLASS = re.compile(
    r"\b(CLASS|CL|SERIES)\s+[A-Z0-9]\b.*$"
    r"|\b(NON[- ]VOTING|PREF|PREFERRED|PRF|ADR|ADS|GDR|NVDR|SPONSORED)\b.*$"
)


@dataclass
class Stock:
    symbol: str      # Yahoo-Ticker
    name: str
    sector: str      # englischer GICS-Name wie in der ETF-Liste
    country: str
    currency: str
    weight: float    # Gewicht im ETF in %


def to_yahoo(ticker: str, exchange: str, location: str = "", currency: str = "") -> str | None:
    """Bildet aus lokalem Kürzel und Börsenname den Yahoo-Ticker. None = unbekannte Börse."""
    ticker = ticker.strip().upper()
    if not ticker or ticker == "-":
        return None
    ex = exchange.strip().lower()
    suffix = next((s for key, s in EXCHANGE_RULES if key in ex), None)
    if suffix == "NORDIC":
        suffix = NORDIC.get(currency) or NORDIC.get(location)
    if suffix is None:
        return None
    if suffix == "":
        return US_ALIASES.get(ticker) or re.sub(r"[ ./]", "-", ticker)
    if suffix == ".HK" and ticker.isdigit():
        return ticker.zfill(4) + suffix
    ticker = ticker.rstrip(".*")                 # "BP." (London), "WALMEX*" (Mexiko)
    ticker = re.sub(r"[ .]", "-", ticker)        # "NOVO B" -> "NOVO-B", "TECK.B" -> "TECK-B"
    return ticker + suffix


def display_currency(symbol: str, currency: str) -> str:
    return next((unit for suffix, unit in MINOR_UNITS.items() if symbol.endswith(suffix)), currency)


def issuer_key(name: str) -> str:
    """Schlüssel, unter dem mehrere Aktiengattungen eines Unternehmens zusammenfallen."""
    words = re.sub(r"[^A-Z0-9& ]", " ", SHARE_CLASS.sub("", name.upper())).split()
    while words and (words[-1] in CORPORATE or words[-1] == "&"):
        words.pop()
    return " ".join(words)


ACRONYMS = {
    "IBM", "UBS", "ING", "AIA", "BMW", "RWE", "SAP", "ABB", "BNP", "AXA", "BP", "GE", "GSK", "HCA",
    "KLA", "AMD", "TJX", "CME", "ICE", "NEC", "SK", "LG", "KB", "DBS", "ICICI", "HDFC", "NTT",
    "KDDI", "CVS", "UPS", "EOG", "ADP", "PNC", "US", "UK", "II", "III", "PDD", "JD", "BYD", "CSL",
    "ANZ", "RTX", "GM", "HP", "EQT", "NXP", "ASM", "BAE", "ENI", "EDP", "UCB", "DSV", "KBC", "OMV",
    "ASML", "RELX", "CRH", "AON", "MSCI", "KKR", "DTE", "AES", "NRG", "AIG", "BNY", "SSE", "TDK", "3M",
}
SPELLING = {
    "JPMORGAN": "JPMorgan", "MCDONALDS": "McDonald's", "PAYPAL": "PayPal", "NESTLE": "Nestlé",
    "ABBVIE": "AbbVie", "UNITEDHEALTH": "UnitedHealth", "TOTALENERGIES": "TotalEnergies",
    "BLACKROCK": "BlackRock", "SERVICENOW": "ServiceNow", "ASTRAZENECA": "AstraZeneca",
    "MERCADOLIBRE": "MercadoLibre", "CONOCOPHILLIPS": "ConocoPhillips", "L'OREAL": "L'Oréal",
    "LOREAL": "L'Oréal", "LAIR": "L'Air", "EXXONMOBIL": "ExxonMobil", "PEPSICO": "PepsiCo",
    "APPLOVIN": "AppLovin", "NEXTERA": "NextEra", "MCDONALD'S": "McDonald's", "GLAXOSMITHKLINE": "GlaxoSmithKline", "WALMART": "Walmart",
}


def display_name(name: str, ticker: str = "") -> str:
    """'BERKSHIRE HATHAWAY INC CLASS B' -> 'Berkshire Hathaway'."""
    cleaned = re.sub(r"\bSOCIETE ANONYME\b.*$", "", SHARE_CLASS.sub("", name.upper()))
    words = re.sub(r"[^A-Z0-9&' -]", " ", cleaned).split()
    while len(words) > 1 and (words[-1] in CORPORATE or words[-1] == "&"):
        words.pop()

    def cap(word: str) -> str:
        if word in SPELLING:
            return SPELLING[word]
        bare = re.sub(r"[^A-Z]", "", word)
        no_vowel = bool(bare) and not re.search(r"[AEIOUY]", bare)
        if word in ACRONYMS or "&" in word or no_vowel:
            return word                                   # ASML, AT&T, LVMH, HSBC
        return "-".join(part.capitalize() for part in word.split("-"))

    return " ".join(cap(w) for w in words) or name.title()


def _iso_date(text: str) -> str:
    """'Dec 29, 2026' -> '2026-12-29'; unbekannte Schreibweisen bleiben unverändert."""
    try:
        return datetime.strptime(text, "%b %d, %Y").date().isoformat()
    except ValueError:
        return text


def parse_holdings(text: str, min_rows: int = 50) -> tuple[list[dict], str]:
    """Liest die Bestandsliste (iShares-CSV). Gibt Aktienzeilen und das Stichtagsdatum zurück."""
    lines = text.lstrip("\ufeff").splitlines()
    as_of = ""
    start = None
    for i, line in enumerate(lines):
        cells = next(csv.reader([line]), [])
        if cells and cells[0].strip().lower().startswith("fund holdings as of") and len(cells) > 1:
            as_of = _iso_date(cells[1].strip())
        if cells and cells[0].strip() == "Ticker" and "Weight (%)" in [c.strip() for c in cells]:
            start = i
            break
    if start is None:
        raise ValueError("Bestandsliste: Kopfzeile mit 'Ticker' und 'Weight (%)' nicht gefunden")

    rows = []
    for row in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        if not row.get("Name") or row.get("Asset Class") != "Equity":
            continue
        if row.get("Sector") not in SECTORS:
            continue
        try:
            weight = float(row["Weight (%)"].replace(",", ""))
        except ValueError:
            continue
        rows.append({
            "ticker": row["Ticker"], "name": row["Name"], "sector": row["Sector"],
            "weight": weight, "location": row.get("Location", ""),
            "exchange": row.get("Exchange", ""),
            "currency": row.get("Market Currency") or row.get("Currency", ""),
        })
    if len(rows) < min_rows:
        raise ValueError(f"Bestandsliste: nur {len(rows)} Aktienzeilen erkannt – Format geändert?")
    return rows, as_of


def select(rows: list[dict], top_per_sector: int, top_overall: int) -> tuple[list[Stock], list[dict]]:
    """Wählt die größten Titel je Branche plus die größten insgesamt.

    Mehrere Gattungen eines Unternehmens (Alphabet A/C, Stämme/Vorzüge) zählen als
    ein Titel: Gewichte werden addiert, überwacht wird die größere Gattung.
    """
    issuers: dict[str, dict] = {}
    for row in rows:
        key = issuer_key(row["name"]) or row["name"]
        item = issuers.get(key)
        if item is None:
            issuers[key] = {**row, "total": row["weight"]}
        else:
            item["total"] += row["weight"]
            if row["weight"] > item["weight"]:
                item.update(row)

    ranked = sorted(issuers.values(), key=lambda r: r["total"], reverse=True)
    chosen = {id(r) for r in ranked[:top_overall]}
    per_sector: dict[str, int] = {}
    for r in ranked:
        per_sector[r["sector"]] = per_sector.get(r["sector"], 0) + 1
        if per_sector[r["sector"]] <= top_per_sector:
            chosen.add(id(r))

    stocks, unmapped, seen = [], [], set()
    for r in ranked:
        if id(r) not in chosen:
            continue
        symbol = to_yahoo(r["ticker"], r["exchange"], r["location"], r["currency"])
        name = display_name(r["name"], r["ticker"])
        if symbol is None:
            unmapped.append({"s": r["ticker"], "n": name, "why": f"Börse nicht zugeordnet: {r['exchange']}"})
        elif symbol not in seen:
            seen.add(symbol)
            stocks.append(Stock(symbol, name, r["sector"], r["location"],
                                display_currency(symbol, r["currency"]), round(r["total"], 4)))
    return stocks, unmapped


def load_seed() -> list[Stock]:
    with SEED.open(encoding="utf-8") as fh:
        return [Stock(r["symbol"], r["name"], r["sector"], r["country"], r["currency"], 0.0)
                for r in csv.DictReader(fh)]


def download(url: str) -> str:
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                             "Chrome/131.0 Safari/537.36",
               "Accept": "text/csv,*/*"}
    response = requests.get(url, headers=headers, timeout=60)
    response.raise_for_status()
    return response.content.decode("utf-8-sig", errors="replace")


def get_universe(cfg: Universe, today: date, log=print) -> dict:
    """Liefert das Universum: frisch geladen, sonst aus dem Cache, zur Not die Notfall-Liste."""
    fingerprint = f"v2|{cfg.holdings_url}|{cfg.top_per_sector}|{cfg.top_overall}"
    cached = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else None
    fresh = (
        cached is not None
        and cached.get("fingerprint") == fingerprint
        and (today - date.fromisoformat(cached["fetched"])).days < cfg.refresh_days
    )
    result = cached if fresh else None
    if result is None:
        try:
            rows, as_of = parse_holdings(download(cfg.holdings_url))
            stocks, unmapped = select(rows, cfg.top_per_sector, cfg.top_overall)
            result = {
                "source": cfg.name, "as_of": as_of, "fetched": today.isoformat(),
                "fingerprint": fingerprint, "fallback": False,
                "stocks": [asdict(s) for s in stocks], "unmapped": unmapped,
            }
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            log(f"Universum neu geladen: {len(stocks)} Titel aus {cfg.name} (Stand {as_of})")
        except Exception as exc:  # Netzwerk, geändertes Format – der Lauf soll trotzdem weitergehen
            log(f"WARNUNG: Bestandsliste nicht ladbar ({exc})")
            if cached is not None:
                result = cached
                log(f"Nutze gespeicherte Liste vom {cached['fetched']}")
            else:
                result = {
                    "source": "Notfall-Liste (ETF-Bestände nicht ladbar)", "as_of": "",
                    "fetched": today.isoformat(), "fingerprint": "", "fallback": True,
                    "stocks": [asdict(s) for s in load_seed()], "unmapped": [],
                }
                log(f"Nutze eingebaute Notfall-Liste mit {len(result['stocks'])} Titeln")

    stocks = [s for s in result["stocks"] if s["symbol"] not in set(cfg.exclude)]
    known = {s["symbol"] for s in stocks}
    for symbol in cfg.extra:
        if symbol not in known:
            stocks.append(asdict(Stock(symbol, symbol, "Zusatz", "", "", 0.0)))
    return {**result, "stocks": stocks}
