import unittest
from types import SimpleNamespace

from employer_adapters import adapter_jobs
from sitemap_adapter import locations
from sources import registry

AD = "https://jobs.peterhahn.com/stellenangebote/Minijob-Passformmodel-m-w-d-Anprobe-Konfektionsgroesse-36-Winterbach-PETER-HAHN-GmbH--653128593"
MAP = ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
       '<url><loc>https://jobs.peterhahn.com/anmeldung</loc></url><url><loc>https://jobs.peterhahn.com/jobs</loc></url>'
       f'<url><loc>{AD}</loc></url><url><loc>https://jobs.peterhahn.com/stellenangebote/x--1/bewerbung</loc></url></urlset>')
AD_HTML = ('<script type="application/ld+json">{"@type":"JobPosting","title":"Minijob Passformmodel (m/w/d)",'
           '"hiringOrganization":{"name":"Peter Hahn GmbH"},"datePosted":"2026-11-08T07:40:57.000",'
           '"jobLocation":{"address":{"addressLocality":"Winterbach","postalCode":"73650"}}}</script>')


class SitemapTest(unittest.TestCase):
    def test_reads_only_urlset_without_doctype(self):
        self.assertIn(AD, locations(MAP))
        with self.assertRaises(Exception):
            locations('<!DOCTYPE x [<!ENTITY a "b">]><urlset><url><loc>' + AD + '</loc></url></urlset>')
        with self.assertRaises(Exception):
            locations('<sitemapindex><sitemap><loc>https://x/sitemap2</loc></sitemap></sitemapindex>')  # nur parse() liest Indizes

    def test_only_matching_pages_are_fetched_and_verified(self):
        source = registry()["peter_hahn"]
        calls = []

        def get(raw, src, **options):
            calls.append((raw, options.get("accept_xml", False)))
            return (raw, MAP) if options.get("accept_xml") else (raw, AD_HTML)

        report = {"filtered": 0, "kept": 0}
        jobs = list(adapter_jobs(source, SimpleNamespace(q="", location="", max_details=10), get, report))
        self.assertEqual([j["company"] for j in jobs], ["Peter Hahn GmbH"])
        self.assertEqual([c for c, _ in calls], ["https://jobs.peterhahn.com/sitemap", AD])


    def test_index_is_followed_one_level_on_same_host_only(self):
        source = registry()["peter_hahn"]
        index = ('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                 '<sitemap><loc>https://jobs.peterhahn.com/sitemap?part=1</loc></sitemap>'
                 '<sitemap><loc>https://fremd.example/sitemap</loc></sitemap></sitemapindex>')
        calls = []

        def get(raw, src, **options):
            calls.append(raw)
            if raw == source.api:
                return raw, index
            return (raw, MAP) if options.get("accept_xml") else (raw, AD_HTML)

        report = {"filtered": 0, "kept": 0}
        jobs = list(adapter_jobs(source, SimpleNamespace(q="", location="", max_details=10), get, report))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(calls, [source.api, "https://jobs.peterhahn.com/sitemap?part=1", AD])


