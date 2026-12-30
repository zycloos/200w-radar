# 200W-Radar

Überwacht die größten Aktien der Welt auf ihren 200-Wochen-Durchschnitt (200W) und meldet sich per Telegram, sobald eine Aktie sich ihm nähert, ihn erreicht, darunter fällt oder ihn zurückerobert. Dazu gibt es ein Dashboard, das du auf dem iPhone wie eine App auf den Home-Bildschirm legst.

Es braucht keinen eigenen Server, keinen App Store und kein Apple-Developer-Konto: Der tägliche Lauf passiert in GitHub Actions, das Dashboard liegt auf GitHub Pages.

## Was es macht

- **Aktien-Universum:** die Bestandsliste des iShares MSCI ACWI ETF (weltweit, Industrie- und Schwellenländer). Daraus die größten 25 Titel je Branche plus die größten 100 insgesamt, zusammen rund 300 Aktien. Mehrere Gattungen eines Unternehmens (Alphabet A/C, Stämme/Vorzüge) zählen als ein Titel. Die Liste wird wöchentlich neu geladen.
- **Kurse:** Wochenkurse von Yahoo Finance über `yfinance`, in der Handelswährung der Heimatbörse.
- **200W:** einfacher Durchschnitt der letzten 200 Wochenschlusskurse; die laufende Woche zählt mit ihrem aktuellen Kurs. Verwendet wird der um Splits bereinigte Schlusskurs, nicht der um Dividenden bereinigte – so wie Chart-Programme ihn standardmäßig zeigen.
- **Zonen** nach Abstand des Kurses zum 200W:

  | Zone | Bedeutung (Standard) |
  |---|---|
  | am 200W | höchstens 1,5 % entfernt, oder das Wochentief hat ihn berührt |
  | nah | bis 5 % darüber |
  | im Blick | bis 10 % darüber (nur im Dashboard) |
  | darunter | mehr als 1,5 % darunter |

- **Push:** eine gebündelte Telegram-Nachricht je Lauf, und nur bei einem Wechsel: „nähert sich“, „am 200W angekommen“, „unter den 200W gefallen“, „testet den 200W von unten“, „zurück über dem 200W“. Dieselbe Meldung für dieselbe Aktie kommt frühestens nach 14 Tagen wieder. Freitags nach US-Börsenschluss kommt ein kurzer Wochenüberblick, sofern dieser Lauf keinen Wechsel meldet – so merkst du, dass das Radar noch läuft. Schlägt ein Lauf fehl, kommt eine Warnung.

## Die Ampel

Zu jeder Aktie zeigt das Dashboard drei Zeichen (Kreis = grün, Dreieck = gelb, Quadrat = rot, leerer Ring = keine Angabe):

| Zeichen | Frage | Grundlage |
|---|---|---|
| Bewertung | Ist der Preis im Verhältnis zum Gewinn günstig? | erwartetes KGV gegen den Median der eigenen Branche: unter 85 % grün, über 115 % rot |
| Geschäft | Ist das Geschäft intakt? | Umsatz und Gewinn gegen Vorjahresquartal, Nettomarge; Schulden über 4× EBITDA stufen herab |
| Umfeld | Fällt die Aktie allein oder mit ihrer Branche? | Kurs über 6 Monate gegen den Median der Branche: mehr als 5 Punkte schwächer gelb, mehr als 15 rot |

Drei Branchen haben eigene Regeln, weil KGV und Schulden zu EBITDA dort in die Irre führen:

- **Immobilien:** Bewertung über Kurs zu Buchwert gegen den Branchenschnitt; Geschäft über Schulden im Verhältnis zum Eigenkapital (unter 80 % grün, über 150 % rot). Umsatz- und Gewinnsprünge zählen nicht, weil sie oft aus Neubewertungen stammen.
- **Finanzen:** Bewertung über Kurs zu Buchwert; Geschäft über die Eigenkapitalrendite (ab 12 % grün, unter 8 % rot).
- **Versorger:** Schuldengrenze 6× statt 4× EBITDA; eine Ausschüttung über 100 % des Gewinns stuft herab.

