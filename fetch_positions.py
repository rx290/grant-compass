"""Fetch open PhD positions from public university RSS feeds, filter by Asad's keywords, print only new ones.

Sources are public feeds the universities publish (no logins, no bot-protection bypass).
State: seen links in ~/phd-hunt/output/seen_positions.json
"""
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEEDS = {
    "KTH (Sweden)": "https://kth.varbi.com/en/what:rssfeed/",
    "Lund University (Sweden)": "https://lu.varbi.com/en/what:rssfeed/",
    "Uppsala University (Sweden)": "https://uu.varbi.com/en/what:rssfeed/",
    "Umea University (Sweden)": "https://umu.varbi.com/en/what:rssfeed/",
    "Karlstad University (Sweden)": "https://kau.varbi.com/en/what:rssfeed/",
    "Mid Sweden University": "https://miun.varbi.com/en/what:rssfeed/",
    "Halmstad University (Sweden)": "https://hh.varbi.com/en/what:rssfeed/",
    "Stockholm University (Sweden)": "https://su.varbi.com/en/what:rssfeed/",
    "Karolinska Institutet (Sweden)": "https://ki.varbi.com/en/what:rssfeed/",
    "Linkoping University (Sweden)": "https://liu.varbi.com/en/what:rssfeed/",
    "Lulea University of Technology (Sweden)": "https://ltu.varbi.com/en/what:rssfeed/",
    "Orebro University (Sweden)": "https://oru.varbi.com/en/what:rssfeed/",
    "Jonkoping University (Sweden)": "https://ju.varbi.com/en/what:rssfeed/",
    "Malardalen University (Sweden)": "https://mdu.varbi.com/en/what:rssfeed/",
    "University of Gothenburg (Sweden)": "https://gu.varbi.com/en/what:rssfeed/",
    "Blekinge Institute of Technology (Sweden)": "https://bth.varbi.com/en/what:rssfeed/",
    "Malmo University (Sweden)": "https://mau.varbi.com/en/what:rssfeed/",
    "Linnaeus University (Sweden)": "https://lnu.varbi.com/en/what:rssfeed/",
    "University of Skovde (Sweden)": "https://his.varbi.com/en/what:rssfeed/",
    "University West (Sweden)": "https://hv.varbi.com/en/what:rssfeed/",
    "Chalmers (Sweden)": "https://chalmers.varbi.com/en/what:rssfeed/",
    "KU Leuven (Belgium)": "https://www.kuleuven.be/personeel/jobsite/jobs/proxy/unit/50000050?hl=en&lang=en&type=rss&rel=implicit&rubriek=9003&size=100",
}
# Public vacancy pages that list jobs as plain links (title taken from the URL slug). No bot protection involved.
HTML_SOURCES = {
    "TU Eindhoven (Netherlands)": ("https://www.tue.nl/en/working-at-tue/vacancies",
                                   r'href="(/en/working-at-tue/vacancy-overview/[^"#?]+)"', "https://www.tue.nl"),
    "Utrecht University (Netherlands)": ("https://www.uu.nl/en/organisation/working-at-utrecht-university/jobs",
                                         r'href="(/en/organisation/working-at-utrecht-university/jobs/[^"#?]+)"', "https://www.uu.nl"),
}
PHD = re.compile(r"\b(phd|ph\.d|doctoral|doktorand)", re.I)
TOPIC = re.compile(r"machine learning|deep learning|artificial intelligence|\bAI\b|sensing|\bsensors?\b|embedded|radar|"
                   r"signal processing|robot|manufactur|additive|process monitoring|edge computing|\bIoT\b|computer vision|"
                   r"mechatronic|tinyml|neural network|data-driven|"
                   r"maskininlärning|robotik|tillverkning|signalbehandling|inbyggda system|sensorer|artificiell intelligens")
STRONG = re.compile(r"machine learning|maskininlärning|deep learning|radar|embedded|inbyggda|sensing|sensor|robot|manufactur|"
                    r"tillverkning|signal", re.I)
STATE = Path(__file__).parent / "output" / "seen_positions.json"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (phd-hunt personal job alert)"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _text(item, name):
    for child in item:
        if _local(child.tag) == name:
            return child.text or ""
    return ""


