"""INTERAMT (interamt.de), Stellenportal des öffentlichen Dienstes: alle Ausschreibungen einer Behörde.

Die Stadt Backnang veröffentlicht ihre Stellen nur über INTERAMT; ihr Karriereportal backnang-karriere.de verlinkt
dorthin (teils auf längst beendete Ausschreibungen), backnang.de/karriere verweist auf das Portal. Gelesen wird
deshalb die öffentliche INTERAMT-Trefferliste mit dem Filter `behoerdenname` aus der Suchadresse der Quelle.

Die Seite ist eine Apache-Wicket-Anwendung ohne JSON-Schnittstelle, aber mit vollständig serverseitig gerendertem
HTML: Die Trefferliste ist eine Tabelle (`td[data-field=…]`: ID, Behörde, Bezeichnung, PLZ/Ort, Eingestellt, Frist)
mit zehn Zeilen. Weitere Zeilen lädt der Link „mehr laden“ (`…loadMoreLink`); als normaler GET mit dem
Sitzungs-Cookie leitet er auf die neu gerenderte Liste mit allen bisher geladenen Zeilen um. Ohne den Cookie hätte
die Wicket-Seite keinen Zustand, deshalb hält der Leser die Cookies der einen Abrufkette (nur Name=Wert).

Pro Zeile mit passender Behörde (`company_pattern`, z. B. genau „Stadt Backnang“; der Suchfilter trifft Teilwörter)
wird die Einzelanzeige `stelle?id=<ID>` gelesen. Sie trägt kein JobPosting-JSON, aber eine Detailliste
(`dt`/`dd`: Stellenbezeichnung, Behörde, Einsatzort, Bewerbungsfrist …) und den Ausschreibungstext. Daraus entsteht
ein JobPosting-Datensatz, der wie überall durch `extract` geht (Host, Adressmuster, Titel, Arbeitgeber, Relevanz,
Ablaufdatum). Beendete Ausschreibungen („nicht (mehr) ausgeschrieben“) zählen als verworfen.
"""
import html as htmllib
import json
import re
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from scrapling import Selector

from extraction import extract, norm, plain
from safe_http import FetchError

HOST = "interamt.de"
APP = "https://interamt.de/koop/app/"
SEARCH = re.compile(r"https://interamt\.de/koop/app/trefferliste\?behoerdenname=[A-Za-z0-9+%-]{3,80}")
DETAIL = APP + "stelle?id={}"
LOAD_MORE = re.compile(r'"u":"\./(trefferliste\?[0-9.-]{1,20}-tabTwoContentContainer-twoContent-1-item-table-'
                       r'bottomToolbars-toolbars-1-container-loadMoreLink(?:&amp;|&)behoerdenname=[A-Za-z0-9+%-]{3,80})"')
GONE = re.compile(r"nicht\s*\(mehr\)\s*ausgeschrieben|nicht mehr ausgeschrieben", re.I)
DATE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


def flat(text):
    return re.sub(r"\s+", " ", plain(text)).strip()


def german_date(value, end_of_day=False):
    """„07.01.2027“ -> ISO; alles andere („baldmöglichst“) -> ""."""
    match = DATE.fullmatch((value or "").strip())
    if not match:
        return ""
    try:
        moment = datetime(int(match[3]), int(match[2]), int(match[1]), *((23, 59, 59) if end_of_day else (0, 0, 0)))
    except ValueError:
        return ""
    return moment.strftime("%Y-%m-%dT%H:%M:%S+01:00") if end_of_day else moment.strftime("%Y-%m-%d")


def result_rows(html):
    """Zeilen der Trefferliste als Dicts (Schlüssel = data-field), nach ID entdoppelt, in Listenreihenfolge."""
    rows = {}
    for tr in Selector(html).css("tr.ia-e-table__row"):
        fields = {}
        for td in tr.css("td[data-field]"):
            fields[td.attrib["data-field"]] = flat(td.get())
        ident = re.match(r"\d{4,9}\b", fields.get("StellenangebotId", ""))
        if ident and ident[0] not in rows:
            fields["id"] = ident[0]
            rows[ident[0]] = fields
    return list(rows.values())


def load_more(html):
    """Adresse des „mehr laden“-Links, solange die Liste einen Knopf dafür zeigt; sonst None."""
    if "ia-m-searchresults__btn-load" not in html:
        return None
    match = LOAD_MORE.search(html)
    return APP + htmllib.unescape(match[1]) if match else None


