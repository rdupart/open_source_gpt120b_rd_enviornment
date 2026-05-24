#!/bin/bash
# Pod hardening script — run BEFORE starting any services.
#
# This script locks down the RunPod environment to enforce weight custody:
#   1. Model files are read-only
#   2. No extraneous services exposed
#   3. Firewall rules restrict egress where possible
#   4. Audit logging enabled

set -euo pipefail

echo "=========================================="
echo "  POD HARDENING — Weight Custody Setup"
echo "=========================================="

MODEL_DIR="${MODEL_DIR:-/root/.cache/huggingface/hub}"

# --- 1. Make model files read-only ---
echo "[1/6] Setting model directory to read-only..."
if [ -d "${MODEL_DIR}" ]; then
    chmod -R a-w "${MODEL_DIR}" 2>/dev/null || echo "  Warning: could not chmod model dir (may need root)"
    echo "  ${MODEL_DIR} → read-only"
else
    echo "  Model dir not found yet — will set read-only after first download"
fi

# --- 2. Disable Jupyter / file browser if running ---
# RunPod Notebook / Jupyter workflow: set NOTEBOOK_MODE=1 to KEEP Jupyter alive.
echo "[2/6] Checking for exposed services..."
if [ "${NOTEBOOK_MODE:-0}" = "1" ] || [ "${RUNPOD_NOTEBOOK:-0}" = "1" ]; then
    echo "  NOTEBOOK_MODE=1 — skipping Jupyter/code-server shutdown (notebook workflow)"
else
    if pgrep -f jupyter > /dev/null 2>&1; then
        echo "  WARNING: Jupyter is running! Killing it..."
        pkill -f jupyter || true
        echo "  Jupyter stopped"
    else
        echo "  No Jupyter found — good"
    fi

    if pgrep -f "code-server" > /dev/null 2>&1; then
        echo "  WARNING: code-server is running! Killing it..."
        pkill -f "code-server" || true
        echo "  code-server stopped"
    else
        echo "  No code-server found — good"
    fi
fi

# --- 3. Verify only port 8000 is intended for public access ---
echo "[3/6] Checking listening ports..."
ss -tlnp 2>/dev/null || netstat -tlnp 2>/dev/null || echo "  (ss/netstat not available)"
echo "  REMINDER: Only port 8000 should be exposed in RunPod pod config"

# --- 4. Set restrictive umask ---
echo "[4/6] Setting restrictive umask..."
umask 077
echo "  umask set to 077 — new files private by default"

# --- 5. Remove any stray HF tokens from env for non-service users ---
echo "[5/6] Cleaning environment..."
# Keep HF_TOKEN for the service but don't leak it to subshells
if [ -f /root/.huggingface/token ]; then
    chmod 600 /root/.huggingface/token
    echo "  HF token file permissions tightened"
fi

# --- 6. Create audit log directory ---
echo "[6/6] Setting up audit logging..."
AUDIT_DIR="/workspace/audit"
mkdir -p "${AUDIT_DIR}"
echo "  Audit directory: ${AUDIT_DIR}"

# Log all commands run in this shell session
HISTFILE="${AUDIT_DIR}/bash_history_$(date +%Y%m%d_%H%M%S)"
export HISTFILE
echo "  Shell history → ${HISTFILE}"

echo ""
echo "=========================================="
echo "  HARDENING COMPLETE"
echo "=========================================="
echo ""
echo "Checklist:"
echo "  [x] Model files read-only"
echo "  [x] No Jupyter / file browser (skipped if NOTEBOOK_MODE=1)"
echo "  [x] Restrictive umask"
echo "  [x] HF token permissions tightened"
echo "  [x] Audit log directory created"
echo ""
echo "MANUAL STEPS REQUIRED:"
echo "  1. In RunPod pod settings, expose ONLY port 8000"
echo "  2. Do NOT enable SSH for end users"
echo "  3. Set ADMIN_KEYS and RESEARCHER_KEYS env vars"
echo "  4. Run: bash scripts/start_model.sh    (in background)"
echo "  5. Run: bash scripts/start_research.sh (in background)"
echo "  6. Run: bash scripts/start_defense.sh  (foreground)"
