"""Reviewer passes: a deterministic ATS parse check plus two model reviewers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import guard as G
from .llm import Provider
from .models import JobProfile, Review

TECH_SYSTEM = """You are a senior engineer and hiring manager for the role below, doing a resume screen.
Judge technical depth and fit the way you would in a real hiring-committee review:
- Do the bullets show ownership, technical difficulty, and measurable results relevant to THIS role?
- Which must-have requirements are clearly evidenced, weakly evidenced, or missing?
- Flag vague claims, buzzwords without substance, and anything an interviewer would immediately probe.
Every fix you suggest must rely only on facts already in the resume or the candidate facts. If a fix
needs information that is not there, put it under questions_to_ask_candidate instead. Be direct and specific."""

HR_SYSTEM = """You are an experienced technical recruiter screening resumes for the role below, plus an ATS expert.
Judge it the way a recruiter does in a six-second skim, then a closer read:
- Does the top third make the fit obvious (title match, summary, strongest skills)?
- Keyword alignment with the posting, readability, bullet length, consistent tense and dates,
  one-page fit, and anything that triggers a pass (gaps, unclear titles, wall-of-text bullets).
- Do not ask for anything the candidate cannot back up. Never suggest adding skills they do not have;
  list those under questions_to_ask_candidate.
Be direct and specific."""


@dataclass
class AtsResult:
    score: int
    matched_must: list[str]
    missing_must: list[str]
    matched_nice: list[str]
    missing_nice: list[str]
    gaps: list[str]          # missing from the resume AND from all candidate facts: true gaps
    could_add: list[str]     # missing from this resume but present in the candidate facts


def ats_check(pdf_text: str, job: JobProfile, bank: str) -> AtsResult:
    """Keyword coverage measured on text extracted from the compiled PDF, like an ATS parser sees it."""
    text = re.sub(r"\s+", " ", pdf_text)
    must = list(dict.fromkeys(job.must_have))
    nice = [k for k in dict.fromkeys(job.nice_to_have) if k not in must]
    mm = [k for k in must if G.in_text(k, text)]
    mn = [k for k in nice if G.in_text(k, text)]
    missing = [k for k in must + nice if k not in mm + mn]
    gaps = [k for k in missing if not G.in_text(k, bank)]
    could = [k for k in missing if k not in gaps]
    cov_must = len(mm) / len(must) if must else 1.0
    cov_nice = len(mn) / len(nice) if nice else 1.0
    return AtsResult(round(100 * (0.75 * cov_must + 0.25 * cov_nice)), mm,
                     [k for k in must if k not in mm], mn, [k for k in nice if k not in mn], gaps, could)


def _context(job: JobProfile, posting_text: str, resume_text: str, facts: str) -> str:
    return (f"ROLE: {job.title} at {job.company} ({job.seniority})\nMust have: {', '.join(job.must_have)}\n"
            f"Nice to have: {', '.join(job.nice_to_have)}\n\nPOSTING:\n{posting_text}\n\n"
            f"RESUME UNDER REVIEW (text as parsed from the PDF):\n{resume_text}\n\n"
            f"ALL CANDIDATE FACTS (the full master resume and repos, for judging what is fair to suggest):\n{facts}")


def technical_review(p: Provider, job, posting_text, resume_text, facts) -> Review:
    return p.structured(TECH_SYSTEM, _context(job, posting_text, resume_text, facts), Review)


def hr_review(p: Provider, job, posting_text, resume_text, facts) -> Review:
    return p.structured(HR_SYSTEM, _context(job, posting_text, resume_text, facts), Review)
