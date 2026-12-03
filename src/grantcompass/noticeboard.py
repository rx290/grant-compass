"""GrantCompass noticeboard: a weekly checked list of funded study, skill, fellowship and internship programmes for Pakistani
students, published as one JSON pack that the Ensei app downloads (and keeps for offline use).

Listings live in noticeboard/listings.json. Every fact in a listing carries `evidence`: a short quote copied from the official page.
A fact the official page does not state stays empty and is named in `unknown` (the app shows "not stated"). Nothing is guessed.

What the weekly robot (.github/workflows/noticeboard.yml) does, in order:
  1. fetch   download every official page named in `sources` (robots.txt obeyed, one request per host every DELAY seconds,
             a plain User-Agent, no cookies, no keys)
  2. check   look for every evidence quote on those pages. All found: last_checked = today, status "ok". Some missing:
             status "changed" and the fields go into `review` (the fact is NOT changed by the robot; a person rereads the page).
             No page text at all: status "unreachable".
  3. watch   read the link titles of a few official index pages (HEC, PEEF, BEEF ...) and list titles not seen before as leads in
             the report. Leads are never published as listings: a person checks them first.
  4. build   validate, carry `first_seen` over from the last pack, write packs/noticeboard-<version>.json, manifest.json
             (bytes + SHA-256, the app checks both) and report.md into the output folder.

    python -m grantcompass.noticeboard validate
    python -m grantcompass.noticeboard refresh --out site [--prev site/manifest.json] [--cache DIR] [--only ID,ID]
    python -m grantcompass.noticeboard build   --out site [--cache DIR]        (no network: uses the cache from an earlier fetch)

Some Pakistani sites (peef.org.pk, digiskills.pk) do not send their intermediate certificate. noticeboard/extra_ca.pem holds that
public Sectigo intermediate, so the check still verifies the full chain instead of turning verification off."""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "noticeboard"
LISTINGS = BOARD / "listings.json"
EXTRA_CA = BOARD / "extra_ca.pem"
USER_AGENT = "GrantCompassNoticeboard/1.0 (+https://github.com/rx290/grant-compass; weekly fact check for a free study app)"
DELAY = 3.0
TIMEOUT = 25
MAX_BYTES = 3_000_000
FORMAT = "ENB1"
KEEP_PACKS = 8

LEVELS = ("school", "dae", "diploma", "short", "fellowship", "internship", "bs", "ms", "phd")
FIELDS = ("any", "stem", "engineering", "it", "health", "agriculture", "business", "social", "law", "arts", "education", "trades")
FUNDING = ("full", "partial", "tuition", "stipend", "free", "varies", "unknown")
LANG_STATUS = ("required", "waived", "alternative", "unknown")
PAKISTAN = ("named", "open", "unknown")
REGIONS = ("pakistan", "asia", "europe", "middle-east", "americas", "online", "worldwide")
STATUS = ("ok", "changed", "unreachable")
FACTS = ("covered", "eligibility", "language", "deadline", "fields")


# ---------------------------------------------------------------- page text
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td", "th", "dd", "dt", "header", "footer"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(raw: str) -> str:
    p = _Text()
    p.feed(raw)
    lines = (re.sub(r"[ \t ]+", " ", ln).strip() for ln in "".join(p.out).splitlines())
    return "\n".join(ln for ln in lines if ln)


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.href, self.buf = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href, self.buf = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self.href is not None:
            self.buf.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href is not None:
            self.links.append((self.href, re.sub(r"\s+", " ", "".join(self.buf)).strip()))
            self.href = None


def link_titles(raw: str, base: str) -> list[tuple[str, str]]:
    """(absolute url, title) of every link on a page that has a title of 4 words or more (menus and buttons are shorter)."""
    p = _Links()
    p.feed(raw)
    out, seen = [], set()
    for href, title in p.links:
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")) or len(title.split()) < 4:
            continue
        url = urllib.parse.urljoin(base, href)
        if url not in seen:
            seen.add(url)
            out.append((url, title[:160]))
    return out


PDF_MARK = "\x00pdf\x00"


def pdf_to_text(data: bytes) -> str:
    import subprocess
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        try:
            out = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            out = ""
    return PDF_MARK + re.sub(r"[ \t]+", " ", out)


