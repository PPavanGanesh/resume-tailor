"""Turn (job, resume, repos) into a guarded draft."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import guard as G
from . import latex as L
from .github import RepoFact
from .job import Posting
from .llm import Provider
from .models import JobProfile, NewProject, PlannedBullet, PlannedEntry, SkillLine, TailorPlan
from .resume import Entry, Resume

TRUTH_RULES = """Hard rules, no exceptions:
- Use only facts present in the CANDIDATE FACTS. Rephrase, reorder, merge, shorten, and emphasize; never add.
- Never add a tool, metric, number, employer, title, date, scale, or outcome that is not in the cited facts.
- Never copy a requirement from the job post into the resume unless the facts already show it.
- Every bullet must cite the fact ids it is based on. A bullet that cites nothing will be deleted.
- If the candidate lacks something the job wants, leave it out. It will be reported as a gap, which is fine."""

JD_SYSTEM = ("You extract structured requirements from job postings for an ATS-aware resume tool. "
             "Be literal: only list what the posting says. The text may be pasted without its header; "
             "then infer the job title from the content rather than leaving it empty.")

TAILOR_SYSTEM = f"""You are an expert technical resume writer who tailors a one-page resume to a specific job.

{TRUTH_RULES}

Writing style for bullets:
- Start with a strong past-tense verb. One line to one and a half lines (about 20-30 words).
- Lead with the outcome or what was built, then how. Keep every metric that exists in the fact.
- Use the job's vocabulary only where the fact genuinely matches it (e.g. "motion planning" if the fact is planning).
- **bold** at most one key result per bullet.

