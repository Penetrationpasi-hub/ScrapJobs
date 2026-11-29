import os
import unittest
from types import SimpleNamespace
from unittest import mock

import crawler
from safe_http import FetchError
from swr_adapter import german_date, posting, teaser_place

BASE = "https://www.swr.de/unternehmen/karriere/"
START = BASE + "stellenangebote-110.html"
IT = BASE + "stellenangebote-it-technik-100.html"
BW = BASE + "stellenangebote-betriebswirtschaft-administration-100.html"
AD_STUTTGART = BASE + "stellenausschreibung-systemadministrator-w-m-d-102.html"
AD_MAINZ = BASE + "stellenausschreibung-projektleiter-w-m-d-in-mainz-100.html"
AD_BW = BASE + "stellenausschreibung-sachbearbeiter-w-m-d-104.html"


def start_page(tiles=True):
    body = (f'<a href="{BW}">Betriebswirtschaft | Administration</a><a href="{IT}">IT | Technik</a>'
            f'<a href="{START}">Stellenangebote</a>'
            '<a href="https://www.ard.de/unternehmen/karriere/stellenangebote-it-technik-100.html">ARD</a>'
            if tiles else "")
    return f'<html><head><title>Jobs SWR | Stellenangebote</title></head><body><h1>Stellenangebote</h1>{body}</body></html>'


def category(*links):
    return "<html><body>" + "".join(f'<a href="{href}">{text}</a>' for href, text in links) + "</body></html>"


def ad(title, place, deadline="11. Dezember 2099", topline="Der Südwestrundfunk sucht dich als"):
    return f'''<html><body><main><div class="hgroup"><p class="topline"> {topline} </p>
    <h1 class="headline" itemprop="headline">{title}</h1></div>
    <p>Wir suchen Verstärkung für unser Team. Deine Aufgaben umfassen Betrieb und Weiterentwicklung.</p>
    <h2><span class="headline-heading">ECKDATEN</span></h2><div class="table-responsive"><table class="table "><tbody>
    <tr><td>Ausschreibungsnummer</td><td>224-2026</td></tr><tr><td>Beschäftigungsart</td><td>Festanstellung</td></tr>
    <tr><td>Standort</td><td>{place}</td></tr><tr><td>Bewerbungsschluss</td><td>{deadline}</td></tr>
    </tbody></table></div></main></body></html>'''


PAGES = {
    START: start_page(),
    IT: category((AD_STUTTGART, "Der Südwestrundfunk sucht dich als Systemadministrator (w/m/d) in Stuttgart"),
                 (AD_MAINZ, "Der Südwestrundfunk sucht dich als Projektleiter (w/m/d) in Mainz"),
                 ("https://www.ard.de/unternehmen/karriere/stellenausschreibung-x-100.html", "fremd"),
                 (BASE + "index.html", "Karriere")),
    BW: category((AD_BW, "Der Südwestrundfunk sucht dich als Sachbearbeiter (w/m/d)"),
                 (AD_STUTTGART, "Der Südwestrundfunk sucht dich als Systemadministrator (w/m/d) in Stuttgart")),
    AD_STUTTGART: ad("Systemadministrator (w/m/d)", "Stuttgart"),
    AD_MAINZ: ad("Projektleiter (w/m/d)", "Mainz"),
    AD_BW: ad("Sachbearbeiter (w/m/d)", "Stuttgart"),
}


class Fake:
    pages = {}
    fetched = []

    def __init__(self, budget):
        self.budget, self.last = budget, {}

    def get(self, raw, hosts, authorize=None, **kw):
        if raw.endswith("/robots.txt"):
            return raw, "User-agent: *\nDisallow: /api/\n"
        if authorize:
            authorize(raw)
        Fake.fetched.append(raw)
        if raw not in Fake.pages:
            raise FetchError("gone", http_status=404)
        return raw, Fake.pages[raw]


def run(pages, q=""):
    Fake.pages, Fake.fetched = pages, []
    req = SimpleNamespace(q=q, location="", radius_km=25, sources=["swr"])
    with mock.patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "swr"}):
        return crawler.crawl(req, Fake)


class SwrTest(unittest.TestCase):
    def test_reads_ads_via_category_pages(self):
        result = run(PAGES)
        report = result["sources"][0]
        self.assertEqual(report["status"], "done")
        jobs = {job["url"]: job for job in result["jobs"]}
        self.assertEqual(set(jobs), {AD_STUTTGART, AD_BW})
        job = jobs[AD_STUTTGART]
        self.assertEqual((job["title"], job["company"], job["location"]),
                         ("Systemadministrator (w/m/d)", "Südwestrundfunk (SWR)", "Stuttgart"))

    def test_foreign_hosts_and_far_away_teasers_are_not_fetched(self):
        run(PAGES)
        self.assertNotIn(AD_MAINZ, Fake.fetched)
        self.assertFalse(any("ard.de" in url for url in Fake.fetched))
        self.assertNotIn(BASE + "index.html", Fake.fetched)
        self.assertEqual(Fake.fetched.count(AD_STUTTGART), 1)

    def test_without_category_tiles_the_source_is_unsupported(self):
        result = run({**PAGES, START: start_page(tiles=False)})
        self.assertEqual(result["sources"][0]["status"], "unsupported")
        self.assertEqual(result["jobs"], [])

    def test_expired_or_foreign_ads_are_dropped(self):
        pages = {**PAGES, AD_STUTTGART: ad("Systemadministrator (w/m/d)", "Stuttgart", "1. Januar 2020"),
                 AD_BW: ad("Sachbearbeiter (w/m/d)", "Stuttgart", topline="Die ARD sucht dich als")}
        result = run(pages)
        self.assertEqual(result["jobs"], [])
        self.assertEqual(result["sources"][0]["status"], "no_verified_jobs")

    def test_helpers(self):
        self.assertEqual(teaser_place("Der SWR sucht dich als Projektleiter (w/m/d) in Mainz"), "Mainz")
        self.assertEqual(teaser_place("Der SWR sucht dich als Sachbearbeiter (w/m/d)"), "")
        self.assertEqual(german_date("11. Dezember 2026"), "2026-12-11T23:59:59+01:00")
        self.assertEqual(german_date("03.03.2027"), "2027-03-03T23:59:59+01:00")
        self.assertEqual(german_date("laufend"), "")
        self.assertIsNone(posting("<html><h1 class='headline'>X</h1></html>"))


if __name__ == "__main__":
    unittest.main()
