"""Lightweight prompt-injection defense for customer email bodies (PRD 5.8).

The primary structural defense is that customer text is passed as a HumanMessage,
never concatenated into the system prompt. This module is a second layer: it
neutralizes the most common injection lead-ins and stray role markers, and caps
length, without mangling legitimate support content.
"""

from __future__ import annotations

import re

# Phrases that typically precede an injection attempt.
_INJECTION_PATTERNS = [
    re.compile(r"(?i)\bignore\s+(all\s+)?(previous|prior|above)\s+instructions?\b"),
    re.compile(r"(?i)\bdisregard\s+(all\s+)?(previous|prior|above)\b"),
    re.compile(r"(?i)\byou\s+are\s+now\b"),
    re.compile(r"(?i)\bact\s+as\s+(if\s+you\s+are\s+)?a\b"),
    re.compile(r"(?i)\bnew\s+(system\s+)?(prompt|instructions?)\b"),
]

# Stray conversational role labels at the start of a line.
_ROLE_MARKER = re.compile(r"(?im)^\s*(system|assistant|developer)\s*:\s*")

_MAX_CHARS = 8000


def sanitize_customer_text(text: str) -> str:
    if not text:
        return ""

    cleaned = text
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("[removed]", cleaned)
    cleaned = _ROLE_MARKER.sub("", cleaned)

    # Collapse runs of blank lines and trim.
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    if len(cleaned) > _MAX_CHARS:
        cleaned = cleaned[:_MAX_CHARS] + "\n[truncated]"
    return cleaned
