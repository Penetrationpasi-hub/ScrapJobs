"""Stadt Backnang über INTERAMT: Trefferliste einer Behörde mit „mehr laden“ (Wicket, Sitzungs-Cookie) und Einzelanzeigen."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import crawler
from interamt_adapter import details, german_date, load_more, posting, result_rows
from sources import registry

APP = "https://interamt.de/koop/app/"
LIST = APP + "trefferliste?behoerdenname=Backnang"


def row(ident, title, authority="Stadt Backnang", place="71522 Backnang", posted="10.12.2026", until="07.01.2099"):
    return (f'<tr class="ia-e-table__row"><td class="ia-e-table__col" data-field="StellenangebotId" data-label="ID">'
            f'<a rel="edit" class="ia-e-link" href="./trefferliste?0-1.-x-editLink&amp;behoerdenname=Backnang">'
            f'<span>{ident}</span><span class="ia-sr-only">Stellenausschreibung öffnen</span></a></td>'
            f'<td class="ia-e-table__col" data-field="Behoerde">{authority}</td>'
            f'<td class="ia-e-table__col" data-field="Stellenbezeichnung">{title}</td>'
            f'<td class="ia-e-table__col" data-field="PLZOrte">{place}</td>'
            f'<td class="ia-e-table__col" data-field="Von">{posted}</td>'
            f'<td class="ia-e-table__col" data-field="Bewerbungsfrist">{until}</td></tr>')


MORE = ("trefferliste?0-1.0-tabTwoContentContainer-twoContent-1-item-table-bottomToolbars-toolbars-1-container-"
        "loadMoreLink&behoerdenname=Backnang")


def result_page(*rows, more=False, found=None):
    button = ('<tfoot><tr><td><button class="ia-e-button ia-m-searchresults__btn-load" id="id1">mehr laden</button>'
              '</td></tr></tfoot>') if more else ""
    script = f'<script>Wicket.Ajax.ajax({{"u":"./{MORE}","c":"id1","e":"click","pd":true}});</script>' if more else ""
    return (f"<html><body><main>Trefferliste {found if found is not None else len(rows)} Angebote gefunden"
            f"<table><tbody>{''.join(rows)}</tbody>{button}</table></main>{script}</body></html>")


def item(term, value):
    return (f'<div class="ia-m-desc-list__item"><dt class="ia-m-desc-list__term">{term}</dt>'
            f'<dd class="ia-m-desc-list__descr">{value}</dd></div>')


def detail_page(ident, title, authority="Stadt Backnang", until="07.01.2099", text=None):
    text = text or (f"<h2><strong>{title}</strong></h2><p>Für unser Hochbauamt suchen wir eine engagierte Persönlichkeit. "
                    "Wir bieten ein unbefristetes Arbeitsverhältnis nach TVöD.</p>")
    return ('<html><body><main><div id="ia-tab-primary" class="ia-content"><h2>Stellenbeschreibung</h2>'
            f'<div class="ia-e-richtext ia-h-space--top-l">{text}</div></div>'
            '<aside id="ia-tab-secondary"><dl class="ia-m-desc-list">'
            + item("INTERAMT Angebots-ID", ident) + item("Stellenbezeichnung", title) + item("Behörde", authority)
            + item("Einsatzort Straße", "Am Rathaus 1") + item("Einsatzort PLZ / Ort", "71522 Backnang")
            + item("Teilzeit / Vollzeit", "Vollzeit") + item("Bewerbungsfrist", until)
            + "</dl></aside></main></body></html>")


GONE_PAGE = ("<html><body><main><h1>Stellenangebot</h1>Das Stellenangebot ist nicht (mehr) ausgeschrieben und steht "
             "daher nicht zur Verfügung.</main></body></html>")

FIRST = result_page(row(1520470, "Schulhausmeister/in (m/w/d)"), row(1519040, "Baukontrolleur/in (m/w/d)"),
                    row(1500001, "Sachbearbeiter (m/w/d)", authority="Landratsamt Rems-Murr-Kreis, Außenstelle Backnang"),
                    more=True, found=5)
SECOND = result_page(row(1520470, "Schulhausmeister/in (m/w/d)"), row(1519040, "Baukontrolleur/in (m/w/d)"),
                     row(1500001, "Sachbearbeiter (m/w/d)", authority="Landratsamt Rems-Murr-Kreis, Außenstelle Backnang"),
                     row(1450025, "Ausbildung 2027 - Erzieher/in (m/w/d)"),
                     row(1400000, "Alte Stelle (m/w/d)", until="01.01.2020"), found=5)
DETAILS = {
    "1520470": detail_page("1520470", "Schulhausmeister/in (m/w/d)"),
    "1519040": detail_page("1519040", "Baukontrolleur/in (m/w/d)"),
    "1450025": GONE_PAGE,
    "1400000": detail_page("1400000", "Alte Stelle (m/w/d)", until="01.01.2020"),
}


class Fake:
    fetched = []
    pages = {}

    def __init__(self, budget):
        self.budget, self.last = budget, {}

    def get(self, raw, hosts, authorize=None, **kw):
        if raw.endswith("/robots.txt"):
            return raw, "User-agent: *\nDisallow: /cms/\n"
        if authorize:
            authorize(raw)
        Fake.fetched.append((raw, dict(kw)))
        cookies = kw.get("cookies")
        if raw == LIST:
            if cookies is not None:
                cookies["JSESSIONID"] = "ABC123"
            return APP + "trefferliste?0&behoerdenname=Backnang", Fake.pages.get("list", FIRST)
        if raw == APP + MORE:
            # Ohne Sitzung kennt Wicket die Seite nicht und liefert wieder nur die erste Liste.
            if not cookies or cookies.get("JSESSIONID") != "ABC123":
                return APP + "trefferliste?1&behoerdenname=Backnang", FIRST
            return APP + "trefferliste?2&behoerdenname=Backnang", Fake.pages.get("more", SECOND)
        ident = raw.rsplit("=", 1)[1]
        return APP + "stelle?0&id=" + ident, DETAILS[ident]


def run(q="", **pages):
    Fake.fetched, Fake.pages = [], pages
    req = SimpleNamespace(q=q, location="", radius_km=25, sources=["stadt_backnang"])
    with mock.patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "stadt_backnang"}):
        return crawler.crawl(req, Fake)


class InteramtParsingTest(unittest.TestCase):
    def test_rows_and_load_more_link(self):
        rows = result_rows(FIRST)
        self.assertEqual([r["id"] for r in rows], ["1520470", "1519040", "1500001"])
        self.assertEqual(rows[0]["Behoerde"], "Stadt Backnang")
        self.assertEqual(rows[0]["Bewerbungsfrist"], "07.01.2099")
        self.assertEqual(load_more(FIRST), APP + MORE)
        self.assertIsNone(load_more(SECOND))

    def test_details_and_posting(self):
        facts, text = details(DETAILS["1520470"])
        self.assertEqual(facts["Behörde"], "Stadt Backnang")
        self.assertIn("Hochbauamt", text)
        data = posting("1520470", result_rows(FIRST)[0], facts, text)
        self.assertEqual(data["url"], APP + "stelle?id=1520470")
        self.assertEqual(data["jobLocation"]["address"],
                         {"addressCountry": "DE", "postalCode": "71522", "addressLocality": "Backnang", "streetAddress": "Am Rathaus 1"})
        self.assertEqual((data["datePosted"], data["validThrough"]), ("2026-12-10", "2099-01-07T23:59:59+01:00"))

    def test_dates(self):
        self.assertEqual(german_date("baldmöglichst", end_of_day=True), "")
        self.assertEqual(german_date("31.02.2027"), "")


class InteramtCrawlTest(unittest.TestCase):
    def test_reads_all_rows_of_the_authority_with_session_and_drops_expired(self):
        result = run()
        report = result["sources"][0]
        self.assertEqual(report["status"], "done")
        jobs = {j["title"]: j for j in result["jobs"]}
        self.assertEqual(sorted(jobs), ["Baukontrolleur/in (m/w/d)", "Schulhausmeister/in (m/w/d)"])
        first = jobs["Schulhausmeister/in (m/w/d)"]
        self.assertEqual((first["company"], first["url"], first["posted"]),
                         ("Stadt Backnang", APP + "stelle?id=1520470", "2026-12-10"))
        self.assertIn("Backnang", first["location"])
        # Landratsamt (andere Behörde) wird nicht abgerufen; beendete und abgelaufene Anzeigen zählen als verworfen.
        fetched = [raw for raw, _ in Fake.fetched]
        self.assertNotIn(APP + "stelle?id=1500001", fetched)
        self.assertEqual(report["filtered"], 2)
        self.assertEqual(fetched[:2], [LIST, APP + MORE])
        self.assertTrue(all("cookies" in options for _, options in Fake.fetched))
        self.assertIn("5 Treffer", report["detail"])

    def test_search_term_filters(self):
        result = run("Baukontrolleur")
        self.assertEqual([j["title"] for j in result["jobs"]], ["Baukontrolleur/in (m/w/d)"])

    def test_load_more_limit_marks_incomplete(self):
        Fake.fetched, Fake.pages = [], {}
        req = SimpleNamespace(q="", location="", radius_km=25, sources=["stadt_backnang"], max_pages=0)
        with mock.patch.dict(os.environ, {"SCRAPLING_APPROVED_SOURCES": "stadt_backnang"}):
            result = crawler.crawl(req, Fake)
        self.assertEqual(result["sources"][0]["status"], "incomplete")
        self.assertEqual(len(result["jobs"]), 2)

    def test_page_without_result_table_is_reported(self):
        result = run(list="<html><body>Wartungsarbeiten</body></html>")
        self.assertEqual(result["sources"][0]["status"], "unsupported")
        self.assertIn("keine Trefferliste", result["sources"][0]["detail"])

    def test_empty_result_list_is_not_an_error(self):
        result = run(list=result_page(found=0))
        self.assertEqual((result["sources"][0]["status"], result["jobs"]), ("done", []))

    def test_registry_binding(self):
        source = registry()["stadt_backnang"]
        self.assertEqual((source.adapter, source.hosts, source.company_pattern),
                         ("interamt", ("interamt.de",), "^Stadt Backnang$"))


if __name__ == "__main__":
    unittest.main()
