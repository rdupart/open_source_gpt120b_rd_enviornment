#!/bin/bash
# Launch the defense API proxy — this is the ONLY public-facing surface.
# Binds to 0.0.0.0:8000.

set -euo pipefail

echo "Starting Defense API on 0.0.0.0:8000"
echo "Mock mode: ${MOCK_MODE:-false}"

uvicorn defense_api:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 2
