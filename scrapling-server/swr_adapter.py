"""SWR-Stellenangebote: Startseite -> Kategorieseiten -> Einzelanzeigen.

Die Startseite (`/unternehmen/karriere/stellenangebote-110.html`) verlinkt nur die Einsatzbereiche
(`stellenangebote-it-technik-100.html` usw.); erst diese verlinken die Anzeigen
(`stellenausschreibung-…-100.html`). Die Anzeigen haben kein JobPosting-JSON-LD, aber ein festes Layout:
Kopfzeile „Der Südwestrundfunk sucht dich als“, Titel in `h1.headline` und eine Tabelle ECKDATEN mit
Standort und Bewerbungsschluss. Daraus wird ein JobPosting gebaut, das die übliche Prüfung durchläuft
(Host, Linkmuster, Titel, Firma, Ablaufdatum). Der Arbeitgeber gilt nur über die Kopfzeile als belegt.
"""
import re
from urllib.parse import urljoin, urlsplit

from scrapling import Selector

import geo
from employer_adapters import detail_document, from_record
from extraction import canonical, is_detail, plain
from retail_region import AREA_KM, AREA_NAME
from safe_http import FetchError

CATEGORY = re.compile(r"^/unternehmen/karriere/stellenangebote-[a-z-]+-\d+\.html$")
MAX_CATEGORIES = 8
MONTHS = {"januar": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7,
          "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}


def links(html, base):
    page = Selector(html)
    for anchor in page.css("a[href]"):
        yield urljoin(base, anchor.attrib.get("href", "")), plain(anchor.get())


def categories(html, base, source):
    found = []
    start = canonical(base)
    for url, _ in links(html, base):
        u = urlsplit(url)
        if u.scheme != "https" or u.hostname not in source.hosts or not CATEGORY.match(u.path):
            continue
        url = canonical(url)
        if url != start and url not in found:
            found.append(url)
    return found[:MAX_CATEGORIES]


def teaser_place(text):
    """Ort am Ende des Teasers („… in der Abteilung X in Mainz“), sonst ''."""
    match = re.search(r"\sin\s+([A-ZÄÖÜ][\wäöüß.-]+(?:[ -][A-ZÄÖÜ][\wäöüß.-]+)?)\s*$", text or "")
    return match.group(1) if match else ""


def german_date(text):
    match = re.search(r"(\d{1,2})\.\s*([A-Za-zÄÖÜäöü]+)\s+(\d{4})", text or "")
    if match and (month := MONTHS.get(match.group(2).casefold())):
        return f"{match.group(3)}-{month:02d}-{int(match.group(1)):02d}T23:59:59+01:00"
    match = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text or "")
    if match:
        return f"{match.group(3)}-{int(match.group(2)):02d}-{int(match.group(1)):02d}T23:59:59+01:00"
    return ""


def posting(html):
    """JobPosting-Felder aus einer SWR-Anzeige, None wenn das Layout nicht passt."""
    page = Selector(html)
    topline = plain(page.css("p.topline").get() or "")
    title = plain(page.css("h1.headline").get() or "")
    if not re.search(r"\bS(?:ü|ue)dwestrundfunk\b", topline) or not title:
        return None
    facts = {}
    for row in page.css("table tr"):
        cells = [plain(cell.get()) for cell in row.css("td, th")]
        if len(cells) == 2 and cells[0]:
            facts[cells[0].casefold()] = cells[1]
    text = " ".join(plain(page.css("article, main").get() or html).split())
    # Ab dem Titel: Navigation und Brotkrumen davor gehören nicht zur Anzeige.
    text = text[text.find(title):] if title in text else text
    data = {"title": title, "hiringOrganization": {"name": "Südwestrundfunk (SWR)"},
            "description": text[:4000]}
    if facts.get("standort"):
        data["jobLocation"] = {"address": {"addressLocality": facts["standort"]}}
    if expiry := german_date(facts.get("bewerbungsschluss", "")):
        data["validThrough"] = expiry
    return data


def swr(source, req, get, report):
    final, html = get(source.search, source)
    sections = categories(html, final, source)
    if not sections:
        raise FetchError("unsupported", detail="keine Kategorieseiten auf " + final)
    origin = geo.center(AREA_NAME)
    details, outside = [], 0
    for section in sections:
        section_final, section_html = get(section, source)
        for url, text in links(section_html, section_final):
            if not is_detail(url, source):
                continue
            url = canonical(url)
            if url in details:
                continue
            # Teaser nennt den Ort; klar außerhalb des Suchgebiets wird die Anzeige nicht abgerufen.
            if geo.in_range(origin, teaser_place(text), AREA_KM) is False:
                outside += 1
                continue
            details.append(url)
    if outside:
        report["outside"] = report.get("outside", 0) + outside
    if not details:
        if outside:
            return
        raise FetchError("unsupported", detail=f"keine Anzeigenlinks auf {len(sections)} Kategorieseiten")
    terms = (req.q or "").casefold().split()
    details.sort(key=lambda link: -sum(term in link.casefold() for term in terms))
    for url in details[:getattr(req, "max_details", source.max_details)]:
        document = detail_document(get, url, source, report)
        if document is None:
            continue
        final_url, detail_html = document
        data = posting(detail_html) if is_detail(final_url, source) else None
        job = from_record(data, canonical(final_url), source, req.q) if data else None
        if job:
            yield job
        else:
            report["filtered"] += 1
