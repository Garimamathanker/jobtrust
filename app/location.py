"""Normalise free-text country / state input."""
from __future__ import annotations

US_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california",
    "CO": "colorado", "CT": "connecticut", "DE": "delaware", "DC": "district of columbia",
    "FL": "florida", "GA": "georgia", "HI": "hawaii", "ID": "idaho", "IL": "illinois",
    "IN": "indiana", "IA": "iowa", "KS": "kansas", "KY": "kentucky", "LA": "louisiana",
    "ME": "maine", "MD": "maryland", "MA": "massachusetts", "MI": "michigan", "MN": "minnesota",
    "MS": "mississippi", "MO": "missouri", "MT": "montana", "NE": "nebraska", "NV": "nevada",
    "NH": "new hampshire", "NJ": "new jersey", "NM": "new mexico", "NY": "new york",
    "NC": "north carolina", "ND": "north dakota", "OH": "ohio", "OK": "oklahoma", "OR": "oregon",
    "PA": "pennsylvania", "RI": "rhode island", "SC": "south carolina", "SD": "south dakota",
    "TN": "tennessee", "TX": "texas", "UT": "utah", "VT": "vermont", "VA": "virginia",
    "WA": "washington", "WV": "west virginia", "WI": "wisconsin", "WY": "wyoming",
}

COUNTRY_ALIASES = {
    "US": {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america", "america"},
    "IN": {"in", "india", "bharat"},
    "GB": {"uk", "u.k.", "gb", "united kingdom", "great britain", "england", "scotland", "wales"},
    "CA": {"canada"},
}


def normalize_country(country: str) -> str:
    c = (country or "").strip().lower()
    if not c:
        return ""
    for code, aliases in COUNTRY_ALIASES.items():
        if c in aliases:
            return code
    return c.upper()


def region_tokens(state: str) -> set[str]:
    """All lower-case names a region could match: 'NY' -> {'ny', 'new york'}."""
    s = (state or "").strip().lower().rstrip(".")
    if not s:
        return set()
    tokens = {s}
    up = s.upper()
    if up in US_STATES:
        tokens.add(US_STATES[up])
    for code, name in US_STATES.items():
        if s == name:
            tokens.add(code.lower())
    # "New York, NY" or "Denver, Colorado" -> also try each part
    if "," in s:
        for part in s.split(","):
            tokens |= region_tokens(part)
    return tokens


def describe(country: str, state: str) -> str:
    return ", ".join(p for p in [(state or "").strip(), (country or "").strip()] if p)
