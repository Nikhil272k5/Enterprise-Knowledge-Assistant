"""Query normalization (always) and optional rewriting (only for vague follow-ups)."""

from __future__ import annotations

import re

from app.core.text_utils import extract_identifiers

REWRITE_SYSTEM = (
    "Rewrite the user's question as a standalone search query for an internal document search. "
    "Keep every identifier, code, product name and error message EXACTLY as written. Do not answer "
    "the question. Output only the rewritten query."
)

_VAGUE = re.compile(r"^(and |what about |how about |why|what|how|ok|then|it|that|this|those|them)\b.{0,40}$", re.I)


def needs_rewrite(question: str, has_history: bool) -> bool:
    """Rewrite only short, pronoun-led follow-ups that have conversation history to resolve."""
    if not has_history or extract_identifiers(question):
        return False
    return len(question.split()) <= 6 and bool(_VAGUE.match(question.strip()))


def rewrite_question(question: str, history_user_turns: list[str]) -> str:
    """Deterministic, safe rewrite: prepend the previous user question for context."""
    if not history_user_turns:
        return question
    return f"{history_user_turns[-1]} {question}"
