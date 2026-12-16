"""Command line entry point: ``resume-tailor <job-url> --resume master.tex``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, job, resume
from .llm import LLMError, get_provider
from .pipeline import run
from .render import CompileError, check_pdflatex


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="resume-tailor",
        description="Tailor a LaTeX resume to a job posting without inventing anything, "
                    "then review it like a hiring manager and a recruiter would.")
    ap.add_argument("url", nargs="?", help="job posting link (Greenhouse, Lever, Ashby, or most career pages)")
    ap.add_argument("-r", "--resume", required=True, type=Path, help="master resume (.tex, Jake template style)")
    ap.add_argument("--jd-file", type=Path, help="job description text file, or - to read from stdin (for LinkedIn or pages that block bots)")
    ap.add_argument("-g", "--github", help="GitHub username whose public repos count as facts")
    ap.add_argument("-o", "--out", type=Path, default=Path("out"), help="output folder (default: out/)")
    ap.add_argument("--provider", default="auto", choices=["auto", "claude-code", "claude", "openai"],
                    help="auto (default): Anthropic API if ANTHROPIC_API_KEY is set, else Claude Code. "
                         "claude-code: runs `claude -p`, uses your Claude subscription. "
                         "claude: Anthropic API. openai: any OpenAI-compatible endpoint, such as Ollama")
    ap.add_argument("--model", help="model id or alias (claude API default: claude-opus-5-5; "
                                    "claude-code default: your Claude Code model)")
    ap.add_argument("--base-url", help="base URL for --provider openai (e.g. http://localhost:11434/v1)")
    ap.add_argument("--offline", action="store_true", help="no model: keyword-based selection, no rewriting")
    ap.add_argument("--no-review", action="store_true", help="skip the two reviewer passes")
    ap.add_argument("--no-pdf", action="store_true", help="write .tex only, skip pdflatex")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    if not a.url and not a.jd_file:
        ap.error("give a job link or --jd-file")
    try:
        if not a.no_pdf:
            check_pdflatex()          # fail before spending any model calls
        master = resume.parse(a.resume.read_text(encoding="utf-8"))
        if a.jd_file:
            text = sys.stdin.read() if str(a.jd_file) == "-" else a.jd_file.read_text(encoding="utf-8")
            posting = job.from_text(text, a.url or "")
        else:
            try:
                posting = job.fetch(a.url)
            except job.LoginWall as e:
                if not sys.stdin.isatty():
                    raise
                print(f"{e}\n\nPaste the job description below, then press Ctrl-D "
                      "(Ctrl-Z then Enter on Windows):", file=sys.stderr)
                text = sys.stdin.read()
                if len(text.strip()) < 200:
                    raise job.FetchError("that description looks too short; try --jd-file") from None
                posting = job.from_text(text, a.url)
        provider = None if a.offline else get_provider(a.provider, a.model, a.base_url)
        r = run(posting, master, provider, a.out, gh_user=a.github, make_pdf=not a.no_pdf,
                reviews=not a.no_review)
    except (job.FetchError, LLMError, CompileError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print()
    print(f"Done: {r.pdf or r.tex}")
    if r.ats:
        print(f"ATS keyword match: {r.ats.score}/100")
    if r.tech:
        print(f"Technical reviewer: {r.tech.score}/100  {r.tech.verdict}")
    if r.hr:
        print(f"HR reviewer: {r.hr.score}/100  {r.hr.verdict}")
    print(f"Full report: {r.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
