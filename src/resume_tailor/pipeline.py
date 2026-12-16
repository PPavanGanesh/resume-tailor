"""End-to-end run: job -> plan -> guard -> render -> fit one page -> review -> report."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import github, review, tailor
from .job import Posting
from .llm import Provider
from .models import JobProfile, Review
from .render import CompileError, compile_pdf, pdf_text, render, trim_once
from .resume import Resume


@dataclass
class Result:
    out_dir: Path
    tex: Path
    pdf: Path | None
    pages: int | None
    job: JobProfile
    draft: tailor.Draft
    ats: review.AtsResult | None
    tech: Review | None
    hr: Review | None
    trims: list[str] = field(default_factory=list)
    report: Path | None = None


def diagnose_master(resume: Resume) -> str:
    """Compile the untouched master to tell 'your file' problems from 'our output' problems."""
    import tempfile

    if not resume.source:
        return ""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "master.tex"
        p.write_text(resume.source, encoding="utf-8")
        try:
            compile_pdf(p)
        except CompileError:
            return ("Your master resume also fails to compile on its own, so fix it first "
                    "(run pdflatex on it and read the first error).")
    return ("Your master resume compiles on its own, so this is a resume-tailor bug. Please open an issue "
            "with the error above and the lines around it in the tailored resume.tex.")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "job"


def run(posting: Posting, resume: Resume, provider: Provider | None, out_root: Path,
        gh_user: str | None = None, make_pdf: bool = True, reviews: bool = True,
        log: Callable[[str], None] = print) -> Result:
    repos = []
    if gh_user:
        log(f"Reading public repos for {gh_user}...")
        try:
            repos = github.fetch_repos(gh_user)
            log(f"  {len(repos)} repos")
        except Exception as e:  # network or rate limit: continue with the resume alone
            log(f"  skipped GitHub ({e})")

    log("Reading the job posting...")
    job = tailor.analyze_job(provider, posting, resume)
    log(f"  {job.title or '(title unknown)'} at {job.company or '(company unknown)'}; "
        f"{len(job.must_have)} must-have keywords")

    log("Tailoring..." if provider else "Selecting bullets (offline mode, no rewriting)...")
    plan = tailor.plan(provider, job, posting, resume, repos) if provider else tailor.offline_plan(job, resume, posting.text)
    draft = tailor.apply_guard(plan, job, resume, repos)
    if provider:
        log(f"  (model via {provider.name})")
    errs = sum(1 for f in draft.flags if f.level == "error")
    log(f"  truth guard: {errs} fixes, {len(draft.flags) - errs} warnings")

    out = out_root / f"{slug(job.company or 'company')}-{slug(job.title or 'role')}"
    out.mkdir(parents=True, exist_ok=True)
    tex = out / "resume.tex"
    res = Result(out, tex, None, None, job, draft, None, None, None)

    tex.write_text(render(resume, draft), encoding="utf-8")
    (out / "plan.json").write_text(json.dumps({
        "job": job.model_dump(), "plan": plan.model_dump(),
        "flags": [asdict(f) for f in draft.flags]}, indent=2), encoding="utf-8")
    if make_pdf:
        log("Compiling and fitting to one page...")
        try:
            pdf, pages = compile_pdf(tex)
        except CompileError as e:
            raise CompileError(f"{e}\n{diagnose_master(resume)}") from None
        while pages > 1:
            what = trim_once(draft)
            if what is None:
                break
            res.trims.append(what)
            tex.write_text(render(resume, draft), encoding="utf-8")
            pdf, pages = compile_pdf(tex)
        res.pdf, res.pages = pdf, pages
        log(f"  {pages} page(s){', ' + str(len(res.trims)) + ' trims' if res.trims else ''}")

    facts = tailor.facts_text(resume, repos)
    text = pdf_text(res.pdf) if res.pdf else ""
    if text:
        res.ats = review.ats_check(text, job, facts)
    if reviews and provider and text:
        log("Technical reviewer...")
        res.tech = review.technical_review(provider, job, posting.text, text, facts)
        log("HR / recruiter reviewer...")
        res.hr = review.hr_review(provider, job, posting.text, text, facts)

    res.report = out / "report.md"
    res.report.write_text(report_md(res, posting), encoding="utf-8")
    (out / "plan.json").write_text(json.dumps({
        "job": job.model_dump(), "plan": plan.model_dump(),
        "flags": [asdict(f) for f in draft.flags], "trims": res.trims}, indent=2), encoding="utf-8")
    return res


def _review_md(title: str, r: Review | None) -> list[str]:
    if r is None:
        return []
    out = [f"## {title}: {r.score}/100", "", r.verdict, "", "**Strengths**", ""]
    out += [f"- {s}" for s in r.strengths]
    out += ["", "**Issues**", ""]
    order = {"high": 0, "medium": 1, "low": 2}
    for i in sorted(r.issues, key=lambda i: order[i.severity]):
        out.append(f"- **{i.severity}** ({i.where}): {i.problem} *Fix:* {i.fix}")
    if r.questions_to_ask_candidate:
        out += ["", "**Worth adding if true**", ""] + [f"- {q}" for q in r.questions_to_ask_candidate]
    return out + [""]


def report_md(r: Result, posting: Posting) -> str:
    j = r.job
    lines = [f"# {j.title or 'Role'} at {j.company or 'company'}", ""]
    if posting.url:
        lines += [f"Posting: {posting.url}", ""]
    lines += [f"Output: `{r.tex.name}`" + (f", `{r.pdf.name}` ({r.pages} page)" if r.pdf else ""), ""]
    if r.ats:
        a = r.ats
        lines += [f"## ATS keyword match: {a.score}/100", "",
                  "Measured on the text extracted from the PDF, the way an ATS parses it.", "",
                  f"- Must-have matched: {', '.join(a.matched_must) or 'none'}",
                  f"- Must-have missing: {', '.join(a.missing_must) or 'none'}",
                  f"- Nice-to-have matched: {', '.join(a.matched_nice) or 'none'}"]
        if a.could_add:
            lines.append(f"- In your facts but not on this page (consider swapping in): {', '.join(a.could_add)}")
        if a.gaps:
            lines.append(f"- True gaps (not in your resume or repos, so not added): {', '.join(a.gaps)}")
        lines.append("")
    lines += _review_md("Technical reviewer", r.tech)
    lines += _review_md("HR / recruiter reviewer", r.hr)
    if r.draft.flags:
        lines += ["## Truth guard", "", "Lines the guard changed or wants you to double-check:", ""]
        lines += [f"- **{f.level}** ({f.where}): {f.message}" for f in r.draft.flags] + [""]
    if r.trims:
        lines += ["## One-page fit", ""] + [f"- {t}" for t in r.trims] + [""]
    if r.draft.rationale:
        lines += ["## Why these bullets", "", r.draft.rationale, ""]
    return "\n".join(lines)