def norm(s: str) -> str:
    """Text folded for quote matching: entities decoded, quotes and dashes unified, case and spacing ignored."""
    s = html.unescape(s or "")
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("​", "")
    s = re.sub("[‐-―]", "-", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_found(quote: str, text: str) -> bool:
    return bool(quote) and norm(quote) in norm(text)


# ---------------------------------------------------------------- polite fetcher
def ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if EXTRA_CA.exists():
        ctx.load_verify_locations(str(EXTRA_CA))
    return ctx


class Fetcher:
    """One polite client: obeys robots.txt and waits `delay` seconds between two requests to the same host."""

    def __init__(self, delay=DELAY, opener=None, clock=time.monotonic, sleep=time.sleep):
        self.delay, self.clock, self.sleep = delay, clock, sleep
        self.opener = opener or urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl_context()))
        self.last, self.robots = {}, {}

    def _wait(self, host):
        gap = self.clock() - self.last.get(host, -1e9)
        if gap < self.delay:
            self.sleep(self.delay - gap)
        self.last[host] = self.clock()

    def _get(self, url):
        self._wait(urllib.parse.urlsplit(url).netloc)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5", "Accept-Language": "en"})
        with self.opener.open(req, timeout=TIMEOUT) as r:
            body = r.read(MAX_BYTES)
            if body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
            if body[:5] == b"%PDF-":
                return r.status, pdf_to_text(body), r.geturl()
            return r.status, body.decode(r.headers.get_content_charset() or "utf-8", "replace"), r.geturl()

    def allowed(self, url):
        parts = urllib.parse.urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                status, body, _ = self._get(base + "/robots.txt")
                rp.parse(body.splitlines() if status == 200 else [])
            except Exception:
                rp.parse([])
            self.robots[base] = rp
        return self.robots[base].can_fetch(USER_AGENT, url)

    def fetch(self, url, raw=False):
        """{"url", "final_url", "status", "text", "error"}; status 0 = not reached. raw=True keeps the HTML (for link titles)."""
        if not self.allowed(url):
            return {"url": url, "final_url": url, "status": 0, "text": "", "error": "robots.txt disallows this page"}
        try:
            status, body, final = self._get(url)
            if body.startswith(PDF_MARK):
                text = body[len(PDF_MARK):]
            else:
                text = body if raw else html_to_text(body)
            return {"url": url, "final_url": final, "status": status, "text": text, "error": ""}
        except urllib.error.HTTPError as e:
            return {"url": url, "final_url": url, "status": e.code, "text": "", "error": f"HTTP {e.code}"}
        except Exception as e:  # DNS, TLS, timeout
            return {"url": url, "final_url": url, "status": 0, "text": "", "error": type(e).__name__ + ": " + str(e)[:160]}


