"""Offline checks for the SWR reader; synthetic feeds and pages in the format observed on www.swr.de (2026-12-01)."""
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import crawler
from safe_http import FetchError
from sources import registry
from swr_adapter import PRAKTIKA_FEED, START_FEED, feed_of, items, swr, vacancy

BASE = "https://www.swr.de/unternehmen/karriere/"
RSS = "https://www.swr.de/~rss/unternehmen/karriere/"
BWL = RSS + "stellenangebote-betriebswirtschaft-administration-100.xml"
IT = RSS + "stellenangebote-it-technik-100.xml"
STUTTGART = BASE + "stellenausschreibung-sachbearbeiter-sachbearbeiterin-w-m-d-im-gebaeudemanagement-100.html"
KARLSRUHE = BASE + "stellenausschreibung-sachbearbeiter-sachbearbeiterin-w-m-d-im-studio-karlsruhe-100.html"
TECHNIK = BASE + "stellenausschreibung-systemtechniker-systemtechnikerin-w-m-d-100.html"
TASKS = ("<h2><span class=\"headline-heading\">DAS ERWARTET SIE</span></h2><ul><li>Sie sind zentrale Ansprechperson "
         "für alle Fragen rund um Gebäude, Ausstattung und Infrastruktur</li><li>Sie holen Angebote ein und verbuchen "
         "Wareneingänge</li></ul><h2><span class=\"headline-heading\">DAS BRINGEN SIE MIT</span></h2><ul><li>Eine "
         "abgeschlossene kaufmännische Ausbildung</li></ul>")


def item(title, link, date="Tue, 27 Oct 2026 05:10:40 +0100"):
    return f"<item><title>{title}</title><link>{link}</link><pubDate>{date}</pubDate></item>"


def feed(*rows):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">'
            "<channel><title>Stellenangebote</title>" + "".join(rows) + "</channel></rss>")


START = feed(
    item("Betriebswirtschaft | Administration", BASE + "stellenangebote-betriebswirtschaft-administration-100.html",
         "Mon, 18 Jul 2022 08:47:15 +0200"),
    item("IT | Technik", BASE + "stellenangebote-it-technik-100.html", "Mon, 18 Jul 2022 08:47:11 +0200"),
    item("Jobs SWR Media Services", "https://www.swrmediaservices.de/unternehmen/karriere"),
    item("Unsere Benefits", BASE + "berufserfahrene/benefits-swr-102.html"),
    item("Praktika im SWR", BASE + "praktika-im-swr-106.html"),
)
PRAKTIKA = feed(item("LinkedIn", "https://de.linkedin.com/company/swr"))


def detail(title="Sachbearbeiter / Sachbearbeiterin (w/m/d) im Gebäudemanagement", place="Stuttgart",
           ident="persisJobAdvertisement:1178192185", topline="Der Südwestrundfunk sucht Sie als", h1=1, body=TASKS):
    facts = ("<h2><span class=\"headline-heading\">ECKDATEN</span></h2><div class=\"table-responsive\"><table class=\"table \">"
             "<tbody><tr><td>Ausschreibungsnummer</td><td>204-2026</td></tr>"
             + (f"<tr><td>Standort</td><td>{place}</td></tr>" if place else "")
             + "<tr><td>Kontakt im Personalmanagement</td><td>Erika Muster, erika.muster@example.org</td></tr>"
             "</tbody></table></div><h2><span class=\"headline-heading\">UNSERE BENEFITS</span></h2><p>Gleitzeit.</p>")
    return (f'<html><head><meta name="swr:id" content="{ident}">'
            '<meta itemprop="datePublished" content="2026-10-27T05:10:40+01:00"></head><body>'
            f'<header><p class="topline">{topline}</p>' + f'<h1 class="headline" itemprop="headline">{title}</h1>' * h1
            + '<p class="lead">Wir dienen der Gesellschaft.</p></header>'
            f'<div class="container detail-body"><div class="bodytext" itemprop="articleBody">{body}{facts}</div></div>'
            "</body></html>")


