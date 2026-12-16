"""Parse a Jake Gutierrez-style LaTeX resume into structured, citable facts.

Every bullet gets a stable id (for example ``exp2.b1``) so the tailoring model can
cite where each rewritten line came from, and the guard can check it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import latex as L


@dataclass
class Bullet:
    id: str
    latex: str

    @property
    def text(self) -> str:
        return L.to_text(self.latex)


@dataclass
class Entry:
    id: str
    kind: str                 # "sub" (resumeSubheading) or "project" (resumeProjectHeading)
    args: list[str]           # raw LaTeX heading arguments
    bullets: list[Bullet] = field(default_factory=list)
    extra: str = ""           # raw LaTeX between heading and bullets (e.g. "Courses: ...")

    @property
    def title(self) -> str:
        if self.kind == "project":
            return L.to_text(self.args[0]).split("|")[0].strip()
        return f"{L.to_text(self.args[0])} - {L.to_text(self.args[2])}"

    @property
    def heading_text(self) -> str:
        return " | ".join(L.to_text(a) for a in self.args)


@dataclass
class Section:
    name: str
    kind: str                 # "entries" | "skills" | "items" | "text"
    raw: str
    entries: list[Entry] = field(default_factory=list)
    skills: list[tuple[str, list[str]]] = field(default_factory=list)
    items: list[Bullet] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.name.lower()


@dataclass
class Resume:
    preamble: str             # everything up to and including \begin{document}
    header: str               # the \begin{center}...\end{center} block (or whatever precedes sections)
    sections: list[Section]
    source: str = ""          # the original file, for diagnostics

    def section(self, *names: str) -> Section | None:
        for s in self.sections:
            if any(n in s.key for n in names):
                return s
        return None

    def bullets(self) -> dict[str, Bullet]:
        out: dict[str, Bullet] = {}
        for s in self.sections:
            for e in s.entries:
                for b in e.bullets:
                    out[b.id] = b
            for b in s.items:
                out[b.id] = b
        return out

    def entries(self) -> dict[str, Entry]:
        return {e.id: e for s in self.sections for e in s.entries}

    def skill_items(self) -> list[str]:
        return [i for s in self.sections for _, items in s.skills for i in items]

    def plain_text(self) -> str:
        parts = []
        for s in self.sections:
            parts.append(f"## {s.name}")
            if s.kind == "text":
                parts.append(L.to_text(s.raw))
            for cat, items in s.skills:
                parts.append(f"{cat}: {', '.join(items)}")
            for e in s.entries:
                parts.append(f"[{e.id}] {e.heading_text}")
                if e.extra.strip():
                    parts.append("  " + L.to_text(e.extra))
                parts += [f"  [{b.id}] {b.text}" for b in e.bullets]
            parts += [f"[{b.id}] {b.text}" for b in s.items]
        return "\n".join(parts)


_PREFIX = {"experience": "exp", "work": "exp", "employment": "exp", "project": "proj",
           "education": "edu", "research": "res", "publication": "pub", "award": "award",
           "honor": "award", "leadership": "lead", "volunteer": "vol"}


def _prefix(name: str) -> str:
    low = name.lower()
    for k, v in _PREFIX.items():
        if k in low:
            return v
    return re.sub(r"[^a-z]", "", low)[:5] or "sec"


def _parse_entries(raw: str, prefix: str) -> list[Entry]:
    heads = sorted(
        [(a, b, args, "sub") for a, b, args in L.find_commands(raw, "resumeSubheading", 4)]
        + [(a, b, args, "project") for a, b, args in L.find_commands(raw, "resumeProjectHeading", 2)]
    )
    entries = []
    for k, (start, end, args, kind) in enumerate(heads):
        stop = heads[k + 1][0] if k + 1 < len(heads) else len(raw)
        body = raw[end:stop]
        e = Entry(id=f"{prefix}{k + 1}", kind=kind, args=args)
        items = L.find_commands(body, "resumeItem", 1)
        e.bullets = [Bullet(id=f"{e.id}.b{j + 1}", latex=it[2][0].strip()) for j, it in enumerate(items)]
        first = items[0][0] if items else len(body)
        extra = body[:first]
        extra = re.sub(r"\\resumeItemListStart|\\resumeItemListEnd|\\resumeSubHeadingListEnd", "", extra)
        extra = L.strip_comments(extra).strip()
        e.extra = extra if L.to_text(extra) else ""
        entries.append(e)
    return entries


def _parse_skills(raw: str) -> list[tuple[str, list[str]]]:
    out = []
    for _, _, (cat, items) in L.find_commands(raw, "textbf", 2):
        items = items.lstrip(":").strip()
        if not items:
            continue
        parts = [p.strip() for p in re.split(r",(?![^()]*\))", L.to_text(items)) if p.strip()]
        out.append((L.to_text(cat), parts))
    return out


def parse(tex: str) -> Resume:
    m = re.search(r"\\begin\{document\}", tex)
    if not m:
        raise ValueError("no \\begin{document} found; is this a LaTeX resume?")
    preamble, body = tex[:m.end()], tex[m.end():]
    body = re.sub(r"\\end\{document\}.*", "", body, flags=re.S)
    secs = [(mm.start(), mm.end()) for mm in re.finditer(r"\\section\{", body)]
    header = body[:secs[0][0]] if secs else body
    sections: list[Section] = []
    used: dict[str, int] = {}
    for k, (start, _) in enumerate(secs):
        name, end = L.read_group(body, start + len("\\section"))
        stop = secs[k + 1][0] if k + 1 < len(secs) else len(body)
        raw = body[end:stop]
        clean = L.strip_comments(raw)
        p = _prefix(name)
        used[p] = used.get(p, 0) + 1
        if used[p] > 1:
            p = f"{p}{used[p]}x"
        if "\\resumeSubheading" in clean or "\\resumeProjectHeading" in clean:
            sec = Section(name, "entries", raw, entries=_parse_entries(raw, p))
        elif re.search(r"\\textbf\{[^}]*\}\s*\{\s*:", clean):
            sec = Section(name, "skills", raw, skills=_parse_skills(raw))
        elif "\\resumeItem" in clean:
            its = L.find_commands(raw, "resumeItem", 1)
            sec = Section(name, "items", raw,
                          items=[Bullet(f"{p}.i{j + 1}", it[2][0].strip()) for j, it in enumerate(its)])
        else:
            sec = Section(name, "text", raw)
        sections.append(sec)
    return Resume(preamble=preamble, header=header.strip("\n"), sections=sections, source=tex)
