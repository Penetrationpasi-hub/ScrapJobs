"""SWR (Südwestrundfunk): öffentliche RSS-Feeds der Karriereseiten und belegte Einzelanzeigen.

Die Listenseite `stellenangebote-110.html` zeigt nur Kategorie-Kacheln, die Anzeigen stehen nicht im HTML.
Jede Seite von www.swr.de hat aber einen RSS-Feed unter `/~rss/<pfad>.xml` (robots.txt sperrt nur /api/,
/cms/ u. a.). Gelesen werden der Feed der Listenseite und der Praktika-Übersicht, daraus die Feeds der
Kategorieseiten (`stellenangebote-<bereich>-100.html`), daraus die Anzeigen
(`stellenausschreibung-<titel>-100.html`).

Die Einzelanzeige hat kein JobPosting. Belege: `swr:id` = `persisJobAdvertisement:<nr>`, genau eine
Überschrift `h1.headline`, Topline „Der Südwestrundfunk sucht Sie als“. Ort aus der Zeile „Standort“ der
ECKDATEN-Tabelle, Datum aus `datePublished`. Die Beschreibung endet vor den ECKDATEN, damit Kontaktnamen
und E-Mail-Adressen nicht in den Katalog gelangen.
"""
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from scrapling import Selector

from employer_adapters import detail_document, from_record, ranked
from extraction import canonical, is_detail, plain
from safe_http import FetchError

HOST = "www.swr.de"
EMPLOYER = "Südwestrundfunk"
START_FEED = "https://www.swr.de/~rss/unternehmen/karriere/stellenangebote-110.xml"
PRAKTIKA_FEED = "https://www.swr.de/~rss/unternehmen/karriere/studenten/praktika-uebersicht-100.xml"
CATEGORY = re.compile(r"/unternehmen/karriere/(?:studenten/)?stellenangebote-[a-z0-9-]+-\d+\.html")
MAX_FEEDS = 10
EXPIRED = re.compile(r"(job|stelle|anzeige).{0,45}(abgelaufen|nicht mehr (verfügbar|online)|bereits besetzt)", re.I)
FACTS = re.compile(r"<h2\b[^>]*>(?:(?!</h2>).){0,200}?ECKDATEN", re.I | re.S)


def items(text):
    """(Titel, Link, Datum) je <item> eines RSS-Feeds; DOCTYPE/ENTITY und Fremdformate werden abgelehnt."""
    if re.search(r"<!(?:DOCTYPE|ENTITY)", text, re.I):
        raise FetchError("unsupported", detail="Feed mit DOCTYPE/ENTITY abgelehnt")
    try:
        root = ET.fromstring(text.lstrip("﻿"))
    except ET.ParseError:
        raise FetchError("unsupported", detail="SWR-Feed nicht lesbar") from None
    if root.tag != "rss" or root.find("channel") is None:
        raise FetchError("unsupported", detail="Kein RSS-Feed")
    rows = []
    for node in root.find("channel").findall("item"):
        def field(name):
            child = node.find(name)
            return " ".join((child.text or "").split()) if child is not None else ""
        try:
            posted = parsedate_to_datetime(field("pubDate")).isoformat()
        except (TypeError, ValueError, IndexError):
            posted = ""
        rows.append({"title": field("title"), "link": field("link"), "posted": posted})
    return rows


def feed_of(link):
    """Feed-Adresse einer Kategorieseite auf www.swr.de, sonst None."""
    url = urlsplit(link)
    if (url.scheme != "https" or url.hostname != HOST or url.username or url.password or url.port
            or url.query or url.fragment or not CATEGORY.fullmatch(url.path)):
        return None
    return f"https://{HOST}/~rss{url.path[:-len('.html')]}.xml"


def _location(body):
    for row in body.css("table tr"):
        cells = row.css("td")
        if len(cells) == 2 and plain(cells[0].get()).rstrip(":").lower() == "standort":
            place = " ".join(plain(cells[1].get()).split())
            return place[:160] if place else ""
    return ""


def vacancy(html):
    """Belegte Felder einer Anzeige oder None."""
    page = Selector(html)
    ident = page.css('meta[name="swr:id"]::attr(content)').get() or ""
    headings = page.css("h1.headline")
    topline = " ".join(plain(" ".join(page.css("p.topline").getall())).split())
    bodies = page.css('.bodytext[itemprop="articleBody"]')
    if (not re.fullmatch(r"persisJobAdvertisement:\d{1,12}", ident.strip()) or len(headings) != 1
            or not re.search(r"S(?:ü|ue)dwestrundfunk", topline) or len(bodies) != 1):
        return None
    body_html = bodies[0].get()
    if EXPIRED.search(plain(body_html)):
        return None
    description = " ".join(plain(FACTS.split(body_html, maxsplit=1)[0]).split())
    if len(description) < 100:
        return None
    row = {"title": " ".join(plain(headings[0].get()).split()), "hiringOrganization": {"name": EMPLOYER},
           "description": description,
           "datePosted": page.css('meta[itemprop="datePublished"]::attr(content)').get() or ""}
    place = _location(bodies[0])
    if place:
        row["jobLocation"] = {"address": {"addressLocality": place}}
    return row


def swr(source, req, get, report):
    feeds, read, ads = [source.api, PRAKTIKA_FEED], set(), {}
    while feeds and len(read) < MAX_FEEDS + 2:
        feed = feeds.pop(0)
        if feed in read:
            continue
        read.add(feed)
        try:
            _, text = get(feed, source, accept_xml=True)
            rows = items(text)
        except FetchError as error:
            # Nur der Startfeed ist Pflicht; eine fehlende oder kaputte Unterseite kostet nur ihre Anzeigen.
            if feed == source.api or error.code not in {"gone", "unsupported"}:
                raise
            report["filtered"] += 1
            continue
        for row in rows:
            link = row["link"]
            target = feed_of(link)
            if target and target not in read and target not in feeds and len(read) + len(feeds) < MAX_FEEDS + 2:
                feeds.append(target)
            elif is_detail(link, source) and urlsplit(link).hostname == HOST:
                ads.setdefault(canonical(link), {**row, "link": canonical(link)})
    candidates = sorted(ads.values(), key=lambda row: row["posted"], reverse=True)
    for row in ranked(candidates, req.q)[:getattr(req, "max_details", source.max_details)]:
        document = detail_document(get, row["link"], source, report)
        if document is None:
            continue
        final, html = document
        if canonical(final) != row["link"]:
            report["filtered"] += 1
            continue
        data = vacancy(html)
        job = from_record(data, row["link"], source, req.q) if data else None
        if job:
            yield job
        else:
            report["filtered"] += 1