def pages(**changes):
    base = {START_FEED: START, PRAKTIKA_FEED: PRAKTIKA,
            BWL: feed(item("Sachbearbeiter im Studio Karlsruhe", KARLSRUHE, "Mon, 02 Nov 2026 09:00:00 +0100"),
                      item("Sachbearbeiter im Gebäudemanagement", STUTTGART)),
            IT: feed(item("Systemtechniker (w/m/d)", TECHNIK, "Mon, 05 Oct 2026 09:00:00 +0200"),
                     item("Sachbearbeiter im Gebäudemanagement", STUTTGART)),
            STUTTGART: detail(),
            KARLSRUHE: detail("Sachbearbeiter / Sachbearbeiterin (w/m/d) im Studio Karlsruhe", "Karlsruhe"),
            TECHNIK: detail("Systemtechniker / Systemtechnikerin (w/m/d)", "Baden-Baden")}
    base.update(changes)
    return base


class SwrReader(unittest.TestCase):
    def setUp(self):
        self.source = registry()["swr"]
        self.report = {"filtered": 0}
        self.fetched = []

    def run_adapter(self, site, q="", max_details=10):
        def get(raw, source, **options):
            self.fetched.append(raw)
            self.assertEqual(options, {"accept_xml": True} if "/~rss/" in raw else {})
            value = site.get(raw, FetchError("gone", http_status=404))
            if isinstance(value, FetchError):
                raise value
            if isinstance(value, tuple):
                return value
            return raw, value
        req = SimpleNamespace(q=q, location="", max_details=max_details)
        return list(swr(self.source, req, get, self.report))

    def test_source_is_enabled_and_bound(self):
        self.assertTrue(self.source.available)
        self.assertEqual((self.source.adapter, self.source.api, self.source.hosts), ("swr_rss", START_FEED, ("www.swr.de",)))
        catalog = json.loads(Path(__file__).with_name("employers.json").read_text(encoding="utf-8"))
        for change in ({"api": "https://www.swr.de/~rss/unternehmen/index.xml"},
                       {"hosts": ["www.swr.de", "bewerberportalng.swr.de"]}):
            rows = [{**row, **change} if row["key"] == "swr" else row for row in catalog]
            with self.subTest(change), mock.patch.object(Path, "read_text", return_value=json.dumps(rows)), \
                    self.assertRaisesRegex(ValueError, "SWR reader"):
                registry()

    def test_category_feeds_lead_to_verified_vacancies(self):
        jobs = {job["url"]: job for job in self.run_adapter(pages())}
        self.assertEqual(set(jobs), {STUTTGART, KARLSRUHE, TECHNIK})
        job = jobs[STUTTGART]
        self.assertEqual(job["title"], "Sachbearbeiter / Sachbearbeiterin (w/m/d) im Gebäudemanagement")
        self.assertEqual(job["company"], "Südwestrundfunk")
        self.assertEqual(job["location"], "Stuttgart")
        self.assertEqual(job["posted"], "2026-10-27")
        self.assertEqual(jobs[TECHNIK]["location"], "Baden-Baden")

    def test_foreign_and_info_links_are_not_fetched_and_duplicates_once(self):
        self.run_adapter(pages())
        self.assertEqual(self.fetched[:2], [START_FEED, PRAKTIKA_FEED])
        self.assertEqual(sorted(self.fetched[2:4]), sorted([BWL, IT]))
        self.assertEqual(self.fetched.count(STUTTGART), 1)
        joined = " ".join(self.fetched)
        for foreign in ("swrmediaservices", "linkedin", "benefits", "praktika-im-swr"):
            self.assertNotIn(foreign, joined)

    def test_newest_first_and_search_term_before_date(self):
        self.run_adapter(pages())
        self.assertEqual(self.fetched[4:], [KARLSRUHE, STUTTGART, TECHNIK])
        self.fetched.clear()
        jobs = self.run_adapter(pages(), q="Systemtechniker", max_details=1)
        self.assertEqual(self.fetched[-1], TECHNIK)
        self.assertEqual([job["url"] for job in jobs], [TECHNIK])

    def test_description_ends_before_the_contact_table(self):
        for job in self.run_adapter(pages()):
            self.assertIn("Ansprechperson", job["description"])
            self.assertNotIn("@", job["description"])
            self.assertNotIn("Muster", job["description"])
            self.assertNotIn("Ausschreibungsnummer", job["description"])

    def test_unproven_pages_are_filtered(self):
        cases = {
            "ohne Anzeigen-ID": detail(ident="article"),
            "zwei Überschriften": detail(h1=2),
            "fremde Topline": detail(topline="Wir suchen Sie als"),
            "besetzt": detail(body=TASKS + "<p>Diese Stelle ist bereits besetzt.</p>"),
            "zu kurz": detail(body="<p>Kurz.</p>"),
            "Initiativbewerbung": detail(title="Initiativbewerbung beim SWR"),
        }
        for name, page in cases.items():
            with self.subTest(name):
                self.report = {"filtered": 0}
                jobs = self.run_adapter(pages(**{STUTTGART: page}))
                self.assertNotIn(STUTTGART, [job["url"] for job in jobs])
                self.assertEqual(self.report["filtered"], 1)

    def test_missing_location_is_not_invented(self):
        jobs = {job["url"]: job for job in self.run_adapter(pages(**{STUTTGART: detail(place="")}))}
        self.assertEqual(jobs[STUTTGART]["location"], "")

    def test_gone_or_redirected_ads_are_filtered(self):
        jobs = self.run_adapter(pages(**{KARLSRUHE: FetchError("gone", http_status=404),
                                         TECHNIK: (BASE + "stellenangebote-it-technik-100.html", detail())}))
        self.assertEqual([job["url"] for job in jobs], [STUTTGART])
        self.assertEqual(self.report["filtered"], 2)

    def test_broken_category_feed_does_not_stop_the_others(self):
        jobs = self.run_adapter(pages(**{IT: "<html>kein Feed</html>"}))
        self.assertEqual({job["url"] for job in jobs}, {STUTTGART, KARLSRUHE})
        self.assertEqual(self.report["filtered"], 1)

    def test_broken_start_feed_is_reported(self):
        for text in ("<html><body>Nein</body></html>", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "a">]><rss/>'):
            with self.subTest(text), self.assertRaises(FetchError) as caught:
                self.run_adapter(pages(**{START_FEED: text}))
            self.assertEqual(caught.exception.code, "unsupported")

    def test_empty_feeds_mean_zero_vacancies(self):
        self.assertEqual(self.run_adapter(pages(**{BWL: feed(), IT: feed()})), [])

    def test_at_most_ten_category_feeds(self):
        many = feed(*(item(f"Bereich {n}", BASE + f"stellenangebote-bereich-{n}-100.html") for n in range(30)))
        self.run_adapter(pages(**{START_FEED: many}))
        self.assertLessEqual(len([raw for raw in self.fetched if "/~rss/" in raw]), 12)

    def test_feed_and_category_helpers(self):
        self.assertEqual(feed_of(BASE + "studenten/stellenangebote-pflichtpraktikum-100.html"),
                         RSS + "studenten/stellenangebote-pflichtpraktikum-100.xml")
        for link in (BASE + "stellenangebote-110.html", BASE + "berufserfahrene/benefits-swr-102.html",
                     "https://www.swrmediaservices.de/unternehmen/karriere/stellenangebote-it-100.html",
                     BASE + "stellenangebote-it-technik-100.html?x=1", "http://www.swr.de/unternehmen/karriere/stellenangebote-it-100.html"):
            self.assertIsNone(feed_of(link), link)
        rows = items(feed(item("A", STUTTGART)))
        self.assertEqual(rows[0]["posted"], "2026-10-27T05:10:40+01:00")
        self.assertIsNone(vacancy("<html></html>"))