def cache_name(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def fetch_all(data, cache: Path, only=None, fetcher=None, log=sys.stderr):
    fetcher = fetcher or Fetcher()
    cache.mkdir(parents=True, exist_ok=True)
    for e in data["listings"]:
        if only and e["id"] not in only:
            continue
        for url in e["sources"]:
            res = fetcher.fetch(url)
            (cache / (cache_name(url) + ".txt")).write_text(res["text"], encoding="utf-8")
            print(f"{res['status']:>3} {len(res['text']):>7}  {e['id']}  {url}  {res['error']}", file=log)
    return fetcher


def page_text(cache: Path, url: str) -> str:
    p = cache / (cache_name(url) + ".txt")
    return p.read_text(encoding="utf-8") if p.exists() else ""


# ---------------------------------------------------------------- check, watch, validate
def check(data, cache: Path, today: str):
    """Stamp status, review and last_checked on every listing from the cached pages. Returns {id: status}."""
    out = {}
    for e in data["listings"]:
        texts = "\n".join(page_text(cache, u) for u in e["sources"])
        if not texts.strip():
            e["status"], e["review"] = "unreachable", []
        else:
            missing = sorted(f for f, q in (e.get("evidence") or {}).items() if q and not quote_found(q, texts))
            e["status"], e["review"] = ("changed" if missing else "ok"), missing
            if not missing:
                e["last_checked"] = today
        out[e["id"]] = e["status"]
    return out


def watch(pages, fetcher, seen: set[str]):
    """New link titles on the watched index pages: [(page, url, title)] not in `seen` (a set of urls)."""
    leads = []
    for page in pages:
        res = fetcher.fetch(page, raw=True)
        for url, title in link_titles(res["text"], res["final_url"]) if res["text"] else []:
            if url not in seen:
                leads.append((page, url, title))
    return leads


def _known(e, f):
    if f == "language":
        return (e.get("language") or {}).get("status") not in (None, "unknown")
    if f == "deadline":
        d = e.get("deadline") or {}
        return bool(d.get("date") or d.get("months") or d.get("note"))
    if f == "fields":
        return bool(e.get("fields"))
    return e.get(f) not in (None, "", [])


def validate_listing(e) -> list[str]:
    i = e.get("id", "?")
    bad = []
    if not re.fullmatch(r"[a-z0-9-]+", str(i)):
        bad.append(f"{i}: id")
    for k in ("title", "provider"):
        if not e.get(k):
            bad.append(f"{i}: {k}")
    if not re.fullmatch(r"[A-Z]{2}", e.get("country", "")):
        bad.append(f"{i}: country (ISO code, XX = online)")
    if e.get("region") not in REGIONS:
        bad.append(f"{i}: region")
    if not e.get("levels") or any(lv not in LEVELS for lv in e["levels"]):
        bad.append(f"{i}: levels")
    if any(f not in FIELDS for f in e.get("fields") or []):
        bad.append(f"{i}: fields")
    if e.get("funding") not in FUNDING:
        bad.append(f"{i}: funding")
    if e.get("pakistan") not in PAKISTAN:
        bad.append(f"{i}: pakistan")
    if (e.get("language") or {}).get("status") not in LANG_STATUS:
        bad.append(f"{i}: language.status")
    d = e.get("deadline") or {}
    if any(not isinstance(m, int) or not 1 <= m <= 12 for m in d.get("months", [])):
        bad.append(f"{i}: deadline months")
    if d.get("date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["date"]):
        bad.append(f"{i}: deadline date")
    if not e.get("sources") or any(not re.match(r"https?://", u) for u in e["sources"]) or e.get("url") != e["sources"][0]:
        bad.append(f"{i}: url must be the first of sources")
    for k in ("last_checked", "first_seen"):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e.get(k, "")):
            bad.append(f"{i}: {k}")
    if not isinstance(e.get("apply"), list):
        bad.append(f"{i}: apply")
    ev, unknown = e.get("evidence") or {}, e.get("unknown") or []
    for f in FACTS:
        known = _known(e, f)
        if known and not ev.get(f):
            bad.append(f"{i}: {f} has no quote from the official page")
        if not known and f not in unknown:
            bad.append(f"{i}: {f} is empty but not listed in unknown")
        if known and f in unknown:
            bad.append(f"{i}: {f} is filled but listed in unknown")
    if e.get("pakistan") == "named" and not (ev.get("pakistan") or ev.get("eligibility")):
        bad.append(f"{i}: pakistan named without a quote")
    if re.search("[–—]|--", json.dumps(e, ensure_ascii=False)):
        bad.append(f"{i}: dash")
    return bad


def validate(data) -> list[str]:
    bad = []
    ids = [e.get("id") for e in data.get("listings", [])]
    if len(ids) != len(set(ids)):
        bad.append("duplicate ids")
    for e in data.get("listings", []):
        bad += validate_listing(e)
    return bad


# ---------------------------------------------------------------- pack
def version_of(now: dt.datetime) -> str:
    return now.strftime("%Y%m%dT%H%MZ")


def build_pack(data, prev_pack, now: dt.datetime):
    """The published pack: listings without the robot's private fields, first_seen carried over from the last pack."""
    before = {e["id"]: e.get("first_seen") for e in (prev_pack or {}).get("listings", [])}
    listings = []
    for e in data["listings"]:
        row = {k: v for k, v in e.items() if k not in ("sources", "notes")}
        if before.get(e["id"]):
            row["first_seen"] = min(before[e["id"]], e["first_seen"])
        listings.append(row)
    gen = now.strftime("%Y-%m-%d")
    baseline = (prev_pack or {}).get("baseline") or gen          # listings in the very first pack are not shown as "new"
    return {"format": FORMAT, "version": version_of(now), "generated": gen, "baseline": baseline, "source": "https://github.com/rx290/grant-compass",
            "rule": "Facts only from official pages, each with a quote. Unknown = not stated. Dates change every year: check the official link.",
            "listings": listings}


def write_site(out: Path, pack, report: str):
    """packs/noticeboard-<version>.json + manifest.json + report.md; keeps the newest KEEP_PACKS packs."""
    (out / "packs").mkdir(parents=True, exist_ok=True)
    body = (json.dumps(pack, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    name = f"packs/noticeboard-{pack['version']}.json"
    (out / name).write_bytes(body)
    manifest = {"format": FORMAT + "-manifest", "latest": {"version": pack["version"], "generated": pack["generated"], "file": name,
                                                          "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(), "count": len(pack["listings"])}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    (out / "report.md").write_text(report, encoding="utf-8")
    for old in sorted((out / "packs").glob("noticeboard-*.json"))[:-KEEP_PACKS]:
        old.unlink()
    return manifest


def load_prev(out: Path):
    m = out / "manifest.json"
    try:
        latest = json.loads(m.read_text())["latest"]
        return json.loads((out / latest["file"]).read_text())
    except (OSError, ValueError, KeyError):
        return None


def report_md(pack, statuses, leads, bad):
    by = lambda s: [i for i, v in statuses.items() if v == s]
    lines = [f"# Noticeboard check {pack['generated']} (pack {pack['version']})", "",
             f"{len(pack['listings'])} listings: {len(by('ok'))} ok, {len(by('changed'))} changed, {len(by('unreachable'))} unreachable.", ""]
    if by("changed"):
        lines += ["## Page changed (a person rereads the official page and updates the fact and quote)", ""]
        lines += [f"- {e['id']}: {', '.join(e['review'])} ({e['url']})" for e in pack["listings"] if e["status"] == "changed"] + [""]
    if by("unreachable"):
        lines += ["## Unreachable this week", ""] + [f"- {i}" for i in by("unreachable")] + [""]
    if leads:
        lines += ["## New links on watched pages (leads, not published)", ""] + [f"- [{t}]({u}) on {p}" for p, u, t in leads[:80]] + [""]
    if bad:
        lines += ["## Validation problems", ""] + [f"- {b}" for b in bad] + [""]
    return "\n".join(lines)


def load(path=LISTINGS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["validate", "refresh", "build"])
    ap.add_argument("--out", type=Path, default=ROOT / "site")
    ap.add_argument("--cache", type=Path, default=ROOT / ".nb-cache")
    ap.add_argument("--listings", type=Path, default=LISTINGS)
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    data = load(a.listings)
    bad = validate(data)
    if a.cmd == "validate":
        print("\n".join(bad) or f"ok: {len(data['listings'])} listings")
        return 1 if bad else 0
    if bad:
        print("\n".join(bad), file=sys.stderr)
        return 1
    now = dt.datetime.now(dt.timezone.utc)
    fetcher = None
    if a.cmd == "refresh":
        fetcher = fetch_all(data, a.cache, only=set(filter(None, a.only.split(","))))
    statuses = check(data, a.cache, now.strftime("%Y-%m-%d"))
    prev = load_prev(a.out)
    seen_file = a.out / "seen_links.json"
    leads = []
    if fetcher and data.get("_meta", {}).get("watch"):
        try:
            seen = set(json.loads(seen_file.read_text()))
        except (OSError, ValueError):
            seen = set()
        leads = watch(data["_meta"]["watch"], fetcher, seen)
        if not seen:
            leads_report = []      # first run: everything is "new", so only remember the links
        else:
            leads_report = leads
        a.out.mkdir(parents=True, exist_ok=True)
        seen_file.write_text(json.dumps(sorted(seen | {u for _, u, _ in leads}), indent=0) + "\n")
        leads = leads_report
    pack = build_pack(data, prev, now)
    bad = validate({"listings": pack["listings"] and [dict(e, sources=[e["url"]]) for e in pack["listings"]]})
    manifest = write_site(a.out, pack, report_md(pack, statuses, leads, bad))
    print(json.dumps(manifest["latest"]))
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write((a.out / "report.md").read_text())
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
