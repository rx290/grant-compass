"""Professor discovery via OpenAlex works search (no auth, no bot walls).

For each field keyword: recent works (from 2023) with an author at an institution in the target countries;
the LAST author (usually the group leader / PI) is collected; authors are ranked by how many matching works
they lead, then enriched with h-index and institution.
Countries come from config applicant.countries (names or ISO-2 codes; "Europe" = all European codes).
"""
import collections
import json
import time
from pathlib import Path

import requests

from .config import load_config
from .professors import EUROPEAN_COUNTRY_CODES

API = "https://api.openalex.org"
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
NAME_TO_CODE = {
    "sweden": "SE", "belgium": "BE", "netherlands": "NL", "germany": "DE", "australia": "AU", "canada": "CA",
    "norway": "NO", "finland": "FI", "denmark": "DK", "france": "FR", "switzerland": "CH", "austria": "AT",
    "ireland": "IE", "italy": "IT", "spain": "ES", "portugal": "PT", "united kingdom": "GB", "uk": "GB",
    "united states": "US", "usa": "US", "new zealand": "NZ", "japan": "JP", "south korea": "KR", "singapore": "SG",
}
MAILTO = "grantcompass@example.org"   # OpenAlex polite pool; generic, no personal data


def country_codes(names):
    codes = set()
    for n in names or ["Europe"]:
        key = str(n).strip().lower()
        if key == "europe":
            codes |= EUROPEAN_COUNTRY_CODES
        elif len(key) == 2:
            codes.add(key.upper())
        elif key in NAME_TO_CODE:
            codes.add(NAME_TO_CODE[key])
    return codes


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
    codes = country_codes(cfg.get("applicant", {}).get("countries"))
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
