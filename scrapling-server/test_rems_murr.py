import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from sources import registry, approved_sources
from extraction import discovery, extract
from crawler import crawl


class RemsMurrTest(unittest.TestCase):
    def setUp(self):
        self.source = registry()["rems_murr_jobs"]
        self.url = "https://rems-murr-jobs.de/job/produktionsmitarbeiter-12345"
        self.html = '<script type="application/ld+json">' + json.dumps({
            "@type": "JobPosting", "title": "Produktionsmitarbeiter",
            "hiringOrganization": {"name": "Testarbeitgeber GmbH"},
            "jobLocation": {"address": {"addressLocality": "Backnang", "postalCode": "71522", "addressCountry": "DE"}},
            "description": "Konkrete Aufgaben und Anforderungen. " * 60,
        }) + "</script>"

    def test_only_job_details_and_short_excerpt_with_original_link(self):
        source = self.source
        self.assertEqual(source.start("Produktion & Montage", "Backnang"),
                         "https://rems-murr-jobs.de/jobs?search=Produktion%20%26%20Montage")
        links, _ = discovery('<a href="' + self.url + '">Produktion</a>'
                             '<a href="/jobs/produktion/backnang">Übersicht</a>'
                             '<a href="https://evil.test/job/produktion-123">Andere</a>',
                             source.search, source, "Produktion")
        self.assertEqual(links, [self.url])
        job = extract(self.html, self.url, source, "Produktion")
        self.assertEqual(job["url"], self.url)
        self.assertIn("Backnang", job["location"])
        self.assertLessEqual(len(job["description"]), 482)
        self.assertTrue(job["description"].endswith(" …"))
        self.assertIsNone(extract(self.html, "https://rems-murr-jobs.de/jobs/produktion/backnang", source, "Produktion"))

    def test_teaser_places_skip_far_ads_and_pager_of_the_observed_jobiqo_list(self):
        import geo

        def teaser(number, place):
            return (f'<div data-test-id="job-teaser-{number} "><a href="/job/elektriker-mwd-{number}">Elektriker</a>'
                    f'<div data-testid="jcl-job-teaser-location"><span>location</span><span>{place}</span></div></div>')
        html = (teaser(1, "71 Leutenbach, Deutschland") + teaser(2, "Kirchhofstraße 4, 73614 Schorndorf, Deutschland")
                + teaser(3, "Beinstein, 71334 Waiblingen, Deutschland") + teaser(4, "04103 Leipzig, Deutschland")
                + '<a data-testid="pager_next" href="https://rems-murr-jobs.de/jobs?search=Elektriker&amp;page=2">Weiter</a>')
        origin = geo.center("Backnang")
        links, following = discovery(html, self.source.search, self.source, "Elektriker",
                                     lambda place: geo.in_range(origin, place, 18))
        self.assertEqual(sorted(link.rsplit("-", 1)[1] for link in links), ["1", "3"])
        self.assertEqual(following, "https://rems-murr-jobs.de/jobs?search=Elektriker&page=2")

    def test_explicit_board_approval_and_separate_worker_group(self):
        from main import Search
        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "employers"}):
            self.assertNotIn(self.source.key, approved_sources())
        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "employers,rems_murr_jobs"}):
            self.assertIn(self.source.key, approved_sources())
        self.assertEqual(Search.validate_sources(["rems_murr_jobs"]), ["rems_murr_jobs"])
        with self.assertRaises(ValueError):
            Search.validate_sources(["rems_murr_jobs", "festo"])

    def test_crawler_respects_ten_second_delay_without_real_sleep(self):
        clock = [100.0]
        pauses = []
        source, detail, html = self.source, self.url, self.html
        def sleep(seconds):
            pauses.append(seconds)
            clock[0] += seconds
        def factory(budget):
            class Fixture:
                def __init__(self):
                    self.last = {}
                def get(self, raw, hosts, authorize=None, **options):
                    if authorize:
                        authorize(raw)
                    budget.claim()
                    self.last[urlsplit(raw).hostname] = clock[0]
                    if raw.endswith("/robots.txt"):
                        return raw, "User-agent: *\nCrawl-delay: 10\nAllow: /"
                    if raw == detail:
                        return raw, html
                    return raw, '<a href="' + detail + '">Produktion</a>'
            return Fixture()
        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": source.key}), \
                patch("crawler.time.monotonic", side_effect=lambda: clock[0]), \
                patch("crawler.time.sleep", side_effect=sleep):
            result = crawl(SimpleNamespace(q="Produktion", location="Backnang", sources=[source.key]), factory)
        self.assertEqual(len(result["jobs"]), 1)
        self.assertEqual(pauses, [10, 10])
        self.assertEqual(result["documents"], 3)


