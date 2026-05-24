"""Secure Research Sandbox — Main Defense API.

This is the SOLE public-facing surface. It proxies requests to:
  - vLLM (port 8001) for chat/completions
  - Research backend (port 8002) for activations/gradients
And applies all four defense layers on every request.
"""

import hashlib
import json
import time
from collections import defaultdict

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

import config
from db import (
    ban, create_alert, get_alerts, get_tier, is_banned, log_query,
)
from monitoring.clone_detector import describe_score, score as clone_score
from monitoring.surveillance import scan_exchange
from perturbations.output_noise import perturb
from perturbations.watermark import watermark

app = FastAPI(
    title="Secure Research Sandbox",
    description="Weight-protected access to frontier open-source models",
    version="0.1.0",
)

# ── Rate limiter (token bucket per key/ip) ─────────────────────────────────

_buckets: dict[str, dict] = defaultdict(
    lambda: {"tokens": float(config.RATE_LIMIT_PUBLIC), "last": time.time()}
)


def _rate_check(identity: str, tier: str) -> bool:
    limit = {
        "admin": 9999,
        "researcher": config.RATE_LIMIT_RESEARCHER,
        "activations": config.RATE_LIMIT_ACTIVATIONS,
        "gradients": config.RATE_LIMIT_GRADIENTS,
    }.get(tier, config.RATE_LIMIT_PUBLIC)

    b = _buckets[identity]
    now = time.time()
    elapsed = now - b["last"]
    refill_rate = limit / 60.0  # tokens per second
    b["tokens"] = min(float(limit), b["tokens"] + elapsed * refill_rate)
    b["last"] = now

    if b["tokens"] < 1:
        return False
    b["tokens"] -= 1
    return True


# ── Auth helper ────────────────────────────────────────────────────────────

def _extract_key(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return request.headers.get("x-api-key", "")


# ── Mock response for local dev ────────────────────────────────────────────

def _mock_chat_response(prompt: str) -> dict:
    return {
        "id": "mock-0",
        "object": "chat.completion",
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": f"[MOCK] This is a simulated response to: {prompt[:80]}",
            },
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": len(prompt.split()), "completion_tokens": 20,
                  "total_tokens": len(prompt.split()) + 20},
    }


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC ENDPOINTS — Tier 0
# ══════════════════════════════════════════════════════════════════════════════

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    ip = request.client.host
    api_key = _extract_key(request)
    tier = get_tier(api_key) if api_key else "public"

    if api_key in config.ADMIN_KEYS:
        tier = "admin"
    elif api_key in config.RESEARCHER_KEYS:
        tier = max(tier, "researcher", key=lambda t: {"public": 0, "researcher": 1, "admin": 2}[t])

    if is_banned(ip, api_key):
        raise HTTPException(403, "Access denied — account suspended")

    if not _rate_check(api_key or ip, tier):
        raise HTTPException(429, "Rate limited — try again later")

    body = await request.json()
    messages = body.get("messages", [])
    prompt = messages[-1]["content"] if messages else ""

    # Clone detection
    suspicion, sig = clone_score(ip, api_key, prompt, endpoint="/v1/chat/completions")
    action = "none"

    # Forward to model (or mock)
    if config.MOCK_MODE:
        result = _mock_chat_response(prompt)
    else:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(config.VLLM_COMPLETIONS, json=body)
            if resp.status_code != 200:
                raise HTTPException(resp.status_code, resp.text)
            result = resp.json()

    content = result["choices"][0]["message"]["content"]

    # Apply defenses based on score
    if suspicion >= config.SCORE_BAN:
        ban(ip, api_key, reason=f"clone_score={suspicion:.2f}")
        content = perturb(content, intensity=1.0)
        action = "ban+perturb"
    elif suspicion >= config.SCORE_PERTURB:
        content = perturb(content, intensity=0.6)
        action = "perturb"
    elif suspicion >= config.SCORE_WATERMARK:
        content = watermark(content)
        action = "watermark"

    result["choices"][0]["message"]["content"] = content

    # Surveillance scan
    flag = scan_exchange(prompt, content)
    if flag.flagged:
        create_alert(
            api_key=api_key, ip=ip, severity=flag.severity,
            category=flag.category, detail=flag.detail,
            prompt_snippet=prompt[:500],
        )

    tokens_used = result.get("usage", {}).get("total_tokens", 0)
    log_query(
        api_key=api_key, ip=ip, endpoint="/v1/chat/completions",
        prompt=prompt, response=content[:2000], tokens_used=tokens_used,
        score=suspicion, action_taken=action, sig=sig,
    )

    return result