In der Detailansicht stehen dazu die Zahlen: Abstand zum 52-Wochen- und 10-Jahres-Hoch, 6 und 12 Monate gegen Branche und Gesamtliste, KGV, Free-Cashflow-Rendite, Dividendenrendite, Wachstum, Marge, Verschuldung.

Kurse und Vergleiche werden bei jedem Lauf neu berechnet. Bewertungs- und Geschäftszahlen lädt der erste Lauf des Tages von Yahoo und speichert sie in `data/fundamentals.json`; schlägt der Abruf fehl, bleiben die alten Werte stehen. Abschalten: `fundamentals = false` in `config.toml`. Die Regeln der Ampel stehen in `radar/rating.py`.

Die Ampel stellt Zahlen nebeneinander. Sie ist keine Kauf- oder Verkaufsempfehlung.

## Einrichten

### 1. Telegram-Bot anlegen

1. In Telegram **@BotFather** öffnen, `/newbot` schicken, Namen und Benutzernamen vergeben. Du bekommst einen **Token** (`123456:ABC…`).
2. Deinem neuen Bot einmal schreiben (z. B. `/start`), sonst darf er dir nichts schicken.
3. Deine **Chat-ID** herausfinden: im Browser `https://api.telegram.org/bot<TOKEN>/getUpdates` öffnen und die Zahl hinter `"chat":{"id":` ablesen. Am Rechner geht auch `TELEGRAM_BOT_TOKEN=<TOKEN> python -m radar.run --chat-id`.

Den Token wie ein Passwort behandeln: nicht ins Repository schreiben, nur als Secret hinterlegen (Schritt 3).

### 2. Repository anlegen

Neues Repository auf GitHub erstellen und den Inhalt dieses Ordners hochladen. **Öffentlich** ist der einfache Weg: GitHub Pages gibt es im kostenlosen Plan nur für öffentliche Repositories. Im Repository liegen keine Geheimnisse; das Dashboard zeigt nur Kursdaten und bittet Suchmaschinen, es nicht aufzunehmen.

### 3. Secrets hinterlegen

Im Repository unter **Settings → Secrets and variables → Actions → New repository secret**:

| Name | Wert |
|---|---|
| `TELEGRAM_BOT_TOKEN` | der Token vom BotFather |
| `TELEGRAM_CHAT_ID` | deine Chat-ID |

### 4. GitHub Pages einschalten

**Settings → Pages → Build and deployment:** Source „Deploy from a branch“, Branch `main`, Ordner `/docs`. Nach ein bis zwei Minuten ist das Dashboard unter `https://<dein-name>.github.io/<repo-name>/` erreichbar. Bis zum ersten Lauf zeigt es erfundene Beispieldaten (steht auch so auf der Seite).

### 5. Ersten Lauf starten

Im Tab **Actions** den Workflow „200W-Radar“ wählen und **Run workflow** drücken. Der Lauf dauert ein paar Minuten. Danach bekommst du eine Start-Nachricht mit den Aktien, die dem 200W gerade am nächsten sind; Wechsel-Meldungen gibt es ab dem zweiten Lauf. Ab dann läuft es montags bis freitags von selbst: stündlich während der Handelszeiten und einmal um 21:40 UTC nach US-Börsenschluss (die Zeiten stehen in `.github/workflows/radar.yml`).

### 6. Aufs iPhone legen

Dashboard-Adresse in **Safari** öffnen → Teilen → **Zum Home-Bildschirm**. Die Telegram-Nachricht enthält einen Link dorthin.

## Anpassen

Alles steht in `config.toml` und ist dort kommentiert. Die wichtigsten Schrauben:

- `top_per_sector`, `top_overall` – wie viele Aktien überwacht werden
- `holdings_url` – ein anderer iShares-ETF als Quelle (z. B. MSCI World)
- `extra`, `exclude` – einzelne Yahoo-Ticker ergänzen oder ausschließen
- `[zones]` – die Schwellen für „am 200W“, „nah“, „im Blick“
- `[alerts] events` – welche Wechsel eine Nachricht auslösen; `cooldown_days`; `weekly_summary`

