"""Pick the sources.yaml entries that fit the applicant's countries and degree level.

An entry matches a place when its `countries` list (ISO-2 codes) overlaps the target
codes, or, for entries without `countries`, when its `region` covers any target code.
`region: Global` entries always match. Excluded countries are already removed from the
target codes, so an entry that only covers excluded countries drops out on its own.
"""
from pathlib import Path

import yaml

from .regions import REGION_CODES, codes_from_config

SOURCES_PATH = Path(__file__).resolve().parent / "sources.yaml"


def load_sources(path: Path = SOURCES_PATH) -> list[dict]:
    with open(path) as f:
        return yaml.safe_load(f) or []


def entry_codes(entry: dict) -> set[str] | None:
    """Codes an entry covers, or None for a Global entry (matches everywhere)."""
    if entry.get("countries"):
        # YAML 1.1 reads an unquoted NO (Norway) as False; map it back instead of losing it.
        return {"NO" if c is False else str(c).upper() for c in entry["countries"]}
    region = entry.get("region", "Europe")
    if region == "Global":
        return None
    return set(REGION_CODES.get(region, set()))


def matches(entry: dict, codes: set[str], levels: list[str] | None = None) -> bool:
    covered = entry_codes(entry)
    if covered is not None and not (covered & codes):
        return False
    if levels:
        return bool(set(levels) & set(entry.get("levels", [])))
    return True


def select(cfg: dict, sources: list[dict] | None = None, include_api: bool = False) -> list[dict]:
    sources = load_sources() if sources is None else sources
    codes = codes_from_config(cfg)
    levels = (cfg or {}).get("applicant", {}).get("degree_target") or None
    return [s for s in sources if (include_api or not s.get("has_api")) and matches(s, codes, levels)]
