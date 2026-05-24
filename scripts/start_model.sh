#!/bin/bash
# Launch vLLM model server — INTERNAL ONLY (127.0.0.1:8001)
# This should NEVER be exposed publicly.

set -euo pipefail

MODEL_ID="${MODEL_ID:-openai/gpt-oss-120b}"

echo "Starting vLLM server for ${MODEL_ID}..."
echo "Binding to 127.0.0.1:8001 (internal only)"

python -m vllm.entrypoints.openai.api_server \
    --model "${MODEL_ID}" \
    --port 8001 \
    --host 127.0.0.1 \
    --dtype bfloat16 \
    --gpu-memory-utilization 0.92 \
    --max-model-len 8192 \
    --max-num-seqs 64 \
    --tensor-parallel-size 1 \
    --trust-remote-code
