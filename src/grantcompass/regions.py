"""Country and region resolution, shared by every part of GrantCompass that filters by place.

Config `applicant.countries` takes any mix of region names ("Europe", "Middle East"),
country names ("Saudi Arabia") or ISO-2 codes ("SA"). `applicant.exclude_countries`
takes the same kinds of values and is subtracted afterwards, so "Asia" minus "China"
is something a user sets in their own config, never something this code decides.
"""

REGION_CODES = {
    "Europe": {
        "AL", "AT", "BA", "BE", "BG", "CH", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR",
        "GB", "GR", "HR", "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "ME", "MK", "MT",
        "NL", "NO", "PL", "PT", "RO", "RS", "SE", "SI", "SK", "TR", "UA",
    },
    "Middle East": {"AE", "BH", "EG", "IL", "IQ", "IR", "JO", "KW", "LB", "OM", "PS", "QA", "SA", "SY", "YE"},
    "Asia": {
        "BD", "BN", "BT", "CN", "HK", "ID", "IN", "JP", "KH", "KR", "KZ", "KG", "LA", "LK", "MN",
        "MM", "MO", "MV", "MY", "NP", "PH", "PK", "SG", "TH", "TJ", "TM", "TW", "UZ", "VN",
    },
    "Oceania": {"AU", "FJ", "NZ", "PG", "WS", "TO"},
    "North America": {"CA", "MX", "US"},
    "South America": {"AR", "BO", "BR", "CL", "CO", "EC", "GY", "PE", "PY", "SR", "UY", "VE"},
    "Africa": {
        "DZ", "EG", "ET", "GH", "KE", "MA", "NG", "RW", "SN", "TN", "TZ", "UG", "ZA", "ZM", "ZW",
    },
}
REGION_ALIASES = {
    "middle east": "Middle East", "gulf": "Middle East", "mena": "Middle East",
    "oceania": "Oceania", "australasia": "Oceania",
    "north america": "North America", "south america": "South America", "latin america": "South America",
    "europe": "Europe", "asia": "Asia", "africa": "Africa",
}
# "UK" is not ISO but people type it; OpenAlex and most boards use GB.
CODE_ALIASES = {"UK": "GB"}
NAME_TO_CODE = {
    "sweden": "SE", "belgium": "BE", "netherlands": "NL", "germany": "DE", "norway": "NO",
    "finland": "FI", "denmark": "DK", "france": "FR", "switzerland": "CH", "austria": "AT",
    "ireland": "IE", "italy": "IT", "spain": "ES", "portugal": "PT", "poland": "PL",
    "czech republic": "CZ", "czechia": "CZ", "hungary": "HU", "greece": "GR", "estonia": "EE",
    "united kingdom": "GB", "uk": "GB", "great britain": "GB", "england": "GB", "scotland": "GB",
    "turkey": "TR", "turkiye": "TR", "türkiye": "TR", "iceland": "IS", "luxembourg": "LU",
    "saudi arabia": "SA", "ksa": "SA", "united arab emirates": "AE", "uae": "AE", "qatar": "QA",
    "kuwait": "KW", "oman": "OM", "bahrain": "BH", "jordan": "JO", "egypt": "EG", "israel": "IL",
    "australia": "AU", "new zealand": "NZ",
    "united states": "US", "usa": "US", "us": "US", "america": "US", "canada": "CA", "mexico": "MX",
    "brazil": "BR", "chile": "CL", "argentina": "AR", "colombia": "CO", "peru": "PE",
    "china": "CN", "japan": "JP", "south korea": "KR", "korea": "KR", "singapore": "SG",
    "hong kong": "HK", "taiwan": "TW", "malaysia": "MY", "india": "IN", "pakistan": "PK",
    "thailand": "TH", "indonesia": "ID", "vietnam": "VN", "brunei": "BN", "republic of korea": "KR",
    "philippines": "PH", "bangladesh": "BD", "sri lanka": "LK", "nepal": "NP",
    "south africa": "ZA", "rwanda": "RW", "kenya": "KE", "morocco": "MA", "ghana": "GH",
    "nigeria": "NG", "ethiopia": "ET", "tunisia": "TN",
}
DEFAULT_REGIONS = ["Europe"]


def _codes_for(value) -> set[str]:
    key = str(value).strip()
    low = key.lower()
    if low in REGION_ALIASES:
        return set(REGION_CODES[REGION_ALIASES[low]])
    if low in NAME_TO_CODE:
        return {NAME_TO_CODE[low]}
    if len(key) == 2 and key.isalpha():
        upper = key.upper()
        return {CODE_ALIASES.get(upper, upper)}
    return set()


def unknown_places(values) -> list[str]:
    """Config values that resolve to nothing, so callers can warn instead of silently searching less."""
    return [str(v) for v in values or [] if not _codes_for(v)]


def resolve_countries(countries=None, exclude=None) -> set[str]:
    """ISO-2 codes for the given places, minus the excluded ones. Empty input means Europe."""
    codes = set()
    for value in countries or DEFAULT_REGIONS:
        codes |= _codes_for(value)
    for value in exclude or []:
        codes -= _codes_for(value)
    return codes


def codes_from_config(cfg: dict) -> set[str]:
    applicant = (cfg or {}).get("applicant", {}) or {}
    return resolve_countries(applicant.get("countries"), applicant.get("exclude_countries"))


def region_of(code: str) -> str | None:
    """First region containing this code (EG sits in both Middle East and Africa; Middle East wins)."""
    code = CODE_ALIASES.get(code.upper(), code.upper())
    return next((name for name, codes in REGION_CODES.items() if code in codes), None)