class ForeignRedirectTest(unittest.TestCase):
    def run_crawl(self, target):
        source = registry()["rems_murr_jobs"]
        ads = [f"https://rems-murr-jobs.de/job/elektriker-mwd-{n}" for n in (1, 2, 3)]
        moved = ads[1]
        listing = "".join(f'<a href="{ad}">Elektriker</a>' for ad in ads)

        def posting(title):
            return '<script type="application/ld+json">' + json.dumps({
                "@type": "JobPosting", "title": title, "hiringOrganization": {"name": "Testarbeitgeber GmbH"},
                "jobLocation": {"address": {"addressLocality": "Backnang", "postalCode": "71522", "addressCountry": "DE"}},
                "description": "Konkrete Aufgaben und Anforderungen. " * 20}) + "</script>"

        def factory(budget):
            class Fixture:
                last = {}

                def get(self, raw, hosts, authorize=None, **options):
                    if authorize:
                        authorize(raw)
                    if raw.endswith("/robots.txt"):
                        return raw, "User-agent: *\nAllow: /"
                    if raw == moved:
                        authorize(target)
                        return target, posting("Elektriker (m/w/d)")
                    if "/jobs" in urlsplit(raw).path:
                        return raw, listing
                    return raw, posting("Elektriker (m/w/d)")
            return Fixture()

        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "rems_murr_jobs"}):
            result = crawl(SimpleNamespace(q="Elektriker", location="", sources=["rems_murr_jobs"]), factory)
        return ads, result

    def test_ad_redirecting_to_foreign_host_is_skipped_and_the_rest_kept(self):
        # 04.12.2026: eine Anzeige leitete auf einen nicht freigegebenen Host um, die ganze Quelle endete mit unsafe_target.
        ads, result = self.run_crawl("https://www.anderejobs.example/job/elektriker-mwd-2")
        report = result["sources"][0]
        self.assertEqual(report["status"], "done")
        self.assertEqual(sorted(job["url"] for job in result["jobs"]), [ads[0], ads[2]])
        self.assertEqual(report["filtered"], 1)
        self.assertIn("anderejobs.example", report["sample"])

    def test_sister_board_neckarfilsjobs_is_approved(self):
        target = "https://neckarfilsjobs.de/job/elektriker-mwd-2"
        self.assertIn("neckarfilsjobs.de", registry()["rems_murr_jobs"].hosts)
        self.assertNotIn("www.neckarfilsjobs.de", registry()["rems_murr_jobs"].hosts)
        ads, result = self.run_crawl(target)
        self.assertEqual(result["sources"][0]["status"], "done")
        self.assertEqual(sorted(job["url"] for job in result["jobs"]), sorted([ads[0], target, ads[2]]))


class JobiqoNetworkCrawlTest(unittest.TestCase):
    HOSTS = ("rems-murr-jobs.de", "neckarfilsjobs.de", "jobsinludwigsburg.de", "jobsbb.de")

    def test_network_boards_share_hosts_and_list_selectors(self):
        from sources import JOBIQO_NETWORK, ISOLATED_SOURCES
        sources = registry()
        base = sources["rems_murr_jobs"]
        for key, host in zip(JOBIQO_NETWORK, self.HOSTS):
            source = sources[key]
            self.assertEqual(source.hosts, self.HOSTS)
            self.assertEqual(urlsplit(source.search).hostname, host)
            self.assertEqual((source.detail, source.next_selector, source.teaser, source.teaser_location),
                             (base.detail, base.next_selector, base.teaser, base.teaser_location))
            self.assertIn(key, ISOLATED_SOURCES)
        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "employers"}):
            self.assertFalse(set(JOBIQO_NETWORK) & set(approved_sources()))

    def test_only_area_teasers_and_unknown_numbers_are_fetched(self):
        def teaser(number, place):
            return (f'<div data-test-id="job-teaser-{number} "><a href="/job/elektriker-mwd-{number}">Elektriker</a>'
                    f'<div data-testid="jcl-job-teaser-location"><span>location</span><span>{place}</span></div></div>')
        listing = (teaser(1, "71332 Waiblingen, Deutschland") + teaser(2, "04103 Leipzig, Deutschland")
                   + teaser(3, "73614 Schorndorf, Deutschland"))
        posting = '<script type="application/ld+json">' + json.dumps({
            "@type": "JobPosting", "title": "Elektriker (m/w/d)", "hiringOrganization": {"name": "Testarbeitgeber GmbH"},
            "jobLocation": {"address": {"addressLocality": "Waiblingen", "postalCode": "71332", "addressCountry": "DE"}},
            "description": "Konkrete Aufgaben und Anforderungen. " * 20}) + "</script>"
        fetched = []

        def factory(budget):
            class Fixture:
                last = {}

                def get(self, raw, hosts, authorize=None, **options):
                    if authorize:
                        authorize(raw)
                    if raw.endswith("/robots.txt"):
                        return raw, "User-agent: *\nAllow: /"
                    fetched.append(raw)
                    return raw, listing if "/jobs" in urlsplit(raw).path else posting
            return Fixture()

        req = SimpleNamespace(q="", location="Waiblingen", radius_km=50, sources=["neckarfils_jobs"],
                              known_ids=frozenset({"3"}))
        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "neckarfils_jobs"}):
            result = crawl(req, factory)
        report = result["sources"][0]
        self.assertEqual(fetched, ["https://neckarfilsjobs.de/jobs?search=", "https://neckarfilsjobs.de/job/elektriker-mwd-1"])
        self.assertEqual((report["status"], report["kept"], report["duplicates"]), ("done", 1, 1))


