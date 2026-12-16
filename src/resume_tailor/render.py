"""Render a guarded draft back into the user's own LaTeX template, and compile it."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from . import latex as L
from .resume import Resume
from .tailor import Draft, DraftEntry


def _items(bullets: list[str]) -> str:
    if not bullets:
        return ""
    body = "\n".join(f"        \\resumeItem{{{b}}}" for b in bullets)
    return f"      \\resumeItemListStart\n{body}\n      \\resumeItemListEnd\n"


def _entry(d: DraftEntry, icons: bool) -> str:
    if d.entry is None:                                         # new project from a repo
        np, repo = d.new, d.repo
        link = f" \\href{{{repo.url}}}{{\\faGithub}}" if icons else ""
        head = f"\\textbf{{{L.escape(np.title)}}} $|$ \\emph{{{L.escape(np.stack)}}}{link}"
        date = repo.pushed_at[:4] if repo.pushed_at else ""
        return f"    \\resumeProjectHeading\n      {{{head}}}{{{date}}}\n" + _items(d.bullets)
    e = d.entry
    args = "".join(f"{{{a}}}" for a in e.args)
    cmd = "resumeSubheading" if e.kind == "sub" else "resumeProjectHeading"
    extra = ""
    if e.extra:
        # Free text right after a subheading (e.g. "Courses: ...") overlaps the heading in the
        # Jake template unless it sits in its own list item, so give it one without a bullet.
        body = re.sub(r"^\\small\s*\{(.*)\}$", r"\1", e.extra.strip(), flags=re.S)
        extra = ("      \\begin{itemize}[leftmargin=0.15in, label={}]\\item\\small{" + body
                 + "}\\end{itemize}\\vspace{-6pt}\n")
    return f"    \\{cmd}\n      {args}\n{extra}" + _items(d.bullets)


def _entries_section(name: str, ds: list[DraftEntry], icons: bool) -> str:
    body = "".join(_entry(d, icons) for d in ds if d.bullets or d.entry is not None)
    return f"\\section{{{name}}}\n  \\resumeSubHeadingListStart\n{body}  \\resumeSubHeadingListEnd\n"


_USEPKG = re.compile(r"^[ \t]*\\usepackage(?:\[([^\]]*)\])?\{([^}]*)\}[^\n]*$", re.M)


def clean_preamble(pre: str) -> str:
    """Merge repeated \\usepackage lines for the same package.

    Loading a package twice with different options (often hyperref) is a fatal
    "Option clash" in LaTeX. Keep the first load, with the union of all options.
    """
    pre_nc = "\n".join(re.sub(r"(?<!\\)%.*$", "", ln) for ln in pre.splitlines())
    seen: dict[str, list[str]] = {}
    for m in _USEPKG.finditer(pre_nc):
        for pkg in (x.strip() for x in m.group(2).split(",")):
            opts = [o.strip() for o in (m.group(1) or "").split(",") if o.strip()]
            seen.setdefault(pkg, [])
            seen[pkg] += [o for o in opts if o not in seen[pkg]]
    dupes = {p for p in seen if len(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b" + re.escape(p) + r"\b[^}]*\}",
                                                 pre_nc)) > 1}
    if not dupes:
        return pre
    done: set[str] = set()
    out = []
    for line in pre.splitlines(keepends=True):
        code = re.sub(r"(?<!\\)%.*$", "", line)
        m = _USEPKG.match(code.rstrip("\n"))
        pkgs = [x.strip() for x in m.group(2).split(",")] if m else []
        if m and len(pkgs) == 1 and pkgs[0] in dupes:
            pkg = pkgs[0]
            if pkg in done:
                out.append("% " + line if line.strip() else line)        # later load: commented out
                continue
            done.add(pkg)
            opts = seen[pkg]
            out.append(f"\\usepackage{'[' + ','.join(opts) + ']' if opts else ''}{{{pkg}}}"
                       f"  % merged by resume-tailor\n")
            continue
        out.append(line)
    return "".join(out)


def render(resume: Resume, draft: Draft) -> str:
    icons = "fontawesome" in resume.preamble
    out = [clean_preamble(resume.preamble), "\n", resume.header, "\n\n"]
    for s in resume.sections:
        k = s.key
        if any(w in k for w in ("summary", "objective", "profile")):
            if draft.summary:
                out.append(f"\\section{{{s.name}}}\n{draft.summary}\n\n")
        elif s.kind == "skills":
            lines = " \\\\\n".join(f"     \\textbf{{{c}}}{{: {', '.join(i)}}}" for c, i in draft.skills)
            out.append(f"\\section{{{s.name}}}\n \\begin{{itemize}}[leftmargin=0.15in, label={{}}]\n"
                       f"    \\small{{\\item{{\n{lines}\n    }}}}\n \\end{{itemize}}\n \\vspace{{-16pt}}\n\n")
        elif s.kind == "entries" and any(w in k for w in ("experience", "work", "employment")):
            out.append(_entries_section(s.name, draft.experience, icons) + "\n")
        elif s.kind == "entries" and "project" in k:
            out.append(_entries_section(s.name, draft.projects, icons) + "\n")
        elif s.kind == "entries":            # education and similar: keep everything, fix layout
            ds = [DraftEntry(e, [b.latex for b in e.bullets]) for e in s.entries]
            out.append(_entries_section(s.name, ds, icons) + "\n")
        else:
            out.append(f"\\section{{{s.name}}}{s.raw.rstrip()}\n\n")
    out.append("\\end{document}\n")
    return "".join(out)


class CompileError(RuntimeError):
    pass


INSTALL_HINT = ("pdflatex not found. Install a TeX distribution and retry:\n"
                "  Ubuntu/Debian: sudo apt install texlive-latex-base texlive-latex-extra "
                "texlive-fonts-recommended texlive-fonts-extra\n"
                "  macOS: brew install --cask mactex-no-gui\n"
                "  Windows: install MiKTeX (https://miktex.org)\n"
                "Or pass --no-pdf to write only the .tex file.")


def check_pdflatex() -> None:
    if not shutil.which("pdflatex"):
        raise CompileError(INSTALL_HINT)


def compile_pdf(tex_path: Path) -> tuple[Path, int]:
    if not shutil.which("pdflatex"):
        raise CompileError(INSTALL_HINT)
    d = tex_path.parent
    r = None
    for _ in range(2):
        r = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", tex_path.name],
                           cwd=d, capture_output=True, text=True)
    pdf = tex_path.with_suffix(".pdf")
    if r is None or r.returncode != 0 or not pdf.exists():
        log = (r.stdout if r else "").splitlines()
        errs = [i for i, ln in enumerate(log) if ln.startswith("!")]
        snippet = "\n".join(log[errs[0]:errs[0] + 6]) if errs else "\n".join(log[-15:])
        raise CompileError(f"pdflatex failed on {tex_path}:\n{snippet}\n"
                           f"Full log: {tex_path.with_suffix('.log')}. Check that your master resume "
                           "compiles on its own; the tailored .tex is kept so you can fix it by hand.")
    for ext in (".aux", ".log", ".out"):
        tex_path.with_suffix(ext).unlink(missing_ok=True)
    from pypdf import PdfReader

    return pdf, len(PdfReader(str(pdf)).pages)


def pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader

    return "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)


def trim_once(draft: Draft) -> str | None:
    """Remove the least important line. Returns a description, or None if nothing is left to cut.

    Projects are assumed ordered most relevant first; bullets within an entry likewise.
    """
    projs, exp = draft.projects, draft.experience

    def cut_bullet(ds, keep):
        cands = [d for d in ds if len(d.bullets) > keep]
        if not cands:
            return None
        d = cands[-1] if ds is projs else max(cands, key=lambda d: len(d.bullets))
        d.bullets.pop()
        return f"cut a bullet from '{_name(d)}'"

    steps = [
        lambda: cut_bullet(projs, 2),
        lambda: cut_bullet(exp, 3),
        lambda: (f"dropped project '{_name(projs.pop())}'" if len(projs) > 3 else None),
        lambda: cut_bullet(projs, 1),
        lambda: (draft.skills.pop() and "dropped the last skills line" if len(draft.skills) > 6 else None),
        lambda: cut_bullet(exp, 2),
        lambda: (f"dropped project '{_name(projs.pop())}'" if len(projs) > 2 else None),
        lambda: (draft.skills.pop() and "dropped the last skills line" if len(draft.skills) > 4 else None),
    ]
    for step in steps:
        if (what := step()):
            return what
    return None


def _name(d: DraftEntry) -> str:
    return d.new.title if d.entry is None else d.entry.title
