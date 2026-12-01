"""Distances for place texts in result lists (same data and rules as netlify/lib/umkreis.mjs).

Only used to decide which listed ads are worth a detail request; the exact radius check still happens
on the verified JobPosting location downstream.
"""
import math
import re
from functools import lru_cache
from pathlib import Path

REGION_WORDS = {
    "badenwuerttemberg", "bayern", "brandenburg", "hessen", "mecklenburgvorpommern", "niedersachsen",
    "nordrheinwestfalen", "rheinlandpfalz", "saarland", "sachsen", "sachsenanhalt", "schleswigholstein",
    "thueringen", "wuerttemberg", "de", "deu", "deutschland", "germany",
}


def norm(text):
    value = text.lower()
    for char, replacement in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(char, replacement)
    return re.sub(r"[^a-z0-9]+", "", value)


@lru_cache(maxsize=1)
def data():
    folder = Path(__file__).parent
    plz = {}
    for line in (folder / "plz_de.txt").read_text(encoding="utf-8").splitlines():
        code, lat, lon = line.split("|")
        plz[code] = (float(lat), float(lon))
    by_key = {}
    for line in (folder / "orte_de.txt").read_text(encoding="utf-8").splitlines():
        name, population, codes, *rest = line.split("|")
        points = [plz[code] for code in codes.split(" ") if code in plz]
        if not points:
            continue
        ort = {"name": name, "population": int(population or 0), "points": points, "codes": codes.split(" ")}
        for key in {norm(name), norm(rest[0] if rest and rest[0] else name)}:
            by_key.setdefault(key, []).append(ort)
    return plz, by_key


def name_for_postcode(code):
    """Größter Ort mit dieser Postleitzahl, None wenn unbekannt."""
    _, by_key = data()
    best = None
    for orte in by_key.values():
        for ort in orte:
            if code in ort["codes"] and (best is None or ort["population"] > best["population"]):
                best = ort
    return best["name"] if best else None


def km(a, b):
    rad = math.pi / 180
    d_lat, d_lon = (b[0] - a[0]) * rad, (b[1] - a[1]) * rad
    h = math.sin(d_lat / 2) ** 2 + math.cos(a[0] * rad) * math.cos(b[0] * rad) * math.sin(d_lon / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def resolve(text):
    """Text → list of points ([one] for a postcode, all postcodes of a municipality otherwise) or None."""
    text = (text or "").strip()
    if not text:
        return None
    plz, by_key = data()
    if code := re.search(r"\b\d{5}\b", text):
        return [plz[code.group(0)]] if code.group(0) in plz else None
    name = text.split(",")[0].strip()
    candidates = by_key.get(norm(name), [])
    exact = [ort for ort in candidates if ort["name"].lower() == name.lower()]
    pool = exact or candidates
    return max(pool, key=lambda ort: ort["population"])["points"] if pool else None


# Bezugspunkt für gleichnamige Orte ohne klaren Favoriten (Waiblingen, PLZ 71332).
ANCHOR = (48.8309, 9.3163)
CLUSTER_KM = 30


def clusters(points, link_km=CLUSTER_KM):
    """Gruppiert Punkte (Single-Linkage): gleichnamige Orte weit voneinander landen in getrennten Gruppen."""
    groups = []
    for point in points:
        near = [group for group in groups if any(km(point, other) <= link_km for other in group)]
        merged = [point]
        for group in near:
            merged.extend(group)
            groups.remove(group)
        groups.append(merged)
    return groups


def mean(points):
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def center(text):
    """Mittelpunkt des Ortes. Bei gleichnamigen Orten weit auseinander (Schorndorf, Leonberg, Lorch …) zählt nur
    eine Gruppe: die mit den meisten Postleitzahlen, bei Gleichstand die dem Anker Waiblingen nächste.
    Ein Mittelwert über mehrere Gruppen läge sonst mitten im Nirgendwo."""
    points = resolve(text)
    if not points:
        return None
    groups = clusters(points)
    if len(groups) > 1:
        points = min(groups, key=lambda group: (-len(group), km(ANCHOR, mean(group))))
    return mean(points)


def distance_km(origin, place_text):
    """Distance to the nearest site named in the text, None if no site can be resolved."""
    text = re.sub(r"\([^)]*\)", " ", place_text or "")
    best = None
    for site in (part.strip() for part in re.split(r"\s/\s|[;|]", text)):
        if not site:
            continue
        if re.search(r"\b\d{5}\b", site):
            candidates = [site]
        else:
            candidates = []
            for part in re.split(r"[,/]|\s[-–]\s", site):
                words = part.strip().split()
                # Gekürzte Postleitzahlen in Teasern („71 Leutenbach“) sind kein Ortsname.
                while words and re.fullmatch(r"\d{1,4}", words[0]):
                    words.pop(0)
                while words and norm(words[-1]) in REGION_WORDS:
                    words.pop()
                joined = " ".join(words)
                if joined and norm(joined) not in REGION_WORDS:
                    candidates.append(joined)
        for candidate in candidates:
            points = resolve(candidate)
            if points:
                distance = min(km(origin, point) for point in points)
                best = distance if best is None else min(best, distance)
    return best


def distance_km_loose(origin, place_text):
    """Wie distance_km, mit Rückfall auf einzelne Wörter („Winnenden BW DE“, Trabajos
    „Waiblingen Rems-Murr-Kreis; Region Stuttgart, …“); None, wenn kein Ort erkennbar ist."""
    distance = distance_km(origin, place_text)
    if distance is not None:
        return distance
    found = [distance_km(origin, word) for word in re.findall(r"[A-ZÄÖÜ][\wäöüß.-]{2,}", place_text or "")
             if norm(word) not in REGION_WORDS]
    found = [value for value in found if value is not None]
    return min(found) if found else None


def in_range(origin, place_text, radius_km):
    """True/False when the listed place can be resolved, None when unknown or multi-site ("…+")."""
    text = (place_text or "").strip()
    if not text or text.endswith("+"):
        return None
    distance = distance_km(origin, text)
    return None if distance is None else distance <= radius_km
