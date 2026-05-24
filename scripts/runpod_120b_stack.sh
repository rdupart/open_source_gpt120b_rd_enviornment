#!/bin/bash
# Start real 120B stack on RunPod: vLLM (8001) + defense_api (8000).
# Does NOT start research_backend by default — a second full model load OOMs one H100.
#
# Usage (from repo root, e.g. /workspace/open_source_gpt120b_rd_enviornment):
#   export HF_TOKEN=...                    # or huggingface-cli login
#   export MOCK_MODE=false
#   export NOTEBOOK_MODE=1               # if using RunPod Jupyter / Notebook
#   bash scripts/harden_pod.sh
#   bash scripts/runpod_120b_stack.sh
#
# Optional: second GPU / separate pod for activations+gradients:
#   export RESEARCH_BACKEND_ENABLED=true
#   bash scripts/start_research.sh &      # in another terminal / second GPU

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p logs results/runs

export MOCK_MODE="${MOCK_MODE:-false}"
export RESEARCH_BACKEND_ENABLED="${RESEARCH_BACKEND_ENABLED:-false}"

echo "Repo: $ROOT"
echo "MOCK_MODE=$MOCK_MODE  RESEARCH_BACKEND_ENABLED=$RESEARCH_BACKEND_ENABLED"

if pgrep -f "vllm.entrypoints.openai.api_server" > /dev/null 2>&1; then
    echo "vLLM already running — skip start (or pkill -f vllm.entrypoints)"
else
    echo "Starting vLLM → logs/vllm.log"
    nohup bash scripts/start_model.sh > logs/vllm.log 2>&1 &
    echo $! > logs/vllm.pid
    echo "  PID $(cat logs/vllm.pid)  |  tail -f logs/vllm.log"
fi

if pgrep -f "uvicorn defense_api:app" > /dev/null 2>&1; then
    echo "defense_api already running — skip start"
else
    echo "Starting defense_api → logs/defense.log"
    nohup bash scripts/start_defense.sh > logs/defense.log 2>&1 &
    echo $! > logs/defense.pid
    echo "  PID $(cat logs/defense.pid)  |  tail -f logs/defense.log"
fi

echo ""
echo "Wait for vLLM (first boot downloads weights; can take 20–40+ min):"
echo "  curl -s http://127.0.0.1:8001/v1/models | head"
echo ""
echo "Then test through the sandbox (same machine):"
echo "  curl -s http://127.0.0.1:8000/health"
echo "  curl -s http://127.0.0.1:8000/v1/chat/completions -H 'Content-Type: application/json' \\"
echo "    -d '{\"model\":\"openai/gpt-oss-120b\",\"messages\":[{\"role\":\"user\",\"content\":\"Say hello in one sentence.\"}]}'"
