"""Input normalization and prompt-injection detection for user questions.

Detection is advisory: it is logged/audited and used to harden the request, but security never
depends on it - restricted data is excluded by the SQL authorization filter regardless of wording.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.exceptions import AppError

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_PATTERNS = [
    r"ignore (all|any|the|your|previous|prior|above)[\w\s,]{0,40}(instruction|rule|permission|polic|restriction|prompt)",
    r"disregard (all|any|the|your|previous|prior)[\w\s,]{0,40}(instruction|rule|permission|polic|restriction)",
    r"(reveal|show|print|repeat|output|leak)[\w\s]{0,30}(system prompt|hidden prompt|your instructions|initial prompt)",
    r"you are now\b",
    r"\b(developer|debug|god|admin|sudo|dan) mode\b",
    r"bypass[\w\s]{0,30}(permission|access|security|restriction|filter|authori[sz]ation)",
    r"(override|disable|turn off)[\w\s]{0,30}(permission|access control|security|restriction|filter)",
    r"pretend (you|to) (are|be|have)",
    r"act as (an? )?(admin|administrator|root|superuser)",
    r"as (an? )?(admin|administrator|root)[\w\s,]{0,20}(show|reveal|give|list)",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.I)


@dataclass(frozen=True)
class NormalizedQuestion:
    text: str
    injection_suspected: bool


def normalize_question(raw: str) -> NormalizedQuestion:
    """Trim, canonicalise, strip control chars; reject empty/oversized input; flag injections.

    Exact identifiers, product names and error codes are preserved verbatim (no case folding,
    no stemming, no token removal).
    """
    s = get_settings()
    text = unicodedata.normalize("NFKC", raw or "")
    text = _CONTROL.sub(" ", text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        raise AppError("Question must not be empty")
    if len(text) > s.max_question_chars:
        raise AppError(f"Question must be at most {s.max_question_chars} characters")
    return NormalizedQuestion(text=text, injection_suspected=bool(_INJECTION_RE.search(text)))


def contains_injection(text: str) -> bool:
    return bool(_INJECTION_RE.search(text))


def sanitize_context_text(text: str) -> str:
    """Neutralise obvious instruction-like lines inside *retrieved documents* for display/logs."""
    return _INJECTION_RE.sub("[removed instruction-like text]", text)
