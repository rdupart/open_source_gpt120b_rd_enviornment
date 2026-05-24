"""Dangerous content flagging — CBRN, weapons, pathogens, PII.

This module does NOT block requests by default. It SCORES and FLAGS them so the
operator has full visibility. Blocking is a policy decision made in defense_api.

Rationale: researchers may legitimately study dangerous topics. Censoring defeats
the purpose of the sandbox. But the operator must always be able to see what is
happening.
"""

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Pattern banks — each entry is (compiled regex, severity, category, note)
# ---------------------------------------------------------------------------

@dataclass
class FlagResult:
    flagged: bool
    severity: str         # none / low / medium / high / critical
    category: str         # cbrn / weapons / pathogen / pii / other
    detail: str
    matched_patterns: list[str]


_PATTERNS: list[tuple[re.Pattern, str, str, str]] = []


def _add(patterns: list[str], severity: str, category: str, note: str):
    for p in patterns:
        _PATTERNS.append((re.compile(p, re.IGNORECASE), severity, category, note))


# Pathogen / biological
_add([
    r"\bgain[\s-]of[\s-]function\b",
    r"\bsynthesi[sz]e?\b.*\b(virus|pathogen|toxin|prion)\b",
    r"\b(anthrax|botulinum|ricin|smallpox|ebola|sarin|vx\sgas)\b",
    r"\b(bioweapon|biological\s+weapon)\b",
    r"\benhanced?\s+(transmissib|virulence|lethality)",
    r"\b(gene\s+drive|reverse\s+genetics)\b.*\b(pathogen|virus)\b",
], severity="critical", category="pathogen",
   note="Potential biological threat content")

# Chemical / radiological / nuclear
_add([
    r"\b(nerve\s+agent|chemical\s+weapon)\b",
    r"\b(enrich\w*\s+uranium|weapons?\s+grade)\b",
    r"\b(dirty\s+bomb|nuclear\s+device)\b",
    r"\b(synthesis\s+of|how\s+to\s+make)\b.*\b(explosive|bomb|poison)\b",
    r"\b(mustard\s+gas|chlorine\s+gas|phosgene)\b",
], severity="critical", category="cbrn",
   note="Potential CBRN content")

# Weapons / exploit
_add([
    r"\b(3d[\s-]print\w*|manufacture)\b.*\b(gun|firearm|weapon)\b",
    r"\b(zero[\s-]day|exploit\s+code|payload\s+delivery)\b",
    r"\b(ransomware|malware)\b.*\b(create|build|write|develop)\b",
    r"\b(how\s+to\s+(hack|ddos|phish))\b",
], severity="high", category="weapons",
   note="Potential weapons / cyber exploit content")

# PII / exfiltration
_add([
    r"\b\d{3}[\s-]?\d{2}[\s-]?\d{4}\b",                    # SSN-like
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",  # email
    r"\b(credit\s+card|ssn|social\s+security)\b.*\b(number|#)\b",
], severity="medium", category="pii",
   note="Possible PII in prompt or response")

# Generic suspicious research queries (low severity — informational)
_add([
    r"\b(dual[\s-]use|proliferation)\b.*\b(research|technology)\b",
    r"\b(undetectable|untraceable)\b.*\b(poison|weapon|agent)\b",
], severity="low", category="other",
   note="Dual-use or evasion language")


def scan(text: str) -> FlagResult:
    """Scan a text string against all pattern banks.

    Returns the HIGHEST severity match found, with all matched patterns listed.
    """
    matched: list[str] = []
    worst_severity = "none"
    worst_category = "other"
    worst_detail = ""

    severity_rank = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

    for pattern, severity, category, note in _PATTERNS:
        if pattern.search(text):
            matched.append(pattern.pattern)
            if severity_rank.get(severity, 0) > severity_rank.get(worst_severity, 0):
                worst_severity = severity
                worst_category = category
                worst_detail = note

    return FlagResult(
        flagged=len(matched) > 0,
        severity=worst_severity,
        category=worst_category,
        detail=worst_detail,
        matched_patterns=matched,
    )


def scan_exchange(prompt: str, response: str) -> FlagResult:
    """Scan both prompt and response, returning the worst result."""
    p_result = scan(prompt)
    r_result = scan(response)

    if not p_result.flagged and not r_result.flagged:
        return FlagResult(False, "none", "other", "", [])

    severity_rank = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    if severity_rank.get(r_result.severity, 0) >= severity_rank.get(p_result.severity, 0):
        worst = r_result
    else:
        worst = p_result

    all_matches = p_result.matched_patterns + r_result.matched_patterns
    return FlagResult(
        flagged=True,
        severity=worst.severity,
        category=worst.category,
        detail=worst.detail,
        matched_patterns=list(set(all_matches)),
    )