def details(html):
    """Detailliste (dt -> dd) und Ausschreibungstext einer Einzelanzeige."""
    page = Selector(html)
    facts = {}
    for item in page.css("div.ia-m-desc-list__item"):
        term, value = item.css("dt"), item.css("dd")
        if term and value:
            key = flat(term[0].get())
            if key and key not in facts:
                facts[key] = flat(value[0].get())
    body = page.css("#ia-tab-primary div.ia-e-richtext")
    text = flat(body[0].get()) if body else ""
    return facts, text


def posting(ident, row, facts, text):
    title = facts.get("Stellenbezeichnung") or row.get("Stellenbezeichnung", "")
    company = facts.get("Behörde") or row.get("Behoerde", "")
    place = facts.get("Einsatzort PLZ / Ort") or row.get("PLZOrte", "")
    address = {"addressCountry": "DE"}
    match = re.match(r"(\d{5})\s+(.+)", place)
    if match:
        address.update(postalCode=match[1], addressLocality=match[2])
    elif place:
        address["addressLocality"] = place
    if facts.get("Einsatzort Straße"):
        address["streetAddress"] = facts["Einsatzort Straße"]
    data = {"@type": "JobPosting", "title": title, "url": DETAIL.format(ident),
            "hiringOrganization": {"name": company}, "jobLocation": {"address": address}}
    if text:
        data["description"] = text[:4000]
    posted = german_date(row.get("Von", ""))
    if posted:
        data["datePosted"] = posted
    valid = german_date(facts.get("Bewerbungsfrist") or row.get("Bewerbungsfrist", ""), end_of_day=True)
    if valid:
        data["validThrough"] = valid
    if facts.get("Teilzeit / Vollzeit"):
        data["employmentType"] = facts["Teilzeit / Vollzeit"]
    return data


def interamt(source, req, get, report):
    if not SEARCH.fullmatch(source.search) or not source.company_pattern:
        raise FetchError("unsupported", detail="INTERAMT-Quelle braucht behoerdenname-Suche und company_pattern")
    wanted = parse_qs(urlsplit(source.search).query)["behoerdenname"][0]
    cookies = {}
    final, html = get(source.search, source, cookies=cookies)
    if urlsplit(final).hostname != HOST:
        raise FetchError("unsupported", detail="Weiterleitung auf " + final)
    rows = result_rows(html)
    if not rows and "Angebote gefunden" not in html and "Angebot gefunden" not in html:
        raise FetchError("unsupported", detail=f"keine Trefferliste auf {source.search} ({len(html)} Zeichen)")
    loads, limit = 0, getattr(req, "max_pages", source.max_pages)
    while (following := load_more(html)) and loads < limit:
        # Der Link muss dieselbe Behördensuche fortsetzen.
        if parse_qs(urlsplit(following).query).get("behoerdenname", [""])[0] != wanted:
            break
        loads += 1
        _, html = get(following, source, cookies=cookies)
        more = result_rows(html)
        if len(more) <= len(rows):
            break
        rows = more
    if load_more(html):
        report["status"] = "incomplete"
    matching = [row for row in rows if re.search(source.company_pattern, row.get("Behoerde", ""), re.I)]
    report["detail"] = f"{len(rows)} Treffer für „{wanted.replace('+', ' ')}“, {len(matching)} von {source.label}"
    terms = norm(req.q).split()
    matching.sort(key=lambda row: -sum(term in norm(row.get("Stellenbezeichnung", "")) for term in terms))
    for row in matching[:getattr(req, "max_details", source.max_details)]:
        raw = DETAIL.format(row["id"])
        try:
            final, page = get(raw, source, cookies=cookies)
        except FetchError as error:
            if error.code != "gone":
                raise
            report["filtered"] += 1
            continue
        if urlsplit(final).hostname != HOST or GONE.search(flat(page[:200000])):
            report["filtered"] += 1
            continue
        facts, text = details(page)
        if facts.get("INTERAMT Angebots-ID", row["id"]) != row["id"]:
            report["filtered"] += 1
            continue
        data = posting(row["id"], row, facts, text)
        safe = json.dumps(data).replace("<", "\\u003c")
        job = extract('<script type="application/ld+json">' + safe + "</script>", raw, source, req.q)
        if job:
            yield job
        else:
            report["filtered"] += 1
