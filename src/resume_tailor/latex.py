"""Small, dependency-free helpers for reading and writing Jake-template LaTeX."""

from __future__ import annotations

import re

_GREEK = ["alpha", "beta", "gamma", "delta", "epsilon", "theta", "lambda", "mu", "pi",
          "sigma", "tau", "phi", "omega"]
_GREEK_UNI = dict(zip("αβγδεθλμπστφω", _GREEK))


def skip_ws(s: str, i: int) -> int:
    """Skip whitespace and % comments."""
    n = len(s)
    while i < n:
        if s[i].isspace():
            i += 1
        elif s[i] == "%" and (i == 0 or s[i - 1] != "\\"):
            while i < n and s[i] != "\n":
                i += 1
        else:
            break
    return i


def read_group(s: str, i: int) -> tuple[str, int]:
    """Read a balanced {...} group starting at or after i. Returns (inner, end_index)."""
    i = skip_ws(s, i)
    if i >= len(s) or s[i] != "{":
        raise ValueError(f"expected '{{' at {i}: {s[i:i + 40]!r}")
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise ValueError("unbalanced braces")


def read_args(s: str, i: int, n: int) -> tuple[list[str], int]:
    args = []
    for _ in range(n):
        a, i = read_group(s, i)
        args.append(a)
    return args, i


def find_commands(s: str, name: str, nargs: int) -> list[tuple[int, int, list[str]]]:
    """Find every \\name{..}{..} occurrence. Returns (start, end, args)."""
    out = []
    for m in re.finditer(r"\\" + re.escape(name) + r"(?![A-Za-z])", s):
        # ignore commented-out lines
        line_start = s.rfind("\n", 0, m.start()) + 1
        if "%" in re.sub(r"\\%", "", s[line_start:m.start()]):
            continue
        try:
            args, end = read_args(s, m.end(), nargs)
        except ValueError:
            continue
        out.append((m.start(), end, args))
    return out


def strip_comments(s: str) -> str:
    return "\n".join(re.sub(r"(?<!\\)%.*$", "", line) for line in s.splitlines())


def to_text(latex: str) -> str:
    """Convert a LaTeX snippet into readable plain text (for LLM input and checks)."""
    s = strip_comments(latex)
    s = re.sub(r"\\href\{[^}]*\}\{\\fa[A-Za-z]+\}", "", s)            # icon-only links
    s = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\fa[A-Za-z]+(\{[^}]*\})?\\?\s?", "", s)
    s = s.replace("$|$", "|").replace("$\\times$", "x")
    for g in _GREEK:
        s = s.replace("\\" + g, g)
    s = re.sub(r"\$([^$]*)\$", r"\1", s)
    s = s.replace("\\%", "%").replace("\\&", "&").replace("\\_", "_").replace("\\#", "#")
    s = s.replace("\\$", "$").replace("--", "-").replace("~", " ").replace("\\\\", " ")
    s = re.sub(r"\\(textbf|textit|emph|underline|small|scshape|large|Large|Huge|textsc)\b", "", s)
    s = re.sub(r"\\[A-Za-z]+\*?", "", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def escape(text: str) -> str:
    """Escape plain text for LaTeX. Supports **bold** markup from the model."""
    s = text
    s = s.replace("\\", r"\textbackslash{}")
    s = re.sub(r"([&%$#_{}])", r"\\\1", s)
    s = s.replace("~", r"\textasciitilde{}").replace("^", r"\textasciicircum{}")
    s = s.replace("textbackslash\\{\\}", "textbackslash{}")
    s = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", s)
    s = s.replace("–", "--").replace("—", "---").replace("’", "'").replace("“", "``").replace("”", "''")
    for u, g in _GREEK_UNI.items():
        s = s.replace(u, f"$\\{g}$")
    s = s.replace("×", r"$\times$").replace("→", r"$\rightarrow$").replace("≈", r"$\approx$")
    return s