# ══════════════════════════════════════════════════════════════════════════════
# RESEARCHER ENDPOINTS — Tier 1
# ══════════════════════════════════════════════════════════════════════════════

def _require_researcher(request: Request) -> tuple[str, str, str]:
    """Enforce researcher-tier auth. Returns (ip, api_key, tier)."""
    ip = request.client.host
    api_key = _extract_key(request)
    tier = get_tier(api_key)

    if api_key in config.ADMIN_KEYS:
        tier = "admin"
    elif api_key in config.RESEARCHER_KEYS:
        tier = "researcher"

    if tier not in ("researcher", "admin"):
        raise HTTPException(403, "Researcher API key required for this endpoint")

    if is_banned(ip, api_key):
        raise HTTPException(403, "Access denied — account suspended")

    return ip, api_key, tier


@app.post("/v1/logits")
async def logits(request: Request):
    ip, api_key, tier = _require_researcher(request)

    if not _rate_check(api_key or ip, tier):
        raise HTTPException(429, "Rate limited")

    body = await request.json()
    messages = body.get("messages", [])
    prompt = messages[-1]["content"] if messages else ""

    suspicion, sig = clone_score(ip, api_key, prompt, endpoint="/v1/logits")

    # Request logprobs from vLLM
    body["logprobs"] = True
    body["top_logprobs"] = body.get("top_logprobs", 5)

    if config.MOCK_MODE:
        result = _mock_chat_response(prompt)
        result["choices"][0]["logprobs"] = {"content": [{"token": "mock", "logprob": -0.5}]}
    else:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(config.VLLM_COMPLETIONS, json=body)
            if resp.status_code != 200:
                raise HTTPException(resp.status_code, resp.text)
            result = resp.json()

    log_query(
        api_key=api_key, ip=ip, endpoint="/v1/logits",
        prompt=prompt, response="[logits]", score=suspicion,
        action_taken="none", sig=sig,
    )
    return result


@app.post("/v1/activations")
async def activations(request: Request):
    ip, api_key, tier = _require_researcher(request)

    if not _rate_check(api_key or ip, "activations"):
        raise HTTPException(429, "Rate limited — activation requests are throttled")

    body = await request.json()
    prompt = body.get("prompt", body.get("text", ""))
    layers = body.get("layers", [0])

    suspicion, sig = clone_score(ip, api_key, prompt, endpoint="/v1/activations")

    if suspicion >= config.SCORE_PERTURB:
        raise HTTPException(
            429,
            "Activation access temporarily restricted due to unusual usage patterns"
        )

    if not config.RESEARCH_BACKEND_ENABLED and not config.MOCK_MODE:
        raise HTTPException(
            503,
            "Research backend disabled (single-GPU 120B: run vLLM only; "
            "set RESEARCH_BACKEND_ENABLED=true on a multi-GPU pod to enable).",
        )

    if config.MOCK_MODE:
        result = {
            "layers": {str(l): [[0.1, 0.2, 0.3]] for l in layers},
            "shape_info": "mock — real activations returned on GPU pod",
        }
    else:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{config.RESEARCH_BACKEND_URL}/activations",
                json={"prompt": prompt, "layers": layers},
            )
            if resp.status_code != 200:
                raise HTTPException(resp.status_code, resp.text)
            result = resp.json()

    log_query(
        api_key=api_key, ip=ip, endpoint="/v1/activations",
        prompt=prompt, response=f"[activations layers={layers}]",
        score=suspicion, action_taken="none", sig=sig,
    )
    return result


