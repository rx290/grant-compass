"""Professor discovery via OpenAlex works search (no auth, no bot walls).

For each field keyword: recent works (from 2023) with an author at an institution in the target countries;
the LAST author (usually the group leader / PI) is collected; authors are ranked by how many matching works
they lead, then enriched with h-index and institution.
Countries come from config applicant.countries (regions, names or ISO-2 codes) minus applicant.exclude_countries.
"""
import collections
import json
import time
from pathlib import Path

import requests

from .config import load_config
from .regions import codes_from_config, resolve_countries

API = "https://api.openalex.org"
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
MAILTO = "grantcompass@example.org"   # OpenAlex polite pool; generic, no personal data


def country_codes(names, exclude=None):
    """Kept for callers of the old name; see regions.resolve_countries."""
    return resolve_countries(names, exclude)


def _get(path, params):
    params = dict(params, mailto=MAILTO)
    for attempt in range(3):
        try:
            r = requests.get(API + path, params=params, timeout=30)
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
    return None


def run(per_keyword=100, top=60):
    cfg = load_config()
    codes = codes_from_config(cfg)
    if not codes:
        return []  # nothing left after exclusions or only unknown names; the CLI warns about those
    keywords = cfg.get("applicant", {}).get("field_keywords", [])
    years = cfg.get("search", {}).get("years", [2025, 2026])
    since = f"{min(min(years), 2023)}-01-01"
    leads = collections.defaultdict(lambda: {"count": 0, "titles": [], "keywords": set()})
    for kw in keywords:
        data = _get("/works", {"search": kw, "per_page": per_keyword, "sort": "relevance_score:desc",
                               "filter": f"from_publication_date:{since},institutions.country_code:{'|'.join(sorted(codes))}",
                               "select": "title,authorships,publication_year"})
        for w in (data or {}).get("results", []):
            last = [a for a in w.get("authorships", []) if a.get("author_position") == "last"]
            if not last:
                continue
            a = last[0]
            insts = [i for i in a.get("institutions", []) if i.get("country_code") in codes]
            if not insts:
                continue
            aid = (a.get("author") or {}).get("id")
            if not aid:
                continue
            rec = leads[aid]
            rec.update(name=a["author"]["display_name"], institution=insts[0]["display_name"],
                       country_code=insts[0]["country_code"], openalex_id=aid)
            rec["count"] += 1
            rec["keywords"].add(kw)
            if len(rec["titles"]) < 3 and w.get("title"):
                rec["titles"].append(f'{w["title"]} ({w.get("publication_year")})')
        time.sleep(0.3)
    ranked = sorted(leads.values(), key=lambda r: (len(r["keywords"]), r["count"]), reverse=True)[:top]
    for r in ranked:
        info = _get("/authors/" + r["openalex_id"].rsplit("/", 1)[-1], {"select": "summary_stats,works_count"})
        r["h_index"] = ((info or {}).get("summary_stats") or {}).get("h_index")
        r["works_count"] = (info or {}).get("works_count")
        r["keywords"] = sorted(r["keywords"])
        r["source_paper_title"] = r["titles"][0] if r["titles"] else None
        time.sleep(0.2)
    DATA_DIR.mkdir(exist_ok=True)
    (DATA_DIR / "professors_raw.json").write_text(json.dumps(ranked, indent=2, ensure_ascii=False))
    return ranked


if __name__ == "__main__":
    res = run()
    print(f"Wrote {len(res)} PI records to data/professors_raw.json")
