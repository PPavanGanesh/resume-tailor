"""Fetch a job posting from a link.

Uses the public JSON APIs of Greenhouse, Lever and Ashby when the link points at
them (clean text, no scraping), then schema.org JobPosting markup, then generic
readable-text extraction. LinkedIn and some career sites block bots: pass the
posting text with --jd-file instead.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

UA = "resume-tailor/0.1 (+https://github.com/PPavanGanesh/resume-tailor)"


@dataclass
class Posting:
    url: str
    title: str
    company: str
    text: str
    source: str


class FetchError(RuntimeError):
    pass


def _html_to_text(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"(?i)<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def _get(client: httpx.Client, url: str) -> httpx.Response:
    try:
        r = client.get(url)
    except httpx.HTTPError as e:
        raise FetchError(f"could not fetch {url}: {e}") from e
    if r.status_code >= 400:
        raise FetchError(f"{url} returned HTTP {r.status_code}")
    return r


def _greenhouse(client, u) -> Posting | None:
    m = re.search(r"/([^/]+)/jobs/(\d+)", u.path)
    board = m.group(1) if m else None
    jid = m.group(2) if m else None
    if not jid:
        q = dict(p.split("=", 1) for p in u.query.split("&") if "=" in p)
        board, jid = q.get("for") or q.get("board"), q.get("gh_jid") or q.get("token")
    if not (board and jid):
        return None
    d = _get(client, f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{jid}").json()
    company = (d.get("company_name") or board).strip()
    return Posting(u.geturl(), d.get("title", ""), company, _html_to_text(d.get("content", "")), "greenhouse")


def _lever(client, u) -> Posting | None:
    parts = [p for p in u.path.split("/") if p]
    if len(parts) < 2:
        return None
    d = _get(client, f"https://api.lever.co/v0/postings/{parts[0]}/{parts[1]}").json()
    lists = "\n".join(f"{x.get('text', '')}\n{_html_to_text(x.get('content', ''))}" for x in d.get("lists", []))
    text = "\n\n".join([d.get("descriptionPlain", ""), lists, d.get("additionalPlain", "")])
    return Posting(u.geturl(), d.get("text", ""), parts[0], text.strip(), "lever")


def _ashby(client, u) -> Posting | None:
    parts = [p for p in u.path.split("/") if p]
    if len(parts) < 2:
        return None
    d = _get(client, f"https://api.ashbyhq.com/posting-api/job-board/{parts[0]}").json()
    for j in d.get("jobs", []):
        if j.get("id") == parts[1] or parts[1] in (j.get("jobUrl") or ""):
            text = j.get("descriptionPlain") or _html_to_text(j.get("descriptionHtml", ""))
            return Posting(u.geturl(), j.get("title", ""), parts[0], text, "ashby")
    return None


def _jsonld(page: str) -> tuple[str, str, str] | None:
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for it in items:
            if isinstance(it, dict) and it.get("@type") in ("JobPosting", ["JobPosting"]):
                org = it.get("hiringOrganization") or {}
                company = org.get("name", "") if isinstance(org, dict) else str(org)
                return it.get("title", ""), company, _html_to_text(it.get("description", ""))
    return None


class LoginWall(FetchError):
    """The site needs a login or blocks automated access; ask the user to paste the text."""


def linkedin_job_id(url: str) -> str | None:
    u = urlparse(url)
    if "linkedin.com" not in u.netloc.lower():
        return None
    q = parse_qs(u.query)
    if q.get("currentJobId"):
        return q["currentJobId"][0]
    m = re.search(r"/jobs/view/(?:[^/]*-)?(\d+)", u.path)
    return m.group(1) if m else None


def fetch(url: str, timeout: float = 20.0) -> Posting:
    u = urlparse(url)
    if u.scheme not in ("http", "https"):
        raise FetchError("job link must start with http:// or https://")
    host = u.netloc.lower()
    if "linkedin.com" in host:
        jid = linkedin_job_id(url)
        where = f" (https://www.linkedin.com/jobs/view/{jid})" if jid else ""
        raise LoginWall(f"LinkedIn doesn't allow automated access to job posts{where}. "
                        "Open the post, copy the full description, and paste it when asked, "
                        "or save it to a file and pass --jd-file job.txt.")
    with httpx.Client(headers={"User-Agent": UA}, follow_redirects=True, timeout=timeout) as client:
        try:
            if "greenhouse.io" in host or "gh_jid=" in u.query:
                p = _greenhouse(client, u)
                if p:
                    return p
            if host.endswith("lever.co"):
                p = _lever(client, u)
                if p:
                    return p
            if host.endswith("ashbyhq.com"):
                p = _ashby(client, u)
                if p:
                    return p
        except (FetchError, ValueError, KeyError):
            pass  # fall through to the generic page fetch
        page = _get(client, url).text
    found = _jsonld(page)
    if found and len(found[2]) > 200:
        return Posting(url, found[0], found[1], found[2], "json-ld")
    try:
        import trafilatura

        text = trafilatura.extract(page, include_comments=False) or ""
    except ImportError:  # pragma: no cover
        text = _html_to_text(page)
    title = html.unescape(re.search(r"<title>(.*?)</title>", page, re.S | re.I).group(1).strip()) \
        if re.search(r"<title>", page, re.I) else ""
    if len(text) < 300 or re.search(r"(?i)sign in|log in to|join linkedin|enable javascript", text[:400]):
        raise LoginWall("couldn't read the posting from that page (it may need a login or JavaScript). "
                        "Paste the description when asked, or save it to a file and pass --jd-file.")
    return Posting(url, title, "", text, "page")


def from_text(text: str, url: str = "") -> Posting:
    return Posting(url, "", "", text.strip(), "file")