class Fake:
    site = {}
    fetched = []

    def __init__(self, budget):
        self.budget, self.last = budget, {}

    def get(self, raw, hosts, authorize=None, **kw):
        if raw.endswith("/robots.txt"):
            return raw, "User-agent: *\nDisallow: /api/\nDisallow: /cms/\n\nUser-agent: claudebot\nDisallow: /\n"
        if authorize:
            authorize(raw)
        Fake.fetched.append((raw, kw))
        if raw not in Fake.site:
            raise FetchError("gone", http_status=404)
        return raw, Fake.site[raw]


class SwrCrawl(unittest.TestCase):
    def test_full_crawl_through_robots_and_transport(self):
        Fake.site, Fake.fetched = pages(), []
        req = SimpleNamespace(q="", location="", radius_km=25, sources=["swr"])
        with mock.patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "swr"}):
            result = crawler.crawl(req, Fake)
        self.assertEqual(result["sources"][0]["status"], "done")
        self.assertEqual({job["url"] for job in result["jobs"]}, {STUTTGART, KARLSRUHE, TECHNIK})
        feeds = [kw for raw, kw in Fake.fetched if "/~rss/" in raw]
        self.assertTrue(feeds and all(kw.get("accept_xml") for kw in feeds))

    def test_employers_group_includes_swr(self):
        with mock.patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "employers"}):
            from sources import approved_sources
            self.assertIn("swr", approved_sources())


if __name__ == "__main__":
    unittest.main()
