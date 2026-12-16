"""Structured outputs exchanged with the model. Kept small and flat on purpose."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class JobProfile(BaseModel):
    company: str = Field(description="Hiring company name, or empty if unknown")
    title: str = Field(description="Job title as posted. If the text never states it, infer the most "
                                   "likely title from the responsibilities (e.g. 'Robotics Engineer'). Never empty.")
    seniority: str = Field(description="intern, new grad, junior, mid, senior, staff, or unknown")
    domain: str = Field(description="One line on what the team builds")
    must_have: list[str] = Field(description="Hard requirements as short ATS keywords (tools, skills, degrees)")
    nice_to_have: list[str] = Field(description="Preferred qualifications as short ATS keywords")
    responsibilities: list[str] = Field(description="Up to 6 core responsibilities, one short line each")


class PlannedBullet(BaseModel):
    sources: list[str] = Field(description="Fact ids this line is based on, e.g. ['exp1.b2'] or ['gh:repo']")
    text: str = Field(description="The bullet in plain text. **bold** allowed for key results. No LaTeX.")


class PlannedEntry(BaseModel):
    entry_id: str = Field(description="Entry id from the resume (e.g. exp1, proj3)")
    bullets: list[PlannedBullet]


class NewProject(BaseModel):
    repo: str = Field(description="GitHub repo name from the facts (gh:<name>)")
    title: str
    stack: str = Field(description="Comma-separated tools, each one present in the repo facts")
    bullets: list[PlannedBullet]


class SkillLine(BaseModel):
    category: str
    items: list[str]


class TailorPlan(BaseModel):
    summary: str = Field(description="2-3 sentence summary aimed at this role, plain text")
    skills: list[SkillLine] = Field(description="Skill lines, reordered for the job, items only from the facts")
    experience: list[PlannedEntry] = Field(description="Experience entries to keep, in display order")
    projects: list[PlannedEntry] = Field(description="Projects to keep, most relevant first")
    new_projects: list[NewProject] = Field(default_factory=list,
                                           description="Optional projects built only from GitHub repo facts")
    rationale: str = Field(description="Two or three lines on the selection strategy")


class Issue(BaseModel):
    severity: Literal["high", "medium", "low"]
    where: str = Field(description="Section or bullet the issue is about")
    problem: str
    fix: str = Field(description="Concrete fix that uses only facts already in the resume or repos")


class Review(BaseModel):
    score: int = Field(description="0-100")
    verdict: str = Field(description="One sentence: would you advance this candidate and why")
    strengths: list[str]
    issues: list[Issue]
    questions_to_ask_candidate: list[str] = Field(
        description="Facts the candidate may have but did not state, worth adding if true")