## Am Rechner ausprobieren

```bash
pip install -r requirements.txt pytest
python -m pytest                  # Rechenweg, Bestandsliste, Nachricht, kompletter Lauf (ohne Internet)
python -m radar.run --demo        # Probelauf mit erfundenen Daten, schreibt docs/data.json
python -m http.server -d docs     # Dashboard unter http://localhost:8000 ansehen
python -m radar.run --no-push     # echter Lauf ohne Telegram
python -m radar.run --test-push   # Testnachricht (braucht die beiden Telegram-Variablen)
```

## Aufbau

```
config.toml                  Einstellungen
radar/universe.py            ETF-Bestandsliste laden, größte Titel je Branche wählen, Yahoo-Ticker bilden
radar/prices.py              Wochenkurse laden (gedrosselt, mit Wiederholungen)
radar/signals.py             200W, Abstand, Zonen, Statuswechsel
radar/notify.py              Telegram-Nachricht
radar/run.py                 der tägliche Lauf
radar/seed_universe.csv      Notfall-Liste, falls die ETF-Bestände beim ersten Lauf nicht ladbar sind
docs/                        Dashboard (index.html) und die Daten dafür (data.json)
data/                        gespeicherter Zustand zwischen den Läufen (entsteht beim ersten Lauf)
.github/workflows/radar.yml  Zeitplan
tests/                       Tests
```

## Was geprüft ist – und was erst dein erster Lauf zeigt

Geprüft: die Rechenlogik und der komplette Ablauf mit nachgestelltem Netz (79 Tests), der Aufbau der iShares-Datei (Spalten, Kopfzeilen und Börsennamen am 30.12.2026 gegen die echte Datei abgeglichen) und das Dashboard in iPhone-Breite, hell und dunkel.

Nicht geprüft, weil die Entwicklungsumgebung diese Dienste nicht erreichen durfte: der echte Abruf bei Yahoo Finance, der Download der iShares-Datei aus GitHub Actions heraus und der Telegram-Versand. Schau dir deshalb das Log des ersten Laufs an. Dort steht, wie viele Titel geladen wurden, wie viele Kurse ankamen und wie oft Yahoo gedrosselt hat.

Womit du rechnen solltest:

- **Yahoo Finance ist keine offizielle Schnittstelle.** Yahoo drosselt Abrufe ohne festes, veröffentlichtes Limit, besonders von Cloud-Adressen wie denen von GitHub. Das Radar ruft deshalb langsam ab, wartet nach einem Limit-Fehler und versucht es erneut. Fehlt eine Aktie trotzdem, zeigt das Dashboard ihren letzten Stand und markiert ihn als veraltet. Kommen weniger als 60 % der Kurse an, wird der Lauf verworfen und du bekommst eine Warnung. Wird das zum Dauerzustand, hilft: `workers` senken und `pause` erhöhen – oder den Lauf per Cron auf einem eigenen Rechner starten (`python -m radar.run`).
- **Einzelne Ticker können nicht passen.** Die Yahoo-Ticker werden aus Börse und lokalem Kürzel der ETF-Liste gebildet. Für die großen Börsen ist das getestet; Titel, bei denen es nicht klappt, stehen unten im Dashboard unter „Titel ohne Auswertung“.
- **Aktien mit weniger als 200 Wochen Kurshistorie** haben noch keinen 200W und werden ausgelassen.
- **GitHub schaltet Zeitpläne ab**, wenn ein öffentliches Repository 60 Tage lang ohne Aktivität bleibt. Die täglichen Daten-Commits zählen als Aktivität; sollte der Zeitplan trotzdem einmal pausieren, zeigt das Dashboard einen Hinweis, sobald die Daten älter als vier Tage sind.

Das Radar zeigt Abstände zu einem Durchschnitt. Es ist keine Anlageberatung.
