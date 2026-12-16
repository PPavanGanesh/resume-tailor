import shutil
from pathlib import Path

import pytest

from resume_tailor import guard, job, latex, resume, tailor
from resume_tailor.models import (JobProfile, NewProject, PlannedBullet, PlannedEntry, Review,
                                  SkillLine, TailorPlan)
from resume_tailor.pipeline import run

EX = Path(__file__).parent.parent / "examples"


@pytest.fixture
def master():
    return resume.parse((EX / "sample_resume.tex").read_text())


@pytest.fixture
def posting():
    return job.from_text((EX / "sample_job.txt").read_text())


JOB = JobProfile(company="Example Dynamics", title="Robot Learning Engineer", seniority="mid",
                 domain="manipulation robots", must_have=["Python", "PyTorch", "imitation learning", "ROS2",
                                                          "Kubernetes"],
                 nice_to_have=["C++", "sim-to-real", "Isaac Sim"], responsibilities=["train policies"])


def test_parse_sections(master):
    kinds = {s.name: s.kind for s in master.sections}
    assert kinds == {"Summary": "text", "Education": "entries", "Technical Skills": "skills",
                     "Experience": "entries", "Projects": "entries", "Honors and Awards": "items"}
    b = master.bullets()
    assert "82%" in b["exp1.b1"].text
    assert master.section("skill").skills[1] == ("Robotics", ["ROS2", "MoveIt", "MuJoCo", "Gazebo", "OMPL"])
    assert master.entries()["edu1"].extra.startswith("\\small")


def test_escape_roundtrip():
    assert latex.escape("cut errors by 15% & **4x** faster_now") == \
        r"cut errors by 15\% \& \textbf{4x} faster\_now"
    assert latex.to_text(r"\textbf{28.5\%} lower in $(x, y, \theta)$") == "28.5% lower in (x, y, theta)"


def test_guard_catches_invented_numbers_and_job_keywords():
    cited = "Trained a diffusion policy on a UR5 from 400 demonstrations, reaching 82% success."
    bank = cited + " Python PyTorch ROS2"
    flags = guard.check_line("Trained a diffusion policy on Kubernetes from 900 demos, reaching 82% success.",
                             "x", cited, bank, ["Kubernetes"])
    msgs = " ".join(f.message for f in flags)
    assert "'900'" in msgs and "Kubernetes" in msgs and "'82'" not in msgs


class FakeProvider:
    """Plays a model that mostly behaves but tries to slip in a few lies."""
    name = "fake"

    def structured(self, system, user, schema):
        if schema is JobProfile:
            return JOB
        if schema is Review:
            return Review(score=70, verdict="Advance to phone screen.", strengths=["Real robot work"],
                          issues=[], questions_to_ask_candidate=["Any Kubernetes use?"])
        assert "never add" in system.lower()
        return TailorPlan(
            summary="Robot learning engineer who trained a diffusion policy on a UR5 from 400 demonstrations.",
            skills=[SkillLine(category="Learning", items=["PyTorch", "Imitation Learning", "Kubernetes"]),
                    SkillLine(category="Robotics", items=["ROS2", "MuJoCo"])],
            experience=[PlannedEntry(entry_id="exp1", bullets=[
                PlannedBullet(sources=["exp1.b1"], text="Trained an **imitation learning** diffusion policy for bin "
                              "picking on a UR5 from 400 demonstrations, reaching 82% success on unseen objects."),
                PlannedBullet(sources=["exp1.b3"], text="Cut the sim-to-real gap from 40% to 5% with Kubernetes."),
                PlannedBullet(sources=["exp9.b9"], text="Led a team of 12 engineers."),
            ])],  # exp2 left out on purpose
            projects=[PlannedEntry(entry_id="proj1", bullets=[
                PlannedBullet(sources=["proj1.b1"], text="Trained a PPO locomotion policy in MuJoCo that walks "
                              "over rough terrain at 0.8 m/s.")])],
            new_projects=[NewProject(repo="gh:nope", title="Fake", stack="Rust", bullets=[])],
            rationale="Lead with manipulation learning.")


