"""Telegram-Nachrichten bauen und verschicken."""
from __future__ import annotations

import html
import os
from datetime import date

import requests

API = "https://api.telegram.org/bot{token}/{method}"
WEEKDAYS = ("Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So.")

# Reihenfolge = Reihenfolge in der Nachricht
GROUPS = {
    "touch": ("🎯", "Am 200W angekommen"),
    "break": ("🔻", "Unter den 200W gefallen"),
    "approach": ("👀", "Nähert sich dem 200W"),
    "retest": ("↩️", "Testet den 200W von unten"),
    "reclaim": ("✅", "Zurück über dem 200W"),
}
ZONE_LABELS = (("touch", "am 200W"), ("near", "nah"), ("watch", "im Blick"), ("below", "darunter"))


def fmt_pct(value: float, digits: int = 1) -> str:
    """+0,8 % / −2,3 % (deutsche Schreibweise, echtes Minuszeichen)."""
    sign = "+" if value > 0 else ("−" if value < 0 else "±")
    return f"{sign}{abs(value):.{digits}f}".replace(".", ",") + " %"


def fmt_date(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day:%d.%m.%Y}"


def contact_note(last_contact: str | None, lookback_weeks: int) -> str:
    """'zuletzt dort 03/2023' bzw. 'erstmals seit über 6 Jahren'."""
    if last_contact:
        return f"zuletzt dort {last_contact[5:7]}/{last_contact[:4]}"
    years = lookback_weeks // 52
    return f"erstmals seit über {years} Jahren" if years >= 1 else ""


def _line(e: dict) -> str:
    text = f"• {html.escape(e['name'])} ({html.escape(e['symbol'])})  <b>{fmt_pct(e['dist'])}</b>"
    if e["event"] == "touch" and e.get("via_low"):
        text += " · Wochentief hat ihn berührt"
    if e["event"] in ("touch", "approach"):
        note = contact_note(e.get("last_contact"), e.get("lookback_weeks", 0))
        if note:
            text += f" · {note}"
    return text


def _situation(counts: dict, total: int) -> str:
    parts = [f"{counts.get(zone, 0)} {label}" for zone, label in ZONE_LABELS]
    return "Lage: " + " · ".join(parts) + f" (von {total})"


def _footer(counts: dict, total: int, dashboard_url: str | None) -> list[str]:
    lines = ["", _situation(counts, total)]
    if dashboard_url:
        lines.append(f'<a href="{html.escape(dashboard_url, quote=True)}">Dashboard öffnen</a>')
    return lines


def build_events_message(events: list[dict], counts: dict, total: int, today: date,
                         dashboard_url: str | None = None, max_per_group: int = 12) -> str:
    """Eine gebündelte Nachricht für alle Statuswechsel eines Laufs."""
    lines = [f"<b>200W-Radar</b> · {fmt_date(today)}"]
    for kind, (icon, title) in GROUPS.items():
        group = sorted((e for e in events if e["event"] == kind), key=lambda e: abs(e["dist"]))
        if not group:
            continue
        lines += ["", f"{icon} <b>{title}</b> ({len(group)})"]
        lines += [_line(e) for e in group[:max_per_group]]
        if len(group) > max_per_group:
            lines.append(f"… und {len(group) - max_per_group} weitere")
    return "\n".join(lines + _footer(counts, total, dashboard_url))


def build_overview_message(title: str, closest: list[dict], counts: dict, total: int, today: date,
                           dashboard_url: str | None = None) -> str:
    """Überblick ohne Statuswechsel: erster Lauf und Wochenüberblick."""
    lines = [f"<b>200W-Radar</b> · {title} · {fmt_date(today)}"]
    if closest:
        lines += ["", "Am nächsten am 200W:"]
        lines += [f"• {html.escape(s['name'])} ({html.escape(s['symbol'])})  <b>{fmt_pct(s['dist'])}</b>"
                  for s in closest]
    return "\n".join(lines + _footer(counts, total, dashboard_url))


def credentials() -> tuple[str, str] | None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return (token, chat_id) if token and chat_id else None


def send(text: str, log=print) -> bool:
    """Schickt die Nachricht. Ohne Zugangsdaten wird sie nur ausgegeben (Probelauf)."""
    creds = credentials()
    if creds is None:
        log("--- Telegram nicht eingerichtet, Nachricht nur als Ausgabe ---\n" + text + "\n---")
        return False
    token, chat_id = creds
    response = _call("post", token, "sendMessage", json={
        "chat_id": chat_id, "text": text[:4096], "parse_mode": "HTML",
        "disable_web_page_preview": True,
    })
    if response.status_code != 200:
        raise RuntimeError(f"Telegram-Fehler {response.status_code}: {response.text[:300]}")
    return True


def _call(method: str, token: str, api_method: str, **kwargs) -> requests.Response:
    """HTTP-Aufruf, dessen Fehlermeldungen den Token nicht enthalten (er steht in der URL)."""
    try:
        return requests.request(method, API.format(token=token, method=api_method), timeout=30, **kwargs)
    except requests.RequestException as exc:
        raise RuntimeError(f"Telegram nicht erreichbar ({type(exc).__name__})") from None


def find_chat_id() -> list[tuple[str, str]]:
    """Listet Chats, die dem Bot zuletzt geschrieben haben: [(chat_id, Name)]."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN ist nicht gesetzt")
    response = _call("get", token, "getUpdates")
    if response.status_code != 200:
        raise RuntimeError(f"Telegram-Fehler {response.status_code}: {response.text[:300]}")
    chats: dict[str, str] = {}
    for update in response.json().get("result", []):
        chat = (update.get("message") or update.get("channel_post") or {}).get("chat")
        if chat:
            name = chat.get("title") or " ".join(
                filter(None, [chat.get("first_name"), chat.get("last_name")])) or chat.get("username", "")
            chats[str(chat["id"])] = name
    return list(chats.items())
