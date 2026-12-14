"""Deterministic text helpers shared by chunking, keyword search, local embeddings and eval."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_WORD = re.compile(r"[a-z0-9]+")
IDENTIFIER_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)+\b")

STOPWORDS = frozenset(
    """a an and are as at be but by can could did do does for from had has have how i if in into is
    it its me my no not of on or our should so than that the their them then there these they this
    to up us was we were what when where which who whom why will with would you your about any all
    also been being both each get got just many more most much must other out over per some such
    tell via""".split()
)

# Light lexical normalisation so the offline embedder/keyword scorer bridge common wording gaps.
_SYNONYMS = {
    "vacation": "leave",
    "pto": "leave",
    "revert": "rollback",
    "undo": "rollback",
    "reverting": "rollback",
    "wage": "pay",
    "salary": "pay",
    "paycheck": "pay",
    "compensation": "pay",
    "laptop": "device",
    "outage": "incident",
}


# Closed compounds are split so "rollback" and "roll back" produce identical tokens.
_COMPOUNDS = {"rollback": ("roll", "back"), "rollbacks": ("roll", "back")}


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", text).strip()


def stem(word: str) -> str:
    """Tiny suffix stripper: employees/employee -> employe, required/requires -> requir."""
    if len(word) <= 3 or word.isdigit():
        return word
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith(("sses", "xes", "ches", "shes", "zes")):
        word = word[:-2]
    else:
        for suffix in ("ations", "ation", "ingly", "ing", "edly", "ed"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                word = word[: -len(suffix)]
                break
        else:
            if word.endswith("s") and not word.endswith(("ss", "us", "is")):
                word = word[:-1]
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return word


def tokenize(text: str, *, keep_stopwords: bool = False) -> list[str]:
    tokens: list[str] = []
    for raw in _WORD.findall(text.lower()):
        raw = _SYNONYMS.get(raw, raw)
        for part in _COMPOUNDS.get(raw, (raw,)):
            if not keep_stopwords and part in STOPWORDS:
                continue
            tokens.append(stem(part))
    return tokens


def content_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).lower().encode("utf-8")).hexdigest()


def estimate_tokens(text: str) -> int:
    """Cheap tokenizer-agnostic estimate (~4 chars/token, never below the word count / 1.3)."""
    if not text:
        return 0
    return max(1, round(max(len(text) / 4, len(text.split()) / 1.3)))


# Words that appear in almost any corporate document: matching them alone is weak evidence.
GENERIC_TERMS = frozenset(
    stem(w)
    for w in """day days employee employees company acme policy policies work worked
    working people team number amount year years month months week weeks time new use used
    required require need needs process procedure procedures document documents information
    rule rules allowed allow report reports""".split()
)


def term_weight(term: str) -> float:
    return 0.25 if term in GENERIC_TERMS else 1.0


def term_coverage(query: str, passage: str) -> float:
    """Weighted fraction of distinct query content terms present in the passage (0..1).

    Generic words (days, employees, policy ...) carry a quarter of the weight of specific terms
    (annual, leave, rollback ...), so a passage that only shares generic words is not 'evidence'.
    """
    q = set(tokenize(query))
    if not q:
        return 0.0
    p = set(tokenize(passage))
    total = sum(term_weight(t) for t in q)
    return sum(term_weight(t) for t in q & p) / total if total else 0.0


def extract_identifiers(text: str) -> list[str]:
    """Exact identifiers/codes such as ERR-4172 or PROJECT-NEBULA-77 (kept verbatim)."""
    return IDENTIFIER_RE.findall(text)


def shingles(text: str, n: int = 5) -> set[str]:
    words = tokenize(text, keep_stopwords=True)
    if len(words) <= n:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