@app.post("/v1/gradients")
async def gradients(request: Request):
    ip, api_key, tier = _require_researcher(request)

    if not _rate_check(api_key or ip, "gradients"):
        raise HTTPException(429, "Rate limited — gradient requests are throttled")

    body = await request.json()
    prompt = body.get("prompt", body.get("text", ""))
    target = body.get("target", "")
    layers = body.get("layers", [0])

    suspicion, sig = clone_score(ip, api_key, prompt, endpoint="/v1/gradients")

    if suspicion >= config.SCORE_WATERMARK:
        raise HTTPException(
            429,
            "Gradient access temporarily restricted due to unusual usage patterns"
        )

    if not config.RESEARCH_BACKEND_ENABLED and not config.MOCK_MODE:
        raise HTTPException(
            503,
            "Research backend disabled (single-GPU 120B: run vLLM only; "
            "set RESEARCH_BACKEND_ENABLED=true on a multi-GPU pod to enable).",
        )

    if config.MOCK_MODE:
        result = {
            "layers": {str(l): [[0.01, -0.02, 0.03]] for l in layers},
            "shape_info": "mock — real gradients returned on GPU pod",
        }
    else:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{config.RESEARCH_BACKEND_URL}/gradients",
                json={"prompt": prompt, "target": target, "layers": layers},
            )
            if resp.status_code != 200:
                raise HTTPException(resp.status_code, resp.text)
            result = resp.json()

    log_query(
        api_key=api_key, ip=ip, endpoint="/v1/gradients",
        prompt=prompt, response=f"[gradients layers={layers}]",
        score=suspicion, action_taken="none", sig=sig,
    )
    return result


# ══════════════════════════════════════════════════════════════════════════════
# ADMIN ENDPOINTS — Tier 2
# ══════════════════════════════════════════════════════════════════════════════

def _require_admin(request: Request):
    api_key = _extract_key(request)
    tier = get_tier(api_key)
    if api_key in config.ADMIN_KEYS:
        tier = "admin"
    if tier != "admin":
        raise HTTPException(403, "Admin access required")
    return api_key


@app.get("/v1/admin/logs")
async def admin_logs(request: Request, limit: int = 100):
    _require_admin(request)
    from db import engine, QueryLog
    from sqlalchemy.orm import Session as SASession
    with SASession(engine) as s:
        rows = s.query(QueryLog).order_by(QueryLog.ts.desc()).limit(limit).all()
        return [
            {"id": r.id, "api_key": r.api_key[:8] + "...", "ip": r.ip,
             "endpoint": r.endpoint, "prompt": r.prompt[:200],
             "score": r.score, "action": r.action_taken, "ts": str(r.ts)}
            for r in rows
        ]


@app.get("/v1/admin/alerts")
async def admin_alerts(request: Request, limit: int = 100):
    _require_admin(request)
    return get_alerts(limit=limit)


@app.post("/v1/admin/ban")
async def admin_ban(request: Request):
    _require_admin(request)
    body = await request.json()
    target_ip = body.get("ip", "")
    target_key = body.get("api_key", "")
    reason = body.get("reason", "manual admin ban")
    if not target_ip and not target_key:
        raise HTTPException(400, "Provide ip or api_key to ban")
    ban(target_ip, target_key, reason)
    return {"status": "banned", "ip": target_ip, "api_key": target_key}


# ══════════════════════════════════════════════════════════════════════════════
# Health / info
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "mock_mode": config.MOCK_MODE,
        "research_backend_enabled": config.RESEARCH_BACKEND_ENABLED,
    }


@app.get("/")
async def root():
    return {
        "service": "Secure Research Sandbox",
        "endpoints": {
            "tier_0": ["/v1/chat/completions"],
            "tier_1": ["/v1/logits", "/v1/activations", "/v1/gradients"],
            "tier_2": ["/v1/admin/logs", "/v1/admin/alerts", "/v1/admin/ban"],
        },
        "docs": "/docs",
    }
