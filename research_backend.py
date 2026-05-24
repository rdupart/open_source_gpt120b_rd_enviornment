"""Research Backend — Activation and Gradient Extraction Server (port 8002).

This runs INSIDE the pod alongside vLLM. It loads the model with transformers
(not vLLM) and uses PyTorch hooks to capture activations and compute gradients
for specific layers/inputs.

SECURITY: This server binds to 127.0.0.1 only. It is NEVER exposed publicly.
All requests come through the defense_api proxy which handles auth, rate
limiting, and clone detection.

Returns sanitized numpy-serializable arrays — NEVER weight tensors.
"""

import os
import json
from typing import Optional

import numpy as np
import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Research Backend (internal)")

MOCK_MODE = os.getenv("MOCK_MODE", "false").lower() == "true"
MODEL_ID = os.getenv("MODEL_ID", "openai/gpt-oss-120b")

_model = None
_tokenizer = None
_hooks = {}


def _load_model():
    """Lazy-load the model. On a real pod this shares GPU with vLLM or uses a
    separate allocation. In mock mode, returns None."""
    global _model, _tokenizer

    if MOCK_MODE:
        return

    if _model is not None:
        return

    from transformers import AutoModelForCausalLM, AutoTokenizer

    _tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, trust_remote_code=True)
    _model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
    )
    _model.eval()


def _get_layer(layer_idx: int):
    """Return the transformer layer module at the given index."""
    if _model is None:
        raise HTTPException(503, "Model not loaded")

    layers = None
    for attr in ("model.layers", "transformer.h", "gpt_neox.layers"):
        parts = attr.split(".")
        obj = _model
        try:
            for p in parts:
                obj = getattr(obj, p)
            layers = obj
            break
        except AttributeError:
            continue

    if layers is None:
        raise HTTPException(500, "Could not locate transformer layers in model")

    if layer_idx < 0 or layer_idx >= len(layers):
        raise HTTPException(400, f"Layer index {layer_idx} out of range [0, {len(layers)})")

    return layers[layer_idx]


def _sanitize_tensor(t: torch.Tensor, max_elements: int = 50_000) -> list:
    """Convert a tensor to a JSON-safe nested list, truncating if huge."""
    flat = t.detach().float().cpu()
    if flat.numel() > max_elements:
        flat = flat.reshape(-1)[:max_elements].reshape(1, -1)
    return flat.numpy().tolist()


# ── Request schemas ────────────────────────────────────────────────────────

class ActivationRequest(BaseModel):
    prompt: str
    layers: list[int] = [0]
    max_tokens: int = 64


class GradientRequest(BaseModel):
    prompt: str
    target: str = ""
    layers: list[int] = [0]


# ── Endpoints ──────────────────────────────────────────────────────────────

@app.post("/activations")
async def get_activations(req: ActivationRequest):
    if MOCK_MODE:
        return {
            "layers": {str(l): [[0.01 * (i + 1) for i in range(10)]] for l in req.layers},
            "shape_info": "mock: [1, seq_len, hidden_dim]",
            "truncated": False,
        }

    _load_model()

    inputs = _tokenizer(req.prompt, return_tensors="pt").to(_model.device)
    captured: dict[int, torch.Tensor] = {}

    handles = []
    for layer_idx in req.layers:
        layer = _get_layer(layer_idx)

        def hook_fn(module, inp, out, idx=layer_idx):
            if isinstance(out, tuple):
                captured[idx] = out[0]
            else:
                captured[idx] = out

        handles.append(layer.register_forward_hook(hook_fn))

    with torch.no_grad():
        _model(**inputs)

    for h in handles:
        h.remove()

    result_layers = {}
    for idx, tensor in captured.items():
        result_layers[str(idx)] = _sanitize_tensor(tensor)

    return {
        "layers": result_layers,
        "shape_info": {str(idx): list(t.shape) for idx, t in captured.items()},
        "truncated": any(t.numel() > 50_000 for t in captured.values()),
    }


@app.post("/gradients")
async def get_gradients(req: GradientRequest):
    if MOCK_MODE:
        return {
            "layers": {str(l): [[0.001 * (i + 1) for i in range(10)]] for l in req.layers},
            "shape_info": "mock: [1, seq_len, hidden_dim]",
        }

    _load_model()

    prompt_text = req.prompt
    if req.target:
        prompt_text = f"{req.prompt} {req.target}"

    inputs = _tokenizer(prompt_text, return_tensors="pt").to(_model.device)

    activations_for_grad: dict[int, torch.Tensor] = {}
    handles = []

    for layer_idx in req.layers:
        layer = _get_layer(layer_idx)

        def hook_fn(module, inp, out, idx=layer_idx):
            tensor = out[0] if isinstance(out, tuple) else out
            tensor.retain_grad()
            activations_for_grad[idx] = tensor

        handles.append(layer.register_forward_hook(hook_fn))

    outputs = _model(**inputs, labels=inputs["input_ids"])
    loss = outputs.loss
    loss.backward()

    for h in handles:
        h.remove()

    result_layers = {}
    shape_info = {}
    for idx, tensor in activations_for_grad.items():
        if tensor.grad is not None:
            result_layers[str(idx)] = _sanitize_tensor(tensor.grad)
            shape_info[str(idx)] = list(tensor.grad.shape)
        else:
            result_layers[str(idx)] = []
            shape_info[str(idx)] = "no gradient captured"

    return {"layers": result_layers, "shape_info": shape_info}


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "mock_mode": MOCK_MODE,
        "model_loaded": _model is not None,
    }