def items_from_feed(raw):
    """RSS 2.0 and RSS 1.0/RDF (namespaced, e.g. KU Leuven) alike."""
    root = ET.fromstring(raw)
    for item in root.iter():
        if _local(item.tag) == "item":
            yield _text(item, "title"), _text(item, "link"), _text(item, "description")


def items_from_page(raw, pattern, base):
    page = raw.decode("utf-8", "replace")
    for path in dict.fromkeys(re.findall(pattern, page)):
        slug = path.rstrip("/").rsplit("/", 1)[-1]
        yield slug.replace("-", " "), base + path, ""


DEADLINE = re.compile(r"(?:deadline|last day|apply by|sista ans\u00f6kningsdag|closing date)[^0-9]{0,40}"
                      r"(\d{4}-\d{2}-\d{2}|\d{1,2}[ /.-](?:[A-Za-z]{3,9}|\d{1,2})[ /.-]\d{4})", re.I)


def collect_all():
    """Every currently open matching position (not only new ones) -> data/programs_raw.json for grantcompass score."""
    out, errors = [], []
    sources = [(n, u, None) for n, u in FEEDS.items()] + [(n, u, (pat, base)) for n, (u, pat, base) in HTML_SOURCES.items()]
    for name, url, page in sources:
        try:
            raw = fetch(url)
            items = list(items_from_page(raw, *page) if page else items_from_feed(raw))
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}")
            continue
        for title, link, desc in items:
            desc = re.sub(r"<[^>]+>", " ", html.unescape(desc or ""))
            text = f"{title} {desc}"
            if PHD.search(title) and TOPIC.search(text) and STRONG.search(title + " " + desc[:1500]):
                m = DEADLINE.search(desc)
                out.append({"name": title.strip(), "degree_type": "PhD", "funding": "Salaried PhD position (employment contract)",
                            "deadline": m.group(1) if m else None, "country": name.split("(")[-1].rstrip(")") if "(" in name else name,
                            "university": name.split(" (")[0], "url": link.strip()})
    dest = Path(__file__).parent / "data" / "programs_raw.json"
    dest.parent.mkdir(exist_ok=True)
    old = json.loads(dest.read_text()) if dest.exists() else []
    urls = {o.get("url") for o in old}
    merged = old + [o for o in out if o["url"] not in urls]
    dest.write_text(json.dumps(merged, indent=1, ensure_ascii=False))
    print(f"{len(out)} matching open positions ({len(merged)} total in programs_raw.json)")
    if errors:
        print("Feeds that failed: " + "; ".join(errors))


def main():
    import sys
    if "--all" in sys.argv:
        return collect_all()
    STATE.parent.mkdir(exist_ok=True)
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    new, errors = [], []
    sources = [(n, u, None) for n, u in FEEDS.items()] + [(n, u, (pat, base)) for n, (u, pat, base) in HTML_SOURCES.items()]
    for name, url, page in sources:
        try:
            raw = fetch(url)
            items = list(items_from_page(raw, *page) if page else items_from_feed(raw))
        except Exception as e:                    # one bad feed must not stop the rest
            errors.append(f"{name}: {type(e).__name__}")
            continue
        for title, link, desc in items:
            title, link = title.strip(), link.strip()
            desc = re.sub(r"<[^>]+>", " ", html.unescape(desc or ""))
            if not link or link in seen:
                continue
            text = f"{title} {desc}"
            if PHD.search(title) and TOPIC.search(text) and STRONG.search(title + " " + desc[:1500]):
                topics = sorted({m.group(0).lower() for m in TOPIC.finditer(text)})[:4]
                new.append((name, title, link, ", ".join(topics)))
            seen.add(link)
    STATE.write_text(json.dumps(sorted(seen)))
    if not new:
        print("[SILENT]")
        return
    print(f"PhD hunt: {len(new)} new matching positions\n")
    for name, title, link, topics in new[:15]:
        print(f"- {title}\n  {name} | matches: {topics}\n  {link}\n")
    if len(new) > 15:
        print(f"(+{len(new) - 15} more)")
    if errors:
        print("Feeds that failed: " + "; ".join(errors))


if __name__ == "__main__":
    main()
