#!/bin/bash
# Launch the research backend — INTERNAL ONLY (127.0.0.1:8002)
# Provides activation and gradient extraction endpoints.

set -euo pipefail

echo "Starting Research Backend on 127.0.0.1:8002"
echo "Mock mode: ${MOCK_MODE:-false}"

uvicorn research_backend:app \
    --host 127.0.0.1 \
    --port 8002 \
    --workers 1
