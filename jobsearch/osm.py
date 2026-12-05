"""Find local organizations from OpenStreetMap: nonprofits, tech and engineering companies, research groups, museums,
libraries, community and arts centers, makerspaces near your home cities, with their websites.

Source: the public Overpass API (https://wiki.openstreetmap.org/wiki/Overpass_API). Free, no key, no login; map data
(c) OpenStreetMap contributors, ODbL. One query covers the whole home area and is run at most once a week (see
storage.local_repo), well inside the public server's fair-use limits. The query looks up the home cities by name
inside your state, then everything with a website within RADIUS_M of them.

The engine only builds the query and reads the answer; fetching goes through the caller's HTTP client."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

from .local import normalize_url, site_domain

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
RADIUS_M = 5000
TIMEOUT_S = 180

# tag -> (value pattern, label)
OFFICE = {"ngo": "Nonprofit", "association": "Association", "charity": "Nonprofit", "foundation": "Foundation",
          "it": "Tech company", "company": "Company", "engineering": "Engineering firm", "research": "Research",
          "educational_institution": "Education", "architect": "Architecture firm", "consulting": "Consulting"}
AMENITY = {"community_centre": "Community center", "library": "Library", "arts_centre": "Arts center",
           "social_centre": "Community center"}
OTHER = {("tourism", "museum"): "Museum", ("leisure", "hackerspace"): "Makerspace"}
# Kinds worth a cold email about an internship (companies and nonprofits; not library branches or rec centers).
PITCHABLE = {"Nonprofit", "Association", "Foundation", "Tech company", "Company", "Engineering firm", "Research",
             "Architecture firm", "Consulting", "Makerspace", "Museum", "Arts center"}

# Websites that are directories or social profiles, not the organization's own site.
SKIP_DOMAINS = {"facebook.com", "instagram.com", "twitter.com", "x.com", "linkedin.com", "linktr.ee", "yelp.com",
                "exploreminnesota.com", "google.com", "sites.google.com", "youtube.com", "tripadvisor.com", "meetup.com",
                "eventbrite.com", "squareup.com", "wixsite.com", "weebly.com"}


@dataclass
class FoundOrg:
    name: str
    website: str
    kind: str
    city: str = ""
    places: int = 1  # how many map entries share this website (e.g. one library system, many branches)

    @property
    def domain(self) -> str:
        return site_domain(self.website)


def _regex_names(names: list[str]) -> str:
    """Overpass regex alternation of place names, with "St." / "Saint" spelled both ways."""
    out = set()
    for n in names:
        n = n.strip()
        if not n:
            continue
        out.add(n)
        if re.match(r"(?i)st\.? ", n):
            out.add(re.sub(r"(?i)^st\.? ", "Saint ", n))
        if re.match(r"(?i)saint ", n):
            out.add(re.sub(r"(?i)^saint ", "St. ", n))
    return "|".join(sorted(re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\\\1", x) for x in out))


def build_query(state: str, cities: list[str], radius_m: int = RADIUS_M) -> str:
    offices = "|".join(OFFICE)
    amenities = "|".join(AMENITY)
    site = '[~"^(website|contact:website)$"~"."]'
    return (f'[out:json][timeout:{TIMEOUT_S}];\n'
            f'area["ISO3166-2"="US-{state.upper()}"]->.st;\n'
            f'node[place~"^(city|town|village|suburb|neighbourhood)$"][name~"^({_regex_names(cities)})$",i](area.st)->.homes;\n'
            f'.homes out;\n'
            f'(\n'
            f'  nwr[office~"^({offices})$"]{site}(around.homes:{radius_m});\n'
            f'  nwr[amenity~"^({amenities})$"]{site}(around.homes:{radius_m});\n'
            f'  nwr[tourism=museum]{site}(around.homes:{radius_m});\n'
            f'  nwr[leisure=hackerspace]{site}(around.homes:{radius_m});\n'
            f');\n'
            f'out center tags;')


def _kind(tags: dict) -> Optional[str]:
    if tags.get("office") in OFFICE:
        return OFFICE[tags["office"]]
    if tags.get("amenity") in AMENITY:
        return AMENITY[tags["amenity"]]
    for (k, v), label in OTHER.items():
        if tags.get(k) == v:
            return label
    return None


def _distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def _skip(domain: str) -> bool:
    return not domain or any(domain == d or domain.endswith("." + d) for d in SKIP_DOMAINS)


def parse(data: dict) -> list[FoundOrg]:
    """Organizations from an Overpass answer, one per website domain, with the nearest home city."""
    elements = (data or {}).get("elements") or []
    homes = [(e["tags"]["name"], (e["lat"], e["lon"])) for e in elements
             if e.get("tags", {}).get("place") and "lat" in e and e["tags"].get("name")]
    by_domain: dict[str, FoundOrg] = {}
    for e in elements:
        tags = e.get("tags") or {}
        if tags.get("place"):
            continue
        kind = _kind(tags)
        website = normalize_url(tags.get("website") or tags.get("contact:website") or "")
        name = (tags.get("name") or "").strip()
        domain = site_domain(website)
        if not kind or not name or _skip(domain) or website.lower().endswith(".pdf"):
            continue
        city = (tags.get("addr:city") or "").strip()
        point = (e.get("lat"), e.get("lon")) if "lat" in e else ((e.get("center") or {}).get("lat"), (e.get("center") or {}).get("lon"))
        if not city and homes and point[0] is not None:
            city = min(homes, key=lambda h: _distance_km(h[1], point))[0]
        org = by_domain.get(domain)
        if org is None:
            by_domain[domain] = FoundOrg(name, website, kind, city)
            continue
        org.places += 1  # several entries, one website: name it for the organization, start at its home page
        operator = (tags.get("operator") or tags.get("brand") or "").strip()
        if operator:
            org.name = operator
        parts = website.split("/")
        org.website = "/".join(parts[:3]) + "/"
    for org in by_domain.values():
        if org.places > 1 and org.website.count("/") > 3:
            org.website = "/".join(org.website.split("/")[:3]) + "/"
    return sorted(by_domain.values(), key=lambda o: (o.kind, o.name.lower()))
