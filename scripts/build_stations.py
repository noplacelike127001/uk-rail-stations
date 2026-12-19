#!/usr/bin/env python3
"""Build UK National Rail station lists by region from DfT NaPTAN + NPTG.

Sources (Department for Transport, Open Government Licence v3.0):
  - NaPTAN rail stations (ATCO area 910), XML: holds the CRS code (CrsRef)
  - NPTG localities (CSV) and NPTG regions/areas/districts (XML)

Outputs (in the repo root):
  data/regions.json                 choices for the widget's Region setting
  data/stations/<region>.json       [{"value": "TWI", "label": "Twickenham"}, ...]
  data/stations/all.json            every station in Great Britain
  data/stations.csv                 full table: crs, name, region, area, district, lat, lon
  last-checked.json                 when the job last ran and what it found

Only the Python standard library is used. Nothing is written unless all sanity
checks pass, so a bad download never replaces good data.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone

API = "https://naptan.api.dft.gov.uk/v1"
URL_RAIL_XML = f"{API}/access-nodes?dataFormat=xml&atcoAreaCodes=910"
URL_NPTG_XML = f"{API}/nptg"
URL_LOCALITIES_CSV = f"{API}/nptg/localities"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
STATIONS_DIR = os.path.join(DATA, "stations")

# Sanity checks: the job refuses to publish if any of these fail.
MIN_TOTAL_STATIONS = 2000
MIN_STATIONS_PER_REGION = 20
MAX_LOCATION_FALLBACKS = 25
MUST_HAVE = {"TWI": "london", "WAT": "london", "EDB": "scotland", "CDF": "wales"}

USER_AGENT = "uk-rail-stations/1.0 (+https://github.com/noplacelike127001/uk-rail-stations)"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=300) as resp:
        if resp.status != 200:
            raise RuntimeError(f"{url} returned HTTP {resp.status}")
        return resp.read()


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def child_text(el: ET.Element, name: str) -> str | None:
    for c in el:
        if local(c.tag) == name:
            return (c.text or "").strip() or None
    return None


def first_text(el: ET.Element, name: str) -> str | None:
    for c in el.iter():
        if local(c.tag) == name:
            return (c.text or "").strip() or None
    return None


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def clean_name(name: str) -> str:
    name = re.sub(r"\s+Rail(way)? Station$", "", name.strip())
    name = re.sub(r"\s+Station$", "", name)
    return name.strip()


def parse_nptg(xml_bytes: bytes):
    """Return {admin_area_code: (region_name, area_name)} and {district_code: name}."""
    areas: dict[str, tuple[str, str]] = {}
    districts: dict[str, str] = {}
    for _, el in ET.iterparse(io.BytesIO(xml_bytes)):
        if local(el.tag) != "Region":
            continue
        region_name = child_text(el, "Name")
        for aa in el.iter():
            if local(aa.tag) != "AdministrativeArea":
                continue
            code = child_text(aa, "AdministrativeAreaCode")
            if code:
                areas[code] = (region_name, child_text(aa, "Name"))
            for nd in aa.iter():
                if local(nd.tag) == "NptgDistrict":
                    dc = child_text(nd, "NptgDistrictCode")
                    if dc:
                        districts[dc] = child_text(nd, "Name")
        el.clear()
    return areas, districts


def parse_localities(csv_bytes: bytes):
    """Return {locality_code: (admin_area_code, district_code)}."""
    out = {}
    reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig")))
    for row in reader:
        out[row["NptgLocalityCode"]] = (row["AdministrativeAreaCode"], row["NptgDistrictCode"])
    return out


def parse_rail(xml_bytes: bytes):
    """Return a list of active rail stop points that have a CRS code."""
    stops = []
    for _, el in ET.iterparse(io.BytesIO(xml_bytes)):
        if local(el.tag) != "StopPoint":
            continue
        if el.get("Status", "active") == "active":
            crs = first_text(el, "CrsRef")
            if crs:
                name = first_text(el, "StationName") or first_text(el, "CommonName") or crs
                lat = first_text(el, "Latitude")
                lon = first_text(el, "Longitude")
                stops.append(
                    {
                        "crs": crs.upper(),
                        "name": clean_name(name),
                        "locality": first_text(el, "NptgLocalityRef"),
                        "lat": float(lat) if lat else None,
                        "lon": float(lon) if lon else None,
                    }
                )
        el.clear()
    return stops


def distance_km(a, b) -> float:
    if None in (a["lat"], a["lon"], b["lat"], b["lon"]):
        return math.inf
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def build():
    print("Downloading NaPTAN rail stations (XML)...", flush=True)
    rail = parse_rail(fetch(URL_RAIL_XML))
    print("Downloading NPTG (regions, areas, districts)...", flush=True)
    areas, districts = parse_nptg(fetch(URL_NPTG_XML))
    print("Downloading NPTG localities...", flush=True)
    localities = parse_localities(fetch(URL_LOCALITIES_CSV))
    print(f"Active rail stop points with a CRS code: {len(rail)}")

    # One entry per CRS code. Some stations have several stop points (e.g. High
    # Level / Low Level, Richmond NLL); prefer the name without such a part
    # marker, then the shortest, which is the main station name.
    part_marker = re.compile(r"\b(NLL|High Level|Low Level|Loop Line|HL|LL)\b", re.I)

    def name_rank(s):
        return (bool(part_marker.search(s["name"])), len(s["name"]), s["name"])

    by_crs: dict[str, dict] = {}
    for s in rail:
        cur = by_crs.get(s["crs"])
        if cur is None or name_rank(s) < name_rank(cur):
            by_crs[s["crs"]] = s

    # Entries without map coordinates are extra Elizabeth line codes (e.g. LSX
    # for Liverpool Street, PDX for Paddington) that the Live Departure Board
    # rejects with HTTP 400, so they are left out.
    no_location = sorted(f"{s['crs']} {s['name']}" for s in by_crs.values() if s["lat"] is None or s["lon"] is None)
    by_crs = {crs: s for crs, s in by_crs.items() if s["lat"] is not None and s["lon"] is not None}

    stations = []
    for s in by_crs.values():
        loc = localities.get(s["locality"] or "")
        area = areas.get(loc[0]) if loc else None
        s["region"], s["area"] = area if area else (None, None)
        s["district"] = districts.get(loc[1]) if loc else None
        s["fallback"] = False
        stations.append(s)

    # A few stations point at a locality missing from the NPTG extract. Give
    # them the region/area of the nearest station that does have one.
    located = [s for s in stations if s["region"]]
    fallbacks = []
    for s in stations:
        if s["region"]:
            continue
        nearest = min(located, key=lambda o: distance_km(s, o), default=None)
        if nearest is None or distance_km(s, nearest) == math.inf:
            raise RuntimeError(f"Cannot place station {s['crs']} {s['name']}")
        s["region"], s["area"], s["district"] = nearest["region"], nearest["area"], nearest["district"]
        s["fallback"] = True
        fallbacks.append(f"{s['crs']} {s['name']} -> {s['region']} (near {nearest['name']})")

    # Two different stations can share a display name (e.g. Whitechapel);
    # add the code so the picker shows them apart.
    name_count = Counter(s["name"] for s in stations)
    for s in stations:
        s["label"] = f"{s['name']} ({s['crs']})" if name_count[s["name"]] > 1 else s["name"]

    stations.sort(key=lambda s: (s["label"].lower(), s["crs"]))
    by_region = defaultdict(list)
    for s in stations:
        by_region[slugify(s["region"])].append(s)

    # ---- sanity checks ----
    problems = []
    if len(stations) < MIN_TOTAL_STATIONS:
        problems.append(f"only {len(stations)} stations (expected at least {MIN_TOTAL_STATIONS})")
    for slug, items in by_region.items():
        if len(items) < MIN_STATIONS_PER_REGION:
            problems.append(f"region {slug} has only {len(items)} stations")
    if len(fallbacks) > MAX_LOCATION_FALLBACKS:
        problems.append(f"{len(fallbacks)} stations needed a location fallback")
    for crs, slug in MUST_HAVE.items():
        if crs not in by_crs or slugify(by_crs[crs]["region"] or "") != slug:
            problems.append(f"{crs} missing or not in region {slug}")
    if problems:
        raise RuntimeError("Sanity checks failed: " + "; ".join(problems))

    return stations, by_region, fallbacks, no_location


def write_json(path: str, obj) -> bool:
    """Write JSON only if the content changed. Returns True if the file changed."""
    text = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def write_csv(path: str, stations) -> bool:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["crs", "name", "region", "area", "district", "latitude", "longitude"])
    for s in sorted(stations, key=lambda s: s["crs"]):
        w.writerow([s["crs"], s["name"], s["region"], s["area"] or "", s["district"] or "",
                    s["lat"] if s["lat"] is not None else "", s["lon"] if s["lon"] is not None else ""])
    text = buf.getvalue()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def main() -> int:
    stations, by_region, fallbacks, no_location = build()
    changed = False

    regions = []
    for slug in sorted(by_region, key=lambda k: by_region[k][0]["region"]):
        items = by_region[slug]
        regions.append({"value": slug, "label": f"{items[0]['region']} ({len(items):,} stations)"})
        changed |= write_json(os.path.join(STATIONS_DIR, f"{slug}.json"),
                              [{"value": s["crs"], "label": s["label"]} for s in items])
    regions.append({"value": "all", "label": f"All of Great Britain ({len(stations):,} stations, slower)"})
    changed |= write_json(os.path.join(STATIONS_DIR, "all.json"),
                          [{"value": s["crs"], "label": s["label"]} for s in stations])
    changed |= write_json(os.path.join(DATA, "regions.json"), regions)
    changed |= write_csv(os.path.join(DATA, "stations.csv"), stations)

    # Remove files for regions that no longer exist.
    keep = {f"{slug}.json" for slug in by_region} | {"all.json"}
    for fname in os.listdir(STATIONS_DIR):
        if fname.endswith(".json") and fname not in keep:
            os.remove(os.path.join(STATIONS_DIR, fname))
            changed = True

    summary = {
        "checkedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "dataChanged": changed,
        "stationCount": len(stations),
        "regions": {slug: len(items) for slug, items in sorted(by_region.items())},
        "locationFallbacks": fallbacks,
        "excludedNoLocation": no_location,
        "source": "Department for Transport NaPTAN and NPTG (Open Government Licence v3.0)",
        "sourceUrls": [URL_RAIL_XML, URL_NPTG_XML, URL_LOCALITIES_CSV],
    }
    with open(os.path.join(ROOT, "last-checked.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")

    print(f"Stations: {len(stations)} in {len(by_region)} regions; data changed: {changed}")
    for line in fallbacks:
        print("  location fallback:", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
