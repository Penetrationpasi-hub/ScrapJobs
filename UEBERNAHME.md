# Änderungen für die Live-Suche (N-chster-Schritt2 / scrapling-server)

Diese Datei fasst zusammen, was in diesem Repo gegenüber dem ursprünglichen Stand des App-Repos geändert wurde.
Der fertige Diff liegt in `uebernahme-live-suche.patch` (Pfade `scrapling-server/…`, passt auf das App-Repo):

```bash
cd N-chster-Schritt2
git apply --check /pfad/zu/uebernahme-live-suche.patch   # trockener Lauf
git apply /pfad/zu/uebernahme-live-suche.patch
```

Falls `employers.json` im App-Repo inzwischen anders aussieht, schlägt der Teil fehl. Dann die Einträge unten von Hand übernehmen.
`batch.py`, `.github/` und `render.yaml` gehören nur zum Sammler und werden nicht übernommen.

## Neue Leser (Adapter), neue Dateien
| Datei | Quelle | Was sie tut |
|---|---|---|
| `dvinci_adapter.py` | WIRmachenDRUCK | liest die DvinciData-Stellenliste (JSON im HTML) |
| `rems_adapter.py` | REMS | liest die Orchard-Listenseite |
| `datafeed_adapter.py` | Löffelhardt (Softgarden) | liest den offiziellen Stellen-Feed `/jobs.feed.json` (schema.org DataFeed), ein Abruf |
| `sitemap_adapter.py` | Peter Hahn, Diakonie Stetten, Syntegon, STIHL, Klinikum Stuttgart | liest die Sitemap der Quelle und prüft jede Anzeige auf der Einzelseite. Eine `<urlset>` wird direkt gelesen; ein `<sitemapindex>` eine Ebene tief (nur Untersitemaps desselben Hosts, höchstens 6, `MAX_PARTS`). Kein DOCTYPE/ENTITY. |
| `personio_adapter.py` | RIVA / Mpire | liest den öffentlichen Personio-XML-Feed (`/xml`); lehnt DOCTYPE/ENTITY ab, IDs müssen numerisch sein |

Dazu: `employer_adapters.adapter_jobs` ruft `dvinci`, `rems_list`, `personio` auf. `sources.py` kennt die Adapter-Namen und bindet sie fest:
`rems_list` nur an Schlüssel `rems`, `personio` nur an einen Host `*.jobs.personio.de` mit `api = https://{host}/xml`.

## Geänderte Leser
- **Workday** (`employer_adapters.workday`): übernimmt `?locations=<32 Hex>` aus der Such-Adresse als `appliedFacets`, blättert bis zur Anzeigengrenze (`req.max_details`, sonst 10 wie bisher). TESAT und Airbus laufen darüber.
- **Mikrodaten** (`extraction.py`: `has_microdata`, `microdata`, `stamp`): SuccessFactors-Seiten (MAHLE, Festo, Kärcher, Klingele) haben kein JSON-LD, sondern `itemprop`-Mikrodaten. Genau eine JobPosting-Struktur, Titel notfalls aus `og:title`, abgelaufene `validThrough` werden verworfen.

## Transport (`safe_http.py`)
- `FetchError(code, http_status=None, detail=None)`: Diagnose-Texte (Content-Type, Netzfehler, DNS).
- Option `accept_xml` (nur `application/xml`, `text/xml`; keine Weiterleitungen).
- gzip wird begrenzt entpackt, auch wenn `identity` verlangt war (Stadt Waiblingen).
- `robots.txt` darf `text/txt` sein (Peter Hahn).