class CatalogReuseTest(unittest.TestCase):
    """Katalog: bekannte, weiter gelistete Anzeigen werden aus dem Vorlauf übernommen, nur neue abgerufen."""
    ADS = [f"https://rems-murr-jobs.de/job/elektriker-mwd-{n}" for n in (1, 2, 3)]

    def run_crawl(self, known, pages=None, listing_pages=1):
        fetched = []

        def posting():
            return '<script type="application/ld+json">' + json.dumps({
                "@type": "JobPosting", "title": "Elektriker (m/w/d)", "hiringOrganization": {"name": "Testarbeitgeber GmbH"},
                "jobLocation": {"address": {"addressLocality": "Backnang", "postalCode": "71522", "addressCountry": "DE"}}}) + "</script>"

        def factory(budget):
            class Fixture:
                last = {}

                def get(self, raw, hosts, authorize=None, **options):
                    if authorize:
                        authorize(raw)
                    if raw.endswith("/robots.txt"):
                        return raw, "User-agent: *\nAllow: /"
                    fetched.append(raw)
                    if "/jobs" in urlsplit(raw).path:
                        page = int(raw.rsplit("page=", 1)[1]) if "page=" in raw else 1
                        nxt = (f'<a data-testid="pager_next" href="https://rems-murr-jobs.de/jobs?page={page + 1}">Weiter</a>'
                               if page < listing_pages else "")
                        return raw, "".join(f'<a href="{ad}">Elektriker</a>' for ad in self_ads) + nxt
                    return raw, posting()
            return Fixture()

        self_ads = self.ADS
        req = SimpleNamespace(q="", location="", sources=["rems_murr_jobs"], known=known)
        if pages:
            req.max_pages = pages
        with patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "rems_murr_jobs"}):
            result = crawl(req, factory)
        return result, [u for u in fetched if "/job/" in u]

    def test_known_ads_are_not_fetched_again(self):
        from crawler import known_key
        old = {"id": "scrapling-alt", "title": "Elektriker alt", "company": "Testarbeitgeber GmbH",
               "location": "71522 Backnang", "url": "https://neckarfilsjobs.de/job/elektriker-mwd-2", "posted": "2026-12-01"}
        # Schlüssel ohne Host: die Anzeige war im Vorlauf auf die Schwesterbörse umgeleitet.
        result, details = self.run_crawl({known_key(old["url"]): old})
        self.assertEqual(details, [self.ADS[0], self.ADS[2]])
        self.assertEqual(len(result["jobs"]), 3)
        self.assertIn(old, [{k: job.get(k) for k in old} for job in result["jobs"]])
        self.assertEqual(result["sources"][0]["reused"], 1)

    def test_page_limit_is_reported(self):
        result, _ = self.run_crawl({}, pages=2, listing_pages=5)
        self.assertEqual(result["sources"][0]["page_limit"], 2)
        result, _ = self.run_crawl({}, pages=5, listing_pages=5)
        self.assertNotIn("page_limit", result["sources"][0])


class KnownJobsTest(unittest.TestCase):
    def test_only_reuse_sources_and_recently_seen(self):
        from batch import known_jobs
        rows = [{"id": "a", "url": "https://rems-murr-jobs.de/job/x-1", "source": "rems_murr_jobs", "title": "X",
                 "zuletztGesehen": "2026-12-08"},
                {"id": "b", "url": "https://rems-murr-jobs.de/job/y-2", "source": "rems_murr_jobs", "title": "Y",
                 "zuletztGesehen": "2026-12-01"},
                {"id": "c", "url": "https://www.stihl.de/job/z-3", "source": "stihl", "zuletztGesehen": "2026-12-09"}]
        found = known_jobs({"stellen": rows}, "2026-12-10")
        self.assertEqual(list(found), ["rems_murr_jobs"])
        self.assertEqual(list(found["rems_murr_jobs"]), ["/job/x-1"])
        self.assertNotIn("zuletztGesehen", found["rems_murr_jobs"]["/job/x-1"])
