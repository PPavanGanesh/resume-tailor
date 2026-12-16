"""Pull public repo facts (description, languages, topics, README excerpt) from GitHub."""

from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass

import httpx

API = "https://api.github.com"


@dataclass
class RepoFact:
    name: str
    url: str
    description: str
    language: str
    topics: list[str]
    stars: int
    pushed_at: str
    readme: str

    @property
    def id(self) -> str:
        return f"gh:{self.name}"

    def text(self) -> str:
        meta = ", ".join(x for x in [self.language, *self.topics] if x)
        return f"{self.name}: {self.description} [{meta}]\n{self.readme}".strip()


def _clean_readme(md: str, limit: int) -> str:
    md = re.sub(r"```.*?```", "", md, flags=re.S)           # code blocks
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)            # images
    md = re.sub(r"<[^>]+>", "", md)
    md = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", md)
    md = re.sub(r"\n\s*\n+", "\n", md)
    return md.strip()[:limit]


def fetch_repos(user: str, max_repos: int = 12, readme_chars: int = 2500,
                timeout: float = 20.0) -> list[RepoFact]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "resume-tailor"}
    if tok := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {tok}"
    out: list[RepoFact] = []
    with httpx.Client(headers=headers, timeout=timeout) as c:
        r = c.get(f"{API}/users/{user}/repos", params={"per_page": 100, "sort": "pushed"})
        r.raise_for_status()
        repos = [x for x in r.json() if not x.get("fork") and not x.get("archived")]
        repos.sort(key=lambda x: (x.get("stargazers_count", 0), x.get("pushed_at", "")), reverse=True)
        for x in repos[:max_repos]:
            readme = ""
            rr = c.get(f"{API}/repos/{user}/{x['name']}/readme")
            if rr.status_code == 200 and rr.json().get("content"):
                raw = base64.b64decode(rr.json()["content"]).decode("utf-8", "replace")
                readme = _clean_readme(raw, readme_chars)
            out.append(RepoFact(
                name=x["name"], url=x["html_url"], description=x.get("description") or "",
                language=x.get("language") or "", topics=x.get("topics") or [],
                stars=x.get("stargazers_count", 0), pushed_at=x.get("pushed_at", ""), readme=readme))
    return out