## Crawler (`crawler.py`)
Rückwärtskompatibel, die Live-Suche verhält sich ohne die neuen Request-Felder wie bisher:
- BOM am Anfang der robots.txt wird entfernt (sicher, kann immer gelten).
- Diagnose: `report["detail"]`, `report["sample"]`, Detailtext bei „Host nicht freigegeben".
- Captcha-Prüfung wird bei `accept_xml` übersprungen.
- Unerwartete Ausnahmen setzen `report["detail"]` ("interner Fehler: <Typ> …") statt eines leeren `unsupported`.
- **Nur Katalog-Lauf, NICHT für die Live-Suche übernehmen:** `robots_missing_ok` (fehlende oder Standard-robots.txt gilt als „keine Regeln"). Ohne das Request-Feld bleibt der Dienst streng. Ebenso die optionalen Felder `max_jobs`, `max_details`, `seconds`, `documents`, `max_pages`.

## Quellen (`employers.json`)
- `wirmachendruck` → `"adapter":"dvinci"`
- `rems` → `"adapter":"rems_list"`
- `riva` → `"adapter":"personio","api":"https://mpire.jobs.personio.de/xml"`
- `tesat` → `"adapter":"workday","api":"https://ag.wd3.myworkdayjobs.com/wday/cxs/ag/Airbus/jobs"`, `detail` `^/de-DE/Airbus/job/[^?#]+`
- neu `airbus` (gleiche API, drei Standort-IDs, `company_pattern` `airbus`)
- `loeffelhardt` → `"adapter":"datafeed","api":"https://stellenangebot-loeffelhardt.career.softgarden.de/jobs.feed.json"`
- `diakonie_stetten`, `syntegon` → `"adapter":"sitemap"` (Sitemap-Datei der Quelle)
- `stihl` → `"adapter":"sitemap","api":"https://corporate.stihl.de/sitemap.xml"` (direkte `urlset`, ca. 149 Anzeigen)
- `klinikum_stuttgart` → `"adapter":"sitemap","api":"https://www.klinikum-stuttgart.de/sitemap.xml"` (Index, Teil „jobs"); `detail` korrigiert auf `/karriere/job/[^/?#]+-\\d+$` (vorher fälschlich `/karriere/jobs/…`)
- `db_audiotechnik`: Sitemap-Eintrag vorbereitet (`https://www.dbaudio.com/global/de/sitemap.xml`), aber `www.dbaudio.com` antwortet von GitHub aus nicht (Timeout). Im Live-Dienst nur eintragen, wenn der Host von dort erreichbar ist.
- `peter_hahn` → `"adapter":"sitemap","api":"https://jobs.peterhahn.com/sitemap"`
- `soehnle` → Selektoren statt strukturierter Daten (`title_selector`, `company_selector`, `company_capture`, `company_pattern`, `description_selector`)
- `catalog_locations` (nur Katalog: Festo, MAHLE, Kärcher) wird von der Live-Suche nicht gebraucht.

## Tests
Neue Tests: `test_sitemap.py` (inkl. Index-Test und Adressmuster von STIHL/d&b/Klinikum), `test_datafeed.py`, `test_dvinci.py`, `test_rems_list.py`, `test_personio.py`, `test_microdata.py` (und ein Workday-Facettentest in `test_employer_adapters.py`).
Nach der Übernahme `python -m pytest -q` in `scrapling-server` ausführen.

## Reihenfolge der Übernahme
1. Neue Dateien kopieren (`dvinci_adapter.py`, `rems_adapter.py`, `personio_adapter.py`, `sitemap_adapter.py`, `datafeed_adapter.py`).
2. `safe_http.py`, `extraction.py`, `crawler.py`, `employer_adapters.py`, `sources.py` per Patch.
3. `employers.json`-Einträge (oben) übernehmen; neue Hosts nur nach eigener Freigabe.
4. Tests kopieren und `python -m pytest -q` ausführen (aktuell 245 grün).

## Noch offen
Die Firmennamen aus Workday tragen eine interne Nummer („922E Airbus …"). Das Entfernen steht noch aus.

## Rückübernahme aus N-chster-Schritt2 (Stand 3374504)
Neue Leser: `persona_adapter.py` (persona service, Sitemap), `persy_adapter.py` (GPM, Liebert), `phenom_adapter.py` (DHL, Catalent),
`waiblingen_adapter.py` (Stadt Waiblingen), `jobsuche_bw.py` (Aggregator) samt Tests. Dazu `safe_http.py` (Cookies, Zusatz-Header,
größere XML-/Listenseiten), `crawler.py` (jobsucheBW-Hook), `robots_exceptions.py`, bessere Suchwort-Prüfung (`extraction.py`),
PLZ→Ort (`geo.py`), `murr_adapter.py`, `personio_adapter.py` (Quellenname als Firma) und myjobboard-Adressen.
`employers.json`: persona, gpm, liebert, iits neu; stadt_waiblingen, catalent, deutsche_post, rems_murr_jobs, jobsuche_bw aktualisiert.
Bewusst NICHT übernommen: Schritt2-Stand von `zvw` und `db_audiotechnik` (Sammler liest ZVW über rems-murr-jobs.de, d&b über Workday).
Tests: 328 grün.

## SWR-Adapter (`swr_rss`)
Neue Datei `swr_adapter.py` (liest die öffentlichen RSS-Feeds `www.swr.de/~rss/…` der Karriereseiten und prüft jede
Anzeige auf der Einzelseite: persis-ID, Überschrift, Topline, Ort aus ECKDATEN, Beschreibung ohne Kontaktdaten) mit
`test_swr.py`. `employer_adapters.adapter_jobs` ruft `swr_rss` auf; `sources.py` bindet ihn an Schlüssel `swr`, Host
`www.swr.de` und `api = https://www.swr.de/~rss/unternehmen/karriere/stellenangebote-110.xml`.
`employers.json`: `swr` → `"adapter":"swr_rss"`, `api` wie oben, `"company_pattern":"^S(?:ü|ue)dwestrundfunk$"`.
Im Live-Dienst nur nach eigener Freigabe von `swr`. Tests: 417 grün.
