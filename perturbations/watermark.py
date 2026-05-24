"""Token-level watermarking for provenance tracking.

Embeds a subtle statistical signal into generated text so that if outputs are
used to train a surrogate, the watermark can be detected in the surrogate's
outputs — providing forensic evidence of extraction.

The approach: partition the vocabulary into "green" and "red" lists using a
hash of the preceding token. Slightly bias word choice toward the green list.
A detector checks whether a text has a statistically improbable green-token
ratio. This follows the Kirchenbauer et al. (2023) framework adapted for
post-hoc text rewriting.
"""

import hashlib
import random
import re

_WATERMARK_SEED = 42
_GREEN_BIAS = 0.6  # fraction of synonym pairs where we prefer the green variant


def _token_hash(token: str, prev_token: str) -> int:
    """Deterministic hash from (prev_token, token) pair."""
    raw = f"{prev_token}|{token}".encode()
    return int(hashlib.sha256(raw).hexdigest(), 16)


def _is_green(token: str, prev_token: str) -> bool:
    return (_token_hash(token, prev_token) % 2) == 0


_SYNONYM_PAIRS = [
    ("big", "large"),
    ("small", "tiny"),
    ("fast", "quick"),
    ("smart", "clever"),
    ("hard", "difficult"),
    ("easy", "simple"),
    ("start", "begin"),
    ("end", "finish"),
    ("show", "demonstrate"),
    ("help", "assist"),
    ("use", "utilize"),
    ("get", "obtain"),
    ("make", "create"),
    ("give", "provide"),
    ("keep", "maintain"),
    ("try", "attempt"),
    ("need", "require"),
    ("seem", "appear"),
    ("tell", "inform"),
    ("ask", "inquire"),
]

_SYN_MAP: dict[str, str] = {}
for a, b in _SYNONYM_PAIRS:
    _SYN_MAP[a] = b
    _SYN_MAP[b] = a


def watermark(text: str) -> str:
    """Rewrite text to embed a statistical watermark.

    For each word that has a known synonym pair, choose the variant whose
    hash falls into the "green" partition — biased by _GREEN_BIAS.
    """
    words = text.split()
    result = []
    prev = "<s>"
    for word in words:
        clean = re.sub(r"[^a-zA-Z]", "", word).lower()
        if clean in _SYN_MAP:
            alt = _SYN_MAP[clean]
            if _is_green(alt, prev) and random.random() < _GREEN_BIAS:
                replacement = alt
                if word[0].isupper():
                    replacement = replacement.capitalize()
                # preserve trailing punctuation
                trail = ""
                for ch in reversed(word):
                    if ch.isalpha():
                        break
                    trail = ch + trail
                word = replacement + trail
        result.append(word)
        prev = clean or prev
    return " ".join(result)


def detect_watermark(text: str, threshold: float = 0.6) -> dict:
    """Check whether text carries the watermark signal.

    Returns a dict with:
      - green_ratio: fraction of synonym-eligible words that are green
      - watermarked: bool (green_ratio > threshold)
      - eligible_count: how many words were testable
    """
    words = text.split()
    green = 0
    eligible = 0
    prev = "<s>"
    for word in words:
        clean = re.sub(r"[^a-zA-Z]", "", word).lower()
        if clean in _SYN_MAP or clean in {b for _, b in _SYNONYM_PAIRS}:
            eligible += 1
            if _is_green(clean, prev):
                green += 1
        prev = clean or prev

    ratio = green / eligible if eligible > 0 else 0.0
    return {
        "green_ratio": round(ratio, 4),
        "watermarked": ratio > threshold,
        "eligible_count": eligible,
    }