Selection:
- Keep every experience entry (do not hide jobs), but choose and order its bullets for this job: 2-4 per entry.
- Pick the 3-4 most relevant projects with 1-2 bullets each. Order projects by relevance.
- Budget for one page: about 14-17 bullets in total.
- Skills: keep the candidate's categories but reorder items so job-relevant ones come first; drop irrelevant items to keep each line short. Items must come from the facts.
- The summary is 2-3 sentences, specific to this role and company, built only from facts."""


@dataclass
class DraftEntry:
    entry: Entry | None
    bullets: list[str]                     # rendered LaTeX bullets
    new: NewProject | None = None
    repo: RepoFact | None = None


@dataclass
class Draft:
    summary: str | None                   # LaTeX
    skills: list[tuple[str, list[str]]]
    experience: list[DraftEntry]
    projects: list[DraftEntry]
    flags: list[G.Flag] = field(default_factory=list)
    rationale: str = ""


def facts_text(resume: Resume, repos: list[RepoFact]) -> str:
    out = ["# RESUME", resume.plain_text()]
    if repos:
        out.append("\n# GITHUB REPOS (cite as gh:<name>)")
        out += [f"[gh:{r.name}] {r.text()}" for r in repos]
    return "\n".join(out)


def analyze_job(provider: Provider | None, posting: Posting, resume: Resume) -> JobProfile:
    if provider is None:
        return offline_profile(posting, resume)
    user = f"Job link: {posting.url}\nTitle hint: {posting.title}\nCompany hint: {posting.company}\n\nPOSTING:\n{posting.text}"
    prof = provider.structured(JD_SYSTEM, user, JobProfile)
    prof.title = prof.title.strip() or posting.title or "Role"
    prof.company = prof.company.strip() or posting.company
    return prof


def plan(provider: Provider, job: JobProfile, posting: Posting, resume: Resume,
         repos: list[RepoFact]) -> TailorPlan:
    user = (f"TARGET ROLE: {job.title} at {job.company} ({job.seniority})\n"
            f"Team: {job.domain}\nMust have: {', '.join(job.must_have)}\n"
            f"Nice to have: {', '.join(job.nice_to_have)}\n"
            f"Responsibilities:\n- " + "\n- ".join(job.responsibilities) +
            f"\n\nFULL POSTING:\n{posting.text}\n\n"
            f"CANDIDATE FACTS (ids in brackets):\n{facts_text(resume, repos)}\n\n"
            "Return the tailored plan. Only use entry ids that exist in the facts. "
            "Use new_projects only for a GitHub repo that is clearly relevant and not already a resume project.")
    return provider.structured(TAILOR_SYSTEM, user, TailorPlan)


# ---------------------------------------------------------------- offline mode

def _vocab(resume: Resume) -> list[str]:
    words = set(resume.skill_items())
    for s in resume.skill_items():
        words |= {p.strip() for p in re.split(r"[()]", s) if len(p.strip()) > 2}
    return sorted(words, key=len, reverse=True)


def offline_profile(posting: Posting, resume: Resume) -> JobProfile:
    found = [w for w in _vocab(resume) if G.in_text(w, posting.text)]
    first = next((ln.strip() for ln in posting.text.splitlines() if ln.strip()), "")
    return JobProfile(company=posting.company, title=posting.title or first[:80], seniority="unknown",
                      domain="", must_have=found, nice_to_have=[], responsibilities=[])


_STOP = set("""a an and are as at be by for from has have in into is it its of on or our that the this to
was we were will with you your using use used built build team work role about across over than""".split())


def _content_words(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z+#-]{2,}", text.lower())
    return {w.rstrip("s") for w in words if w not in _STOP}


def offline_plan(job: JobProfile, resume: Resume, posting_text: str = "") -> TailorPlan:
    """Keyword-overlap selection with no rewriting. Works without any API key."""
    kws = job.must_have + job.nice_to_have
    jd_words = _content_words(posting_text)

    def score(text: str) -> float:
        return sum(2 for k in kws if G.in_text(k, text)) + len(_content_words(text) & jd_words) * 0.5

    def entries(section_names, max_bullets, max_entries=None):
        sec = resume.section(*section_names)
        if not sec:
            return []
        ranked = sorted(sec.entries, key=lambda e: -(score(e.heading_text)
                                                      + max([score(b.text) for b in e.bullets] or [0]))) \
            if max_entries else sec.entries
        out = []
        for e in ranked[: max_entries or len(ranked)]:
            bs = sorted(e.bullets, key=lambda b: -score(b.text))[:max_bullets]
            bs = [b for b in e.bullets if b in bs]
            out.append(PlannedEntry(entry_id=e.id, bullets=[PlannedBullet(sources=[b.id], text=b.text) for b in bs]))
        return out

    skills = []
    sk = resume.section("skill")
    for cat, items in (sk.skills if sk else []):
        skills.append(SkillLine(category=cat, items=sorted(items, key=lambda i: -score(i))))
    summ = resume.section("summary", "objective", "profile")
    return TailorPlan(summary=L.to_text(summ.raw) if summ else "", skills=skills,
                      experience=entries(("experience", "work", "employment"), 3),
                      projects=entries(("project",), 2, max_entries=4),
                      rationale="Offline mode: picked bullets by keyword overlap with the posting, no rewriting.")


# ---------------------------------------------------------------- guard

def apply_guard(p: TailorPlan, job: JobProfile, resume: Resume, repos: list[RepoFact]) -> Draft:
    bullets = resume.bullets()
    entries = resume.entries()
    repo_map = {r.id: r for r in repos}
    bank = facts_text(resume, repos)
    jd_kws = list(dict.fromkeys(job.must_have + job.nice_to_have))
    flags: list[G.Flag] = []

    def cited_text(ids: list[str]) -> str | None:
        parts = []
        for i in ids:
            i = i.strip().strip("[]")
            if i in bullets:
                parts.append(bullets[i].text)
            elif i in repo_map:
                parts.append(repo_map[i].text())
            elif i in entries:
                parts.append(entries[i].heading_text + " " + L.to_text(entries[i].extra))
            else:
                return None
        return " ".join(parts) if parts else None

    def guard_bullet(b: PlannedBullet, where: str) -> str | None:
        src = cited_text(b.sources)
        if src is None:
            flags.append(G.Flag("error", where, f"cites unknown fact {b.sources}; dropped: \"{b.text[:70]}\""))
            return None
        if len(b.sources) == 1 and b.sources[0] in bullets and G.norm(b.text.replace("**", "")) == G.norm(src):
            return bullets[b.sources[0]].latex                     # unchanged: keep original formatting
        fl = G.check_line(b.text, where, src, bank, jd_kws)
        flags.extend(fl)
        if any(f.level == "error" for f in fl):
            own = [s for s in b.sources if s in bullets]
            if own:
                flags.append(G.Flag("error", where, f"rewrite reverted to your original line {own[0]}"))
                return bullets[own[0]].latex
            flags.append(G.Flag("error", where, f"dropped: \"{b.text[:70]}\""))
            return None
        return L.escape(b.text)

    def guard_entries(planned: list[PlannedEntry], label: str) -> list[DraftEntry]:
        out, seen = [], set()
        for pe in planned:
            e = entries.get(pe.entry_id)
            if e is None or pe.entry_id in seen:
                flags.append(G.Flag("error", label, f"unknown or repeated entry '{pe.entry_id}' skipped"))
                continue
            seen.add(pe.entry_id)
            bs = [x for i, b in enumerate(pe.bullets) if (x := guard_bullet(b, f"{e.title} #{i + 1}"))]
            out.append(DraftEntry(e, bs))
        return out

    # summary
    summary = None
    if p.summary.strip():
        fl = G.check_line(p.summary, "summary", bank, bank, jd_kws)
        flags.extend(fl)
        if any(f.level == "error" for f in fl):
            orig = resume.section("summary", "objective", "profile")
            summary = orig.raw.strip() if orig else None
            flags.append(G.Flag("error", "summary", "kept your original summary"))
        else:
            summary = L.escape(p.summary.strip())

    # skills
    skills = []
    for line in p.skills:
        keep = []
        for it in line.items:
            if (f := G.check_skill(it, bank)):
                flags.append(f)
            else:
                keep.append(L.escape(it))
        if keep:
            skills.append((L.escape(line.category), keep))

    experience = guard_entries(p.experience, "experience")
    # never silently hide a job: re-add any experience entry the model left out
    exp_sec = resume.section("experience", "work", "employment")
    if exp_sec:
        have = {d.entry.id for d in experience if d.entry}
        for e in exp_sec.entries:
            if e.id not in have:
                flags.append(G.Flag("warn", "experience", f"model left out '{e.title}'; added back"))
                experience.append(DraftEntry(e, [b.latex for b in e.bullets[:2]]))
        order = {e.id: k for k, e in enumerate(exp_sec.entries)}
        experience.sort(key=lambda d: order.get(d.entry.id, 99))
    projects = guard_entries(p.projects, "projects")

    for np in p.new_projects:
        repo = repo_map.get(np.repo if np.repo.startswith("gh:") else f"gh:{np.repo}")
        if repo is None:
            flags.append(G.Flag("error", "projects", f"unknown repo '{np.repo}' skipped"))
            continue
        stack = [s.strip() for s in np.stack.split(",") if s.strip()]
        bad = [s for s in stack if not G.in_text(s, repo.text())]
        if bad:
            flags.append(G.Flag("warn", np.title, f"stack items not in repo facts removed: {', '.join(bad)}"))
        np.stack = ", ".join(s for s in stack if s not in bad)
        bs = [x for i, b in enumerate(np.bullets) if (x := guard_bullet(b, f"{np.title} #{i + 1}"))]
        if bs:
            projects.append(DraftEntry(None, bs, new=np, repo=repo))

    return Draft(summary=summary, skills=skills, experience=experience, projects=projects,
                 flags=flags, rationale=p.rationale)
