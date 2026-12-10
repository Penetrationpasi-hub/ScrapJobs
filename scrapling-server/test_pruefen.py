import json
import unittest
from pathlib import Path

import pruefen
from sources import registry


def zeile(lauf, quelle, status="done", n=3, label=None):
    return {"lauf": lauf, "datum": lauf[:10], "quelle": quelle, "label": label or quelle, "adapter": "html",
            "status": status, "stellen_lauf": str(n), "neu": "0", "im_katalog": str(n), "detail": ""}


class PruefenTest(unittest.TestCase):
    def test_nur_juengster_lauf_und_ausnahmen(self):
        rows = [zeile("2026-11-17T10:00:00", "a", "timeout", 0), zeile("2026-11-17T10:00:00", "b"),
                zeile("2026-11-18T10:00:00", "a"), zeile("2026-11-18T10:00:00", "b", "network_error", 0),
                zeile("2026-11-18T10:00:00", "c", "unsupported", 0), zeile("2026-11-18T10:00:00", "d"),
                zeile("2026-11-18T10:00:00", "e", "network_error", 0)]
        fehler, entbehrlich, lauf, warnungen = pruefen.pruefe(rows, {"c": "x", "d": "x"})
        self.assertEqual([r["quelle"] for r in fehler], ["e"])  # nie Stellen gehabt: echter Fehler
        self.assertEqual([r["quelle"] for r in warnungen], ["b"])  # Anbieter-Ausfall, Vorlauf hatte Stellen
        self.assertEqual([r["quelle"] for r in entbehrlich], ["d"])
        self.assertEqual(lauf, "2026-11-18T10:00:00")

    def test_jobiqo_boerse_nur_mit_bekannten_anzeigen_ist_kein_fehler(self):
        row = {**zeile("2026-12-05T10:00:00", "jobs_bb", "done", 0), "detail": "0 neu, 12 schon über andere Jobiqo-Börse"}
        self.assertEqual(pruefen.pruefe([row], {})[0], [])

    def test_done_ohne_stellen_ist_fehler(self):
        fehler, _, _, _ = pruefen.pruefe([zeile("2026-11-18T10:00:00", "a", "done", 0)], {})
        self.assertEqual(len(fehler), 1)

    def test_unsupported_ist_auch_nach_stellen_ein_fehler(self):
        rows = [zeile("2026-11-17T1", "a"), zeile("2026-11-18T1", "a", "unsupported", 0)]
        fehler, _, _, warnungen = pruefen.pruefe(rows, {})
        self.assertEqual(([r["quelle"] for r in fehler], warnungen), (["a"], []))

    def test_unvollstaendig_ohne_stellen_warnt_nur_nach_frueheren_stellen(self):
        rows = [zeile("2026-11-17T1", "a"), zeile("2026-11-18T1", "a", "incomplete", 0),
                zeile("2026-11-18T1", "b", "incomplete", 0)]
        fehler, _, _, warnungen = pruefen.pruefe(rows, {})
        self.assertEqual(([r["quelle"] for r in fehler], [r["quelle"] for r in warnungen]), (["b"], ["a"]))

    def test_abgeschnittene_quelle_wird_gemeldet(self):
        alt = zeile("2026-11-17T1", "a")
        alt["detail"] = "teilweise: a timeout nach 99 Stellen"
        neu, sauber = zeile("2026-11-18T1", "a", n=136), zeile("2026-11-18T1", "b")
        neu["detail"] = "teilweise: a timeout nach 136 Stellen"
        self.assertEqual([r["quelle"] for r in pruefen.abgeschnitten([alt, neu, sauber])], ["a"])
        self.assertEqual(pruefen.abgeschnitten([alt, zeile("2026-11-18T1", "a")]), [])
        fehler, _, _, _ = pruefen.pruefe([neu], {})
        self.assertEqual(fehler, [])  # nur Warnung, kein roter Lauf

    def test_einbruch_gegen_den_median_der_letzten_laeufe(self):
        rows = []
        for tag, (a, b, c) in enumerate([(155, 20, 8), (160, 22, 8), (150, 21, 8), (155, 20, 8)]):
            lauf = f"2026-12-0{tag + 1}T10"
            rows += [zeile(lauf, "a", n=a), zeile(lauf, "b", n=b), zeile(lauf, "c", n=c)]
        lauf = "2026-12-05T10"
        rows += [zeile(lauf, "a", n=28), zeile(lauf, "b", n=11), zeile(lauf, "c", n=2)]
        # a: 28 < 155/2 -> Warnung; b: 11 >= 21/2 -> keine; c: zu klein fuer eine Aussage
        self.assertEqual([(r["quelle"], m) for r, m in pruefen.eingebrochen(rows)], [("a", 155)])
        # zu wenig Vorlaeufe: keine Aussage
        self.assertEqual(pruefen.eingebrochen(rows[-6:]), [])

    def test_laeufe_in_folge(self):
        rows = [zeile("2026-11-16T1", "a"), zeile("2026-11-17T1", "a", "timeout", 0), zeile("2026-11-18T1", "a", "timeout", 0)]
        self.assertEqual(pruefen.seit(rows, "a"), 2)

    def test_ausnahmeliste_nennt_nur_bekannte_quellen(self):
        ausnahmen = json.loads(Path(__file__).with_name("ohne_stellen_ok.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(set(ausnahmen) - set(registry())), [])


if __name__ == "__main__":
    unittest.main()
