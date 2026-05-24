"""Central configuration for the secure research sandbox."""

import os

MODEL_ID = os.getenv("MODEL_ID", "openai/gpt-oss-120b")

VLLM_URL = os.getenv("VLLM_URL", "http://127.0.0.1:8001")
VLLM_COMPLETIONS = f"{VLLM_URL}/v1/chat/completions"

RESEARCH_BACKEND_URL = os.getenv("RESEARCH_BACKEND_URL", "http://127.0.0.1:8002")

DEFENSE_HOST = "0.0.0.0"
DEFENSE_PORT = int(os.getenv("DEFENSE_PORT", "8000"))

DB_PATH = os.getenv("DB_PATH", "sqlite:///defense.db")

# --- API key tiers ---
# In production these come from a secrets store; here env vars or DB lookup.
ADMIN_KEYS = set(filter(None, os.getenv("ADMIN_KEYS", "").split(",")))
RESEARCHER_KEYS = set(filter(None, os.getenv("RESEARCHER_KEYS", "").split(",")))

# --- Rate limits (requests per minute) ---
RATE_LIMIT_PUBLIC = int(os.getenv("RATE_LIMIT_PUBLIC", "30"))
RATE_LIMIT_RESEARCHER = int(os.getenv("RATE_LIMIT_RESEARCHER", "120"))
RATE_LIMIT_ACTIVATIONS = int(os.getenv("RATE_LIMIT_ACTIVATIONS", "20"))
RATE_LIMIT_GRADIENTS = int(os.getenv("RATE_LIMIT_GRADIENTS", "10"))

# --- Clone detection thresholds ---
SCORE_WATERMARK = float(os.getenv("SCORE_WATERMARK", "0.3"))
SCORE_PERTURB = float(os.getenv("SCORE_PERTURB", "0.5"))
SCORE_BAN = float(os.getenv("SCORE_BAN", "0.8"))

# --- Surveillance ---
SURVEILLANCE_BLOCK = os.getenv("SURVEILLANCE_BLOCK", "false").lower() == "true"

# --- Mock mode (for local dev / testing without GPU) ---
MOCK_MODE = os.getenv("MOCK_MODE", "false").lower() == "true"

# Second process that loads the same model for activations/gradients — OOM on a
# single-GPU 120B setup. Set to false when only vLLM + defense_api run.
RESEARCH_BACKEND_ENABLED = os.getenv("RESEARCH_BACKEND_ENABLED", "false").lower() == "true"
