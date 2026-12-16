# resume-tailor

Tailor your LaTeX resume to a job posting from just the link, **without inventing anything**, then get it
reviewed the way a hiring manager and a recruiter would read it.

```bash
resume-tailor https://job-boards.greenhouse.io/acme/jobs/123 --resume master.tex --github your-username
```

Example output (illustrative):

```
Reading public repos for your-username...
Reading the job posting...
  Robot Learning Engineer at Acme; 9 must-have keywords
Tailoring...
  truth guard: 2 fixes, 1 warnings
Compiling and fitting to one page...
Technical reviewer...
HR / recruiter reviewer...

Done: out/acme-robot-learning-engineer/resume.pdf
ATS keyword match: 84/100
Technical reviewer: 78/100  Advance to a technical phone screen; strong manipulation-learning evidence.
HR reviewer: 81/100  Clear fit in the top third; tighten two long bullets.
Full report: out/acme-robot-learning-engineer/report.md
```

## Why another resume tool

Most AI resume tools happily "tailor" by pasting the job's requirements into your resume. That gets you
past an ATS and then sinks you in the interview. resume-tailor is built around one rule:

> Only rephrase, reorder, and select facts that are already in your resume or your public repos.

The model is asked to follow that rule, and a **deterministic truth guard** checks every line anyway:

| Check | What happens |
|---|---|
| A bullet cites a fact id that doesn't exist | bullet dropped |
| A number (28.5%, 4x, 300 demos) is not in the cited fact | rewrite reverted to your original line |
| A job-post keyword (e.g. "Kubernetes") appears but none of your facts mention it | reverted, and listed as a true gap |
| A skill is not anywhere in your resume or repos | removed from the skills section |
| A tech term appears that isn't in your facts | kept, flagged for you to check |
| The model drops one of your jobs | added back (no silent gaps in your history) |

Everything the guard did is listed in `report.md`.

## What you get

`out/<company>-<role>/`

- `resume.tex` and `resume.pdf`: your own template and preamble, one page (the tool trims the least
  relevant lines until it fits, and tells you what it cut).
- `report.md`:
  - **ATS keyword match**, measured on text extracted from the compiled PDF (what an ATS actually parses),
    split into *matched*, *in your facts but not on this page*, and *true gaps*.
  - **Technical reviewer**: a hiring manager for the role on depth, relevance, and claims that will be probed.
  - **HR / recruiter reviewer**: the six-second skim, keyword alignment, readability, red flags.
  - Both reviewers may only suggest fixes backed by your facts; anything else becomes a
    "worth adding if true" question for you.
- `plan.json`: the parsed job, the model's plan with fact citations, guard flags.

## Install

Requires Python 3.10+ and a TeX distribution with `pdflatex`:

```bash
# Ubuntu / Debian / WSL
sudo apt install texlive-latex-base texlive-latex-extra texlive-fonts-recommended texlive-fonts-extra
# macOS
brew install --cask mactex-no-gui
# Windows: install MiKTeX from https://miktex.org
```

Then:

```bash
pip install git+https://github.com/PPavanGanesh/resume-tailor
```

### Pick how it talks to Claude

| You have | Use | Setup |
|---|---|---|
| A Claude Pro or Max subscription | **Claude Code** (no API key) | Install [Claude Code](https://claude.com/claude-code) and run `claude` once to log in |
| An Anthropic API account | **Anthropic API** | `ant auth login`, or set `ANTHROPIC_API_KEY` |
| Neither | `--offline` or a local model | See below |

With the default `--provider auto`, the tool uses the API when `ANTHROPIC_API_KEY` is set and Claude Code
otherwise. Through Claude Code each step runs as a headless `claude -p` call with a JSON schema, in an
empty temporary folder with file, shell, and web tools turned off, so it only sees the resume and posting
text the tool hands it. Usage counts against your subscription's limits.

## Usage

```bash
# from a link (Greenhouse, Lever, and Ashby use their public APIs; other pages use schema.org/JobPosting or page text)
resume-tailor <job-url> -r master.tex -g <github-username>

# always quote links: an unquoted & splits the command in your shell
resume-tailor "https://jobs.lever.co/acme/1234?lever-source=x&y=z" -r master.tex

# LinkedIn and some career sites block bots: you'll be asked to paste the description,
# or pass it as a file (or - for stdin)
resume-tailor --jd-file job.txt -r master.tex

# force a provider
resume-tailor <job-url> -r master.tex --provider claude-code   # your Claude subscription
resume-tailor <job-url> -r master.tex --provider claude        # Anthropic API

# no model at all: keyword-based selection, no rewriting, still compiles and runs the ATS check
resume-tailor --jd-file job.txt -r master.tex --offline

# any OpenAI-compatible endpoint, e.g. a local model through Ollama
pip install "resume-tailor[openai] @ git+https://github.com/PPavanGanesh/resume-tailor"
resume-tailor <job-url> -r master.tex --provider openai --base-url http://localhost:11434/v1 --model qwen2.5:14b
```

Try it on the fictional example: `resume-tailor --jd-file examples/sample_job.txt -r examples/sample_resume.tex --offline`.

### Inside Claude Code

The repo ships a `/tailor` skill. Clone it, `pip install -e .`, put your resume at `master.tex`
(or set `RESUME_TAILOR_RESUME`), then:

```
claude
> /tailor https://jobs.lever.co/acme/1234
```

Claude runs the tool, summarizes the report, and can apply the reviewers' fixes for you, under the same
no-invented-facts rule. You can also paste a job description instead of a link.

### Troubleshooting

- `ModuleNotFoundError: No module named 'resume_tailor'`: reinstall from the repo folder inside the
  environment you run it from: `pip install -U pip && pip install -e .` (or `pip install .`).
- `-r: command not found` or `[1] 12345` lines: the link wasn't quoted; wrap it in double quotes.
- `Claude Code error ... logged in`: run `claude` once and log in, then retry.

### Resume format

Built for the popular [Jake Gutierrez template](https://github.com/jakegut/resume) and its variants:
`\section{...}`, `\resumeSubheading{}{}{}{}`, `\resumeProjectHeading{}{}`, `\resumeItem{}`, and a skills
section written as `\textbf{Category}{: a, b, c}`. Keep a long **master** resume with every bullet you
have ever written; the tool picks from it. Sections it does not recognise (awards, publications) are kept as is.

`GITHUB_TOKEN` is optional and only raises the GitHub API rate limit.

## How it works

1. **Fetch** the posting and extract a structured job profile (must-haves, nice-to-haves, responsibilities).
2. **Collect facts**: every bullet in your master resume gets an id (`exp1.b2`), and each public repo becomes
   a fact (`gh:repo`) from its description, topics, languages, and README.
3. **Plan**: the model selects and rewrites bullets, reorders skills, and writes a summary, citing fact ids.
4. **Guard**: the deterministic checks above.
5. **Render** into your own template, compile, and trim to one page.
6. **Review**: ATS parse check, then technical and HR reviewers.

## Roadmap

- [ ] Reviewer-driven revision loop (apply accepted fixes, re-check)
- [ ] Interview prep for shortlisted roles: likely questions from the posting, mapped to your own stories
- [ ] Cover letter from the same fact base, same guard
- [ ] Markdown and JSON Resume input

## Credits

The example resume uses [Jake Gutierrez's resume template](https://github.com/jakegut/resume) (MIT). The person in it is fictional.

## License

MIT
