"""Small, conservative scanner for likely secrets in text that is about to leave Context OS.

It errs towards flagging; findings never echo the full secret back, only a masked excerpt.
"""

import re

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("api_key", re.compile(r"\b(?:sk|rk|pk)-(?:live-|test-|proj-)?[A-Za-z0-9_\-]{20,}\b")),
    ("contextos_token", re.compile(r"\bctx_[A-Za-z0-9_\-]{30,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")),
    ("password_in_url", re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s/:@]+:[^\s/@]+@")),
    ("password_assignment", re.compile(
        r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*['\"]?[^\s'\"]{6,}")),
]
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def _luhn(digits: str) -> bool:
    total, double = 0, False
    for char in reversed(digits):
        value = int(char) * (2 if double else 1)
        total += value - 9 if value > 9 else value
        double = not double
    return total % 10 == 0


def _mask(value: str) -> str:
    value = value.strip()
    return value[:4] + "…" + ("*" * 4) if len(value) > 4 else "****"


def scan(text: str) -> list[dict]:
    """Return [{kind, start, end, excerpt}] for likely secrets; excerpt is masked."""
    findings = []
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            findings.append({"kind": kind, "start": match.start(), "end": match.end(), "excerpt": _mask(match.group(0))})
    for match in CARD.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits) and len(set(digits)) > 1:
            findings.append({"kind": "payment_card", "start": match.start(), "end": match.end(), "excerpt": _mask(digits)})
    findings.sort(key=lambda item: (item["start"], item["end"]))
    return findings


def redact(text: str) -> str:
    """Replace every finding with a visible marker (overlapping findings merge)."""
    spans = []
    for finding in scan(text):
        if spans and finding["start"] <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], finding["end"]))
        else:
            spans.append((finding["start"], finding["end"]))
    for start, end in reversed(spans):
        text = text[:start] + "[redacted]" + text[end:]
    return text
