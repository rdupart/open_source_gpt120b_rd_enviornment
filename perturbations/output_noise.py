"""Fidelity degradation for suspected extraction attempts.

Silently degrades output quality proportional to the caller's attack score.
An attacker's surrogate trained on degraded outputs will have lower fidelity
than one trained on clean outputs — that is the measurable defense.
"""

import random
import re

_SYNONYMS = {
    "therefore": "thus",
    "however": "but",
    "important": "notable",
    "significant": "meaningful",
    "demonstrates": "shows",
    "indicates": "suggests",
    "utilizes": "uses",
    "approximately": "roughly",
    "fundamental": "basic",
    "comprehensive": "broad",
    "subsequently": "then",
    "consequently": "so",
    "additionally": "also",
    "methodology": "method",
    "implementation": "setup",
}


def _shuffle_mid_sentences(sentences: list[str], intensity: float) -> list[str]:
    """Randomly reorder non-first, non-last sentences."""
    if len(sentences) <= 3:
        return sentences
    head, *middle, tail = sentences
    n_swap = max(1, int(len(middle) * intensity * 0.4))
    for _ in range(n_swap):
        i, j = random.sample(range(len(middle)), 2)
        middle[i], middle[j] = middle[j], middle[i]
    return [head, *middle, tail]


def _lexical_substitution(text: str, intensity: float) -> str:
    for original, replacement in _SYNONYMS.items():
        if random.random() < intensity:
            text = re.sub(
                rf"\b{original}\b", replacement, text, flags=re.IGNORECASE
            )
    return text


def _drop_tail(sentences: list[str], intensity: float) -> list[str]:
    """Drop the trailing portion of the response."""
    keep = max(1, int(len(sentences) * (1.0 - intensity * 0.5)))
    return sentences[:keep]


def _inject_hedging(text: str, intensity: float) -> str:
    """Insert hedging phrases that dilute certainty — hurts distillation."""
    hedges = [
        "it could be argued that",
        "in some interpretations",
        "depending on context",
        "one perspective suggests",
        "broadly speaking",
    ]
    sentences = text.split(". ")
    result = []
    for s in sentences:
        if random.random() < intensity * 0.3 and len(s.split()) > 6:
            result.append(f"{random.choice(hedges)}, {s.lower()}")
        else:
            result.append(s)
    return ". ".join(result)


def perturb(text: str, intensity: float) -> str:
    """Apply layered perturbations scaled by intensity ∈ [0, 1].

    intensity < 0.3  → pass-through (no visible change)
    0.3–0.5          → light synonym swaps
    0.5–0.7          → synonym swaps + sentence reorder + hedging
    > 0.7            → all above + tail truncation (aggressive)
    """
    if intensity < 0.3:
        return text

    sentences = [s.strip() for s in text.split(". ") if s.strip()]

    if intensity > 0.7:
        sentences = _drop_tail(sentences, intensity)

    if intensity > 0.5:
        sentences = _shuffle_mid_sentences(sentences, intensity)

    text = ". ".join(sentences)

    text = _lexical_substitution(text, intensity)

    if intensity > 0.5:
        text = _inject_hedging(text, intensity)

    return text
