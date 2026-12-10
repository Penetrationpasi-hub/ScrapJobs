"""Prueft den letzten Lauf in laeufe.csv: jede Quelle ohne Stellen macht den Lauf rot.

    python pruefen.py ../laeufe.csv ohne_stellen_ok.json

Quellen auf der Ausnahmeliste (dauerhaft nicht lauffaehig) zaehlen nicht.
Liefert eine Ausnahme-Quelle wieder Stellen, kommt ein Hinweis, sie von der
Liste zu streichen. Die Tabelle landet in $GITHUB_STEP_SUMMARY.
Exit 1, wenn eine nicht ausgenommene Quelle keine Stellen geliefert hat.
Ausnahme: Ausfaelle des Anbieters (upstream_error/robots_unavailable/network_error/timeout/incomplete) bei einer Quelle,
die im Lauf davor Stellen hatte, sind nur eine Warnung - der Katalog behaelt ihre Stellen ohnehin.
Eine Boerse des Jobiqo-Netzes mit 0 Stellen, deren Anzeigen alle schon eine andere Netz-Boerse geliefert hat
(Detail "schon über andere Jobiqo-Börse"), ist kein Fehler.
"""
import csv
import json
import os
import sys


def lies(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


VORUEBERGEHEND = {"upstream_error", "robots_unavailable", "network_error", "timeout", "incomplete"}
# Wie batch.JOBIQO_DUPLICATES (hier nicht importiert: pruefen.py braucht keine Scraping-Abhaengigkeiten).
JOBIQO_DOPPELT = "schon über andere Jobiqo-Börse"


def vorher_stellen(rows, quelle, lauf):
    """Hatte die Quelle im juengsten frueheren Lauf Stellen?"""
    frueher = [r for r in rows if r["quelle"] == quelle and r["lauf"] < lauf]
    if not frueher:
        return False
    return int(max(frueher, key=lambda r: r["lauf"])["stellen_lauf"] or 0) > 0


def pruefe(rows, ausnahmen):
    """-> (fehler, entbehrlich, laufzeit, warnungen). Nur die Zeilen des juengsten Laufs zaehlen."""
    if not rows:
        return [], [], None, []
    lauf = max(r["lauf"] for r in rows)
    jetzt = [r for r in rows if r["lauf"] == lauf]
    fehler, entbehrlich, warnungen = [], [], []
    for r in sorted(jetzt, key=lambda r: r["label"].casefold()):
        leer = int(r["stellen_lauf"] or 0) == 0
        if leer and r["status"] == "done" and JOBIQO_DOPPELT in (r["detail"] or ""):
            continue
        if leer and r["quelle"] not in ausnahmen:
            if r["status"] in VORUEBERGEHEND and vorher_stellen(rows, r["quelle"], lauf):
                warnungen.append(r)
            else:
                fehler.append(r)
        elif not leer and r["quelle"] in ausnahmen:
            entbehrlich.append(r)
    return fehler, entbehrlich, lauf, warnungen


def abgeschnitten(rows):
    """Quellen des juengsten Laufs, die Stellen geliefert haben, aber vor dem Ende ins Zeitbudget liefen."""
    if not rows:
        return []
    lauf = max(r["lauf"] for r in rows)
    return [r for r in rows if r["lauf"] == lauf
            and ("timeout nach" in (r["detail"] or "") or "Seitengrenze" in (r["detail"] or ""))]


def eingebrochen(rows, anteil=0.5, mindestens=10, vergleich=5):
    """Quellen des juengsten Laufs mit Stellen, aber weniger als `anteil` des Medians der letzten Laeufe.

    Faengt stille Ausfaelle ab (Anbieter liefert nur noch einen Teil, Seitenwechsel greift nicht mehr), die als
    `done` mit Stellen durchrutschen. Nur Warnung: der Rueckgang kann echt sein. -> [(zeile, median)]
    """
    if not rows:
        return []
    lauf = max(r["lauf"] for r in rows)
    treffer = []
    for r in (r for r in rows if r["lauf"] == lauf):
        n = int(r["stellen_lauf"] or 0)
        if n == 0:
            continue  # leer meldet pruefe()
        frueher = sorted((x for x in rows if x["quelle"] == r["quelle"] and x["lauf"] < lauf
                          and x["status"] == "done" and int(x["stellen_lauf"] or 0) > 0),
                         key=lambda x: x["lauf"])[-vergleich:]
        if len(frueher) < 3:
            continue
        werte = sorted(int(x["stellen_lauf"]) for x in frueher)
        median = werte[len(werte) // 2]
        if median >= mindestens and n < median * anteil:
            treffer.append((r, median))
    return sorted(treffer, key=lambda t: t[0]["label"].casefold())


def seit(rows, quelle):
    """Laeufe ohne Ergebnis in Folge (neueste zuerst gezaehlt)."""
    n = 0
    for r in sorted((r for r in rows if r["quelle"] == quelle), key=lambda r: r["lauf"], reverse=True):
        if int(r["stellen_lauf"] or 0) != 0:
            break
        n += 1
    return n


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    rows = lies(argv[0] if argv else "../laeufe.csv")
    with open(argv[1] if len(argv) > 1 else "ohne_stellen_ok.json", encoding="utf-8") as fh:
        ausnahmen = json.load(fh)
    fehler, entbehrlich, lauf, warnungen = pruefe(rows, ausnahmen)
    if lauf is None:
        print("::warning::laeufe.csv ist leer, nichts zu prüfen.")
        return 0
    for r in fehler:
        print(f"::error::{r['label']} ({r['quelle']}, Adapter {r['adapter']}): "
              f"{r['status']}, 0 Stellen{' - ' + r['detail'] if r['detail'] else ''}")
    for r in warnungen:
        print(f"::warning::{r['label']} ({r['quelle']}): {r['status']}"
              f"{' - ' + r['detail'] if r['detail'] else ''} - Anbieter vorübergehend nicht erreichbar, Stellen aus dem Vorlauf bleiben.")
    for r in entbehrlich:
        print(f"::notice::{r['label']} liefert wieder Stellen - aus ohne_stellen_ok.json streichen.")
    teilweise = abgeschnitten(rows)
    for r in teilweise:
        print(f"::warning::{r['label']} ({r['quelle']}) nicht vollständig gelesen: {r['detail']} - "
              f"Zeitbudget (SLOW_SOURCES) bzw. Seitengrenze (SOURCE_PAGES) in batch.py prüfen.")
    einbruch = eingebrochen(rows)
    for r, median in einbruch:
        print(f"::warning::{r['label']} ({r['quelle']}): nur {r['stellen_lauf']} Stellen, zuletzt meist {median} - "
              f"Quelle prüfen (Seitenwechsel, Schnittstelle, Filter).")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"## Quellen ohne Stellen (Lauf {lauf[:16].replace('T', ' ')} UTC)\n\n")
            if fehler:
                fh.write("| Arbeitgeber | Schlüssel | Adapter | Status | Läufe in Folge | Detail |\n|---|---|---|---|---|---|\n")
                for r in fehler:
                    fh.write(f"| {r['label']} | {r['quelle']} | {r['adapter']} | {r['status']} | "
                             f"{seit(rows, r['quelle'])} | {r['detail']} |\n")
            else:
                fh.write("Alle Quellen außerhalb der Ausnahmeliste haben Stellen geliefert.\n")
            if warnungen:
                fh.write("\nVorübergehend nicht erreichbar (nur Warnung): " + ", ".join(r["quelle"] for r in warnungen) + "\n")
            if entbehrlich:
                fh.write("\nVon der Ausnahmeliste streichen: " + ", ".join(r["quelle"] for r in entbehrlich) + "\n")
            if einbruch:
                fh.write("\nDeutlich weniger Stellen als sonst (nur Warnung): "
                         + ", ".join(f"{r['quelle']} ({r['stellen_lauf']} statt meist {median})" for r, median in einbruch) + "\n")
            if teilweise:
                fh.write("\nNicht vollständig gelesen (Zeitbudget, nur Warnung): "
                         + ", ".join(f"{r['quelle']} ({r['stellen_lauf']} Stellen)" for r in teilweise) + "\n")
    print(f"{len(fehler)} Quelle(n) ohne Stellen (ohne Ausnahmen).")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
