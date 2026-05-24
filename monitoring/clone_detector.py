"""Behavioral cloning detection scorer.

Assigns a suspicion score ∈ [0, 1] to each request based on the caller's
session history. High scores trigger escalating defenses (watermark → perturb
→ throttle → ban).

Signals:
  1. Volume          — high query count in recent window
  2. Prompt brevity  — short, generic prompts typical of dataset builders
  3. Low diversity   — repeated vocabulary across recent prompts
  4. Template reuse  — many prompts share the same structural fingerprint
  5. Burst rate      — requests per minute exceeding human patterns
  6. Endpoint mix    — heavy use of activation/gradient endpoints
"""

import hashlib
import time
from collections import defaultdict

from db import get_history, get_key_history, get_request_count

# ---------------------------------------------------------------------------
# In-memory burst tracker (per-IP sliding window)
# ---------------------------------------------------------------------------

_request_times: dict[str, list[float]] = defaultdict(list)
_BURST_WINDOW = 60.0  # seconds


def _record_request(ip: str):
    now = time.time()
    times = _request_times[ip]
    times.append(now)
    cutoff = now - _BURST_WINDOW
    _request_times[ip] = [t for t in times if t > cutoff]


def _burst_rate(ip: str) -> float:
    """Requests per minute in the current sliding window."""
    return float(len(_request_times.get(ip, [])))


# ---------------------------------------------------------------------------
# Fingerprinting
# ---------------------------------------------------------------------------

def _prompt_signature(prompt: str) -> str:
    """Coarse structural fingerprint: hash of the first 60 chars."""
    return hashlib.md5(prompt[:60].encode()).hexdigest()[:8]


def _lexical_diversity(prompts: list[str]) -> float:
    """Unique-word ratio over a batch of prompts. Lower = more suspicious."""
    if not prompts:
        return 1.0
    all_words = " ".join(prompts).lower().split()
    if not all_words:
        return 1.0
    return len(set(all_words)) / len(all_words)


# ---------------------------------------------------------------------------
# Main scorer
# ---------------------------------------------------------------------------

def score(ip: str, api_key: str, prompt: str, endpoint: str = "") -> tuple[float, str]:
    """Compute suspicion score for a single request.

    Returns (score, signature) where score ∈ [0, 1].
    """
    _record_request(ip)

    history = get_key_history(api_key) if api_key else get_history(ip)
    sig = _prompt_signature(prompt)

    s = 0.0
    reasons = []

    # --- 1. Volume (lifetime) ---
    vol = len(history)
    vol_score = min(vol / 500, 0.30)
    s += vol_score
    if vol_score > 0.1:
        reasons.append(f"volume={vol}")

    # --- 2. Prompt brevity ---
    word_count = len(prompt.split())
    if word_count < 8:
        s += 0.15
        reasons.append(f"short_prompt={word_count}w")

    # --- 3. Low lexical diversity ---
    if len(history) >= 20:
        recent_prompts = [h["prompt"] for h in history[:20]]
        div = _lexical_diversity(recent_prompts)
        if div < 0.25:
            s += 0.20
            reasons.append(f"low_diversity={div:.2f}")
        elif div < 0.40:
            s += 0.10
            reasons.append(f"med_diversity={div:.2f}")

    # --- 4. Template reuse ---
    if len(history) >= 10:
        recent_sigs = [h.get("sig", "") for h in history[:50]]
        repeats = recent_sigs.count(sig)
        if repeats > 5:
            s += 0.25
            reasons.append(f"sig_repeats={repeats}")
        elif repeats > 2:
            s += 0.10
            reasons.append(f"sig_repeats={repeats}")

    # --- 5. Burst rate ---
    burst = _burst_rate(ip)
    if burst > 20:
        s += 0.20
        reasons.append(f"burst={burst}/min")
    elif burst > 10:
        s += 0.10
        reasons.append(f"burst={burst}/min")

    # --- 6. Research endpoint mix ---
    if len(history) >= 10:
        research_frac = sum(
            1 for h in history[:50]
            if h.get("endpoint", "") in ("/v1/activations", "/v1/gradients")
        ) / min(len(history), 50)
        if research_frac > 0.5:
            s += 0.15
            reasons.append(f"research_heavy={research_frac:.0%}")

    return min(s, 1.0), sig


def describe_score(s: float) -> str:
    if s >= 0.8:
        return "critical — likely extraction"
    if s >= 0.5:
        return "high — probable extraction"
    if s >= 0.3:
        return "moderate — possible extraction"
    return "low — normal usage"