def test_full_run_with_guard(tmp_path, master, posting):
    r = run(posting, master, FakeProvider(), tmp_path, make_pdf=False, log=lambda *_: None)
    msgs = [f.message for f in r.draft.flags]
    # invented skill removed
    assert all("Kubernetes" not in i for _, items in r.draft.skills for i in items)
    assert any("Kubernetes" in m and "skill" in m for m in msgs)
    exp1 = r.draft.experience[0]
    # good rewrite kept, lie reverted to the original line, unknown fact dropped
    assert any("imitation learning" in b for b in exp1.bullets)
    assert any("40\\% to 12\\%" in b for b in exp1.bullets)
    assert not any("12 engineers" in b for b in exp1.bullets)
    # job left out by the model is added back
    assert [d.entry.id for d in r.draft.experience] == ["exp1", "exp2"]
    assert any("unknown repo" in m for m in msgs)
    tex = r.tex.read_text()
    assert "\\textbf{imitation learning}" in tex and "Kubernetes" not in tex
    assert r.report.exists() and "Truth guard" in r.report.read_text()


@pytest.mark.skipif(not shutil.which("pdflatex"), reason="pdflatex not installed")
def test_offline_compiles_to_one_page(tmp_path, master, posting):
    r = run(posting, master, None, tmp_path, log=lambda *_: None)
    assert r.pages == 1
    assert r.ats is not None and r.ats.score > 0
    assert "Alex Rivera" in r.pdf.read_bytes().decode("latin-1", "ignore") or r.pdf.exists()


def test_jsonld_extraction():
    page = ('<html><script type="application/ld+json">{"@type": "JobPosting", "title": "Robotics Engineer", '
            '"hiringOrganization": {"name": "Acme"}, "description": "<p>Build robots.</p><ul><li>ROS2</li></ul>"}'
            '</script></html>')
    title, company, text = job._jsonld(page)
    assert (title, company) == ("Robotics Engineer", "Acme") and "- ROS2" in text


def test_claude_code_provider_with_fake_cli(tmp_path, monkeypatch):
    from resume_tailor import llm

    fake = tmp_path / "claude"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "assert '-p' in args and '--json-schema' in args and sys.stdin.read()\n"
        "schema = json.loads(args[args.index('--json-schema') + 1])\n"
        "assert 'score' in schema['properties']\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'result': '', 'structured_output': {\n"
        "  'score': 80, 'verdict': 'ok', 'strengths': [], 'issues': [], 'questions_to_ask_candidate': []}}))\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{__import__('os').environ['PATH']}")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    p = llm.get_provider("auto")
    assert p.name == "claude-code"
    assert p.structured("sys", "hello", Review).score == 80


def test_linkedin_gets_clear_message():
    url = ("https://www.linkedin.com/jobs/search-results/?currentJobId=4502782295&eBP=X"
           "&keywords=robotics%20engineer")
    assert job.linkedin_job_id(url) == "4502782295"
    assert job.linkedin_job_id("https://www.linkedin.com/jobs/view/robotics-engineer-at-acme-123456") == "123456"
    with pytest.raises(job.LoginWall, match="jobs/view/4502782295"):
        job.fetch(url)


def test_clean_preamble_merges_duplicate_packages():
    from resume_tailor.render import clean_preamble

    pre = ("\\documentclass{article}\n\\usepackage[hidelinks]{hyperref}\n\\usepackage{enumitem}\n"
           "% \\usepackage{hyperref}\n\\usepackage[pdftex]{hyperref}\n\\begin{document}")
    out = clean_preamble(pre)
    assert "\\usepackage[hidelinks,pdftex]{hyperref}" in out
    assert out.count("{hyperref}") == 3          # merged line + old commented + newly commented
    assert "\n% \\usepackage[pdftex]{hyperref}" in out
    assert clean_preamble("\\usepackage{a}\n\\usepackage{b}\n") == "\\usepackage{a}\n\\usepackage{b}\n"