class SitemapSourcesTest(unittest.TestCase):
    def test_configured_sitemap_sources_match_their_ad_addresses(self):
        from extraction import is_detail
        cases = {
            "diakonie_stetten": ("https://deinjob.diakonie-stetten.de/jobs/23893460/Mitarbeiter-m-w-d-in-der-Reinigung/", "https://deinjob.diakonie-stetten.de/"),
            "syntegon": ("https://jobs.syntegon.com/offer/hse-manager-m-w-d/1c3136a0-a713-41b7-9e23-b5789225c66e", "https://jobs.syntegon.com/search"),
        }
        # Seit 07.12.2026 liegen die Syntegon-Anzeigen unter /jobs/ statt /offer/.
        cases["syntegon_neu"] = ("https://jobs.syntegon.com/jobs/monteur-maschinenbau-m-w-d/de91f899-14e8-41f4-b3e0-cae0a7249171", "https://jobs.syntegon.com/jobs")
        cases["stihl"] = ("https://corporate.stihl.de/de/karriere/stellenangebote/job-details/praktikum-produktfunktionen-in-der-vorentwicklung-sf38922", "https://corporate.stihl.de/de/karriere/stellenangebote")
        # d&b audiotechnik ist bewusst nicht eingetragen (www.dbaudio.com antwortet von GitHub aus nicht).
        cases["klinikum_stuttgart"] = ("https://www.klinikum-stuttgart.de/karriere/job/pflegefachkraft-m-w-d-3502", "https://www.klinikum-stuttgart.de/karriere/jobs")
        for key, (ad, listing) in cases.items():
            with self.subTest(key=key):
                source = registry()[key.removesuffix("_neu")]
                self.assertEqual(source.adapter, "sitemap")
                self.assertTrue(is_detail(ad, source))
                self.assertFalse(is_detail(listing, source))


class JudoRelaunchTest(unittest.TestCase):
    """JUDO seit 08.12.2026: TYPO3-Sitemap-Index, Arbeitgeber nur als @id-Verweis im @graph."""
    INDEX = ('<?xml version="1.0" encoding="UTF-8"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
             '<sitemap><loc>https://www.judo.eu/sitemap.xml?tx_seo%5Bsitemap%5D=jobs&amp;cHash=abc</loc></sitemap>'
             '<sitemap><loc>https://www.judo.eu/sitemap.xml?tx_seo%5Bsitemap%5D=pages&amp;cHash=def</loc></sitemap>'
             '</sitemapindex>')
    AD = "https://www.judo.eu/jobs-list/detail/versandmitarbeiter-m-w-d"
    JOBS = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f'<url><loc>{AD}</loc></url></urlset>')
    PAGES = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
             '<url><loc>https://www.judo.eu/karriere</loc></url></urlset>')
    HTML = ('<script type="application/ld+json">{"@context":"https://schema.org","@graph":['
            '{"@type":"JobPosting","@id":"' + AD + '#jobPosting","url":"' + AD + '","title":"Versandmitarbeiter (m/w/d)",'
            '"jobLocation":{"@type":"Place","address":{"@type":"PostalAddress","postalCode":"71522",'
            '"addressLocality":"Backnang-Waldrems","addressCountry":"DE"}},"datePosted":"2026-12-08T08:12:04+01:00",'
            '"hiringOrganization":{"@id":"https://www.judo.eu/#organization"}},'
            '{"@type":"Organization","@id":"https://www.judo.eu/#organization","name":"JUDO Wasseraufbereitung GmbH"}'
            ']}</script>')

    def test_jobs_part_of_the_index_and_organization_reference(self):
        source = registry()["judo"]
        self.assertEqual(source.adapter, "sitemap")

        def get(raw, src, **options):
            if raw == source.api:
                return raw, self.INDEX
            if "sitemap%5D=jobs" in raw:
                return raw, self.JOBS
            if "sitemap%5D=pages" in raw:
                return raw, self.PAGES
            return raw, self.HTML

        report = {"filtered": 0, "kept": 0}
        jobs = list(adapter_jobs(source, SimpleNamespace(q="", location="", max_details=10), get, report))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["company"], "JUDO Wasseraufbereitung GmbH")
        self.assertEqual(jobs[0]["location"], "71522 Backnang-Waldrems DE")
        self.assertEqual(report["matched"], 1)

    def test_a_reference_to_a_missing_or_foreign_node_gives_no_employer(self):
        from extraction import extract
        source = registry()["judo"]
        for html in [self.HTML.replace('"name":"JUDO Wasseraufbereitung GmbH"', '"name":"Andere GmbH"'),
                     self.HTML.replace('"@id":"https://www.judo.eu/#organization","name"', '"@id":"x","name"')]:
            self.assertIsNone(extract(html, self.AD, source))
