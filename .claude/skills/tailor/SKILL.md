---
name: tailor
description: Tailor the user's master LaTeX resume to a job posting (link or pasted text) with resume-tailor, then walk through the technical and HR review. Use when the user gives a job link or description and wants a tailored resume.
argument-hint: <job link or pasted job description>
allowed-tools: Bash(resume-tailor *), Bash(pdflatex *), Read, Write, Edit
---

# Tailor a resume to a job

Input: $ARGUMENTS

1. **Find the master resume.** Use `master.tex` in the current folder if it exists, otherwise the path in
   `RESUME_TAILOR_RESUME`, otherwise ask the user for the path once. Use `RESUME_TAILOR_GITHUB` as the
   GitHub username if it is set.
2. **Job input.** If the input is a link, pass it as the first argument. If it is pasted text, or a
   LinkedIn link (LinkedIn blocks bots), save the description to `jobs/<short-name>.txt` and pass `--jd-file`.
3. **Run** (it uses this same Claude subscription through `claude -p`):

   ```bash
   resume-tailor "<link>" -r <master.tex> [-g <github-user>] --provider claude-code
   ```

   If `resume-tailor` is not installed, tell the user to run `pip install -e .` in this repo.
4. **Report back** from `out/<company>-<role>/report.md`, in this order: the ATS score with true gaps,
   the two reviewer scores and verdicts, the high-severity issues, and anything the truth guard
   changed. Keep it short. Give the PDF path.
5. **Offer fixes.** If the user wants reviewer fixes applied, edit `out/.../resume.tex` directly and
   recompile with `pdflatex -interaction=nonstopmode resume.tex` in that folder. Keep it to one page.

## The one rule

Only rephrase, reorder, or select facts that are already in the master resume or the user's repos.
Never add a tool, number, title, or outcome the user has not stated, even if a reviewer suggests it.
If a fix needs a fact you do not have, ask the user whether it is true before adding it.
