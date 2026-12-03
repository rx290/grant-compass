"""Noticeboard robot: polite fetcher, quote check, validation, pack + manifest, link leads. No network: a fake opener serves pages."""
import datetime as dt
import hashlib
import io
import json
import urllib.error

import pytest

from grantcompass import noticeboard as nb


def listing(**kw):
    e = {"id": "demo", "title": "Demo Scholarship", "provider": "Demo Ministry", "levels": ["ms"], "fields": ["any"], "country": "PK",
         "region": "pakistan", "funding": "full", "covered": "Tuition and a monthly stipend.", "eligibility": "Pakistani nationals under 35.",
         "pakistan": "named", "language": {"status": "waived", "note": None}, "deadline": {"date": "2027-01-05", "months": [1], "note": None},
         "url": "https://a.example/p", "sources": ["https://a.example/p"], "apply": ["Apply online."],
         "evidence": {"covered": "covers full tuition", "eligibility": "open to Pakistani nationals", "language": "no IELTS required",
                      "deadline": "closes 5 January 2027", "fields": "all disciplines"},
         "unknown": [], "last_checked": "2026-12-01", "first_seen": "2026-12-01", "status": "ok", "review": []}
    e.update(kw)
    return e


PAGE = "<html><body><h1>Demo</h1><p>The award covers full tuition.</p><p>It is open to Pakistani&nbsp;nationals.</p>" \
       "<p>No IELTS required. Applications closes 5 January 2027 in all disciplines.</p><script>var x='hidden quote';</script></body></html>"


class FakeResp(io.BytesIO):
    def __init__(self, body, url, status=200, ctype="text/html; charset=utf-8"):
        super().__init__(body)
        self.status, self._url = status, url
        self.headers = type("H", (), {"get_content_charset": lambda s: "utf-8"})()

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def open(self, req, timeout=None):
        url = req.full_url
        self.calls.append((url, req.get_header("User-agent")))
        if url not in self.pages:
            raise urllib.error.HTTPError(url, 404, "nf", {}, None)
        return FakeResp(self.pages[url].encode(), url)


def fetcher(pages, **kw):
    t = [0.0]
    slept = []
    f = nb.Fetcher(delay=3, opener=FakeOpener(pages), clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    f.slept = slept
    return f


def test_html_to_text_drops_scripts_and_keeps_blocks():
    txt = nb.html_to_text(PAGE)
    assert "hidden quote" not in txt and "open to Pakistani nationals" in txt


def test_quote_matching_ignores_case_space_and_curly_quotes():
    assert nb.quote_found("It’s  OPEN", "it's open now")
    assert not nb.quote_found("", "anything")


def test_fetcher_obeys_robots_and_waits_between_requests():
    pages = {"https://a.example/robots.txt": "User-agent: *\nDisallow: /private", "https://a.example/p": PAGE, "https://a.example/q": PAGE}
    f = fetcher(pages)
    assert f.fetch("https://a.example/private/x")["error"] == "robots.txt disallows this page"
    assert f.fetch("https://a.example/p")["status"] == 200
    assert f.fetch("https://a.example/q")["status"] == 200
    assert f.slept and all(abs(s - 3) < 1e-9 for s in f.slept)
    assert all(ua == nb.USER_AGENT for _, ua in f.opener.calls)


def test_fetch_reports_http_errors_without_raising():
    f = fetcher({})
    r = f.fetch("https://a.example/missing")
    assert r["status"] == 404 and r["text"] == ""


def test_check_marks_ok_changed_unreachable(tmp_path):
    data = {"listings": [listing(), listing(id="gone", sources=["https://b.example/x"], url="https://b.example/x"),
                         listing(id="moved", evidence=dict(listing()["evidence"], covered="a quote that vanished"))]}
    f = fetcher({"https://a.example/robots.txt": "", "https://a.example/p": PAGE})
    nb.fetch_all(data, tmp_path, fetcher=f, log=io.StringIO())
    st = nb.check(data, tmp_path, "2026-12-07")
    assert st == {"demo": "ok", "gone": "unreachable", "moved": "changed"}
    assert data["listings"][0]["last_checked"] == "2026-12-07"
    assert data["listings"][2]["review"] == ["covered"] and data["listings"][2]["last_checked"] == "2026-12-01"


def test_validate_requires_quotes_unknowns_and_no_dashes():
    assert nb.validate_listing(listing()) == []
    assert any("covered has no quote" in b for b in nb.validate_listing(listing(evidence={**listing()["evidence"], "covered": ""})))
    assert any("empty but not listed" in b for b in nb.validate_listing(listing(covered=None)))
    assert nb.validate_listing(listing(covered=None, unknown=["covered"], evidence={k: v for k, v in listing()["evidence"].items() if k != "covered"})) == []
    assert any("dash" in b for b in nb.validate_listing(listing(title="A — B")))
    assert any("levels" in b for b in nb.validate_listing(listing(levels=["postdoc"])))
    assert any("url must be" in b for b in nb.validate_listing(listing(url="https://other.example")))


def test_shipped_listings_are_valid():
    data = nb.load()
    assert nb.validate(data) == []
    assert len(data["listings"]) >= 40
    levels = {lv for e in data["listings"] for lv in e["levels"]}
    assert {"dae", "short", "fellowship", "internship", "bs", "ms", "phd"} <= levels
    assert sum(e["region"] == "pakistan" for e in data["listings"]) >= 10


def test_pack_manifest_hash_and_first_seen_carry_over(tmp_path):
    data = {"listings": [listing(first_seen="2026-12-07")]}
    prev = {"listings": [{"id": "demo", "first_seen": "2026-11-30"}]}
    pack = nb.build_pack(data, prev, dt.datetime(2026, 12, 7, 2, 17, tzinfo=dt.timezone.utc))
    assert pack["version"] == "20261207T0217Z" and pack["format"] == "ENB1"
    assert pack["listings"][0]["first_seen"] == "2026-11-30" and "sources" not in pack["listings"][0]
    m = nb.write_site(tmp_path, pack, "# r")
    body = (tmp_path / m["latest"]["file"]).read_bytes()
    assert m["latest"]["bytes"] == len(body) and m["latest"]["sha256"] == hashlib.sha256(body).hexdigest()
    assert nb.load_prev(tmp_path)["version"] == pack["version"]


def test_write_site_keeps_only_recent_packs(tmp_path):
    for d in range(1, 12):
        nb.write_site(tmp_path, nb.build_pack({"listings": [listing()]}, None, dt.datetime(2026, 12, d, tzinfo=dt.timezone.utc)), "")
    assert len(list((tmp_path / "packs").glob("*.json"))) == nb.KEEP_PACKS


def test_watch_lists_only_new_long_link_titles():
    page = '<a href="/a">Home</a><a href="/s/new">New Scholarship Programme for Balochistan Students</a><a href="/s/old">Old Programme Still Open Today</a>'
    f = fetcher({"https://h.example/robots.txt": "", "https://h.example/": page})
    leads = nb.watch(["https://h.example/"], f, {"https://h.example/s/old"})
    assert leads == [("https://h.example/", "https://h.example/s/new", "New Scholarship Programme for Balochistan Students")]


def test_report_lists_changed_and_leads():
    pack = {"generated": "2026-12-07", "version": "v", "listings": [listing(status="changed", review=["deadline"])]}
    md = nb.report_md(pack, {"demo": "changed"}, [("p", "https://x", "A new lead title here")], [])
    assert "demo: deadline" in md and "A new lead title here" in md
