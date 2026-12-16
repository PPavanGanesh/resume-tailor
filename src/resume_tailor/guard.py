"""Truthfulness guard: deterministic checks that a rewritten line says nothing new.

The model is told to only rephrase facts, but we never take that on trust. Each
generated line is checked against the facts it cites:

* every number (28.5%, 4x, 300, 24 fps) must appear in the cited sources;
* every technical-looking token (PyTorch, ROS2, C++, CUDA) must appear somewhere
  in the candidate's facts;
* no keyword from the job post may appear unless the candidate's facts contain it
  (the most common way tailoring tools quietly invent experience).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)?")
_TECH = re.compile(r"\b(?:[A-Za-z]*[A-Z][A-Za-z]*[A-Z0-9][A-Za-z0-9]*|[A-Za-z]+\d[A-Za-z0-9]*|[A-Za-z]+\+\+|[A-Za-z]+#)")
_COMMON_CAPS = {"I", "AI", "ML", "US", "MS", "BS", "PhD", "B.Tech", "MSc", "OK"}


def norm(s: str) -> str:
    s = s.lower().replace("\\%", "%")
    s = re.sub(r"[\s\-_/]+", " ", s)
    return s


def squash(s: str) -> str:
    return re.sub(r"[^a-z0-9+#]", "", s.lower())


def numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(s)}


def tech_tokens(s: str) -> set[str]:
    plain = s.replace("**", "")
    return {t for t in _TECH.findall(plain) if t not in _COMMON_CAPS and len(t) > 1}


@dataclass
class Flag:
    level: str      # "error" (reverted or dropped) | "warn" (kept, please check)
    where: str
    message: str


def in_text(term: str, text: str) -> bool:
    t, x = norm(term).strip(), norm(text)
    if not t:
        return True
    if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", x):
        return True
    return squash(term) in squash(text)


def check_line(text: str, where: str, cited: str, bank: str, jd_keywords: list[str]) -> list[Flag]:
    flags: list[Flag] = []
    src_nums = numbers(cited)
    for n in sorted(numbers(text) - src_nums):
        flags.append(Flag("error", where, f"number '{n}' is not in the cited source"))
    for tok in sorted(tech_tokens(text)):
        if not in_text(tok, bank):
            flags.append(Flag("warn", where, f"'{tok}' does not appear anywhere in your resume or repos"))
    for kw in jd_keywords:
        if in_text(kw, text) and not in_text(kw, bank):
            flags.append(Flag("error", where, f"job keyword '{kw}' is not supported by your resume or repos"))
    return flags


def check_skill(item: str, bank: str) -> Flag | None:
    if in_text(item, bank):
        return None
    return Flag("error", "skills", f"skill '{item}' is not in your resume or repos; removed")
